"""The five incident drills of section 9.2 on Azure: python tests/drills.py --only 1,2,3,4,5

Every drill makes one fault, keeps normal traffic running, waits for the alert, finds the cause with a query, repairs the fault
and waits until the platform is healthy. Times are measured, not estimated. Results: docs/evidence/drills.json
"""
import argparse
import asyncio
import datetime as dt
import json
import os
import pathlib
import random
import sys
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "infra"))
sys.path.insert(0, str(ROOT / "scripts"))
import deploy  # noqa: I001
from kql import kql

BASE, RG, PW = deploy.url(), deploy.RG, os.environ["SEED_PASSWORD"]
now = lambda: dt.datetime.now(dt.UTC)
iso = lambda t: t.isoformat(timespec="seconds")


def az(*a):
    return deploy.az(*a)


def env_set(app: str, *pairs: str) -> None:
    az("containerapp", "update", "-g", RG, "-n", f"shp-{app}", "--set-env-vars", *pairs, "-o", "none")


class Client:
    def __init__(self):
        self.c, self.t = httpx.AsyncClient(base_url=BASE, timeout=40), {}

    async def login(self, u):
        for _ in range(60):
            r = await self.c.post("/v1/auth/login", json={"username": u, "password": PW})
            if r.status_code != 429:
                self.t[u] = {"authorization": "Bearer " + r.raise_for_status().json()["access_token"]}
                return
            await asyncio.sleep(2)

    async def go(self, u, m, p, **kw):
        if u not in self.t:
            await self.login(u)
        try:
            r = await self.c.request(m, p, headers=self.t[u], **kw)
            if r.status_code == 401:
                await self.login(u)
                r = await self.c.request(m, p, headers=self.t[u], **kw)
            return r
        except httpx.HTTPError:
            return None


async def traffic(c: Client, stop: asyncio.Event, log: list) -> None:
    """A small, steady stream of real bookings and reads, so that alerts have something to measure."""
    while not stop.is_set():
        t = time.perf_counter()
        day = (now() + dt.timedelta(days=random.randint(2, 9))).date().isoformat()
        s = await c.go("patient3", "GET", f"/v1/slots/search?department={random.choice(['ent', 'dermatology', 'cardiology'])}&date={day}&limit=20")
        items = s.json()["items"] if s is not None and s.status_code == 200 else []
        code = s.status_code if s is not None else 0
        if items:
            t = time.perf_counter()
            b = await c.go("patient3", "POST", "/v1/appointments", json={"slot_id": random.choice(items)["slot_id"], "channel": "portal"})
            code = b.status_code if b is not None else 0
            if code == 201:
                await c.go("patient3", "POST", f"/v1/appointments/{b.json()['id']}/cancel", json={})
        log.append((time.time(), code, round((time.perf_counter() - t) * 1000)))
        await c.go("labtech1", "GET", "/v1/lab/orders")
        await asyncio.sleep(2)


async def wait_alert(c: Client, name: str, since: dt.datetime, limit: int) -> dt.datetime | None:
    end = time.time() + limit
    while time.time() < end:
        r = await c.go("sre1", "GET", "/v1/platform-alerts")
        for x in (r.json()["items"] if r is not None and r.status_code == 200 else []):
            if name in x["rule"] and x["condition"] == "Fired" and dt.datetime.fromisoformat(x["received_at"]) >= since:
                return dt.datetime.fromisoformat(x["received_at"])
        await asyncio.sleep(10)
    return None


async def until(check, limit: int) -> dt.datetime | None:
    end = time.time() + limit
    while time.time() < end:
        if await check():
            return now()
        await asyncio.sleep(4)
    return None


