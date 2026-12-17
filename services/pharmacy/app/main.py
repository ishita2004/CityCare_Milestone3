"""Pharmacy and Inventory service: verification queue, dispensing, stock and reorder levels."""
import datetime as dt

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import CheckConstraint, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, require_role
from common.errors import AppError
from common.events import emit
from common.mcp import ToolServer
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import stock_low


class Drug(db.Base):
    __tablename__ = "drugs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    drug_class: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(24))
    unit_price: Mapped[float]
    stock: Mapped[int]
    reorder_level: Mapped[int]
    max_daily_mg: Mapped[float]
    unit_mg: Mapped[float]
    __table_args__ = (CheckConstraint("stock >= 0", name="ck_stock_not_negative"),)


class QueueItem(db.Base):
    __tablename__ = "prescription_queue"
    prescription_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    doctor_id: Mapped[str] = mapped_column(String(32))
    encounter_id: Mapped[str] = mapped_column(String(32))
    items: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | verified | rejected | dispensed
    warnings: Mapped[list | None]  # from the Pharmacy Safety Agent; null = not checked yet
    verified_by: Mapped[str | None] = mapped_column(String(80))
    override_reason: Mapped[str | None] = mapped_column(String(400))
    received_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Dispense(db.Base):
    __tablename__ = "dispenses"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    prescription_id: Mapped[str] = mapped_column(String(32), unique=True)
    items: Mapped[list]
    dispensed_by: Mapped[str] = mapped_column(String(80))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


router = APIRouter(prefix="/v1", tags=["pharmacy"])
PHARM = require_role("pharmacist")


@router.get("/pharmacy/queue")
async def queue(status: str | None = None, user: User = Depends(PHARM), s=Depends(db.get_session)):
    stmt = select(QueueItem).order_by(QueueItem.received_at.desc()).limit(100)
    if status:
        stmt = stmt.where(QueueItem.status == status)
    rows = (await s.scalars(stmt)).all()
    names = dict((await s.execute(select(Drug.id, Drug.name))).all())
    audit(s, user, "list", "prescription", "-", purpose="worklist")
    await s.commit()
    return {"items": [{**db.row(q), "items": [{**i, "drug_name": names.get(i["drug_id"], "?")} for i in q.items]}
                      for q in rows]}


async def _q(s, pid: str) -> QueueItem:
    q = await s.get(QueueItem, pid, with_for_update=True)
    if not q:
        raise AppError("NOT_FOUND", "prescription is not in the pharmacy queue")
    return q


class Warnings(BaseModel):
    warnings: list[dict] = Field(max_length=40)


@router.post("/pharmacy/queue/{prescription_id}/warnings")
async def save_warnings(prescription_id: str, req: Warnings, user: User = Depends(require_role("pharmacist", SYSTEM)),
                        s=Depends(db.get_session)):
    q = await _q(s, prescription_id)
    q.warnings = req.warnings
    audit(s, user, "update", "prescription", q.prescription_id, q.patient_id, "ai-safety-check")
    await s.commit()
    return db.row(q)


class AdjustedItem(BaseModel):
    drug_id: str = Field(max_length=32)
    dose_mg: float = Field(gt=0, le=10000)
    times_per_day: int = Field(ge=1, le=8)
    days: int = Field(ge=1, le=90)
    quantity: int = Field(ge=1, le=500)


class Verify(BaseModel):
    approve: bool
    reason: str | None = Field(None, max_length=400)
    items: list[AdjustedItem] | None = Field(None, min_length=1, max_length=15)


@router.post("/pharmacy/queue/{prescription_id}/verify")
async def verify(prescription_id: str, req: Verify, user: User = Depends(PHARM), s=Depends(db.get_session)):
    """The pharmacist decides. Overriding a warning, changing items or rejecting needs a reason."""
    q = await _q(s, prescription_id)
    if q.status != "pending":
        raise AppError("DB_CONFLICT", f"the prescription is already {q.status}")
    if (q.warnings or req.items or not req.approve) and not (req.reason and len(req.reason.strip()) >= 5):
        raise AppError("VALIDATION_ERROR", "reason: required when there are warnings, changes or a rejection")
    if req.items:
        known = set(await s.scalars(select(Drug.id)))
        if bad := {i.drug_id for i in req.items} - known:
            raise AppError("VALIDATION_ERROR", f"items: unknown drugs {sorted(bad)}")
        q.items = [i.model_dump() for i in req.items]
    q.status, q.verified_by, q.override_reason = "verified" if req.approve else "rejected", user.sub, req.reason
    audit(s, user, "approve" if req.approve else "reject", "prescription", q.prescription_id, q.patient_id,
          "pharmacist-verification")
    await s.commit()
    return db.row(q)


