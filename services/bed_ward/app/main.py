"""Bed and Ward service: wards, beds, admission, transfer, discharge, occupancy."""
import asyncio
import datetime as dt
import math

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import Index, String, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, require_role
from common.errors import AppError
from common.events import emit
from common.logging import error
from common.mcp import ToolServer
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import beds_occupancy


class Ward(db.Base):
    __tablename__ = "wards"
    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


class Bed(db.Base):
    __tablename__ = "beds"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ward: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="free")  # free | occupied | cleaning | out_of_service


class Admission(db.Base):
    __tablename__ = "admissions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    doctor_id: Mapped[str] = mapped_column(String(32))
    bed_id: Mapped[str] = mapped_column(String(32))
    ward: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="admitted")  # admitted | discharged | cancelled
    admitted_at: Mapped[dt.datetime]
    discharged_at: Mapped[dt.datetime | None]
    # one patient per bed and one bed per patient, enforced by the database
    __table_args__ = (Index("uq_bed_active", "bed_id", unique=True, postgresql_where=text("status = 'admitted'")),
                      Index("uq_patient_active", "patient_id", unique=True,
                            postgresql_where=text("status = 'admitted'")))


def stay_days(start: dt.datetime, end: dt.datetime) -> int:
    """Any started day is charged; the minimum is one day."""
    return max(1, math.ceil((end - start).total_seconds() / 86400))


router = APIRouter(prefix="/v1", tags=["beds and wards"])
STAFF = ("nurse", "receptionist", "doctor", "administrator")


async def occupancy_rows(s) -> list[dict]:
    rows = await s.execute(select(Ward.code, Ward.name, func.count(Bed.id),
                                  func.count(Bed.id).filter(Bed.status == "occupied"),
                                  func.count(Bed.id).filter(Bed.status == "free"))
                           .join(Bed, Bed.ward == Ward.code).group_by(Ward.code, Ward.name).order_by(Ward.code))
    return [{"ward": c, "name": n, "beds": t, "occupied": o, "free": f, "ratio": round(o / t, 4)}
            for c, n, t, o, f in rows]


@router.get("/wards/occupancy")
async def occupancy(user: User = Depends(require_role(*STAFF, SYSTEM)), s=Depends(db.get_session)):
    items = await occupancy_rows(s)
    beds, occ = sum(i["beds"] for i in items), sum(i["occupied"] for i in items)
    return {"items": items, "total": {"beds": beds, "occupied": occ, "ratio": round(occ / beds, 4) if beds else 0}}


@router.get("/beds")
async def beds(ward: str | None = None, status: str | None = None, user: User = Depends(require_role(*STAFF)),
               s=Depends(db.get_session)):
    stmt = select(Bed).order_by(Bed.id)
    if ward:
        stmt = stmt.where(Bed.ward == ward)
    if status:
        stmt = stmt.where(Bed.status == status)
    return {"items": [db.row(b) for b in await s.scalars(stmt)]}


class BedPatch(BaseModel):
    status: str = Field(pattern="^(free|cleaning|out_of_service)$")


@router.put("/beds/{bed_id}")
async def set_bed(bed_id: str, req: BedPatch, user: User = Depends(require_role("nurse", "administrator")),
                  s=Depends(db.get_session)):
    b = await s.get(Bed, bed_id, with_for_update=True)
    if not b:
        raise AppError("NOT_FOUND", "bed not found")
    if b.status == "occupied":
        raise AppError("DB_CONFLICT", "an occupied bed changes only through transfer or discharge")
    b.status = req.status
    await s.commit()
    return db.row(b)


@router.get("/admissions")
async def admissions(status: str | None = "admitted", user: User = Depends(require_role(*STAFF)),
                     s=Depends(db.get_session)):
    stmt = select(Admission).order_by(Admission.admitted_at.desc()).limit(100)
    if status:
        stmt = stmt.where(Admission.status == status)
    return {"items": [db.row(a) for a in await s.scalars(stmt)]}


class Admit(BaseModel):
    patient_id: str = Field(max_length=32)
    doctor_id: str = Field(max_length=32)
    ward: str = Field(max_length=16)


async def _free_bed(s, ward: str) -> Bed:
    b = await s.scalar(select(Bed).where(Bed.ward == ward, Bed.status == "free").order_by(Bed.id).limit(1)
                       .with_for_update(skip_locked=True))
    if not b:
        raise AppError("DB_CONFLICT", f"no free bed in the {ward} ward")
    return b


