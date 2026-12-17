import datetime as dt
from types import SimpleNamespace

import pytest

from app.main import CriticalAlert, flag_value, sweep_late
from common import db

K = SimpleNamespace(low=3.5, high=5.1, crit_low=2.5, crit_high=6.5)


@pytest.mark.parametrize("v,flag", [(2.5, "critical_low"), (2.6, "low"), (3.5, "normal"), (5.1, "normal"), (5.2, "high"),
                                    (6.4, "high"), (6.5, "critical_high"), (9, "critical_high")])
def test_reference_range_flagging(v, flag):
    assert flag_value(v, K) == flag


def test_no_critical_limit_means_no_critical_flag():
    assert flag_value(99, SimpleNamespace(low=4, high=5.7, crit_low=None, crit_high=None)) == "high"


@pytest.fixture
async def order(deliver):
    oid = db.new_id("O")
    await deliver("LabOrdered", order_id=oid, patient_id="P-0001", doctor_id="D-04", encounter_id="E-1", tests=["K", "HGB"])
    return oid


async def enter(client, h, oid, k, hgb=14):
    return await client.post(f"/v1/lab/orders/{oid}/results", headers=h, json={
        "results": [{"code": "K", "value": k}, {"code": "HGB", "value": hgb}]})


async def test_normal_result(client, as_, order, outbox):
    r = await enter(client, as_("lab_technician"), order, 4.27)
    assert r.json()["abnormal"] is False
    e = (await outbox("LabResultReady"))[-1]
    assert e["data"]["order_id"] == order and "4.27" not in str(e["data"])  # reference only, no values


async def test_T4_critical_value_raises_event_and_alert_lifecycle(client, as_, order, outbox, token):
    r = await enter(client, as_("lab_technician"), order, 7.1)
    assert {x["code"]: x["flag"] for x in r.json()["results"]}["K"] == "critical_high"
    a = (await outbox("CriticalLabValueDetected"))[-1]["data"]
    assert a["test"] == "K"
    assert (await client.post(f"/v1/lab/alerts/{a['alert_id']}/sent", headers=token("system"))).json()["status"] == "sent"
    assert (await client.post(f"/v1/lab/alerts/{a['alert_id']}/acknowledge", headers=as_("nurse"))).status_code == 403
    r = await client.post(f"/v1/lab/alerts/{a['alert_id']}/acknowledge", headers=as_("doctor"))
    assert r.json()["status"] == "acknowledged"


async def test_unacknowledged_alert_becomes_late_once(app):
    async with db.session() as s:
        s.add(CriticalAlert(id="CA-late", order_id="o", patient_id="P-0001", doctor_id="D-04", code="K",
                            detected_at=db.utcnow() - dt.timedelta(minutes=30)))
        await s.flush()
        assert (await sweep_late(s), await sweep_late(s)) == (1, 0)


async def test_results_must_match_the_order_and_are_final(client, as_, order):
    h = as_("lab_technician")
    r = await client.post(f"/v1/lab/orders/{order}/results", json={"results": [{"code": "K", "value": 4}]}, headers=h)
    assert r.status_code == 422
    await enter(client, h, order, 4)
    assert (await enter(client, h, order, 5)).status_code == 409


async def test_patient_sees_report_only_after_release(client, as_, order, token):
    await enter(client, as_("lab_technician"), order, 5.9)
    x = (await client.post(f"/v1/lab/orders/{order}/explanation", headers=token("system"),
                           json={"text": "Your potassium is a little high.", "sources": ["lab-reference"]})).json()
    get = lambda: client.get("/v1/lab/patients/P-0001/reports", headers=as_("patient"))
    assert order not in (await get()).text
    assert (await client.get(f"/v1/lab/orders/{order}", headers=as_("patient"))).status_code == 403
    await client.post(f"/v1/lab/explanations/{x['id']}/decision", json={"approve": True}, headers=as_("doctor"))
    assert order in (await get()).text
