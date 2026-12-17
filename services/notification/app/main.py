"""Notification service: templates, reminders, mock SMS/email, retries, staff inbox, Azure Monitor alert receiver."""
import asyncio
import datetime as dt
import hmac
import random
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Index, String, Text, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from common import context, db
from common.auth import SYSTEM, User, require_role
from common.config import env, env_float
from common.errors import AppError
from common.events import record_failed_work
from common.http import call
from common.logging import error, log
from common.mcp import ToolServer
from common.pseudo import patient_ref
from common.service import create_app
from common.telemetry import context_from, current_traceparent, notifications_sent, span

TZ = ZoneInfo(env("HOSPITAL_TZ", "Asia/Kolkata"))
MAX_ATTEMPTS = 5
TEMPLATES = {
    "welcome": "Welcome to CityCare. Your patient id is {patient_id}.",
    "booking_confirmed": "Your {department} appointment {appointment_id} is confirmed for {slot}.",
    "booking_changed": "Your appointment {appointment_id} has moved to {slot}.",
    "booking_cancelled": "Your appointment {appointment_id} has been cancelled.",
    "reminder": "Reminder: your appointment {appointment_id} is at {slot}.",
    "slot_offer": "A {department} slot is free at {slot}. Reply or book online to take it.",
    "report_released": "A doctor has released a lab report for you. Sign in to read it.",
    "invoice": "Invoice {invoice_id} for INR {amount} is ready.",
    "payment": "We received INR {amount} for invoice {invoice_id}. Thank you.",
    "admitted": "You have been admitted to the {ward} ward, bed {bed_id}.",
    "discharged": "You have been discharged. Your discharge instructions and bill are available online.",
    "bill_explained": "Your bill has been explained in plain language. Sign in to read it.",
    "critical_result": "CRITICAL lab value: test {test}, order {order_id}. Acknowledge alert {alert_id} now.",
    "result_ready": "Results are ready for order {order_id}.",
    "stock_low": "Stock of {drug_id} is {level}, at or below the reorder level {reorder_level}.",
    "staff_message": "{message}",
}


class Template(db.Base):
    __tablename__ = "templates"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    body: Mapped[str] = mapped_column(Text)


class Notification(db.Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(120), unique=True)  # a repeated event can never send twice
    recipient_type: Mapped[str] = mapped_column(String(8))  # patient | doctor | role
    recipient_id: Mapped[str] = mapped_column(String(32))
    template: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict]
    reference: Mapped[str] = mapped_column(String(64), default="")
    channel: Mapped[str] = mapped_column(String(8), default="")
    send_at: Mapped[dt.datetime]
    status: Mapped[str] = mapped_column(String(12), default="scheduled")  # scheduled|sent|failed|cancelled|suppressed
    attempts: Mapped[int] = mapped_column(default=0)
    provider_ref: Mapped[str | None] = mapped_column(String(48))
    sent_at: Mapped[dt.datetime | None]
    read_at: Mapped[dt.datetime | None]
    correlation_id: Mapped[str] = mapped_column(String(64), default="-")
    traceparent: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("ix_due", "status", "send_at"), Index("ix_inbox", "recipient_type", "recipient_id"))


class PlatformAlert(db.Base):
    """Alerts delivered by the Azure Monitor action group."""
    __tablename__ = "platform_alerts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rule: Mapped[str] = mapped_column(String(160))
    severity: Mapped[str] = mapped_column(String(8))
    condition: Mapped[str] = mapped_column(String(16))
    fired_at: Mapped[str] = mapped_column(String(40))
    received_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


def local(iso: str) -> str:
    return dt.datetime.fromisoformat(iso).astimezone(TZ).strftime("%d %b %Y, %I:%M %p")


async def schedule(s, key: str, rtype: str, rid: str, template: str, params: dict, when: dt.datetime | None = None,
                   reference: str = "") -> None:
    await s.execute(insert(Notification).values(
        id=db.new_id("NT"), dedupe_key=key, recipient_type=rtype, recipient_id=rid, template=template, params=params,
        reference=reference, channel="inbox" if rtype != "patient" else "", send_at=when or db.utcnow(),
        status="scheduled", attempts=0, correlation_id=context.correlation_id.get(), traceparent=current_traceparent(),
    ).on_conflict_do_nothing(index_elements=["dedupe_key"]))


def reminder_times(slot: dt.datetime, now: dt.datetime) -> list[tuple[str, dt.datetime]]:
    """24 hours and 2 hours before the visit; times already in the past are skipped."""
    return [(n, t) for n, t in (("24h", slot - dt.timedelta(hours=24)), ("2h", slot - dt.timedelta(hours=2))) if t > now]


async def _reminders(s, d: dict) -> None:
    slot = dt.datetime.fromisoformat(d["slot"])
    for name, when in reminder_times(slot, db.utcnow()):
        await schedule(s, f"rem:{name}:{d['appointment_id']}:{d['slot_id']}", "patient", d["patient_id"], "reminder",
                       {"appointment_id": d["appointment_id"], "slot": local(d["slot"])}, when, d["appointment_id"])


