"""Base of every agent: A2A endpoint and agent card, MCP tool access with an allow-list, telemetry, audit."""
import contextvars
import json
import time
import uuid

import httpx
from fastapi import APIRouter, Depends
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field

from common import context
from common.auth import ROLES, SYSTEM, User, require_role
from common.config import env, service_url
from common.errors import TAXONOMY, AppError
from common.logging import error, log
from common.service import create_app
from common.telemetry import agent_duration_ms, agent_runs, current_traceparent, span

tool_log: contextvars.ContextVar[list | None] = contextvars.ContextVar("tool_log", default=None)


class Reply(BaseModel):
    """What every agent returns. `approval` asks the orchestrator to pause for a human."""
    text: str
    data: dict = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
    approval: dict | None = None  # {kind, role, reference, payload}
    status: str = "ok"  # ok | failed | blocked
    used_model: bool = False
    ai_generated: bool = True
    tools: list[str] = Field(default_factory=list)


async def call_mcp(service: str, tool: str, args: dict) -> dict:
    """One MCP tool call over streamable HTTP, with the caller's own token."""
    headers = {"authorization": context.authorization.get(), "x-correlation-id": context.correlation_id.get(),
               "traceparent": current_traceparent()}
    url = env(f"MCP_{service.upper()}_URL", service_url(service) + "/mcp")
    try:
        async with (httpx.AsyncClient(headers=headers, timeout=20) as hc, streamable_http_client(url, http_client=hc) as (r, w, _),
                    ClientSession(r, w) as s):
            await s.initialize()
            res = await s.call_tool(tool, args)
    except* (httpx.HTTPError, OSError) as eg:
        raise AppError("DEP_UNAVAILABLE", f"{service} tools are unavailable") from eg
    if res.isError:
        msg = res.content[0].text if res.content else "tool failed"
        for code in (*TAXONOMY, "CONFIRMATION_REQUIRED"):
            if f"{code}: " in msg:
                raise AppError(code if code in TAXONOMY else "VALIDATION_ERROR", msg.split(f"{code}: ", 1)[1])
        raise AppError("VALIDATION_ERROR", "the tool rejected the request")
    if res.structuredContent is not None:
        return res.structuredContent.get("result", res.structuredContent) if set(res.structuredContent) == {"result"} else res.structuredContent
    return json.loads(res.content[0].text) if res.content else {}


