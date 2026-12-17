from app.main import claim_findings
from common.db import new_id


async def consultation(deliver, pid):
    await deliver("EncounterClosed", encounter_id="E-1", patient_id=pid, doctor_id="D-04", encounter_type="opd",
                  services=["CONSULT-OPD"])
    await deliver("LabResultReady", order_id="O-1", patient_id=pid, doctor_id="D-04", encounter_id="E-1", result_ref="x",
                  abnormal=False, tests=["K", "HGB"])
    await deliver("MedicationDispensed", prescription_id="RX-1", patient_id=pid, encounter_id="E-1",
                  items=[{"drug_id": "DRG-PARA", "description": "Paracetamol", "quantity": 15, "unit_price": 1.1}])


async def invoice(client, h, pid, kind="opd"):
    return await client.post("/v1/invoices", json={"patient_id": pid, "type": kind}, headers=h)


async def test_invoice_reconciles_with_events(client, as_, deliver, outbox):
    pid, h = new_id("P"), as_("billing_officer")
    await consultation(deliver, pid)
    i = (await invoice(client, h, pid)).json()
    assert i["total"] == 600 + 180 + 150 + 16.5 == round(sum(x["amount"] for x in i["lines"]), 2)
    assert (await outbox("InvoiceGenerated"))[-1]["data"]["amount"] == i["total"]
    pdf = await client.get(f"/v1/invoices/{i['id']}/pdf", headers=as_("patient", patient_id=pid))
    assert pdf.content.startswith(b"%PDF")
    assert (await invoice(client, h, pid)).status_code == 404  # nothing is billed twice


async def test_repeated_event_charges_once(client, as_, deliver):
    from common.events import build_envelope
    pid = new_id("P")
    e = build_envelope("EncounterClosed", {"encounter_id": "E", "patient_id": pid, "doctor_id": "D", "encounter_type": "opd",
                                           "services": ["CONSULT-OPD"]})
    for _ in range(3):
        await deliver("EncounterClosed", e)
    r = await client.get("/v1/charges", params={"patient_id": pid}, headers=as_("billing_officer"))
    assert r.json()["total"] == 600


async def test_payments(client, as_, deliver):
    pid, h = new_id("P"), as_("billing_officer")
    await consultation(deliver, pid)
    i = (await invoice(client, h, pid)).json()
    pay = lambda amount: client.post(f"/v1/invoices/{i['id']}/payments", json={"amount": amount, "method": "upi"}, headers=h)
    assert (await pay("100.00")).json()["status"] == "part_paid"
    assert (await pay("99999")).status_code == 422
    assert (await pay(str(i["total"] - 100))).json()["balance"] == 0


async def test_patient_scope(client, as_, deliver):
    pid = new_id("P")
    await consultation(deliver, pid)
    i = (await invoice(client, as_("billing_officer"), pid)).json()
    for role in ("patient", "doctor"):
        assert (await client.get(f"/v1/invoices/{i['id']}", headers=as_(role))).status_code == 403


async def test_T7_precheck_lists_missing_documents_and_blocks_submission(client, as_, deliver, mock_call):
    pid, h = new_id("P"), as_("billing_officer")
    mock_call({"patient": {"insurance_id": "****0001"}})
    await deliver("PatientDischarged", admission_id="ADM-9", patient_id=pid, bed_id="B", ward="general", days=3)
    i = (await invoice(client, h, pid, "ipd")).json()
    assert i["total"] == 4500
    c = (await client.post("/v1/claims/precheck", headers=h, json={
        "invoice_id": i["id"], "documents": ["invoice", "insurance_card"], "diagnosis_codes": ["bad"]})).json()
    msgs = " ".join(f["message"] for f in c["findings"])
    assert c["status"] == "not_ready"
    assert all(x in msgs for x in ("discharge summary", "pre authorisation", "ICD-10"))
    assert (await client.post(f"/v1/claims/{c['id']}/submit", headers=h)).status_code == 409


async def test_cancelled_admission_voids_charges(client, as_, deliver):
    pid = new_id("P")
    await deliver("PatientDischarged", admission_id="ADM-7", patient_id=pid, bed_id="B", ward="icu", days=1)
    await deliver("AdmissionCancelled", admission_id="ADM-7", patient_id=pid, bed_id="B")
    r = await client.get("/v1/charges", params={"patient_id": pid}, headers=as_("billing_officer"))
    assert r.json()["items"] == []


def test_complete_claim_is_ready():
    docs = ["invoice", "prescription", "insurance_card"]
    assert claim_findings("opd", 500, docs, ["J06.9"], True, False) == []
    assert claim_findings("opd", 200000, docs, ["J06.9"], True, False)[0]["severity"] == "warning"
