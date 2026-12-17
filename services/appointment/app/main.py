"""Appointment service: search, book, reschedule, cancel, check in, waiting list.

Double booking is impossible: a partial unique index allows one active appointment per slot, whatever the concurrency.
"""
import datetime as dt
import time

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Index, String, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, ensure_patient_scope, require_role
from common.config import env_float
from common.errors import AppError
from common.events import emit
from common.http import call
from common.logging import log, warn
from common.mcp import ToolServer
from common.pseudo import patient_ref
from common.service import create_app
from common.telemetry import appointments_booked, appointments_noshow, cache_requests

ACTIVE = ("booked", "checked_in")


class Appointment(db.Base):
    __tablename__ = "appointments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32))
    doctor_name: Mapped[str] = mapped_column(String(120), default="")
    department: Mapped[str] = mapped_column(String(32))
    slot_id: Mapped[str] = mapped_column(String(48))
    slot_start: Mapped[dt.datetime] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(16), default="booked")  # booked|checked_in|cancelled|no_show
    channel: Mapped[str] = mapped_column(String(16))
    checked_in_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("uq_active_slot", "slot_id", unique=True,
                            postgresql_where=text("status in ('booked', 'checked_in')")),)


class Waiting(db.Base):
    __tablename__ = "waiting_list"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    department: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting | offered | booked
    offered_slot_id: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


router = APIRouter(prefix="/v1", tags=["appointments"])
CLERKS = ("patient", "receptionist", "nurse")
_cache: dict[tuple, tuple[float, list]] = {}


async def published_slots(department: str | None, date: dt.date, doctor_id: str | None) -> list[dict]:
    """The doctor service's schedule, cached for a few seconds. A stale copy is used if that service is down."""
    key, now = (department, date, doctor_id), time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < env_float("SLOT_CACHE_TTL_S", 20):
        cache_requests.add(1, {"cache": "slots", "result": "hit"})
        return hit[1]
    cache_requests.add(1, {"cache": "slots", "result": "miss"})
    params = {"date": date.isoformat(), **({"department": department} if department else {}),
              **({"doctor_id": doctor_id} if doctor_id else {})}
    try:
        items = (await call("doctor", "GET", "/v1/slots", params=params, as_system=True))["items"]
    except AppError as e:
        if hit and e.retryable:
            warn("slots.stale_cache_used", dependency="doctor", error_code=e.code)
            return hit[1]
        raise
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (now, items)
    return items


@router.get("/slots/search")
async def search_slots(date: dt.date, department: str | None = None, doctor_id: str | None = None,
                       limit: int = Query(40, ge=1, le=200), user: User = Depends(require_role(*CLERKS, "doctor")),
                       s=Depends(db.get_session)):
    if not (department or doctor_id):
        raise AppError("VALIDATION_ERROR", "department or doctor_id is required")
    items = await published_slots(department, date, doctor_id)
    taken = set(await s.scalars(select(Appointment.slot_id).where(
        Appointment.slot_id.in_([i["id"] for i in items]), Appointment.status.in_(ACTIVE))))
    now = db.utcnow()
    free = [{"slot_id": i["id"], "doctor_id": i["doctor_id"], "doctor_name": i["doctor_name"],
             "department": i["department"], "start": i["start_at"]} for i in items
            if i["status"] != "blocked" and i["id"] not in taken and dt.datetime.fromisoformat(i["start_at"]) > now]
    return {"items": free[:limit], "total": len(free)}


class BookRequest(BaseModel):
    slot_id: str = Field(max_length=48)
    patient_id: str | None = Field(None, max_length=32)
    channel: str | None = Field(None, pattern="^(agent|portal|reception)$")


async def _slot(slot_id: str) -> dict:
    slot = await call("doctor", "GET", f"/v1/slots/{slot_id}", as_system=True)
    if slot["status"] == "blocked":
        raise AppError("DB_CONFLICT", "this slot is not available")
    if dt.datetime.fromisoformat(slot["start_at"]) < db.utcnow() - dt.timedelta(minutes=30):
        raise AppError("VALIDATION_ERROR", "slot_id: the slot is in the past")
    return slot