@router.post("/admissions", status_code=201)
async def admit(req: Admit, user: User = Depends(require_role("nurse")), s=Depends(db.get_session)):
    b = await _free_bed(s, req.ward)
    b.status = "occupied"
    a = Admission(id=db.new_id("ADM"), patient_id=req.patient_id, doctor_id=req.doctor_id, bed_id=b.id, ward=b.ward,
                  status="admitted", admitted_at=db.utcnow())
    s.add(a)
    try:
        await s.flush()
    except IntegrityError as e:
        raise AppError("DB_CONFLICT", "the patient is already admitted") from e
    audit(s, user, "create", "admission", a.id, a.patient_id)
    emit(s, "PatientAdmitted", admission_id=a.id, patient_id=a.patient_id, doctor_id=a.doctor_id, bed_id=b.id,
         ward=b.ward)
    await s.commit()
    await publish_occupancy()
    return db.row(a)


async def _adm(s, aid: str) -> Admission:
    a = await s.get(Admission, aid, with_for_update=True)
    if not a:
        raise AppError("NOT_FOUND", "admission not found")
    if a.status != "admitted":
        raise AppError("DB_CONFLICT", f"the admission is already {a.status}")
    return a


async def _release(s, bed_id: str, status: str) -> None:
    (await s.get(Bed, bed_id, with_for_update=True)).status = status


class Transfer(BaseModel):
    ward: str = Field(max_length=16)


@router.post("/admissions/{admission_id}/transfer")
async def transfer(admission_id: str, req: Transfer, user: User = Depends(require_role("nurse")),
                   s=Depends(db.get_session)):
    a = await _adm(s, admission_id)
    b = await _free_bed(s, req.ward)
    await _release(s, a.bed_id, "cleaning")
    b.status, a.bed_id, a.ward = "occupied", b.id, b.ward
    audit(s, user, "update", "admission", a.id, a.patient_id, "transfer")
    emit(s, "PatientTransferred", admission_id=a.id, patient_id=a.patient_id, bed_id=b.id, ward=b.ward)
    await s.commit()
    await publish_occupancy()
    return db.row(a)


@router.post("/admissions/{admission_id}/discharge")
async def discharge(admission_id: str, user: User = Depends(require_role("nurse", "doctor")),
                    s=Depends(db.get_session)):
    a = await _adm(s, admission_id)
    a.status, a.discharged_at = "discharged", db.utcnow()
    await _release(s, a.bed_id, "free")
    days = stay_days(a.admitted_at, a.discharged_at)
    audit(s, user, "update", "admission", a.id, a.patient_id, "discharge")
    emit(s, "PatientDischarged", admission_id=a.id, patient_id=a.patient_id, bed_id=a.bed_id, ward=a.ward, days=days)
    await s.commit()
    await publish_occupancy()
    return {**db.row(a), "days": days}


@router.post("/admissions/{admission_id}/cancel")
async def cancel(admission_id: str, user: User = Depends(require_role("nurse")), s=Depends(db.get_session)):
    """Saga compensation: frees the bed and tells EMR and Billing to undo their part."""
    a = await _adm(s, admission_id)
    a.status = "cancelled"
    await _release(s, a.bed_id, "free")
    audit(s, user, "update", "admission", a.id, a.patient_id, "cancel")
    emit(s, "AdmissionCancelled", admission_id=a.id, patient_id=a.patient_id, bed_id=a.bed_id)
    await s.commit()
    await publish_occupancy()
    return db.row(a)


async def publish_occupancy() -> None:
    async with db.session() as s:
        for r in await occupancy_rows(s):
            beds_occupancy.set(r["ratio"], {"ward": r["ward"]})


async def gauge_loop() -> None:
    while True:
        try:
            await publish_occupancy()
        except Exception as e:  # noqa: BLE001 - refreshed on the next pass
            error("beds.gauge_failed", e, error_code="DB_ERROR")
        await asyncio.sleep(30)


tools = ToolServer("bed-mcp")


@tools.tool()
async def get_occupancy() -> dict:
    """Beds, occupied beds and occupancy ratio by ward (aggregates)."""
    return await tools.api("GET", "/v1/wards/occupancy")


async def seed(s) -> None:
    if not await is_empty(s, Ward):
        return
    for w in load("wards"):
        s.add(Ward(code=w["code"], name=w["name"]))
        s.add_all([Bed(id=f"{w['code'][:3].upper()}-{n:02d}", ward=w["code"], status="free")
                   for n in range(1, w["beds"] + 1)])


app = create_app("bed-service", "Bed and Ward Service", routers=[router], tools=tools, seed=seed, background=[gauge_loop])
