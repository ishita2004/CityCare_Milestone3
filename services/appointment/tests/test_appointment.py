import asyncio
import datetime as dt

import pytest

from common.errors import AppError

T0 = dt.datetime.now(dt.UTC).replace(minute=0, second=0, microsecond=0) + dt.timedelta(days=3)


def slot(n, status="free"):
    return {"id": f"S-{n}", "doctor_id": "D-04", "doctor_name": "Dr. X", "department": "dermatology", "status": status,
            "start_at": (T0 + dt.timedelta(minutes=30 * n)).isoformat()}


@pytest.fixture(autouse=True)
def doctor_service(mock_call):
    def one(path, kw):
        if path == "/v1/slots":
            return {"items": [slot(n) for n in range(900, 905)] + [slot(905, "blocked")]}
        n = int(path.rsplit("-", 1)[1])
        return slot(n, "blocked" if n == 905 else "free")
    mock_call({"doctor": one})


async def book(client, h, n, **kw):
    return await client.post("/v1/appointments", json={"slot_id": f"S-{n}", **kw}, headers=h)


async def test_T1_twenty_parallel_bookings_one_wins(client, as_, outbox):
    before = len(await outbox("AppointmentBooked"))
    rs = await asyncio.gather(*(book(client, as_("patient", patient_id=f"P-{i:04d}"), 1) for i in range(1, 21)))
    codes = sorted(r.status_code for r in rs)
    assert codes == [201] + [409] * 19
    assert len(await outbox("AppointmentBooked")) == before + 1  # losers publish nothing


async def test_search_hides_booked_and_blocked(client, as_):
    await book(client, as_("patient"), 900)
    r = (await client.get("/v1/slots/search", params={"department": "dermatology", "date": "2030-01-01"}, headers=as_("patient"))).json()
    assert {i["slot_id"] for i in r["items"]} == {f"S-{n}" for n in range(901, 905)}


async def test_patient_cannot_book_for_someone_else(client, as_):
    assert (await book(client, as_("patient"), 2, patient_id="P-0002")).status_code == 403


async def test_blocked_slot_is_refused(client, as_):
    assert (await book(client, as_("patient"), 905)).status_code == 409


async def test_cancel_releases_slot_and_offers_it_to_the_waiting_list(client, as_, outbox):
    a = (await book(client, as_("patient"), 10)).json()
    await client.post("/v1/waiting-list", json={"department": "dermatology"}, headers=as_("patient", patient_id="P-0009"))
    assert (await client.post(f"/v1/appointments/{a['id']}/cancel", headers=as_("patient"))).json()["status"] == "cancelled"
    offer = (await outbox("WaitingListOffered"))[-1]["data"]
    assert (offer["patient_id"], offer["slot_id"]) == ("P-0009", "S-10")
    assert (await book(client, as_("patient", patient_id="P-0009"), 10)).status_code == 201


async def test_reschedule_moves_and_conflicts(client, as_, outbox):
    a = (await book(client, as_("patient"), 20)).json()
    await book(client, as_("patient", patient_id="P-0003"), 21)
    r = await client.put(f"/v1/appointments/{a['id']}", json={"slot_id": "S-21"}, headers=as_("patient"))
    assert r.status_code == 409
    r = await client.put(f"/v1/appointments/{a['id']}", json={"slot_id": "S-22"}, headers=as_("patient"))
    assert r.json()["slot_id"] == "S-22"
    assert (await outbox("AppointmentRescheduled"))[-1]["data"]["old_slot_id"] == "S-20"


async def test_checkin_once_by_staff_only(client, as_, outbox):
    a = (await book(client, as_("patient"), 30)).json()
    url = f"/v1/appointments/{a['id']}/checkin"
    assert (await client.post(url, headers=as_("patient"))).status_code == 403
    assert (await client.post(url, headers=as_("receptionist"))).json()["status"] == "checked_in"
    assert (await client.post(url, headers=as_("receptionist"))).status_code == 409
    assert (await outbox("PatientCheckedIn"))[-1]["data"]["appointment_id"] == a["id"]


async def test_stale_schedule_is_used_when_the_doctor_service_is_down(client, as_, mock_call, monkeypatch):
    q = {"params": {"department": "dermatology", "date": "2030-02-02"}, "headers": as_("patient")}
    assert (await client.get("/v1/slots/search", **q)).status_code == 200
    monkeypatch.setenv("SLOT_CACHE_TTL_S", "0.0001")
    mock_call({"doctor": AppError("DEP_UNAVAILABLE", "down")})
    assert (await client.get("/v1/slots/search", **q)).status_code == 200


async def test_mcp_booking_needs_confirmation(client, as_):
    h = {**as_("patient"), "accept": "application/json, text/event-stream"}

    async def tool(**args):
        r = await client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "book_appointment", "arguments": args}})
        return r.json()["result"]
    assert "CONFIRMATION_REQUIRED" in str(await tool(slot_id="S-40", patient_id="P-0001", confirmed=False))
    assert (await tool(slot_id="S-40", patient_id="P-0002", confirmed=True))["isError"]
    assert not (await tool(slot_id="S-40", patient_id="P-0001", confirmed=True)).get("isError")
