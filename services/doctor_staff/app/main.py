"""Doctor and Staff service: departments, doctors, weekly schedule and slots."""
import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Index, String, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.auth import ROLES, SYSTEM, User, require_role
from common.config import env, env_int
from common.errors import AppError
from common.logging import error, log
from common.seed import is_empty, load
from common.service import create_app

TZ = ZoneInfo(env("HOSPITAL_TZ", "Asia/Kolkata"))
HOURS = [(h, m) for h in (9, 10, 11, 12, 14, 15, 16) for m in (0, 30)]


class Department(db.Base):
    __tablename__ = "departments"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    block: Mapped[str] = mapped_column(String(4))


class Doctor(db.Base):
    __tablename__ = "doctors"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    department: Mapped[str] = mapped_column(String(32), index=True)
    active: Mapped[bool] = mapped_column(default=True)


class Slot(db.Base):
    __tablename__ = "slots"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    doctor_id: Mapped[str] = mapped_column(String(32))
    department: Mapped[str] = mapped_column(String(32))
    start_at: Mapped[dt.datetime]
    status: Mapped[str] = mapped_column(String(12), default="free")  # free | booked | blocked
    __table_args__ = (Index("uq_slot_doctor_time", "doctor_id", "start_at", unique=True),
                      Index("ix_slot_search", "department", "start_at"))


def slot_id(doctor_id: str, local: dt.datetime) -> str:
    return f"S-{doctor_id}-{local:%Y%m%d-%H%M}"


def weekly_slots(doctor_id: str, department: str, start: dt.date, days: int) -> list[dict]:
    """Half-hour clinics; closed on Sundays except the emergency department."""
    out = []
    for n in range(days):
        day = start + dt.timedelta(days=n)
        if day.weekday() == 6 and department != "emergency":
            continue
        for h, m in HOURS:
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=TZ)
            out.append({"id": slot_id(doctor_id, t), "doctor_id": doctor_id, "department": department, "start_at": t,
                        "status": "free"})
    return out


router = APIRouter(prefix="/v1", tags=["doctors"])
ANY = require_role(*ROLES, SYSTEM)
ADMIN = require_role("administrator")


@router.get("/departments")
async def departments(user: User = Depends(ANY), s=Depends(db.get_session)):
    return {"items": [db.row(d) for d in await s.scalars(select(Department).order_by(Department.code))]}


@router.get("/doctors")
async def doctors(department: str | None = None, user: User = Depends(ANY), s=Depends(db.get_session)):
    stmt = select(Doctor).where(Doctor.active).order_by(Doctor.id)
    if department:
        stmt = stmt.where(Doctor.department == department)
    return {"items": [db.row(d) for d in await s.scalars(stmt)]}


