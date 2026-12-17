"""Lab service: orders, samples, results, reference ranges, critical-value alerts, patient explanations."""
import asyncio
import datetime as dt

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, ensure_patient_scope, require_role
from common.config import env_int
from common.errors import AppError
from common.events import emit
from common.logging import error, log
from common.mcp import ToolServer
from common.pseudo import patient_ref
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import lab_critical_ack_ms, lab_critical_alerts, lab_critical_delivery_ms, lab_turnaround_ms


class LabTest(db.Base):
    __tablename__ = "reference_ranges"
    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    test_group: Mapped[str] = mapped_column(String(32))
    unit: Mapped[str] = mapped_column(String(16))
    low: Mapped[float]
    high: Mapped[float]
    crit_low: Mapped[float | None]
    crit_high: Mapped[float | None]


class LabOrder(db.Base):
    __tablename__ = "lab_orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32))
    encounter_id: Mapped[str] = mapped_column(String(32))
    tests: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="ordered")  # ordered | sampled | resulted
    ordered_at: Mapped[dt.datetime]
    sampled_at: Mapped[dt.datetime | None]
    resulted_at: Mapped[dt.datetime | None]


class Result(db.Base):
    __tablename__ = "results"
    order_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[float]
    flag: Mapped[str] = mapped_column(String(16))  # normal | low | high | critical_low | critical_high
    entered_by: Mapped[str] = mapped_column(String(80))


class CriticalAlert(db.Base):
    __tablename__ = "critical_alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(32))
    patient_id: Mapped[str] = mapped_column(String(32))
    doctor_id: Mapped[str] = mapped_column(String(32), index=True)
    code: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="detected")  # detected | sent | acknowledged
    late: Mapped[bool] = mapped_column(default=False)
    detected_at: Mapped[dt.datetime]
    sent_at: Mapped[dt.datetime | None]
    acknowledged_at: Mapped[dt.datetime | None]


class Explanation(db.Base):
    __tablename__ = "explanations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    sources: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | released | rejected
    decided_by: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


def flag_value(value: float, t) -> str:
    """Reference-range rule. Critical limits are checked first; the limits themselves are critical."""
    if t.crit_low is not None and value <= t.crit_low:
        return "critical_low"
    if t.crit_high is not None and value >= t.crit_high:
        return "critical_high"
    if value < t.low:
        return "low"
    return "high" if value > t.high else "normal"


router = APIRouter(prefix="/v1/lab", tags=["laboratory"])


@router.get("/reference-ranges")
async def ranges(user: User = Depends(require_role("doctor", "nurse", "lab_technician", SYSTEM)),
                 s=Depends(db.get_session)):
    return {"items": [db.row(t) for t in await s.scalars(select(LabTest).order_by(LabTest.code))]}


@router.get("/orders")
async def orders(status: str | None = None, user: User = Depends(require_role("lab_technician", "doctor", "nurse")),
                 s=Depends(db.get_session)):
    stmt = select(LabOrder).order_by(LabOrder.ordered_at.desc()).limit(100)
    if status:
        stmt = stmt.where(LabOrder.status == status)
    rows = (await s.scalars(stmt)).all()
    audit(s, user, "list", "lab-order", "-", purpose="worklist")
    await s.commit()
    return {"items": [db.row(o) for o in rows]}


async def _order(s, oid: str, lock: bool = False) -> LabOrder:
    o = await s.get(LabOrder, oid, with_for_update=lock)
    if not o:
        raise AppError("NOT_FOUND", "lab order not found")
    return o


async def _results(s, oid: str) -> list[dict]:
    rows = await s.execute(select(Result, LabTest).join(LabTest, LabTest.code == Result.code)
                           .where(Result.order_id == oid).order_by(Result.code))
    return [{"code": t.code, "name": t.name, "value": r.value, "unit": t.unit, "low": t.low, "high": t.high,
             "flag": r.flag} for r, t in rows]


@router.get("/orders/{order_id}")
async def get_order(order_id: str, user: User = Depends(require_role("lab_technician", "doctor", "nurse", "pharmacist",
                                                                     SYSTEM)), s=Depends(db.get_session)):
    o = await _order(s, order_id)
    r = {**db.row(o), "results": await _results(s, order_id)}
    audit(s, user, "read", "lab-result", order_id, o.patient_id)
    await s.commit()
    return r


@router.post("/orders/{order_id}/sample")
async def sample(order_id: str, user: User = Depends(require_role("lab_technician", "nurse")),
                 s=Depends(db.get_session)):
    o = await _order(s, order_id, lock=True)
    if o.status != "ordered":
        raise AppError("DB_CONFLICT", f"the order is already {o.status}")
    o.status, o.sampled_at = "sampled", db.utcnow()
    audit(s, user, "update", "lab-order", o.id, o.patient_id, "sample-collected")
    await s.commit()
    return db.row(o)


class Value(BaseModel):
    code: str = Field(max_length=16)
    value: float = Field(ge=0, le=100000, allow_inf_nan=False)


