import asyncio

import pytest

from common.db import new_id


def item(drug="DRG-PARA", qty=10):
    return {"drug_id": drug, "dose_mg": 500, "times_per_day": 2, "days": 5, "quantity": qty}


@pytest.fixture
def issue(deliver):
    async def go(*items):
        rx = new_id("RX")
        await deliver("PrescriptionIssued", prescription_id=rx, patient_id="P-0001", doctor_id="D-04", encounter_id="E-1",
                      items=list(items))
        return rx
    return go


async def verify(client, h, rx, **kw):
    return await client.post(f"/v1/pharmacy/queue/{rx}/verify", json={"approve": True, **kw}, headers=h)


async def stock(client, h, drug):
    return next(d for d in (await client.get("/v1/stock", headers=h)).json()["items"] if d["id"] == drug)["stock"]


async def test_dispense_reduces_stock_and_publishes(client, as_, issue, outbox):
    h, rx = as_("pharmacist"), await issue(item(qty=10))
    before = await stock(client, h, "DRG-PARA")
    assert (await client.post("/v1/dispense", json={"prescription_id": rx}, headers=h)).status_code == 409  # not verified
    await verify(client, h, rx)
    assert (await client.post("/v1/dispense", json={"prescription_id": rx}, headers=h)).status_code == 201
    assert await stock(client, h, "DRG-PARA") == before - 10
    assert (await outbox("MedicationDispensed"))[-1]["data"]["items"][0]["unit_price"] == 2
    assert (await client.post("/v1/dispense", json={"prescription_id": rx}, headers=h)).status_code == 409


async def test_low_stock_event_only_when_the_level_is_crossed(client, as_, issue, outbox):
    h = as_("pharmacist")  # tramadol: stock 310, reorder level 300
    for q in (20, 5):
        rx = await issue(item("DRG-TRAM", q))
        await verify(client, h, rx)
        await client.post("/v1/dispense", json={"prescription_id": rx}, headers=h)
    ev = [e for e in await outbox("StockBelowReorderLevel") if e["data"]["drug_id"] == "DRG-TRAM"]
    assert len(ev) == 1 and ev[0]["data"]["level"] == 290


async def test_warning_override_needs_a_reason(client, as_, issue, token):
    rx = await issue(item("DRG-AMOX"))
    await client.post(f"/v1/pharmacy/queue/{rx}/warnings", json={"warnings": [{"type": "allergy"}]}, headers=token("system"))
    assert (await verify(client, as_("pharmacist"), rx)).status_code == 422
    assert (await verify(client, as_("pharmacist"), rx, reason="Discussed with the doctor")).status_code == 200


async def test_agent_cannot_approve(client, issue, token):
    assert (await verify(client, token("system"), await issue(item()))).status_code == 403


async def test_stock_never_goes_negative_under_concurrency(client, as_, issue):
    h = as_("pharmacist")
    n = await stock(client, h, "DRG-CLAR")
    rxs = [await issue(item("DRG-CLAR", n // 2 + 1)) for _ in range(2)]
    for rx in rxs:
        await verify(client, h, rx)
    rs = await asyncio.gather(*(client.post("/v1/dispense", json={"prescription_id": rx}, headers=h) for rx in rxs))
    assert sorted(r.status_code for r in rs) == [201, 409]
    assert await stock(client, h, "DRG-CLAR") >= 0
