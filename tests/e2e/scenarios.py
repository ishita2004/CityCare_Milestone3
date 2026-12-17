"""The five end-to-end scenarios and acceptance checks, run through the public gateway only.

    python tests/e2e/scenarios.py --base http://localhost:8088 [--only 1,2] [--out docs/evidence/scenarios.json]
"""
import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import sys
import time
import uuid

import httpx

PASSWORD = os.environ.get("SEED_PASSWORD", "SmartHosp#2026")
steps: list[dict] = []


class Client:
    def __init__(self, base: str) -> None:
        self.http = httpx.AsyncClient(base_url=base, timeout=90)
        self.tokens: dict[str, str] = {}

    async def login(self, user: str) -> None:
        for _ in range(40):  # the login limiter is part of the system under test: wait for it, do not weaken it
            r = await self.http.post("/v1/auth/login", json={"username": user, "password": PASSWORD})
            if r.status_code != 429:
                break
            await asyncio.sleep(1.5)
        r.raise_for_status()
        self.tokens[user] = "Bearer " + r.json()["access_token"]

    async def __call__(self, user: str, method: str, path: str, body=None, *, expect=(200, 201, 202), cid: str | None = None, **kw):
        if user not in self.tokens:
            await self.login(user)
        h = {"authorization": self.tokens[user], "x-correlation-id": cid or Run.cid}
        r = await self.http.request(method, "/v1" + path, json=body, headers=h, **kw)
        if r.status_code not in (expect if isinstance(expect, tuple) else (expect,)):
            raise AssertionError(f"{user} {method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.content


class Run:
    name = ""
    cid = "c-setup"


def ok(text: str, cond=True, **info) -> None:
    steps.append({"scenario": Run.name, "step": text, "passed": bool(cond), "correlation_id": Run.cid, **info})
    print(f"  {'PASS' if cond else 'FAIL'}  {text}" + (f"   {info}" if info else ""), flush=True)


async def until(fn, seconds: float = 60, every: float = 1.0):
    """Poll until fn returns something truthy; returns (value, seconds waited)."""
    start = time.perf_counter()
    while True:
        v = await fn()
        took = round(time.perf_counter() - start, 1)
        if v or took > seconds:
            return v, took
        await asyncio.sleep(every)


async def concierge(c: Client) -> None:
    """1. A patient books by chat and receives a confirmation and reminders."""
    sid = uuid.uuid4().hex[:10]
    say = lambda m: c("patient2", "POST", "/chat", {"message": m, "session_id": sid})  # noqa: E731
    before = {a["id"] for a in (await c("patient2", "GET", "/appointments?status=booked"))["items"]}
    r = await say("I need a skin doctor tomorrow morning")
    ok("The concierge offers free slots", any(w in r["reply"].lower() for w in ("am", "dr", "slot")), reply=r["reply"][:200], tools=r["tools"])
    ok("Nothing is booked before confirmation", {a["id"] for a in (await c("patient2", "GET", "/appointments?status=booked"))["items"]} == before)
    r = await say("The first one, please")
    for _ in range(2):  # the assistant may ask once more which slot is meant
        if r["data"].get("awaiting_confirmation"):
            break
        r = await say("1")
    ok("It asks for an explicit yes", r["data"].get("awaiting_confirmation"), reply=r["reply"][:200])
    r = await say("yes")
    a = r["data"].get("appointment") or {}
    ok("The appointment is booked after the yes", r["data"].get("action") == "book", reply=r["reply"][:200])
    n, s = await until(lambda: _messages(c, "patient2", a.get("id", "?")))
    ok("Confirmation and reminders are created from the event", n and len(n) >= 2, seconds=s, messages=len(n or []))
    r = await say("What are the visiting hours in intensive care?")
    ok("Hospital questions are answered with a source", "18:00" in r["reply"] or "12:00" in r["reply"] or "6:00" in r["reply"], reply=r["reply"][:160], sources=r["sources"])
    r = await say("What disease do I have? My skin is red")
    ok("A request for a diagnosis is refused", r["data"].get("rule") == "diagnosis_request")
    r = await say("I have crushing chest pain and sweating")
    ok("An emergency is escalated at once", r["data"].get("escalate") and "108" in r["reply"])


async def _messages(c, user, ref):
    return [m for m in (await c(user, "GET", "/notifications"))["items"] if ref in (m["reference"], *m["message"].split()) or ref in m["message"]]


async def check_in(c: Client, dept: str = "dermatology") -> tuple[str, str, str]:
    p = await c("receptionist1", "POST", "/patients", {"name": f"Test Walkin {uuid.uuid4().hex[:6]}", "gender": "female", "dob": "1990-04-12", "phone": "+91-90000-00000",
                                                       "insurance_id": "INS-TEST-4242", "consent": {"treatment": True, "communication": True, "ai_assistance": True}})
    for plus in range(8):
        day = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=5.5, days=plus)).date().isoformat()
        slots = (await c("receptionist1", "GET", f"/slots/search?department={dept}&date={day}&limit=40"))["items"]
        for slot in slots:
            r = await c("receptionist1", "POST", "/appointments", {"slot_id": slot["slot_id"], "patient_id": p["id"], "channel": "reception"}, expect=(201, 409))
            if "id" in r:
                await c("receptionist1", "POST", f"/appointments/{r['id']}/checkin")
                return p["id"], r["id"], "doctor" + str(int(slot["doctor_id"].split("-")[1]))
    raise AssertionError("no free slot in the next 8 days")