class ResultsIn(BaseModel):
    results: list[Value] = Field(min_length=1, max_length=20)


@router.post("/orders/{order_id}/results", status_code=201)
async def enter_results(order_id: str, req: ResultsIn, user: User = Depends(require_role("lab_technician")),
                        s=Depends(db.get_session)):
    o = await _order(s, order_id, lock=True)
    if o.status == "resulted":
        raise AppError("DB_CONFLICT", "results have already been entered for this order")
    if {v.code for v in req.results} != set(o.tests) or len(req.results) != len(o.tests):
        raise AppError("VALIDATION_ERROR", f"results: exactly one value for each of {o.tests} is required")
    tests = {t.code: t for t in await s.scalars(select(LabTest).where(LabTest.code.in_(o.tests)))}
    now, flags = db.utcnow(), {}
    for v in req.results:
        flags[v.code] = flag_value(v.value, tests[v.code])
        s.add(Result(order_id=o.id, code=v.code, value=v.value, flag=flags[v.code], entered_by=user.sub))
    o.status, o.resulted_at = "resulted", now
    abnormal = any(f != "normal" for f in flags.values())
    audit(s, user, "create", "lab-result", o.id, o.patient_id)
    for code, f in flags.items():
        if f.startswith("critical"):
            a = CriticalAlert(id=db.new_id("CA"), order_id=o.id, patient_id=o.patient_id, doctor_id=o.doctor_id,
                              code=code, detected_at=now)
            s.add(a)
            emit(s, "CriticalLabValueDetected", alert_id=a.id, order_id=o.id, patient_id=o.patient_id,
                 doctor_id=o.doctor_id, test=code)
            log("lab.critical_detected", patient_ref=patient_ref(o.patient_id), resource_id=a.id)
    emit(s, "LabResultReady", order_id=o.id, patient_id=o.patient_id, doctor_id=o.doctor_id,
         encounter_id=o.encounter_id, result_ref=f"/v1/lab/orders/{o.id}", abnormal=abnormal, tests=o.tests)
    await s.commit()
    for t in tests.values():
        lab_turnaround_ms.record((now - o.ordered_at).total_seconds() * 1000, {"test_group": t.test_group})
    return {**db.row(o), "results": await _results(s, o.id), "abnormal": abnormal}


# ---------------------------------------------------------------- critical alerts
@router.get("/alerts")
async def alerts(user: User = Depends(require_role("doctor", "lab_technician", "nurse")), s=Depends(db.get_session)):
    stmt = select(CriticalAlert).order_by(CriticalAlert.detected_at.desc()).limit(50)
    if user.role == "doctor":
        stmt = stmt.where(CriticalAlert.doctor_id == user.doctor_id)
    rows = (await s.scalars(stmt)).all()
    audit(s, user, "list", "critical-alert", "-", purpose="worklist")
    await s.commit()
    return {"items": [db.row(a) for a in rows]}


async def _alert(s, aid: str) -> CriticalAlert:
    a = await s.get(CriticalAlert, aid, with_for_update=True)
    if not a:
        raise AppError("NOT_FOUND", "alert not found")
    return a


@router.post("/alerts/{alert_id}/sent")
async def alert_sent(alert_id: str, user: User = Depends(require_role(SYSTEM)), s=Depends(db.get_session)):
    """Called by the Lab Results Agent once the doctor has been notified."""
    a = await _alert(s, alert_id)
    if a.sent_at is None:
        a.sent_at = db.utcnow()
        a.status = "sent" if a.status == "detected" else a.status
        audit(s, user, "update", "critical-alert", a.id, a.patient_id, "critical-value-delivery")
        await s.commit()
        lab_critical_alerts.add(1, {"status": "sent"})
        lab_critical_delivery_ms.record((a.sent_at - a.detected_at).total_seconds() * 1000)
    return db.row(a)