class DoctorIn(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    department: str


@router.post("/doctors", status_code=201)
async def add_doctor(req: DoctorIn, user: User = Depends(ADMIN), s=Depends(db.get_session)):
    if not await s.get(Department, req.department):
        raise AppError("VALIDATION_ERROR", "department: unknown department")
    d = Doctor(id=db.new_id("D"), **req.model_dump())
    s.add(d)
    await s.commit()
    return db.row(d)


def _day(date: dt.date) -> tuple[dt.datetime, dt.datetime]:
    a = dt.datetime(date.year, date.month, date.day, tzinfo=TZ)
    return a, a + dt.timedelta(days=1)


@router.get("/slots")
async def slots(date: dt.date, department: str | None = None, doctor_id: str | None = None,
                status: str | None = Query(None, pattern="^(free|booked|blocked)$"), user: User = Depends(ANY),
                s=Depends(db.get_session)):
    a, b = _day(date)
    stmt = (select(Slot, Doctor.name).join(Doctor, Doctor.id == Slot.doctor_id)
            .where(Slot.start_at >= a, Slot.start_at < b).order_by(Slot.start_at, Slot.doctor_id))
    for col, val in ((Slot.department, department), (Slot.doctor_id, doctor_id), (Slot.status, status)):
        if val:
            stmt = stmt.where(col == val)
    return {"items": [{**db.row(x), "start_at": x.start_at.astimezone(TZ).isoformat(), "doctor_name": n}
                      for x, n in await s.execute(stmt)]}


@router.get("/doctors/{doctor_id}/slots")
async def doctor_slots(doctor_id: str, date: dt.date, user: User = Depends(ANY), s=Depends(db.get_session)):
    return await slots(date, None, doctor_id, None, user, s)


@router.get("/slots/{slot_id}")
async def get_slot(slot_id: str, user: User = Depends(ANY), s=Depends(db.get_session)):
    x = await s.get(Slot, slot_id)
    if not x:
        raise AppError("NOT_FOUND", "slot not found")
    return {**db.row(x), "start_at": x.start_at.astimezone(TZ).isoformat()}


class SlotsIn(BaseModel):
    doctor_id: str
    from_date: dt.date
    days: int = Field(7, ge=1, le=31)


@router.post("/slots", status_code=201)
async def create_slots(req: SlotsIn, user: User = Depends(ADMIN), s=Depends(db.get_session)):
    d = await s.get(Doctor, req.doctor_id)
    if not d:
        raise AppError("NOT_FOUND", "doctor not found")
    n = await _insert(s, weekly_slots(d.id, d.department, req.from_date, req.days))
    await s.commit()
    return {"created": n}


class SlotPatch(BaseModel):
    status: str = Field(pattern="^(free|blocked)$")


@router.patch("/slots/{slot_id}")
async def set_slot(slot_id: str, req: SlotPatch, user: User = Depends(ADMIN), s=Depends(db.get_session)):
    x = await s.get(Slot, slot_id, with_for_update=True)
    if not x:
        raise AppError("NOT_FOUND", "slot not found")
    if x.status == "booked":
        raise AppError("DB_CONFLICT", "a booked slot cannot be changed; reschedule the appointment first")
    x.status = req.status
    await s.commit()
    return db.row(x)


# ---------------------------------------------------------------- events: keep the published schedule in step
async def _set(s, sid: str, status: str) -> None:
    await s.execute(update(Slot).where(Slot.id == sid, Slot.status != "blocked").values(status=status))


async def on_booked(s, e):
    await _set(s, e["data"]["slot_id"], "booked")


async def on_rescheduled(s, e):
    await _set(s, e["data"]["old_slot_id"], "free")
    await _set(s, e["data"]["slot_id"], "booked")


async def on_cancelled(s, e):
    await _set(s, e["data"]["slot_id"], "free")


async def _insert(s, rows: list[dict]) -> int:
    n = 0
    for i in range(0, len(rows), 1000):
        n += (await s.execute(insert(Slot).values(rows[i:i + 1000]).on_conflict_do_nothing())).rowcount
    return n


async def extend_schedule(s) -> int:
    today = dt.datetime.now(TZ).date()
    rows = [r for d in await s.scalars(select(Doctor).where(Doctor.active))
            for r in weekly_slots(d.id, d.department, today, env_int("SCHEDULE_DAYS", 14))]
    return await _insert(s, rows)


async def schedule_loop() -> None:
    """Rolling schedule: once a day, open the new day at the end of the window."""
    while True:
        try:
            async with db.session() as s:
                n = await extend_schedule(s)
                await s.commit()
            log("schedule.extended", count=n)
        except Exception as e:  # noqa: BLE001 - retried on the next pass
            error("schedule.extend_failed", e, error_code="DB_ERROR")
            await asyncio.sleep(60)
            continue
        await asyncio.sleep(6 * 3600)


async def seed(s) -> None:
    if await is_empty(s, Department):
        s.add_all([Department(**d) for d in load("departments")])
        s.add_all([Doctor(**d) for d in load("doctors")])


app = create_app("doctor-service", "Doctor and Staff Service", routers=[router], seed=seed, background=[schedule_loop],
                 handlers={"AppointmentBooked": on_booked, "AppointmentRescheduled": on_rescheduled,
                           "AppointmentCancelled": on_cancelled})