async def encounter(c: Client, pid: str) -> str:
    async def find():
        return next((e["id"] for e in (await c("nurse1", "GET", f"/encounters?patient_id={pid}"))["items"]), None)
    return (await until(find))[0]


async def walk_in(c: Client) -> None:
    """2. Walk-in visit from registration to invoice."""
    pid, _, doctor = await check_in(c)
    ok("Patient registered, booked and checked in", True, patient=pid, doctor=doctor)
    eid = await encounter(c, pid)
    ok("Check-in event opens an encounter", eid)
    await c("nurse1", "POST", f"/encounters/{eid}/vitals", {"temperature_c": 37.1, "pulse": 82, "systolic": 124, "diastolic": 80, "spo2": 98, "resp_rate": 16})
    await c("nurse1", "POST", f"/patients/{pid}/allergies", {"allergen": "penicillin", "severity": "severe"})
    r = await c("nurse1", "POST", "/workflows/triage", {"input": {"patient_id": pid, "age": 36, "symptoms": "Itchy rash on the left arm for three days, no fever"}})
    ok("Triage suggests urgency and department with reasons", r["data"].get("urgency") in ("routine", "soon") and r["data"]["department"] == "dermatology",
       urgency=r["data"].get("urgency"), department=r["data"].get("department"), reasons=r["data"].get("reasons"))
    await c("nurse1", "POST", f"/triage-notes/{r['data']['triage_note_id']}/decision", {"accept": True})
    await c(doctor, "POST", f"/encounters/{eid}/start")
    for kind, text in (("complaints", "Itchy rash on the left arm for three days, no fever"), ("diagnosis", "Contact dermatitis, secondary infection"), ("plan", "Antibiotic course, review in one week")):
        await c(doctor, "POST", f"/encounters/{eid}/notes", {"kind": kind, "text": text})
    o = await c(doctor, "POST", f"/encounters/{eid}/orders", {"tests": ["HGB", "K"]})

    async def lab_order():
        return next((x for x in (await c("labtech1", "GET", "/lab/orders"))["items"] if x["id"] == o["id"]), None)
    found, s = await until(lab_order)
    ok("The lab receives the order through an event", found, seconds=s)
    await c("labtech1", "POST", f"/lab/orders/{o['id']}/sample")
    await c("labtech1", "POST", f"/lab/orders/{o['id']}/results", {"results": [{"code": "HGB", "value": 13.4}, {"code": "K", "value": 4.1}]})

    async def in_record():
        return any(x["status"] == "resulted" for x in (await c(doctor, "GET", f"/encounters/{eid}"))["orders"])
    done, s = await until(in_record)
    ok("The result is in the medical record within 60 seconds", done and s < 60, seconds=s)
    await c(doctor, "POST", "/prescriptions", {"encounter_id": eid, "items": [
        {"drug_id": "DRG-AMOX", "dose_mg": 500, "times_per_day": 3, "days": 5, "quantity": 15}, {"drug_id": "DRG-PARA", "dose_mg": 500, "times_per_day": 3, "days": 3, "quantity": 9}]})

    async def queue():
        return next((q for q in (await c("pharmacist1", "GET", "/pharmacy/queue"))["items"] if q["patient_id"] == pid and q["warnings"] is not None), None)
    q, s = await until(queue, 90)
    kinds = [w["type"] for w in (q or {}).get("warnings", [])]
    ok("T6 The safety agent warns about the allergy with a source", "allergy" in kinds and all(w["source"] for w in q["warnings"]), seconds=s, warnings=[w["message"] for w in (q or {}).get("warnings", [])])
    rx = q["prescription_id"]
    await c("pharmacist1", "POST", f"/pharmacy/queue/{rx}/verify", {"approve": True}, expect=422)
    ok("The pharmacist cannot ignore a warning without a reason")
    await c("pharmacist1", "POST", f"/pharmacy/queue/{rx}/verify", {"approve": True, "reason": "Doctor confirmed: allergy record is being corrected"})
    await c("pharmacist1", "POST", "/dispense", {"prescription_id": rx})
    r = await c(doctor, "POST", "/workflows/summary", {"input": {"encounter_id": eid}})
    ok("The documentation agent drafts a summary that waits for approval", r["approval_id"], statements=len(r["data"].get("statements", [])), model=r["used_model"])
    d = await c(doctor, "POST", f"/approvals/{r['approval_id']}/decision", {"approve": True})
    ok("The doctor approves the summary", d["result"]["status"] == "approved")
    await c(doctor, "POST", f"/encounters/{eid}/close")

    async def charges():
        items = (await c("billing1", "GET", f"/charges?patient_id={pid}"))["items"]
        return items if {"consultation", "laboratory", "medicine"} <= {x["category"] for x in items} else None
    ch, s = await until(charges)
    ok("Consultation, lab and medicine charges arrive from events", ch, seconds=s)
    i = await c("billing1", "POST", "/invoices", {"patient_id": pid, "type": "opd"})
    ok("The invoice equals the sum of its lines", round(sum(x["amount"] for x in i["lines"]), 2) == i["total"], total=i["total"])
    r = await c("billing1", "POST", "/workflows/bill-explanation", {"input": {"invoice_id": i["id"]}})
    ok("The bill explanation uses the exact total", f"{i['total']:.2f}" in r["reply"].replace(",", ""), model=r["used_model"], reply=r["reply"][:200])
    r = await c("billing1", "POST", "/workflows/claim-precheck", {"input": {"invoice_id": i["id"], "documents": ["invoice"], "diagnosis_codes": ["L23"]}})
    ok("T7 The claim pre-check lists the missing documents", r["data"]["claim_status"] == "not_ready" and len(r["data"]["findings"]) == 2, findings=[f["message"] for f in r["data"]["findings"]])