async def _cancel_reminders(s, appointment_id: str) -> None:
    await s.execute(update(Notification).where(Notification.reference == appointment_id, Notification.template == "reminder",
                                               Notification.status == "scheduled").values(status="cancelled"))


async def on_registered(s, e):
    await schedule(s, e["event_id"], "patient", e["data"]["patient_id"], "welcome", {"patient_id": e["data"]["patient_id"]})


async def on_booked(s, e):
    d = e["data"]
    await schedule(s, e["event_id"], "patient", d["patient_id"], "booking_confirmed", {
        "department": d["department"].replace("_", " "), "appointment_id": d["appointment_id"], "slot": local(d["slot"])},
        reference=d["appointment_id"])
    await _reminders(s, d)


async def on_rescheduled(s, e):
    d = e["data"]
    await _cancel_reminders(s, d["appointment_id"])
    await schedule(s, e["event_id"], "patient", d["patient_id"], "booking_changed",
                   {"appointment_id": d["appointment_id"], "slot": local(d["slot"])}, reference=d["appointment_id"])
    await _reminders(s, d)


async def on_cancelled(s, e):
    d = e["data"]
    await _cancel_reminders(s, d["appointment_id"])
    await schedule(s, e["event_id"], "patient", d["patient_id"], "booking_cancelled",
                   {"appointment_id": d["appointment_id"]}, reference=d["appointment_id"])


async def on_offer(s, e):
    d = e["data"]
    await schedule(s, e["event_id"], "patient", d["patient_id"], "slot_offer",
                   {"department": d["department"].replace("_", " "), "slot": local(d["slot"])})


def simple(template: str, rtype: str, rid: str, *fields: str):
    """Handler that sends one message; rid is a data field name or a literal role."""
    async def h(s, e):
        d = e["data"]
        await schedule(s, e["event_id"], rtype, d.get(rid, rid), template, {f: d[f] for f in fields})
    return h


# ---------------------------------------------------------------- delivery
class ProviderError(Exception):
    pass


async def mock_provider(channel: str, address: str, body: str) -> str:
    """Pretends to be an SMS/email gateway. MOCK_FAILURE_RATE injects transient failures to exercise the retries."""
    await asyncio.sleep(0.02)
    if random.random() < env_float("MOCK_FAILURE_RATE", 0.05):
        raise ProviderError("provider unavailable")
    return db.new_id("MOCK")


async def deliver_due() -> int:
    async with db.session() as s, s.begin():
        rows = (await s.scalars(select(Notification).where(Notification.status == "scheduled",
                                                           Notification.send_at <= db.utcnow())
                                .order_by(Notification.send_at).limit(20).with_for_update(skip_locked=True))).all()
        templates = {t.key: t.body for t in await s.scalars(select(Template))} if rows else {}
        for n in rows:
            context.correlation_id.set(n.correlation_id)
            n.attempts += 1
            try:
                with span("notification.send", parent=context_from(n.traceparent), template=n.template,
                          attempt=n.attempts):
                    body = templates[n.template].format(**n.params)
                    if n.recipient_type == "patient":
                        c = await call("patient", "GET", f"/v1/patients/{n.recipient_id}/contact", as_system=True)
                        n.channel = c["channel"]
                        if not c["consented"] or not c["address"]:
                            n.status = "suppressed"
                            continue
                        n.provider_ref = await mock_provider(c["channel"], c["address"], body)
                    else:
                        n.provider_ref = "inbox"
                n.status, n.sent_at = "sent", db.utcnow()
            except Exception as e:  # noqa: BLE001 - every provider failure goes through the same retry policy
                if n.attempts >= MAX_ATTEMPTS:
                    n.status = "failed"
                    await record_failed_work("notification", n.id, "DEP_UNAVAILABLE", {"notification_id": n.id})
                else:
                    n.send_at = db.utcnow() + dt.timedelta(seconds=2**n.attempts)
                error("notification.retry", e, attempt=n.attempts, error_code="DEP_UNAVAILABLE")
            notifications_sent.add(1, {"channel": n.channel or "none", "status": n.status})
            log("notification.delivery", channel=n.channel, status=n.status, attempt=n.attempts,
                patient_ref=patient_ref(n.recipient_id) if n.recipient_type == "patient" else None)
        return len(rows)


async def delivery_loop() -> None:
    while True:
        try:
            n = await deliver_due()
        except Exception as e:  # noqa: BLE001 - loop must survive a database outage
            error("notification.loop_failed", e, error_code="DB_ERROR")
            n = 0
            await asyncio.sleep(5)
        if not n:
            await asyncio.sleep(1)


# ---------------------------------------------------------------- API
router = APIRouter(prefix="/v1", tags=["notifications"])


class Send(BaseModel):
    recipient_type: str = Field(pattern="^(patient|doctor|role)$")
    recipient_id: str = Field(max_length=32)
    template: str = Field(max_length=32)
    params: dict = Field(default_factory=dict)
    dedupe_key: str = Field(min_length=4, max_length=120)


