NEW = {"name": "Test Person", "gender": "other", "dob": "1990-02-03", "phone": "+91-00000-55555",
       "email": "t@example.invalid", "insurance_id": "INS-TEST-9", "consent": {"treatment": True, "communication": False}}


async def test_register_publishes_event_without_identity(client, as_, outbox):
    r = await client.post("/v1/patients", json=NEW, headers=as_("receptionist"))
    assert r.status_code == 201
    e = (await outbox("PatientRegistered"))[-1]
    assert e["data"] == {"patient_id": r.json()["id"]} and "Test Person" not in str(e)
    c = await client.get(f"/v1/patients/{r.json()['id']}/consents", headers=as_("receptionist"))
    assert c.json()["items"]["communication"] is False


async def test_duplicate_is_refused(client, as_):
    await client.post("/v1/patients", json=NEW, headers=as_("receptionist"))
    r = await client.post("/v1/patients", json={**NEW, "name": "TEST person"}, headers=as_("receptionist"))
    assert r.status_code == 409


async def test_consent_to_treatment_is_required(client, as_):
    r = await client.post("/v1/patients", json={**NEW, "phone": "+91-1111111", "consent": {"treatment": False}},
                          headers=as_("receptionist"))
    assert r.status_code == 422


async def test_patient_reads_only_their_own_record(client, as_):
    assert (await client.get("/v1/patients/P-0001", headers=as_("patient"))).status_code == 200
    assert (await client.get("/v1/patients/P-0002", headers=as_("patient"))).status_code == 403


async def test_sre_never_sees_patients(client, as_):
    assert (await client.get("/v1/patients/P-0001", headers=as_("sre"))).status_code == 403


async def test_minimum_necessary_view(client, as_):
    r = (await client.get("/v1/patients/P-0001", headers=as_("pharmacist"))).json()
    assert set(r) == {"id", "name", "dob", "gender", "has_insurance"}
    d = (await client.get("/v1/patients/P-0001", headers=as_("doctor"))).json()
    assert d["insurance_id"].startswith("****")


async def test_insurance_id_is_encrypted_at_rest(client, as_):
    from app.main import Patient
    from common import db
    async with db.session() as s:
        p = await s.get(Patient, "P-0001")
    assert "INS-TEST" not in p.insurance_id_enc


async def test_changes_are_audited_and_visible_to_the_patient(client, as_):
    r = await client.put("/v1/patients/P-0001", json={"address": "2 New Street"}, headers=as_("patient"))
    assert r.json()["address"] == "2 New Street"
    a = (await client.get("/v1/patients/P-0001/audit", headers=as_("patient"))).json()["items"]
    assert a[0]["action"] == "update" and a[0]["role"] == "patient"


async def test_audit_log_is_append_only(client, as_):
    import pytest
    from sqlalchemy import text

    from common import db
    await client.get("/v1/patients/P-0001", headers=as_("doctor"))
    for q in ("delete from audit_log", "update audit_log set role='x'"):
        async with db.session() as s:
            with pytest.raises(Exception, match="append-only"):
                await s.execute(text(q))


async def test_search_treats_wildcards_and_sql_as_text(client, as_):
    for q in ("%", "_", "' OR 1=1 --"):
        assert (await client.get("/v1/patients", params={"q": q}, headers=as_("doctor"))).json()["items"] == []


async def test_validation_error_does_not_echo_the_value(client, as_):
    r = await client.post("/v1/patients", json={**NEW, "phone": "secret-phone-value!"}, headers=as_("receptionist"))
    assert r.status_code == 422 and "secret-phone" not in r.text


async def mcp(client, headers, name, args):
    h = {**headers, "accept": "application/json, text/event-stream"}
    r = await client.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                   "params": {"name": name, "arguments": args}})
    return r


async def test_mcp_tools_enforce_the_callers_scope(client, as_):
    ok = (await mcp(client, as_("patient"), "get_patient_contact", {"patient_id": "P-0001"})).json()["result"]
    assert not ok.get("isError") and "+91" not in str(ok)
    bad = (await mcp(client, as_("patient"), "get_patient_contact", {"patient_id": "P-0002"})).json()["result"]
    assert bad["isError"] and "AUTH_FORBIDDEN" in str(bad)
    assert (await mcp(client, {}, "get_patient_contact", {"patient_id": "P-0001"})).status_code == 401