def out(a: Appointment) -> dict:
    return db.row(a, "created_at")


@router.post("/appointments", status_code=201)
async def book(req: BookRequest, user: User = Depends(require_role(*CLERKS)), s=Depends(db.get_session)):
    pid = req.patient_id or user.patient_id
    if not pid:
        raise AppError("VALIDATION_ERROR", "patient_id is required")
    ensure_patient_scope(user, pid)
    slot = await _slot(req.slot_id)
    channel = req.channel or ("portal" if user.is_patient else "reception")
    a = Appointment(id=db.new_id("A"), patient_id=pid, doctor_id=slot["doctor_id"], department=slot["department"],
                    slot_id=slot["id"], slot_start=dt.datetime.fromisoformat(slot["start_at"]), channel=channel,
                    doctor_name="")
    s.add(a)
    try:
        await s.flush()
    except IntegrityError as e:
        raise AppError("DB_CONFLICT", "this slot has just been booked; please choose another") from e
    w = await s.scalar(select(Waiting).where(Waiting.patient_id == pid, Waiting.department == a.department,
                                             Waiting.status != "booked").limit(1))
    if w:
        w.status = "booked"
    audit(s, user, "create", "appointment", a.id, pid, "booking")
    emit(s, "AppointmentBooked", appointment_id=a.id, patient_id=pid, doctor_id=a.doctor_id, slot_id=a.slot_id,
         slot=slot["start_at"], department=a.department, channel=channel)
    await s.commit()
    appointments_booked.add(1, {"channel": channel, "department": a.department})
    log("appointment.booked", patient_ref=patient_ref(pid), channel=channel, department=a.department, status=201)
    return out(a)


@router.get("/appointments")
async def list_appointments(patient_id: str | None = None, date: dt.date | None = None, doctor_id: str | None = None,
                            status: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                            user: User = Depends(require_role(*CLERKS, "doctor", "billing_officer", "administrator",
                                                              SYSTEM)), s=Depends(db.get_session)):
    if user.is_patient:
        patient_id = patient_id or user.patient_id
        ensure_patient_scope(user, patient_id)
    stmt = select(Appointment).order_by(Appointment.slot_start).limit(limit).offset(offset)
    for col, val in ((Appointment.patient_id, patient_id), (Appointment.doctor_id, doctor_id),
                     (Appointment.status, status)):
        if val:
            stmt = stmt.where(col == val)
    if date:
        stmt = stmt.where(func.date(func.timezone("Asia/Kolkata", Appointment.slot_start)) == date)
    return {"items": [out(a) for a in await s.scalars(stmt)], "limit": limit, "offset": offset}


async def _get(s, aid: str, user: User, lock: bool = False) -> Appointment:
    a = await s.get(Appointment, aid, with_for_update=lock)
    if not a:
        raise AppError("NOT_FOUND", "appointment not found")
    ensure_patient_scope(user, a.patient_id)
    return a


@router.get("/appointments/stats")
async def stats(user: User = Depends(require_role("administrator", SYSTEM)), s=Depends(db.get_session)):
    """Aggregates for the operations brief; no patient data."""
    since = db.utcnow() - dt.timedelta(days=7)
    rows = (await s.execute(select(Appointment.department, Appointment.status, func.count()).where(
        Appointment.created_at >= since).group_by(Appointment.department, Appointment.status))).all()
    upcoming = await s.scalar(select(func.count()).select_from(Appointment).where(
        Appointment.status == "booked", Appointment.slot_start.between(db.utcnow(), db.utcnow() + dt.timedelta(days=1))))
    by = {}
    for d, st, n in rows:
        by.setdefault(d, {})[st] = n
    total = sum(n for _, _, n in rows)
    missed = sum(n for _, st, n in rows if st == "no_show")
    return {"window_days": 7, "total": total, "no_show": missed, "no_show_rate": round(missed / total, 4) if total else 0,
            "upcoming_24h": upcoming, "by_department": by}