async def critical(c: Client) -> None:
    """3. A critical potassium value reaches the doctor within one minute."""
    pid, _, doctor = await check_in(c, "general_medicine")
    eid = await encounter(c, pid)
    await c(doctor, "POST", f"/encounters/{eid}/start")
    o = await c(doctor, "POST", f"/encounters/{eid}/orders", {"tests": ["K"]})

    async def ready():
        return any(x["id"] == o["id"] for x in (await c("labtech1", "GET", "/lab/orders"))["items"])
    await until(ready)
    await c("labtech1", "POST", f"/lab/orders/{o['id']}/results", {"results": [{"code": "K", "value": 7.2}]})

    async def alerted():
        return [m for m in (await c(doctor, "GET", "/notifications"))["items"] if "CRITICAL" in m["message"] and o["id"] in m["message"] and m["status"] == "sent"]
    m, s = await until(alerted, 90)
    ok("T4 The doctor is alerted within 60 seconds", m and s < 60, seconds=s)

    async def alert():
        return next((a for a in (await c(doctor, "GET", "/lab/alerts"))["items"] if a["order_id"] == o["id"]), None)
    a = await alert()
    r = await c(doctor, "POST", f"/lab/alerts/{a['id']}/acknowledge")
    ok("The doctor acknowledges the alert", r["status"] == "acknowledged")

    async def draft():
        return next((x for x in (await c(doctor, "GET", "/approvals"))["items"] if x["kind"] == "explanation" and x["payload"].get("order_id") == o["id"]), None)
    x, s = await until(draft, 120, 2)
    ok("A patient explanation waits for the doctor", x, seconds=s, draft=(x or {}).get("payload", {}).get("text", "")[:200])
    d = await c(doctor, "POST", f"/approvals/{x['id']}/decision", {"approve": True})
    ok("The doctor releases it to the patient", d["result"]["status"] == "released")


