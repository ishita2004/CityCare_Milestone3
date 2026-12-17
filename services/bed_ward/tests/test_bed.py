import asyncio
import datetime as dt

from app.main import stay_days


async def admit(client, h, pid, ward="private"):
    return await client.post("/v1/admissions", json={"patient_id": pid, "doctor_id": "D-04", "ward": ward}, headers=h)


def test_stay_days():
    t = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert [stay_days(t, t + dt.timedelta(hours=h)) for h in (0, 1, 24, 25, 72)] == [1, 1, 1, 2, 3]


async def test_admit_transfer_discharge(client, as_, outbox):
    h = as_("nurse")
    a = (await admit(client, h, "P-1")).json()
    assert (await admit(client, h, "P-1")).status_code == 409  # one bed per patient
    t = (await client.post(f"/v1/admissions/{a['id']}/transfer", json={"ward": "icu"}, headers=h)).json()
    assert t["ward"] == "icu"
    d = (await client.post(f"/v1/admissions/{a['id']}/discharge", headers=h)).json()
    assert (d["status"], d["days"]) == ("discharged", 1)
    assert (await outbox("PatientDischarged"))[-1]["data"]["ward"] == "icu"
    assert (await client.post(f"/v1/admissions/{a['id']}/discharge", headers=h)).status_code == 409


async def test_a_bed_belongs_to_one_patient_under_concurrency(client, as_):
    rs = await asyncio.gather(*(admit(client, as_("nurse"), f"P-c{i}", "icu") for i in range(14)))  # 10 ICU beds
    ok = [r.json()["bed_id"] for r in rs if r.status_code == 201]
    assert len(ok) == len(set(ok)) == 10
    occ = (await client.get("/v1/wards/occupancy", headers=as_("administrator"))).json()
    assert next(w for w in occ["items"] if w["ward"] == "icu")["ratio"] == 1


async def test_cancel_frees_the_bed(client, as_, outbox):
    a = (await admit(client, as_("nurse"), "P-9", "surgical")).json()
    await client.post(f"/v1/admissions/{a['id']}/cancel", headers=as_("nurse"))
    r = await client.get("/v1/beds", params={"ward": "surgical", "status": "free"}, headers=as_("nurse"))
    assert a["bed_id"] in [b["id"] for b in r.json()["items"]]
    assert (await outbox("AdmissionCancelled"))[-1]["data"]["admission_id"] == a["id"]


async def test_roles(client, as_):
    assert (await admit(client, as_("receptionist"), "P-5")).status_code == 403
    assert (await client.get("/v1/wards/occupancy", headers=as_("patient"))).status_code == 403
