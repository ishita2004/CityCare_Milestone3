import pytest

T = "2026-12-17T05:00:00+00:00"


@pytest.fixture
async def enc(client, as_, deliver):
    """A fresh encounter opened by check-in, started by the doctor."""
    from common.db import new_id
    aid, pid = new_id("A"), new_id("P")
    await deliver("PatientCheckedIn", appointment_id=aid, patient_id=pid, doctor_id="D-04", department="dermatology", time=T)
    items = (await client.get("/v1/encounters", params={"patient_id": pid}, headers=as_("doctor"))).json()["items"]
    assert [i["status"] for i in items] == ["waiting"]
    return (await client.post(f"/v1/encounters/{items[0]['id']}/start", headers=as_("doctor"))).json()


async def test_checkin_event_opens_exactly_one_encounter(client, as_, deliver):
    from common.events import build_envelope
    e = build_envelope("PatientCheckedIn", {"appointment_id": "A-dup", "patient_id": "P-dup", "doctor_id": "D-04",
                                            "department": "ent", "time": T})
    assert [await deliver("PatientCheckedIn", e) for _ in range(3)] == ["complete"] * 3
    r = await client.get("/v1/encounters", params={"patient_id": "P-dup"}, headers=as_("doctor"))
    assert len(r.json()["items"]) == 1


async def test_amendments_keep_history(client, as_, enc):
    h = as_("doctor")
    n = (await client.post(f"/v1/encounters/{enc['id']}/notes", json={"kind": "diagnosis", "text": "first"}, headers=h)).json()
    await client.put(f"/v1/notes/{n['note_id']}", json={"text": "second", "reason": "typo fixed"}, headers=h)
    hist = (await client.get(f"/v1/notes/{n['note_id']}/history", headers=h)).json()["items"]
    assert [(x["version"], x["text"]) for x in hist] == [(1, "first"), (2, "second")]
    rec = (await client.get(f"/v1/encounters/{enc['id']}", headers=h)).json()
    assert rec["notes"][0]["text"] == "second" and rec["notes"][0]["amended"] and next(iter(rec)) == "allergies"


async def test_orders_and_prescriptions_publish_events(client, as_, enc, outbox):
    h = as_("doctor")
    o = (await client.post(f"/v1/encounters/{enc['id']}/orders", json={"tests": ["K", "HGB"]}, headers=h)).json()
    assert (await outbox("LabOrdered"))[-1]["data"]["order_id"] == o["id"]
    item = {"drug_id": "DRG-PARA", "dose_mg": 500, "times_per_day": 3, "days": 3, "quantity": 9}
    p = (await client.post("/v1/prescriptions", json={"encounter_id": enc["id"], "items": [item]}, headers=h)).json()
    assert (await outbox("PrescriptionIssued"))[-1]["data"]["prescription_id"] == p["id"]
    assert (await client.post(f"/v1/encounters/{enc['id']}/orders", json={"tests": ["XYZ"]}, headers=h)).status_code == 422


async def test_result_event_fetches_values_from_lab(client, as_, enc, deliver, mock_call):
    o = (await client.post(f"/v1/encounters/{enc['id']}/orders", json={"tests": ["K"]}, headers=as_("doctor"))).json()
    mock_call({("lab", f"/v1/lab/orders/{o['id']}"): {"results": [{"code": "K", "value": 4, "flag": "normal"}]}})
    assert await deliver("LabResultReady", order_id=o["id"], patient_id=enc["patient_id"], doctor_id="D-04",
                         encounter_id=enc["id"], result_ref="x", abnormal=False, tests=["K"]) == "complete"
    rec = (await client.get(f"/v1/encounters/{enc['id']}", headers=as_("doctor"))).json()
    assert rec["orders"][0]["status"] == "resulted" and rec["orders"][0]["results"][0]["value"] == 4