@router.post("/alerts/{alert_id}/acknowledge")
async def acknowledge(alert_id: str, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    a = await _alert(s, alert_id)
    if a.status == "acknowledged":
        raise AppError("DB_CONFLICT", "the alert is already acknowledged")
    a.status, a.acknowledged_at = "acknowledged", db.utcnow()
    audit(s, user, "approve", "critical-alert", a.id, a.patient_id, "acknowledge")
    await s.commit()
    ms = (a.acknowledged_at - a.detected_at).total_seconds() * 1000
    lab_critical_alerts.add(1, {"status": "acknowledged"})
    lab_critical_ack_ms.record(ms)
    log("lab.critical_acknowledged", patient_ref=patient_ref(a.patient_id), duration_ms=round(ms), resource_id=a.id)
    return db.row(a)


async def sweep_late(s) -> int:
    """Alerts that nobody acknowledged inside the target time: metric, error log (drives the Sev 1 alert)."""
    limit = db.utcnow() - dt.timedelta(seconds=env_int("CRITICAL_ACK_TARGET_S", 300))
    rows = (await s.scalars(select(CriticalAlert).where(CriticalAlert.status != "acknowledged",
                                                        CriticalAlert.late.is_(False), CriticalAlert.detected_at < limit)
                            .with_for_update(skip_locked=True))).all()
    for a in rows:
        a.late = True
        lab_critical_alerts.add(1, {"status": "late"})
        error("lab.critical_ack_late", patient_ref=patient_ref(a.patient_id), resource_id=a.id, severity="sev1")
    return len(rows)


async def late_loop() -> None:
    while True:
        try:
            async with db.session() as s:
                if await sweep_late(s):
                    await s.commit()
        except Exception as e:  # noqa: BLE001 - the next pass tries again
            error("lab.late_sweep_failed", e, error_code="DB_ERROR")
        await asyncio.sleep(15)


# ---------------------------------------------------------------- patient-facing explanation (released by a doctor)
class ExplanationIn(BaseModel):
    text: str = Field(min_length=10, max_length=4000)
    sources: list[str] = Field(default_factory=list, max_length=10)


class Release(BaseModel):
    approve: bool
    text: str | None = Field(None, min_length=10, max_length=4000)


@router.post("/orders/{order_id}/explanation", status_code=201)
async def save_explanation(order_id: str, req: ExplanationIn, user: User = Depends(require_role("doctor", SYSTEM)),
                           s=Depends(db.get_session)):
    o = await _order(s, order_id)
    x = Explanation(id=db.new_id("X"), order_id=o.id, patient_id=o.patient_id, **req.model_dump())
    s.add(x)
    audit(s, user, "create", "explanation-draft", x.id, o.patient_id, "ai-draft")
    await s.commit()
    return db.row(x)


@router.post("/explanations/{explanation_id}/decision")
async def release(explanation_id: str, req: Release, user: User = Depends(require_role("doctor")),
                  s=Depends(db.get_session)):
    x = await s.get(Explanation, explanation_id, with_for_update=True)
    if not x:
        raise AppError("NOT_FOUND", "explanation not found")
    if x.status != "draft":
        raise AppError("DB_CONFLICT", f"the explanation is already {x.status}")
    x.text = req.text or x.text
    x.status, x.decided_by = "released" if req.approve else "rejected", user.sub
    audit(s, user, "approve" if req.approve else "reject", "explanation", x.id, x.patient_id, "clinical-sign-off")
    await s.commit()
    return db.row(x)


@router.get("/patients/{patient_id}/reports")
async def patient_reports(patient_id: str, user: User = Depends(require_role("patient", "doctor")),
                          s=Depends(db.get_session)):
    """A patient sees a report only after a doctor has released its explanation."""
    ensure_patient_scope(user, patient_id)
    rows = (await s.scalars(select(Explanation).where(Explanation.patient_id == patient_id,
                                                      Explanation.status == "released")
                            .order_by(Explanation.created_at.desc()).limit(20))).all()
    items = [{"order_id": x.order_id, "explanation": x.text, "sources": x.sources, "ai_generated": True,
              "released": True, "results": await _results(s, x.order_id)} for x in rows]
    audit(s, user, "read", "lab-report", patient_id, patient_id)
    await s.commit()
    return {"items": items}


async def on_ordered(s, e):
    d = e["data"]
    s.add(LabOrder(id=d["order_id"], patient_id=d["patient_id"], doctor_id=d["doctor_id"],
                   encounter_id=d["encounter_id"], tests=d["tests"],
                   ordered_at=dt.datetime.fromisoformat(e["occurred_at"])))


tools = ToolServer("lab-mcp")


@tools.tool()
async def get_result(order_id: str) -> dict:
    """Results of a lab order with reference ranges and flags computed by the laboratory rules."""
    return await tools.api("GET", f"/v1/lab/orders/{order_id}")


@tools.tool()
async def get_reference_range(code: str) -> dict:
    """Reference and critical limits of one test code."""
    items = (await tools.api("GET", "/v1/lab/reference-ranges"))["items"]
    return next((t for t in items if t["code"] == code.upper()), {})


@tools.tool()
async def mark_alert_sent(alert_id: str) -> dict:
    """Record that the ordering doctor has been notified of a critical value."""
    return await tools.api("POST", f"/v1/lab/alerts/{alert_id}/sent")


@tools.tool()
async def save_explanation_draft(order_id: str, text: str, sources: list[str]) -> dict:
    """Save a patient-friendly explanation as a draft. The patient cannot see it until a doctor releases it."""
    return await tools.api("POST", f"/v1/lab/orders/{order_id}/explanation", json={"text": text, "sources": sources})


async def seed(s) -> None:
    if await is_empty(s, LabTest):
        s.add_all([LabTest(**{k: v for k, v in t.items() if k != "price"}) for t in load("lab_tests")])


app = create_app("lab-service", "Lab Service", routers=[router], tools=tools, seed=seed, background=[late_loop],
                 handlers={"LabOrdered": on_ordered})