@router.get("/appointments/{appointment_id}")
async def get_appointment(appointment_id: str, user: User = Depends(require_role(*CLERKS, "doctor", SYSTEM)),
                          s=Depends(db.get_session)):
    return out(await _get(s, appointment_id, user))


class Reschedule(BaseModel):
    slot_id: str = Field(max_length=48)


@router.put("/appointments/{appointment_id}")
async def reschedule(appointment_id: str, req: Reschedule, user: User = Depends(require_role(*CLERKS)),
                     s=Depends(db.get_session)):
    slot = await _slot(req.slot_id)
    a = await _get(s, appointment_id, user, lock=True)
    if a.status != "booked":
        raise AppError("DB_CONFLICT", f"a {a.status} appointment cannot be rescheduled")
    old, old_start, old_dept = a.slot_id, a.slot_start, a.department
    a.slot_id, a.slot_start = slot["id"], dt.datetime.fromisoformat(slot["start_at"])
    a.doctor_id, a.department = slot["doctor_id"], slot["department"]
    try:
        await s.flush()
    except IntegrityError as e:
        raise AppError("DB_CONFLICT", "this slot has just been booked; please choose another") from e
    audit(s, user, "update", "appointment", a.id, a.patient_id, "reschedule")
    emit(s, "AppointmentRescheduled", appointment_id=a.id, patient_id=a.patient_id, doctor_id=a.doctor_id,
         slot_id=a.slot_id, slot=slot["start_at"], old_slot_id=old, department=a.department)
    await offer_to_waiting(s, old, old_start, old_dept)
    await s.commit()
    return out(a)


@router.post("/appointments/{appointment_id}/cancel")
async def cancel(appointment_id: str, user: User = Depends(require_role(*CLERKS)), s=Depends(db.get_session)):
    a = await _get(s, appointment_id, user, lock=True)
    if a.status != "booked":
        raise AppError("DB_CONFLICT", f"a {a.status} appointment cannot be cancelled")
    a.status = "cancelled"
    audit(s, user, "update", "appointment", a.id, a.patient_id, "cancel")
    emit(s, "AppointmentCancelled", appointment_id=a.id, patient_id=a.patient_id, doctor_id=a.doctor_id,
         slot_id=a.slot_id, slot=a.slot_start.isoformat(), department=a.department)
    await offer_to_waiting(s, a.slot_id, a.slot_start, a.department)
    await s.commit()
    return out(a)


async def offer_to_waiting(s, slot_id: str, start: dt.datetime, department: str) -> None:
    """The released slot is offered to the patient who has waited longest."""
    if start < db.utcnow():
        return
    w = await s.scalar(select(Waiting).where(Waiting.department == department, Waiting.status == "waiting")
                       .order_by(Waiting.created_at).limit(1).with_for_update(skip_locked=True))
    if w:
        w.status, w.offered_slot_id = "offered", slot_id
        emit(s, "WaitingListOffered", waiting_id=w.id, patient_id=w.patient_id, slot_id=slot_id,
             slot=start.isoformat(), department=department)


@router.post("/appointments/{appointment_id}/checkin")
async def checkin(appointment_id: str, user: User = Depends(require_role("receptionist", "nurse")),
                  s=Depends(db.get_session)):
    a = await _get(s, appointment_id, user, lock=True)
    if a.status != "booked":
        raise AppError("DB_CONFLICT", f"a {a.status} appointment cannot be checked in")
    a.status, a.checked_in_at = "checked_in", db.utcnow()
    audit(s, user, "update", "appointment", a.id, a.patient_id, "check-in")
    emit(s, "PatientCheckedIn", appointment_id=a.id, patient_id=a.patient_id, doctor_id=a.doctor_id,
         department=a.department, time=a.checked_in_at.isoformat())
    await s.commit()
    return out(a)