class DispenseIn(BaseModel):
    prescription_id: str = Field(max_length=32)


@router.post("/dispense", status_code=201)
async def dispense(req: DispenseIn, user: User = Depends(PHARM), s=Depends(db.get_session)):
    q = await _q(s, req.prescription_id)
    if q.status != "verified":
        raise AppError("DB_CONFLICT", f"a {q.status} prescription cannot be dispensed; verify it first")
    need: dict[str, int] = {}
    for i in q.items:
        need[i["drug_id"]] = need.get(i["drug_id"], 0) + i["quantity"]
    # fixed lock order avoids deadlocks between two pharmacists
    drugs = {d.id: d for d in await s.scalars(select(Drug).where(Drug.id.in_(need)).order_by(Drug.id)
                                              .with_for_update())}
    short = [drugs[k].name for k, n in need.items() if drugs[k].stock < n]
    if short:
        raise AppError("DB_CONFLICT", f"not enough stock: {', '.join(short)}")
    low = []
    for k, n in need.items():
        d, before = drugs[k], drugs[k].stock
        d.stock -= n
        if d.stock <= d.reorder_level < before:  # alert once, when the level is crossed
            low.append(d)
            emit(s, "StockBelowReorderLevel", drug_id=d.id, category=d.category, level=d.stock,
                 reorder_level=d.reorder_level)
    lines = [{"drug_id": i["drug_id"], "description": drugs[i["drug_id"]].name, "quantity": i["quantity"],
              "unit_price": drugs[i["drug_id"]].unit_price} for i in q.items]
    x = Dispense(id=db.new_id("DSP"), prescription_id=q.prescription_id, items=lines, dispensed_by=user.sub)
    s.add(x)
    q.status = "dispensed"
    audit(s, user, "create", "dispense", x.id, q.patient_id)
    emit(s, "MedicationDispensed", prescription_id=q.prescription_id, patient_id=q.patient_id,
         encounter_id=q.encounter_id, items=lines)
    await s.commit()
    for d in low:
        stock_low.add(1, {"category": d.category})
    return db.row(x)


@router.get("/stock")
async def stock(low_only: bool = False, user: User = Depends(require_role("pharmacist", "administrator", "doctor",
                                                                          SYSTEM)), s=Depends(db.get_session)):
    stmt = select(Drug).order_by(Drug.name)
    if low_only:
        stmt = stmt.where(Drug.stock <= Drug.reorder_level)
    return {"items": [{**db.row(d), "low": d.stock <= d.reorder_level} for d in await s.scalars(stmt)]}


class Restock(BaseModel):
    quantity: int = Field(ge=1, le=100000)


@router.post("/stock/{drug_id}/restock")
async def restock(drug_id: str, req: Restock, user: User = Depends(PHARM), s=Depends(db.get_session)):
    d = await s.get(Drug, drug_id, with_for_update=True)
    if not d:
        raise AppError("NOT_FOUND", "drug not found")
    d.stock += req.quantity
    await s.commit()
    return db.row(d)


async def on_issued(s, e):
    d = e["data"]
    s.add(QueueItem(prescription_id=d["prescription_id"], patient_id=d["patient_id"], doctor_id=d["doctor_id"],
                    encounter_id=d["encounter_id"], items=d["items"]))


tools = ToolServer("pharmacy-mcp")


@tools.tool()
async def check_stock(drug_ids: list[str]) -> dict:
    """Stock, class, unit strength and maximum daily dose for the given drug ids."""
    items = (await tools.api("GET", "/v1/stock"))["items"]
    return {"items": [i for i in items if i["id"] in drug_ids]}


@tools.tool()
async def get_stock_alerts() -> dict:
    """Drugs at or below their reorder level."""
    items = (await tools.api("GET", "/v1/stock", params={"low_only": True}))["items"]
    return {"items": [{k: i[k] for k in ("id", "name", "category", "stock", "reorder_level")} for i in items]}


@tools.tool()
async def save_prescription_warnings(prescription_id: str, warnings: list[dict]) -> dict:
    """Attach safety warnings to a prescription in the pharmacist's queue. Never approves anything."""
    return await tools.api("POST", f"/v1/pharmacy/queue/{prescription_id}/warnings", json={"warnings": warnings})


async def seed(s) -> None:
    if await is_empty(s, Drug):
        s.add_all([Drug(**d) for d in load("drugs")])


app = create_app("pharmacy-service", "Pharmacy and Inventory Service", routers=[router], tools=tools, seed=seed,
                 handlers={"PrescriptionIssued": on_issued})