async def drill(c: Client, n: int, title: str, alert: str, break_, query: str, repair, healthy, limit=420) -> dict:
    print(f"\nDrill {n}: {title}", flush=True)
    t0 = now()
    await break_()
    t1 = now()
    print(f"  fault active {iso(t1)}", flush=True)
    fired = await wait_alert(c, alert, t0, limit)
    print(f"  alert '{alert}' {'received ' + iso(fired) if fired else 'NOT received within ' + str(limit) + ' s'}", flush=True)
    rows = []
    for _ in range(12):
        rows = await asyncio.to_thread(kql, query)
        if rows:
            break
        await asyncio.sleep(15)
    t3 = now()
    print(f"  cause visible {iso(t3)}: {json.dumps(rows[:3])[:300]}", flush=True)
    await repair()
    t4 = await until(healthy, 600)
    sec = lambda a, b: round((b - a).total_seconds()) if a and b else None
    out = {"drill": n, "title": title, "alert": alert, "fault_at": iso(t1), "alert_at": iso(fired) if fired else None, "cause_at": iso(t3), "recovered_at": iso(t4) if t4 else None,
           "detect_s": sec(t1, fired), "diagnose_s": sec(fired or t1, t3), "recover_s": sec(t3, t4), "query": query, "evidence": rows[:6]}
    print("  " + json.dumps({k: v for k, v in out.items() if k.endswith("_s")}), flush=True)
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="1,2,3,4,5")
    only = [int(x) for x in ap.parse_args().only.split(",")]
    c, stop, log = Client(), asyncio.Event(), []
    for u in ("patient3", "labtech1", "sre1"):
        await c.login(u)
    f = ROOT / "docs/evidence/drills.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    done = {d["drill"]: d for d in json.loads(f.read_text(encoding="utf-8"))} if f.exists() else {}
    bg = asyncio.create_task(traffic(c, stop, log))
    th = asyncio.to_thread
    revision = lambda app: az("containerapp", "show", "-g", RG, "-n", f"shp-{app}", "--query", "properties.latestRevisionName", "-o", "tsv").strip()

    async def get_ok(u, p):
        r = await c.go(u, "GET", p)
        return r is not None and r.status_code == 200

    async def fast():
        recent = [x for x in log if x[0] > time.time() - 40]
        return len(recent) >= 4 and all(x[1] in (201, 409) and x[2] < 800 for x in recent[-4:])

    async def noop():
        return None

    plans = {}
    if 1 in only:
        rev = revision("lab")
        plans[1] = ("The lab service stops", "service-down", lambda: th(az, "containerapp", "revision", "deactivate", "-g", RG, "-n", "shp-lab", "--revision", rev),
                    "AppRequests | where TimeGenerated > ago(15m) and AppRoleName == 'gateway' and Url contains '/lab/' or Name contains '/lab/' | summarize Failed = countif(toint(ResultCode) >= 500), Total = count() by Name, ResultCode",
                    lambda: th(az, "containerapp", "revision", "activate", "-g", RG, "-n", "shp-lab", "--revision", rev), lambda: get_ok("labtech1", "/v1/lab/orders"))
    if 2 in only:
        plans[2] = ("The appointment database answers slowly", "booking-slow", lambda: th(env_set, "appointment", "DRILL_DB_DELAY_MS=400"),
                    "AppDependencies | where TimeGenerated > ago(10m) and AppRoleName == 'appointment-service' | summarize p95 = round(percentile(DurationMs, 95)), n = count() by Name | top 5 by p95",
                    lambda: th(env_set, "appointment", "DRILL_DB_DELAY_MS=0"), fast)
    if 3 in only:
        async def chats():
            await th(env_set, "concierge", "CHAT_DEPLOYMENT=does-not-exist")
            await asyncio.sleep(45)
            for n in range(12):
                await c.go("patient3", "POST", "/v1/chat", json={"message": f"I need an ENT doctor tomorrow, request {n}", "session_id": f"drill3-{n}"})
                await asyncio.sleep(1)

        async def model_back():
            r = await c.go("patient3", "POST", "/v1/chat", json={"message": "What are the visiting hours?", "session_id": f"d3-{time.time():.0f}"})
            return r is not None and r.status_code == 200 and r.json().get("ai_generated") is not False
        plans[3] = ("The concierge points to a model deployment that does not exist", "llm-throttled", chats,
                    "AppMetrics | where TimeGenerated > ago(15m) and Name == 'sh.llm.errors' | summarize Errors = sum(Sum) by Code = tostring(Properties['code']), Deployment = tostring(Properties['deployment'])",
                    lambda: th(env_set, "concierge", "CHAT_DEPLOYMENT=chat"), model_back)
    if 4 in only:
        async def forged():
            good = c.t["patient3"]["authorization"].split(" ")[1].split(".")
            for n in range(20):
                await c.c.get("/v1/appointments", headers={"authorization": f"Bearer {good[0]}.{good[1]}.{'A' * 300}{n}"})
        plans[4] = ("Twenty requests with forged tokens", "suspicious-access", forged,
                    "AppTraces | where TimeGenerated > ago(15m) and Message == 'auth.failed' | summarize Refused = sum(ItemCount) by Source = tostring(Properties['source'])",
                    noop, lambda: get_ok("patient3", "/v1/appointments"))
    if 5 in only:
        plans[5] = ("A malformed event reaches four consumers", "dead-letter", lambda: c.go("sre1", "POST", "/v1/ops/drill/malformed-event", json={"topic": "emr-events", "kind": "missing_fields"}),
                    "AppTraces | where TimeGenerated > ago(15m) and Message startswith 'event.' and Message has_any ('dead', 'malformed') | summarize n = count() by Message, AppRoleName, Reason = tostring(Properties['reason'])",
                    lambda: drain(c), lambda: no_dead(c))
    for n in sorted(plans):
        title, alert, brk, q, rep, ok = plans[n]
        done[n] = await drill(c, n, title, alert, brk, q, rep, ok)
        f.write_text(json.dumps([done[k] for k in sorted(done)], indent=1), encoding="utf-8")
    stop.set()
    await bg


async def drain(c):
    r = await c.go("sre1", "GET", "/v1/ops/queues")
    for x in r.json()["items"]:
        if x["dead_letter"]:
            await c.go("sre1", "POST", f"/v1/ops/dead-letters/{x['subscription']}/replay")


async def no_dead(c):
    r = await c.go("sre1", "GET", "/v1/ops/queues")
    return r is not None and r.status_code == 200 and not any(x["dead_letter"] for x in r.json()["items"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
