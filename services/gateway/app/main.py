"""API gateway: the only public entry point. Routing, JWT validation, rate and size limits, correlation id, web UI.

Azure API Management is the managed equivalent (infra/bicep/apim.bicep holds the same policies); see docs/design-note.md
for why this deployment uses a self-hosted gateway.
"""
import pathlib
import re
import time

import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents.mcp_servers import billing_rules
from app import broker, dashboards
from common import context
from common.auth import authenticate, deny
from common.config import env_int, service_url
from common.errors import AppError
from common.http import Breaker, client
from common.logging import warn
from common.service import create_app
from common.telemetry import current_traceparent, span

# longest prefix wins; anything not listed is 404, so internal endpoints stay internal
ROUTES = {
    "/v1/auth": "identity", "/v1/roles": "identity", "/v1/audit/sign-ins": "identity",
    "/v1/patients": "patient",
    "/v1/patients/{id}/summary": "emr", "/v1/patients/{id}/allergies": "emr", "/v1/patients/{id}/vitals": "emr",
    "/v1/departments": "doctor", "/v1/doctors": "doctor", "/v1/slots": "doctor", "/v1/slots/search": "appointment",
    "/v1/appointments": "appointment", "/v1/waiting-list": "appointment",
    "/v1/encounters": "emr", "/v1/notes": "emr", "/v1/prescriptions": "emr", "/v1/summaries": "emr",
    "/v1/triage-notes": "emr", "/v1/operations/waiting-times": "emr", "/v1/admissions/{id}/encounter": "emr",
    "/v1/lab": "lab",
    "/v1/pharmacy": "pharmacy", "/v1/dispense": "pharmacy", "/v1/stock": "pharmacy",
    "/v1/charges": "billing", "/v1/invoices": "billing", "/v1/claims": "billing",
    "/v1/wards": "bed", "/v1/beds": "bed", "/v1/admissions": "bed",
    "/v1/notifications": "notification", "/v1/platform-alerts": "notification",
    "/v1/chat": "orchestrator", "/v1/approvals": "orchestrator", "/v1/agents": "orchestrator",
    "/v1/workflows": "orchestrator",
}
PUBLIC = {("POST", "/v1/auth/login"), ("POST", "/v1/platform-alerts/webhook")}
INTERNAL = {"/v1/auth/service-token"}
FAILED_WORK = re.compile(r"^/v1/ops/(identity|patient|doctor|appointment|emr|lab|pharmacy|billing|bed|notification"
                         r"|orchestrator)/(failed-work(?:/\d+/redrive)?|outbox/replay)$")
MAX_BODY = env_int("MAX_BODY_BYTES", 262144)
SLOW = {"orchestrator": 75.0}  # agent calls wait for a model
_ID = re.compile(r"^(?=.*\d)[A-Za-z0-9_-]+$")
_matchers = sorted(((re.compile("^" + re.escape(p).replace(r"\{id\}", "[^/]+") + "(/|$)"), svc, p.count("/") * 100 + len(p))
                    for p, svc in ROUTES.items()), key=lambda x: -x[2])
breakers: dict[str, Breaker] = {}


def resolve(path: str) -> str | None:
    if path.rstrip("/") in INTERNAL or ".." in path or "//" in path:
        return None
    return next((svc for rx, svc, _ in _matchers if rx.match(path)), None)


def template(path: str) -> str:
    """Operation name without identifiers: /v1/patients/P-0001 -> /v1/patients/{id}."""
    return "/".join("{id}" if i > 1 and _ID.match(p) else p for i, p in enumerate(path.split("/")))


class RateLimiter:
    """Token bucket per caller, in memory per replica (APIM or Redis would share it)."""

    def __init__(self, per_minute: int) -> None:
        self.rate, self.burst = per_minute / 60, max(5, per_minute / 4)
        self.state: dict[str, tuple[float, float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if len(self.state) > 20000:
            self.state = {k: v for k, v in self.state.items() if now - v[1] < 120}
        tokens, last = self.state.get(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        ok = tokens >= 1
        self.state[key] = (tokens - 1 if ok else tokens, now)
        return ok


api_limit = RateLimiter(env_int("RATE_LIMIT_PER_MIN", 600))
login_limit = RateLimiter(env_int("LOGIN_LIMIT_PER_MIN", 60))
proxy = APIRouter(tags=["gateway"])


async def forward(request: Request, svc: str, path: str, role: str) -> Response:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise AppError("PAYLOAD_TOO_LARGE", "request body is too large")
    brk = breakers.setdefault(svc, Breaker(svc, threshold=8, cooldown=10))
    brk.check()
    headers = {"x-correlation-id": context.correlation_id.get(), "x-forwarded-for": context.client_ip.get(),
               "content-type": request.headers.get("content-type", "application/json")}
    if auth := request.headers.get("authorization"):
        headers["authorization"] = auth
    with span("gateway.request", route=template(path), role=role, backend=svc) as s:
        headers["traceparent"] = current_traceparent()
        try:
            r = await client().request(request.method, service_url(svc) + path, params=request.query_params.multi_items(),
                                       content=body, headers=headers, timeout=SLOW.get(svc, 15.0))
        except httpx.TimeoutException as e:
            brk.record(False)
            raise AppError("DEP_TIMEOUT", f"the {svc} service did not answer in time") from e
        except httpx.HTTPError as e:
            brk.record(False)
            raise AppError("DEP_UNAVAILABLE", f"the {svc} service is unavailable") from e
        brk.record(r.status_code < 500)
        s.set_attribute("status", r.status_code)
    keep = {k: v for k, v in r.headers.items() if k in ("content-type", "content-disposition")}
    return Response(r.content, r.status_code, headers={**keep, "cache-control": "no-store"})


@proxy.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def route(path: str, request: Request):
    full = "/v1/" + path
    request.state.route_template = template(full)
    ip = context.client_ip.get()
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        raise AppError("PAYLOAD_TOO_LARGE", "request body is too large")
    if (request.method, full) in PUBLIC:
        if not login_limit.allow(ip):
            warn("gateway.rate_limited", audit=True, source=ip, reason="login", status=429)
            raise AppError("RATE_LIMITED", "too many attempts, please wait a minute")
        return await forward(request, resolve(full), full, "anonymous")
    user = await authenticate(request)
    if not api_limit.allow(user.sub):
        warn("gateway.rate_limited", audit=True, subject=user.sub, reason="api", status=429)
        raise AppError("RATE_LIMITED", "request limit reached, please slow down")
    if m := FAILED_WORK.match(full):
        if user.role not in ("sre", "administrator"):
            raise deny(user, "role", "ops")
        return await forward(request, m[1], f"/v1/ops/{m[2]}", user.role)
    svc = resolve(full)
    if not svc:
        raise AppError("NOT_FOUND", "unknown route")
    return await forward(request, svc, full, user.role)


STATIC = pathlib.Path(__file__).parent / "static"
ui = APIRouter(include_in_schema=False)
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


@ui.get("/")
async def index(request: Request):
    request.state.route_template = "/"
    return FileResponse(STATIC / "index.html", headers={"content-security-policy": CSP, "x-content-type-options": "nosniff",
                                                        "referrer-policy": "no-referrer"})


app = create_app("gateway", "Smart Hospital API Gateway", database=False, span_name="gateway.request", tools=dashboards.tools,
                 routers=[dashboards.router, broker.router, ui, proxy], background=[*broker.background(), billing_rules.run])
app.router.routes.insert(0, billing_rules.route())  # public rules for the agent hosted in Foundry; before the catch-all proxy
app.mount("/static", StaticFiles(directory=STATIC), name="static")