async def test_failure_is_retried_then_dead_lettered_and_recorded(client, as_, enc, deliver, mock_call):
    from common.errors import AppError
    from common.events import build_envelope
    o = (await client.post(f"/v1/encounters/{enc['id']}/orders", json={"tests": ["K"]}, headers=as_("doctor"))).json()
    mock_call({"lab": AppError("DEP_UNAVAILABLE", "down")})
    e = build_envelope("LabResultReady", {"order_id": o["id"], "patient_id": "P", "doctor_id": "D-04", "encounter_id": "E",
                                          "result_ref": "x", "abnormal": False, "tests": ["K"]})
    assert await deliver("LabResultReady", e, 1) == "abandon"
    assert await deliver("LabResultReady", e, 5) == "dead_letter"
    w = (await client.get("/v1/ops/failed-work", headers=as_("sre"))).json()["items"][0]
    assert w["reference"] == e["event_id"]
    mock_call({"lab": {"results": []}})  # dependency back: the work item can be re-driven
    r = await client.post(f"/v1/ops/failed-work/{w['id']}/redrive", headers=as_("sre"))
    assert r.json()["result"] == "complete"


async def test_malformed_event_is_dead_lettered_at_once(app):
    from common.events import process_message
    for raw in ("{bad", "{}", '{"event_type":"PatientCheckedIn","event_id":"1","occurred_at":"2026-01-01","data":{}}'):
        assert (await process_message(app.state.handlers, raw))[0] == "dead_letter"


async def test_ai_summary_is_a_draft_until_a_doctor_approves(client, as_, enc, token):
    sysh = token("system")
    s = (await client.post(f"/v1/encounters/{enc['id']}/summaries", headers=sysh, json={
        "kind": "encounter", "statements": [{"text": "Seen in clinic", "source": enc["id"]}]})).json()
    me = as_("patient", patient_id=enc["patient_id"])
    url = f"/v1/patients/{enc['patient_id']}/summary"
    assert (await client.get(url, headers=me)).json()["summaries"] == []
    assert (await client.post(f"/v1/summaries/{s['id']}/decision", json={"approve": True}, headers=sysh)).status_code == 403
    assert (await client.post(f"/v1/summaries/{s['id']}/decision", json={"approve": True}, headers=as_("doctor"))).status_code == 200
    assert len((await client.get(url, headers=me)).json()["summaries"]) == 1


async def test_rbac_matrix(client, as_, enc):
    url = f"/v1/encounters/{enc['id']}"
    for role in ("receptionist", "lab_technician", "pharmacist", "billing_officer", "administrator", "sre", "patient"):
        assert (await client.get(url, headers=as_(role))).status_code == 403, role
    assert (await client.post(url + "/notes", json={"kind": "plan", "text": "xx"}, headers=as_("nurse"))).status_code == 403
    assert (await client.get("/v1/patients/P-0002/summary", headers=as_("patient"))).status_code == 403


async def test_admission_saga_and_compensation(client, as_, deliver, outbox):
    base = {"patient_id": "P-77", "bed_id": "B", "ward": "general"}
    await deliver("PatientAdmitted", admission_id="ADM-1", doctor_id="D-04", **base)
    await deliver("PatientDischarged", admission_id="ADM-1", days=2, **base)
    assert (await outbox("EncounterClosed"))[-1]["data"]["services"] == ["CONSULT-IPD"]
    n = len(await outbox("EncounterClosed"))
    await deliver("PatientAdmitted", admission_id="ADM-2", doctor_id="D-04", **base)
    await deliver("AdmissionCancelled", admission_id="ADM-2", patient_id="P-77", bed_id="B")
    assert len(await outbox("EncounterClosed")) == n  # nothing to bill


def test_events_refuse_identity_and_free_text():
    from common.events import build_envelope
    with pytest.raises(ValueError, match="forbidden"):
        build_envelope("PatientRegistered", {"patient_id": "P-1", "name": "Someone"})
