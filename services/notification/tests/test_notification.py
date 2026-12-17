import asyncio
import datetime as dt

import pytest
from sqlalchemy import select

from app.main import Notification, deliver_due, reminder_times
from common import db
from common.db import new_id

SLOT = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).isoformat()


@pytest.fixture(autouse=True)
def contacts(mock_call):
    mock_call({"patient": {"channel": "sms", "consented": True, "address": "+91-0"}})


def booked(**kw):
    return {"appointment_id": new_id("A"), "patient_id": "P-0001", "doctor_id": "D-04", "slot_id": "S-1", "slot": SLOT,
            "department": "ent", **kw}


async def rows(ref):
    async with db.session() as s:
        return (await s.scalars(select(Notification).where(Notification.reference == ref)
                                .order_by(Notification.send_at))).all()


async def settle(ref):
    """Wait until the first message of this booking has left (the delivery loop also runs in the background)."""
    for _ in range(60):
        await deliver_due()
        first = (await rows(ref))[0]
        if first.status != "scheduled":
            return first
        await asyncio.sleep(0.1)
    raise AssertionError("not delivered")


def test_reminders_24h_and_2h_before():
    now = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert [n for n, _ in reminder_times(now + dt.timedelta(days=2), now)] == ["24h", "2h"]
    assert [n for n, _ in reminder_times(now + dt.timedelta(hours=5), now)] == ["2h"]
    assert reminder_times(now + dt.timedelta(hours=1), now) == []


async def test_T3_repeated_event_sends_once(deliver):
    from common.events import build_envelope
    d = booked()
    e = build_envelope("AppointmentBooked", d)
    for _ in range(3):
        await deliver("AppointmentBooked", e)
    await settle(d["appointment_id"])
    r = await rows(d["appointment_id"])
    assert [(x.template, x.status) for x in r] == [("booking_confirmed", "sent"), ("reminder", "scheduled"),
                                                   ("reminder", "scheduled")]


async def test_reschedule_and_cancel_replace_reminders(deliver):
    d = booked()
    live = lambda rs: [x for x in rs if x.template == "reminder" and x.status == "scheduled"]
    await deliver("AppointmentBooked", **d)
    await deliver("AppointmentRescheduled", **{**d, "slot_id": "S-2", "old_slot_id": "S-1"})
    assert len(live(await rows(d["appointment_id"]))) == 2
    await deliver("AppointmentCancelled", **d)
    assert not live(await rows(d["appointment_id"]))


async def test_provider_failure_is_retried(deliver, monkeypatch):
    import app.main as m
    calls = []

    async def flaky(*a):
        if d["appointment_id"] not in a[2]:  # other queued messages are not part of this test
            return "ok"
        calls.append(1)
        if len(calls) < 2:
            raise m.ProviderError
        return "ok"
    d = booked()
    monkeypatch.setattr(m, "mock_provider", flaky)
    await deliver("AppointmentBooked", **d)
    first = await settle(d["appointment_id"])
    assert (first.status, first.attempts) == ("sent", 2)


async def test_no_consent_means_no_message(deliver, mock_call):
    mock_call({"patient": {"channel": "sms", "consented": False, "address": "x"}})
    d = booked()
    await deliver("AppointmentBooked", **d)
    assert (await settle(d["appointment_id"])).status == "suppressed"


async def test_inbox_is_scoped(client, as_, deliver):
    d = booked()
    await deliver("AppointmentBooked", **d)
    await settle(d["appointment_id"])
    r = await client.get("/v1/notifications", headers=as_("patient", patient_id="P-0002"))
    assert r.json()["items"] == []
    assert (await client.get("/v1/notifications", headers=as_("patient"))).json()["items"]


async def test_alert_webhook_needs_the_key(client, as_):
    body = {"data": {"essentials": {"alertRule": "dead-letter", "severity": "Sev2", "monitorCondition": "Fired",
                                    "firedDateTime": "2026-12-17T00:00:00Z"}}}
    assert (await client.post("/v1/platform-alerts/webhook?key=bad", json=body)).status_code == 401
    assert (await client.post("/v1/platform-alerts/webhook?key=hook-key", json=body)).status_code == 200
    r = await client.get("/v1/platform-alerts", headers=as_("sre"))
    assert r.json()["items"][0]["rule"] == "dead-letter"
