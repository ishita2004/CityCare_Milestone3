"""ASGI middleware: correlation id, server span (RED metrics), access log. Pure ASGI so context variables propagate."""
import re
import time
import uuid

from opentelemetry import propagate
from opentelemetry.trace import SpanKind, Status, StatusCode

from common import context
from common.logging import log
from common.telemetry import tracer

QUIET = {"/health", "/ready"}
_CID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


class CorrelationIdMiddleware:
    def __init__(self, app, span_name: str = "http.server") -> None:
        self.app = app
        self.span_name = span_name

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        cid = headers.get("x-correlation-id", "")
        cid = cid if _CID.match(cid) else "c-" + uuid.uuid4().hex[:12]
        context.correlation_id.set(cid)
        context.user_role.set("-")
        context.authorization.set("")
        fwd = headers.get("x-forwarded-for", "").split(",")[0].strip()
        context.client_ip.set(fwd or (scope["client"][0] if scope.get("client") else "-"))
        path, status, start = scope["path"], 500, time.perf_counter()

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), (b"x-correlation-id", cid.encode())]
            await send(message)

        if path in QUIET:
            return await self.app(scope, receive, send_wrapper)
        with tracer.start_as_current_span(f"{scope['method']} unmatched", context=propagate.extract(headers),
                                          kind=SpanKind.SERVER, record_exception=False) as span:
            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                # the template (/v1/patients/{id}), never the raw path: ids stay out of operation names
                route = scope.get("state", {}).get("route_template") or getattr(scope.get("route"), "path", None)
                op = f"{scope['method']} {route or 'unmatched'}"
                ms = round((time.perf_counter() - start) * 1000, 1)
                role = scope.get("state", {}).get("user_role", "-")
                span.update_name(op)
                for k, v in {"http.request.method": scope["method"], "http.route": route or "unmatched",
                             "http.response.status_code": status, "url.scheme": "http", "url.path": route or "/",
                             "correlation_id": cid, "user_role": role, "span_type": self.span_name}.items():
                    span.set_attribute(k, v)
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                log("http.request", operation=op, duration_ms=ms, status=status, user_role=role)