class Agent:
    """Subclass, set the class attributes and implement run()."""
    name = ""
    title = ""
    description = ""
    skills: list[str] = []
    tools: dict[str, str] = {}  # allow-list: tool name -> service
    roles: tuple[str, ...] = ()  # who may call this agent

    async def run(self, task: str, inp: dict, user: User) -> Reply:
        raise NotImplementedError

    async def tool(self, name: str, **args) -> dict:
        if name not in self.tools:
            raise AppError("GUARDRAIL_BLOCKED", f"tool {name} is not on the allow-list of {self.name}")
        calls = tool_log.get()
        if calls is not None:
            calls.append(name)
        start = time.perf_counter()
        with span("tool.call", tool=name, agent=self.name) as s:
            try:
                out = await call_mcp(self.tools[name], name, args)
                s.set_attribute("status", "ok")
                return out
            except AppError as e:
                s.set_attribute("status", e.code)
                raise
            finally:
                s.set_attribute("duration_ms", round((time.perf_counter() - start) * 1000))

    async def handle(self, task: str, inp: dict, user: User) -> Reply:
        start, calls = time.perf_counter(), []
        tok = tool_log.set(calls)
        try:
            with span("agent.run", agent=self.name, intent=task) as s:
                try:
                    r = await self.run(task, inp, user)
                except AppError as e:
                    if e.code in ("AUTH_FORBIDDEN", "NOT_FOUND", "VALIDATION_ERROR", "DB_CONFLICT", "GUARDRAIL_BLOCKED"):
                        r = Reply(text=e.message, status="blocked", data={"error_code": e.code}, ai_generated=False)
                    else:
                        error("agent.failed", e, agent=self.name, error_code=e.code, intent=task)
                        r = Reply(text="Sorry, I cannot do that right now. Please try again in a moment or ask the reception desk.",
                                  status="failed", data={"error_code": e.code}, ai_generated=False)
                s.set_attribute("status", r.status)
        finally:
            tool_log.reset(tok)
        r.tools = calls
        ms = (time.perf_counter() - start) * 1000
        agent_runs.add(1, {"agent": self.name, "status": r.status})
        agent_duration_ms.record(ms, {"agent": self.name})
        log("agent.run", agent=self.name, intent=task, status=r.status, duration_ms=round(ms), audit=True, user_role=user.role)
        return r

    # ---------------------------------------------------------------- A2A (JSON-RPC binding)
    def card(self) -> dict:
        return {"protocolVersion": "0.3.0", "name": self.name, "description": self.description, "version": "1.0.0",
                "url": env("A2A_SELF_URL", f"http://{self.name}-agent:8000") + "/a2a", "preferredTransport": "JSONRPC",
                "capabilities": {"streaming": False, "pushNotifications": False},
                "defaultInputModes": ["application/json"], "defaultOutputModes": ["application/json"],
                "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}},
                "security": [{"bearer": []}],
                "skills": [{"id": s, "name": s.replace("_", " "), "description": f"{self.title}: {s.replace('_', ' ')}",
                            "tags": [self.name]} for s in self.skills]}

    def build_app(self):
        router = APIRouter(tags=["a2a"])

        @router.get("/.well-known/agent-card.json")
        async def card():
            return self.card()

        @router.post("/a2a")
        async def a2a(req: dict, user: User = Depends(require_role(*(self.roles or ROLES), SYSTEM))):
            rid = req.get("id")
            if req.get("jsonrpc") != "2.0" or req.get("method") != "message/send":
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}}
            try:
                msg = req["params"]["message"]
                part = next(p for p in msg["parts"] if p["kind"] == "data")["data"]
                task, inp = part["task"], part["input"]
            except (KeyError, TypeError, StopIteration):
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "invalid params"}}
            if task not in self.skills:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "unknown skill"}}
            r = await self.handle(task, inp, user)
            state = {"ok": "completed", "failed": "failed", "blocked": "rejected"}[r.status]
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "kind": "task", "id": uuid.uuid4().hex, "contextId": msg.get("contextId") or uuid.uuid4().hex,
                "status": {"state": state}, "artifacts": [{"artifactId": "reply", "parts": [
                    {"kind": "data", "data": r.model_dump(mode="json")}]}]}}

        return create_app(f"{self.name}-agent", self.title, routers=[router], database=False)


async def send_a2a(agent: str, task: str, inp: dict, *, auth: str, context_id: str = "") -> Reply:
    """A2A client used by the orchestrator."""
    url = env(f"A2A_{agent.upper().replace('-', '_')}_URL", f"http://{agent}-agent:8000")
    body = {"jsonrpc": "2.0", "id": uuid.uuid4().hex, "method": "message/send", "params": {"message": {
        "kind": "message", "role": "user", "messageId": uuid.uuid4().hex, "contextId": context_id,
        "parts": [{"kind": "data", "data": {"task": task, "input": inp}}]}}}
    headers = {"authorization": auth, "x-correlation-id": context.correlation_id.get(), "traceparent": current_traceparent()}
    try:
        async with httpx.AsyncClient(timeout=70) as c:
            r = await c.post(url + "/a2a", json=body, headers=headers)
    except httpx.TimeoutException as e:
        raise AppError("DEP_TIMEOUT", f"{agent} agent timed out") from e
    except httpx.HTTPError as e:
        raise AppError("DEP_UNAVAILABLE", f"{agent} agent is unavailable") from e
    doc = r.json()
    if r.status_code >= 400 or "error" in doc:
        err = doc.get("error", {})
        code = err.get("code")
        raise AppError(code if code in TAXONOMY else "DEP_UNAVAILABLE", err.get("message", f"{agent} agent failed"))
    return Reply(**doc["result"]["artifacts"][0]["parts"][0]["data"])