@router.post("/appointments/{appointment_id}/no-show")
async def no_show(appointment_id: str, user: User = Depends(require_role("receptionist")), s=Depends(db.get_session)):
    a = await _get(s, appointment_id, user, lock=True)
    if a.status != "booked":
        raise AppError("DB_CONFLICT", f"a {a.status} appointment cannot be marked as a no-show")
    a.status = "no_show"
    audit(s, user, "update", "appointment", a.id, a.patient_id, "no-show")
    await s.commit()
    appointments_noshow.add(1, {"department": a.department})
    return out(a)


class WaitIn(BaseModel):
    department: str = Field(max_length=32)
    patient_id: str | None = None


@router.post("/waiting-list", status_code=201)
async def join_waiting(req: WaitIn, user: User = Depends(require_role("patient", "receptionist")),
                       s=Depends(db.get_session)):
    pid = req.patient_id or user.patient_id
    if not pid:
        raise AppError("VALIDATION_ERROR", "patient_id is required")
    ensure_patient_scope(user, pid)
    w = Waiting(id=db.new_id("W"), patient_id=pid, department=req.department)
    s.add(w)
    await s.commit()
    return db.row(w, "created_at")


@router.get("/waiting-list")
async def waiting(user: User = Depends(require_role("patient", "receptionist")), s=Depends(db.get_session)):
    stmt = select(Waiting).order_by(Waiting.created_at).limit(100)
    if user.is_patient:
        stmt = stmt.where(Waiting.patient_id == user.patient_id)
    return {"items": [db.row(w) for w in await s.scalars(stmt)]}


# ---------------------------------------------------------------- MCP tools
tools = ToolServer("appointment-mcp")


@tools.tool()
async def search_free_slots(department: str, date: str, limit: int = 6) -> dict:
    """Free appointment slots for a department code (e.g. dermatology) on a date (YYYY-MM-DD)."""
    return await tools.api("GET", "/v1/slots/search", params={"department": department, "date": date, "limit": limit})


@tools.tool()
async def book_appointment(slot_id: str, patient_id: str, confirmed: bool) -> dict:
    """Book a slot. Only allowed when the patient has explicitly confirmed this slot."""
    _require(confirmed)
    return await tools.api("POST", "/v1/appointments", json={"slot_id": slot_id, "patient_id": patient_id,
                                                             "channel": "agent"})


@tools.tool()
async def reschedule_appointment(appointment_id: str, new_slot_id: str, confirmed: bool) -> dict:
    """Move an appointment to another slot. Only allowed when the patient has explicitly confirmed."""
    _require(confirmed)
    return await tools.api("PUT", f"/v1/appointments/{appointment_id}", json={"slot_id": new_slot_id})


@tools.tool()
async def cancel_appointment(appointment_id: str, confirmed: bool) -> dict:
    """Cancel an appointment. Only allowed when the patient has explicitly confirmed."""
    _require(confirmed)
    return await tools.api("POST", f"/v1/appointments/{appointment_id}/cancel")


@tools.tool()
async def list_my_appointments() -> dict:
    """Upcoming appointments of the signed-in patient."""
    r = await tools.api("GET", "/v1/appointments", params={"status": "booked"})
    return {"items": [{k: a[k] for k in ("id", "department", "doctor_id", "slot_start", "status")} for a in r["items"]]}


@tools.tool()
async def get_appointment_stats() -> dict:
    """Aggregated booking and no-show figures for the last 7 days (no patient data)."""
    return await tools.api("GET", "/v1/appointments/stats")


def _require(confirmed: bool) -> None:
    if not confirmed:
        from mcp.server.fastmcp.exceptions import ToolError
        raise ToolError("CONFIRMATION_REQUIRED: patient confirmation required")


app = create_app("appointment-service", "Appointment Service", routers=[router], tools=tools)
