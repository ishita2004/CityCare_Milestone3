"""MCP tool server mounted inside a service at /mcp.

Every tool is a thin wrapper over the service's own REST API, called in-process with the caller's token. Role checks,
patient-scope checks, validation and audit are therefore exactly the same for an agent as for a person.
"""
import functools
import time

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from common import context
from common.logging import log
from common.telemetry import current_traceparent, span


class ToolServer:
    def __init__(self, name: str) -> None:
        self.mcp = FastMCP(name, stateless_http=True, json_response=True, log_level="WARNING",
                           transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
        self.app = None

    def tool(self):
        def deco(fn):
            @functools.wraps(fn)
            async def wrapper(*a, **kw):
                start, status = time.perf_counter(), "ok"
                try:
                    with span("tool.call", tool=fn.__name__) as s:
                        try:
                            return await fn(*a, **kw)
                        except ToolError:
                            status = "rejected"
                            raise
                        finally:
                            s.set_attribute("status", status)
                            s.set_attribute("duration_ms", round((time.perf_counter() - start) * 1000))
                finally:
                    log("tool.call", tool=fn.__name__, result=status,
                        duration_ms=round((time.perf_counter() - start) * 1000))
            self.mcp.tool()(wrapper)
            return fn
        return deco

    async def api(self, method: str, path: str, **kw) -> dict:
        """Call this service's own API as the caller."""
        headers = {"authorization": context.authorization.get(), "x-correlation-id": context.correlation_id.get(),
                   "traceparent": current_traceparent(), "x-forwarded-for": context.client_ip.get()}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url="http://self") as c:
            r = await c.request(method, path, headers=headers, **kw)
        body = r.json() if r.content else {}
        if r.status_code >= 400:
            err = body.get("error", {})
            raise ToolError(f"{err.get('code', 'ERROR')}: {err.get('message', r.status_code)}")
        return body if isinstance(body, dict) else {"items": body}
