"""Acceptance tests T3, T8 and T9 on Azure, and the collection of T1-T10:  python tests/acceptance.py --only t3,t9,collect

T8 runs beside the load test: start it one or two minutes after scripts/load_test.sh.
"""
import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests/e2e"), str(ROOT / "tests"), str(ROOT / "infra")]
os.environ.setdefault("SEED_PASSWORD", "unset")
import deploy
from drills import kql
from scenarios import Client, _messages, until

EV, RG = ROOT / "docs/evidence", deploy.RG
F = EV / "acceptance-steps.json"


def save(key: str, passed: bool, text: str) -> None:
    d = json.loads(F.read_text(encoding="utf-8")) if F.exists() else {}
    d[key] = {"passed": passed, "evidence": text, "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds")}
    EV.mkdir(parents=True, exist_ok=True)
    F.write_text(json.dumps(d, indent=1), encoding="utf-8")
    print(f"  {'PASS' if passed else 'FAIL'}  {key}: {text}", flush=True)


def revision(app: str) -> str:
    return deploy.az("containerapp", "show", "-g", RG, "-n", f"shp-{app}", "--query", "properties.latestRevisionName", "-o", "tsv").strip()


async def t3(c: Client) -> None:
    slots: list = []
    for plus in range(2, 12):  # find the slot first, so that nothing is stopped for no reason
        day = (dt.datetime.now(dt.UTC) + dt.timedelta(days=plus)).date().isoformat()
        for dep in ("cardiology", "ent", "dermatology"):
            slots = slots or (await c("patient7", "GET", f"/slots/search?department={dep}&date={day}&limit=20"))["items"]
    rev = revision("notification")
    deploy.az("containerapp", "revision", "deactivate", "-g", RG, "-n", "shp-notification", "--revision", rev)
    await asyncio.sleep(25)
    try:
        a = await c("patient7", "POST", "/appointments", {"slot_id": slots[0]["slot_id"], "channel": "portal"})
        await asyncio.sleep(30)  # the event is published and waits in the queue
    finally:
        deploy.az("containerapp", "revision", "activate", "-g", RG, "-n", "shp-notification", "--revision", rev)
    start = time.time()

    async def back():
        try:
            return await _messages(c, "patient7", a["id"])
        except Exception:  # noqa: BLE001 - the service is still starting
            return None
    await until(back, 240, 4)
    took = round(time.time() - start)
    await asyncio.sleep(25)  # a duplicate would arrive in this time
    got = [f"{m['template']} at {m['send_at'][:16]}" for m in await _messages(c, "patient7", a["id"])]
    save("T3", bool(got) and len(got) == len(set(got)), f"Booked while notification-service was stopped. {took} s after the restart the messages were there, each exactly once: {', '.join(map(str, got))}")


async def t8(c: Client) -> None:
    before = json.loads(deploy.az("containerapp", "replica", "list", "-g", RG, "-n", "shp-appointment", "--query", "[].name", "-o", "json"))
    t0 = dt.datetime.now(dt.UTC)
    deploy.az("containerapp", "revision", "restart", "-g", RG, "-n", "shp-appointment", "--revision", revision("appointment"))
    print(f"  replicas of shp-appointment replaced during the load at {t0:%H:%M:%S} UTC; before: {before}")
    (EV / "t8.json").write_text(json.dumps({"at": t0.isoformat(), "replicas_before": before}), encoding="utf-8")


async def t9(c: Client) -> None:
    names = {p.get("name") for p in json.loads((ROOT / "data/synthetic/patients.json").read_text(encoding="utf-8"))} - {None}
    total, hits = 0, 0
    for table in ("AppTraces", "AppRequests", "AppDependencies", "AppExceptions"):
        q = f"{table} | where TimeGenerated > ago(2d) | summarize Rows = count(), Hits = countif(tostring(pack_all()) has_any (dynamic({json.dumps(sorted(names))})) or tostring(pack_all()) has 'Test Walkin')"
        r = (await asyncio.to_thread(kql, q) or [{"Rows": 0, "Hits": 0}])[0]
        total, hits = total + int(r["Rows"]), hits + int(r["Hits"])
    save("T9", total > 1000 and hits == 0, f"{total} telemetry rows searched for {len(names)} synthetic patient names: {hits} hits")


async def collect(c: Client) -> None:
    sc = {s["step"][:3].strip(): s for s in json.loads((EV / "scenarios.json").read_text(encoding="utf-8"))["steps"] if s["step"].startswith("T")}
    own = json.loads(F.read_text(encoding="utf-8")) if F.exists() else {}
    dr = {d["drill"]: d for d in json.loads((EV / "drills.json").read_text(encoding="utf-8"))} if (EV / "drills.json").exists() else {}
    k6 = json.loads((EV / "load.json").read_text(encoding="utf-8")) if (EV / "load.json").exists() else None
    if k6 and (EV / "t8.json").exists():
        ok = k6["metrics"]["booking_no_5xx"]["values"]["rate"]
        own["T8"] = {"passed": ok > 0.99, "evidence": f"Replicas replaced during the load test: {100 * ok:.2f} % of the bookings without a 5xx"}
    if 5 in dr:
        own["T5"] = {"passed": bool(dr[5]["alert_at"] and dr[5]["recovered_at"]), "evidence": f"Event in the dead-letter queue, alert after {dr[5]['detect_s']} s, other events kept flowing"}
    names = {"T1": "20 parallel bookings of one slot", "T2": "Record of another patient", "T3": "Notification stopped", "T4": "Critical value to the doctor", "T5": "Malformed event", "T6": "Allergy warning with a source",
             "T7": "Claim with missing documents", "T8": "Replica lost during load", "T9": "No patient names in telemetry", "T10": "Redeploy on an empty resource group"}
    rows = []
    for t, n in names.items():
        if t in sc:
            s = sc[t]
            info = {k: v for k, v in s.items() if k in ("created", "conflict", "status", "seconds", "warnings", "findings")}
            rows.append({"id": t, "name": n, "result": "pass" if s["passed"] else "**fail**", "evidence": f"{json.dumps(info)} `{s['correlation_id']}`"})
        elif t in own:
            rows.append({"id": t, "name": n, "result": "pass" if own[t]["passed"] else "**fail**", "evidence": own[t]["evidence"]})
        else:
            rows.append({"id": t, "name": n, "result": "not run", "evidence": "No right to create a resource group in this subscription" if t == "T10" else "–"})
        print(f"  {rows[-1]['id']:4} {rows[-1]['result']:9} {n}")
    (EV / "acceptance.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="t3,t9,collect")
    c = Client(deploy.url())
    for k in ap.parse_args().only.split(","):
        await {"t3": t3, "t8": t8, "t9": t9, "collect": collect}[k](c)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