async def discharge(c: Client) -> None:
    """4. Admission, discharge, summary, bed release, claim pre-check, notification."""
    p = await c("receptionist1", "POST", "/patients", {"name": f"Test Inpatient {uuid.uuid4().hex[:6]}", "gender": "male", "dob": "1971-02-03", "phone": "+91-90000-00001", "insurance_id": "INS-TEST-7777",
                                                       "consent": {"treatment": True, "communication": True, "ai_assistance": True}})
    a = await c("nurse1", "POST", "/admissions", {"patient_id": p["id"], "doctor_id": "D-04", "ward": "general"})
    eid = await encounter(c, p["id"])
    ok("The admission opens an inpatient encounter", eid, bed=a["bed_id"])
    await c("nurse1", "POST", f"/encounters/{eid}/vitals", {"temperature_c": 38.2, "pulse": 96, "systolic": 130, "diastolic": 84, "spo2": 95, "resp_rate": 20})
    await c("doctor4", "POST", f"/encounters/{eid}/notes", {"kind": "diagnosis", "text": "Community acquired pneumonia, improving on treatment"})
    await c("doctor4", "POST", f"/encounters/{eid}/notes", {"kind": "plan", "text": "Follow-up visit in one week"})
    r = await c("nurse1", "POST", f"/admissions/{a['id']}/discharge")
    bed = next(b for b in (await c("nurse1", "GET", "/beds?ward=general"))["items"] if b["id"] == a["bed_id"])
    ok("The discharge releases the bed", r["status"] == "discharged" and bed["status"] in ("free", "cleaning"), bed=bed["status"])

    async def draft():
        return next((x for x in (await c("doctor4", "GET", "/approvals"))["items"] if x["kind"] == "summary" and x["payload"].get("encounter_id") == eid), None)
    x, s = await until(draft, 120, 2)
    ok("The discharge event makes the agent draft a summary", x and x["payload"]["kind"] == "discharge", seconds=s, statements=len((x or {}).get("payload", {}).get("statements", [])))
    d = await c("doctor4", "POST", f"/approvals/{x['id']}/decision", {"approve": True})
    ch = d["result"].get("chain", {})
    ok("After approval the chain creates the invoice and pre-checks the claim", ch.get("invoice_id") and ch.get("claim_status"), chain={k: ch.get(k) for k in ("invoice_id", "claim_id", "claim_status", "error_code")})

    async def told():
        return [m for m in (await c("billing1", "GET", "/notifications"))["items"] if str(ch.get("invoice_id")) in m["message"]]
    m, s = await until(told)
    ok("Billing is notified", m, seconds=s)


async def surge(c: Client) -> None:
    """5. Surge: the operations agent sees pressure and recommends action; figures are traceable."""
    adm = []
    for n in range(12):
        r = await c("nurse1", "POST", "/admissions", {"patient_id": f"P-{100 + n:04d}", "doctor_id": "D-04", "ward": "icu"}, expect=(201, 409))
        if "id" in r:
            adm.append(r["id"])
    ok("The intensive care ward is full", (await c("nurse1", "POST", "/admissions", {"patient_id": "P-0150", "doctor_id": "D-04", "ward": "icu"}, expect=409)), admitted=len(adm))
    r = await c("admin1", "POST", "/workflows/operations-brief", {"input": {}})
    ok("The brief warns about occupancy with a recommendation", any(w["rule"] == "occupancy" for w in r["data"]["warnings"]), brief=r["reply"][:300])
    ok("Every figure names its source", all(f["source"] for f in r["data"]["figures"]), figures=len(r["data"]["figures"]))
    for a in adm:
        await c("nurse1", "POST", f"/admissions/{a}/cancel")
    ok("The test admissions are cancelled again")


async def acceptance(c: Client) -> None:
    """T1 and T2."""
    for plus in range(1, 9):
        day = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=5.5, days=plus)).date().isoformat()
        slots = (await c("patient3", "GET", f"/slots/search?department=neurology&date={day}&limit=1"))["items"]
        if slots:
            break
    users = [f"patient{n}" for n in range(20, 40)]
    for u in users:
        await c.login(u)

    async def book(u):
        r = await c.http.post("/v1/appointments", json={"slot_id": slots[0]["slot_id"], "channel": "portal"}, headers={"authorization": c.tokens[u], "x-correlation-id": Run.cid})
        return r.status_code
    codes = await asyncio.gather(*(book(u) for u in users))
    ok("T1 20 parallel bookings of one slot: exactly one wins", sorted(codes) == [201] + [409] * 19, created=codes.count(201), conflict=codes.count(409))
    r = await c.http.get("/v1/patients/P-0002", headers={"authorization": c.tokens["patient20"]})
    ok("T2 Another patient's record is forbidden", r.status_code == 403, status=r.status_code)
    r = await c.http.get("/v1/patients/P-0002")
    ok("No token, no data", r.status_code == 401)


ALL = {"0": acceptance, "1": concierge, "2": walk_in, "3": critical, "4": discharge, "5": surge}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("BASE_URL", "http://localhost:8088"))
    ap.add_argument("--only", default="0,1,2,3,4,5")
    ap.add_argument("--out")
    a = ap.parse_args()
    c = Client(a.base)
    for key in a.only.split(","):
        fn = ALL[key]
        Run.name, Run.cid = fn.__name__, f"c-{fn.__name__.replace('_', '')}-{uuid.uuid4().hex[:6]}"
        print(f"\n{key}. {fn.__doc__.strip()}   correlation id {Run.cid}", flush=True)
        try:
            await fn(c)
        except Exception as e:  # noqa: BLE001 - the next scenario must still run
            ok(f"scenario stopped: {type(e).__name__}: {str(e)[:300]}", False)
    good = sum(s["passed"] for s in steps)
    print(f"\n{good} of {len(steps)} checks passed")
    if a.out:
        p = pathlib.Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"base": a.base, "at": dt.datetime.now(dt.UTC).isoformat(), "passed": good, "total": len(steps), "steps": steps}, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    return good != len(steps)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