@router.post("/notifications", status_code=202)
async def send(req: Send, user: User = Depends(require_role(SYSTEM, "administrator")), s=Depends(db.get_session)):
    body = TEMPLATES.get(req.template)
    if not body:
        raise AppError("VALIDATION_ERROR", "template: unknown template")
    try:
        body.format(**req.params)
    except KeyError as e:
        raise AppError("VALIDATION_ERROR", f"params: missing {e}") from e
    await schedule(s, req.dedupe_key, req.recipient_type, req.recipient_id, req.template, req.params)
    await s.commit()
    n = await s.scalar(select(Notification).where(Notification.dedupe_key == req.dedupe_key))
    return {"id": n.id, "status": n.status}


async def _view(s, rows) -> list[dict]:
    t = {x.key: x.body for x in await s.scalars(select(Template))}
    return [{**db.row(n, "params", "dedupe_key", "traceparent"), "message": t[n.template].format(**n.params)} for n in rows]


@router.get("/notifications")
async def inbox(limit: int = Query(50, ge=1, le=200), user: User = Depends(require_role(
        "patient", "doctor", "nurse", "pharmacist", "administrator", "billing_officer")), s=Depends(db.get_session)):
    rtype, rid = {"patient": ("patient", user.patient_id), "doctor": ("doctor", user.doctor_id)}.get(
        user.role, ("role", user.role))
    rows = (await s.scalars(select(Notification).where(Notification.recipient_type == rtype,
                                                       Notification.recipient_id == rid,
                                                       Notification.status != "cancelled")
                            .order_by(Notification.created_at.desc()).limit(limit))).all()
    return {"items": await _view(s, rows)}


@router.get("/notifications/by-reference/{reference}")
async def by_reference(reference: str, user: User = Depends(require_role("administrator", "receptionist")),
                       s=Depends(db.get_session)):
    rows = (await s.scalars(select(Notification).where(Notification.reference == reference)
                            .order_by(Notification.send_at))).all()
    return {"items": [db.row(n, "params", "traceparent") for n in rows]}


@router.get("/notifications/{notification_id}")
async def get_one(notification_id: str, user: User = Depends(require_role("patient", "administrator", SYSTEM)),
                  s=Depends(db.get_session)):
    n = await s.get(Notification, notification_id)
    if not n or (user.is_patient and (n.recipient_type, n.recipient_id) != ("patient", user.patient_id)):
        raise AppError("NOT_FOUND", "notification not found")
    return db.row(n, "params", "traceparent")


@router.post("/platform-alerts/webhook")
async def azure_alert(request: Request, key: str = "", s=Depends(db.get_session)):
    """Action-group webhook (common alert schema). Authenticated with a shared key from Key Vault."""
    if not hmac.compare_digest(key, env("ALERT_WEBHOOK_KEY")):
        raise AppError("AUTH_INVALID", "invalid webhook key")
    try:
        ess = (await request.json())["data"]["essentials"]
        a = PlatformAlert(rule=str(ess["alertRule"])[:160], severity=str(ess["severity"])[:8],
                          condition=str(ess["monitorCondition"])[:16], fired_at=str(ess["firedDateTime"])[:40])
    except (KeyError, TypeError, ValueError) as e:
        raise AppError("VALIDATION_ERROR", "not a common-schema alert") from e
    s.add(a)
    await s.commit()
    log("platform.alert_received", alert=a.rule, severity=a.severity, state=a.condition)
    return {"stored": a.id}


@router.get("/platform-alerts")
async def platform_alerts(user: User = Depends(require_role("sre", "administrator")), s=Depends(db.get_session)):
    rows = await s.scalars(select(PlatformAlert).order_by(PlatformAlert.id.desc()).limit(100))
    return {"items": [db.row(a) for a in rows]}


async def seed(s) -> None:
    await s.execute(insert(Template).values([{"key": k, "body": v} for k, v in TEMPLATES.items()])
                    .on_conflict_do_nothing())


tools = ToolServer("notification-tools")


@tools.tool()
async def notify_doctor(doctor_id: str, template: str, params: dict, dedupe_key: str) -> dict:
    """Send a templated message to a doctor's inbox. The same dedupe_key is delivered once."""
    return await tools.api("POST", "/v1/notifications", json={
        "recipient_type": "doctor", "recipient_id": doctor_id, "template": template, "params": params, "dedupe_key": dedupe_key})


app = create_app("notification-service", "Notification Service", routers=[router], seed=seed, tools=tools,
                 background=[delivery_loop], handlers={
    "PatientRegistered": on_registered, "AppointmentBooked": on_booked, "AppointmentRescheduled": on_rescheduled,
    "AppointmentCancelled": on_cancelled, "WaitingListOffered": on_offer,
    "LabResultReady": simple("result_ready", "doctor", "doctor_id", "order_id"),
    "StockBelowReorderLevel": simple("stock_low", "role", "pharmacist", "drug_id", "level", "reorder_level"),
    "InvoiceGenerated": simple("invoice", "patient", "patient_id", "invoice_id", "amount"),
    "PaymentReceived": simple("payment", "patient", "patient_id", "invoice_id", "amount"),
    "PatientAdmitted": simple("admitted", "patient", "patient_id", "ward", "bed_id"),
    "PatientDischarged": simple("discharged", "patient", "patient_id"),
})
