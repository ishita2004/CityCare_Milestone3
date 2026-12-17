import datetime as dt

from app.main import TZ, extend_schedule, weekly_slots


def monday():
    d = dt.datetime.now(TZ).date() + dt.timedelta(days=1)
    while d.weekday() != 0:
        d += dt.timedelta(days=1)
    return d


def test_schedule_rule_closes_on_sundays_except_emergency():
    sunday = dt.date(2026, 12, 20)
    assert weekly_slots("D-01", "cardiology", sunday, 1) == []
    assert len(weekly_slots("D-24", "emergency", sunday, 1)) == 14
    assert len(weekly_slots("D-01", "cardiology", sunday, 7)) == 6 * 14


async def ready(client, as_):
    from common import db
    async with db.session() as s:
        await extend_schedule(s)
        await s.commit()


async def test_slots_by_department_and_date(client, as_):
    await ready(client, as_)
    r = (await client.get("/v1/slots", params={"date": monday(), "department": "dermatology"}, headers=as_("patient"))).json()
    assert len(r["items"]) == 42 and {i["department"] for i in r["items"]} == {"dermatology"}


async def test_only_admin_blocks_slots(client, as_):
    await ready(client, as_)
    sid = f"S-D-01-{monday():%Y%m%d}-0900"
    assert (await client.patch(f"/v1/slots/{sid}", json={"status": "blocked"}, headers=as_("doctor"))).status_code == 403
    r = await client.patch(f"/v1/slots/{sid}", json={"status": "blocked"}, headers=as_("administrator"))
    assert r.json()["status"] == "blocked"


async def test_booking_events_keep_the_schedule_in_step(client, as_, deliver):
    await ready(client, as_)
    a, b = (f"S-D-02-{monday():%Y%m%d}-{t}" for t in ("0900", "0930"))
    base = {"appointment_id": "A-1", "patient_id": "P-0001", "doctor_id": "D-02", "slot": "x", "department": "cardiology"}

    async def status(s):
        return (await client.get(f"/v1/slots/{s}", headers=as_("patient"))).json()["status"]
    assert await deliver("AppointmentBooked", slot_id=a, **base) == "complete"
    assert await status(a) == "booked"
    await deliver("AppointmentRescheduled", slot_id=b, old_slot_id=a, **base)
    assert (await status(a), await status(b)) == ("free", "booked")
    await deliver("AppointmentCancelled", slot_id=b, **base)
    assert await status(b) == "free"
