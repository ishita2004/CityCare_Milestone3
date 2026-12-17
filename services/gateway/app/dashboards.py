"""The six dashboards of section 7.6, rendered in the operations console.

monitoring/dashboards.json is the single definition: the Azure Workbooks (infra/monitoring) are generated from the same
file, so both show the same queries. Queries run with the gateway's managed identity (Log Analytics Reader).
"""
import asyncio
import json
import os
import pathlib
import time

import httpx
from fastapi import APIRouter, Depends, Query

from common.auth import SYSTEM, User, deny, require_role
from common.config import env
from common.errors import AppError
from common.http import client
from common.mcp import ToolServer

FILE = pathlib.Path(os.environ.get("DASHBOARD_FILE") or pathlib.Path(__file__).resolve().parents[3]
                    / "monitoring/dashboards.json")
DASHBOARDS = {d["id"]: d for d in json.loads(FILE.read_text(encoding="utf-8"))["dashboards"]}
router = APIRouter(prefix="/v1/ops", tags=["operations"])
VIEW = require_role("sre", "administrator")
_token: dict = {"value": "", "exp": 0}
_cache: dict[tuple, tuple[float, dict]] = {}
_gate = asyncio.Semaphore(4)


async def token() -> str:
    if time.time() > _token["exp"] - 120:
        from azure.identity.aio import DefaultAzureCredential
        async with DefaultAzureCredential() as c:
            t = await c.get_token("https://api.loganalytics.io/.default")
        _token.update(value=t.token, exp=t.expires_on)
    return _token["value"]


async def run_query(kql: str) -> dict:
    ws = env("LOG_ANALYTICS_WORKSPACE_ID", "-")
    if ws == "-":
        raise AppError("DEP_UNAVAILABLE", "dashboards need a Log Analytics workspace (LOG_ANALYTICS_WORKSPACE_ID)")
    try:
        async with _gate:
            r = await client().post(f"https://api.loganalytics.io/v1/workspaces/{ws}/query", json={"query": kql},
                                    headers={"authorization": f"Bearer {await token()}"}, timeout=30)
    except httpx.HTTPError as e:
        raise AppError("DEP_UNAVAILABLE", "Log Analytics is not reachable") from e
    if r.status_code != 200:
        raise AppError("DEP_UNAVAILABLE", f"Log Analytics returned {r.status_code}")
    t = r.json()["tables"][0]
    return {"columns": [c["name"] for c in t["columns"]], "rows": t["rows"]}


def build(kql: str, hours: int, service: str) -> str:
    """Fill the two parameters. Both are validated before they get here, so the query text cannot be changed."""
    bin_ = "1m" if hours <= 1 else "5m" if hours <= 6 else "30m" if hours <= 48 else "3h"
    return (kql.replace("{TimeRange}", f"> ago({hours}h)").replace("{bin}", bin_)
            .replace("{Service}", service))


@router.get("/dashboards")
async def index(user: User = Depends(VIEW)):
    return {"items": [{"id": d["id"], "title": d["title"], "audience": d["audience"]} for d in DASHBOARDS.values()
                      if user.role in d["roles"]]}


@router.get("/dashboards/{dashboard_id}")
async def dashboard(dashboard_id: str, hours: int = Query(24, ge=1, le=168),
                    service: str = Query("*", pattern=r"^(\*|[a-z][a-z-]{2,40})$"), user: User = Depends(VIEW)):
    d = DASHBOARDS.get(dashboard_id)
    if not d:
        raise AppError("NOT_FOUND", "unknown dashboard")
    if user.role not in d["roles"]:
        raise deny(user, "dashboard", dashboard_id)
    key, now = (dashboard_id, hours, service), time.monotonic()
    if key in _cache and now - _cache[key][0] < 30:
        return _cache[key][1]

    async def one(p: dict) -> dict:
        base = {k: p.get(k) for k in ("title", "viz", "unit", "help", "wide", "target")}
        try:
            return {**base, **await run_query(build(p["kql"], hours, service))}
        except AppError as e:
            return {**base, "error": e.message, "columns": [], "rows": []}

    out = {"id": d["id"], "title": d["title"], "audience": d["audience"], "hours": hours, "service": service,
           "panels": await asyncio.gather(*(one(p) for p in d["panels"]))}
    _cache[key] = (now, out)
    return out


# ---------------------------------------------------------------- approved metric queries for the Operations agent
METRICS = {
    "api_requests_24h": ("API requests, last 24 h", "AppRequests | where TimeGenerated > ago(24h) and AppRoleName == 'gateway' "
                         "| summarize v=sum(ItemCount)", lambda v: f"{int(v or 0)}"),
    "api_failures_24h": ("API failures, last 24 h", "AppRequests | where TimeGenerated > ago(24h) and AppRoleName == 'gateway' "
                         "and toint(ResultCode) >= 500 | summarize v=sum(ItemCount)", lambda v: f"{int(v or 0)}"),
}


@router.get("/metrics-summary")
async def metrics_summary(user: User = Depends(require_role("administrator", SYSTEM))):
    """Fixed, named queries only: an agent can never send its own KQL."""
    async def one(name: str) -> dict:
        label, kql, fmt = METRICS[name]
        rows = (await run_query(kql))["rows"]
        return {"query": name, "label": label, "value": fmt(rows[0][0] if rows else 0)}
    return {"items": await asyncio.gather(*(one(n) for n in METRICS))}


tools = ToolServer("gateway-tools")


@tools.tool()
async def query_metrics() -> dict:
    """Platform figures from a fixed list of approved queries."""
    return await tools.api("GET", "/v1/ops/metrics-summary")
