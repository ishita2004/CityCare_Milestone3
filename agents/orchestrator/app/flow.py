"""The LangGraph flow every agent request passes through:

    input_guard -> route -> agent -> output_guard -> request_approval -> approval (interrupt) -> execute -> audit

State is checkpointed in PostgreSQL, so a paused approval survives a restart. Tokens are never part of the state.
"""
import asyncio
import os
import re
from typing import Any, TypedDict

from guardrails import rules
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.models import Approval
from base.agent import Reply, send_a2a
from common import context, db
from common.config import env
from common.errors import AppError
from common.http import call, service_token
from common.logging import log, warn
from common.telemetry import agent_approvals, span

AGENTS = ("concierge", "triage", "clinical-docs", "lab-results", "pharmacy-safety", "billing-insurance", "operations")


class State(TypedDict, total=False):
    channel: str  # chat | workflow | event
    agent: str
    task: str
    input: dict
    message: str
    role: str
    sub: str
    patient_id: str | None
    language: str
    thread: str
    chain: str  # "discharge" continues with billing and notification after the approval
    history: list[dict]
    agent_state: dict
    reply: dict
    blocked: bool
    approval_id: str | None
    decision: dict | None
    result: dict | None


async def alert_nurses(s: State, flags: list[str]) -> str:
    """Creates an emergency note for the nurses. Returns the sentence for the patient only when that worked."""
    if not s.get("patient_id"):
        return ""
    try:
        r = await send_a2a("triage", "assess", {"symptoms": s["message"], "patient_id": s["patient_id"], "flags": flags},
                           auth=await service_token())
        return " The nursing team has been alerted." if r.data.get("triage_note_id") else ""
    except AppError as e:  # the advice must reach the patient even when the alert cannot be saved
        warn("triage.alert_failed", error_code=e.code)
        return ""


async def input_guard(s: State) -> dict:
    """Runs before any model. Chat text is screened in full; workflow input is ids and gets its own checks in the agent."""
    base = {"reply": {}, "blocked": False, "approval_id": None, "decision": None, "result": None}
    if s["channel"] != "chat":
        return base
    v = rules.check_input(s["message"], s["role"], s.get("patient_id"))
    if v.action == "allow":
        rules.record("input", "orchestrator", "pass")
        return {**base, "message": rules.mask_pii(s["message"])}
    rules.record(v.rule, "orchestrator", v.action)
    text = v.reply + (await alert_nurses(s, v.flags) if v.action == "escalate" else "")
    return {**base, "blocked": True, "reply": Reply(text=text, status="blocked", ai_generated=False, data={
        "rule": v.rule, "red_flags": v.flags, "escalate": v.action == "escalate"}).model_dump()}


BILL = re.compile(r"(explain|understand|why|breakdown|what is (this|my)|details?)[\w\s']{0,30}\b(bill|invoice|charge)", re.I)


async def route(s: State) -> dict:
    """Deterministic routing by role and intent; a model never chooses which agent gets access."""
    if s["channel"] != "chat":
        return {}
    if s["role"] == "patient" and BILL.search(s["message"]):
        items = (await call("billing", "GET", "/v1/invoices"))["items"]
        if items:
            return {"agent": "billing-insurance", "task": "explain_bill", "input": {"invoice_id": items[0]["id"]}}
        return {"agent": "", "reply": Reply(text="You have no bill at the moment.", ai_generated=False).model_dump()}
    if s["role"] == "patient":
        return {"agent": "concierge", "task": "chat", "input": {
            "message": s["message"], "history": s.get("history", [])[-8:], "state": s.get("agent_state") or {},
            "language": s.get("language", "")}}
    if s["role"] == "administrator":
        return {"agent": "operations", "task": "daily_brief", "input": {}}
    return {"agent": "", "reply": Reply(ai_generated=False, text="The chat is for patients and administrators. Staff assistants "
                                        "are available on the work screens.").model_dump()}


async def agent(s: State) -> dict:
    auth = context.authorization.get() or await service_token()
    r = await send_a2a(s["agent"], s["task"], s["input"], auth=auth, context_id=s["thread"])
    return {"reply": r.model_dump()}


async def output_guard(s: State) -> dict:
    """Second, independent check of everything a patient reads directly."""
    r = s["reply"]
    if s["channel"] == "chat" and r.get("data", {}).get("escalate"):  # found by the second safety layer
        return {"reply": {**r, "text": r["text"] + await alert_nurses(s, r["data"]["red_flags"])}}
    if s["role"] == "patient" and r.get("ai_generated", True):
        text, changed = rules.check_output(r["text"], "orchestrator")
        if changed:
            return {"reply": {**r, "text": text}}
    return {}


async def request_approval(s: State) -> dict:
    a = s["reply"]["approval"]
    async with db.session() as d:
        row = Approval(id=db.new_id("APR"), thread=s["thread"], agent=s["agent"], kind=a["kind"], role=a["role"],
                       reference=a["reference"], patient_id=a.get("patient_id"), payload=a["payload"])
        d.add(row)
        await d.commit()
    agent_approvals.add(1, {"agent": s["agent"], "status": "requested"})
    log("approval.requested", agent=s["agent"], resource=a["kind"], approval_id=row.id, audit=True)
    return {"approval_id": row.id}


async def approval(s: State) -> dict:
    return {"decision": interrupt({"approval_id": s["approval_id"]})}


async def execute(s: State) -> dict:
    """Carries out the decision with the approver's own token, so the owning service checks the permission again."""
    a, d = s["reply"]["approval"], s["decision"]
    ok, ref = d["approve"], a["reference"]
    with span("tool.call", tool=f"execute_{a['kind']}", agent="orchestrator"):
        if a["kind"] == "summary":
            body = {"approve": ok, **({"statements": d["statements"]} if d.get("statements") else {})}
            res = await call("emr", "POST", f"/v1/summaries/{ref}/decision", json=body)
        elif a["kind"] == "explanation":
            res = await call("lab", "POST", f"/v1/lab/explanations/{ref}/decision",
                             json={"approve": ok, **({"text": d["text"]} if d.get("text") else {})})
            if ok:
                await notify("patient", a["patient_id"], "report_released", {}, f"released:{ref}")
        elif a["kind"] == "claim":
            res = await call("billing", "POST", f"/v1/claims/{ref}/submit") if ok else {"status": "rejected"}
        else:
            raise AppError("VALIDATION_ERROR", "unknown approval kind")
    out = {"status": res.get("status")}
    if ok and s.get("chain") == "discharge":
        out["chain"] = await discharge_chain(a["patient_id"])
    return {"result": out}


async def notify(rtype: str, rid: str, template: str, params: dict, key: str) -> None:
    try:
        await call("notification", "POST", "/v1/notifications", as_system=True, retries=2, json={
            "recipient_type": rtype, "recipient_id": rid, "template": template, "params": params, "dedupe_key": key})
    except AppError as e:
        warn("notify.failed", error_code=e.code, resource=template)


async def discharge_chain(patient_id: str) -> dict:
    """Sequential chain after the doctor's approval: documentation -> billing -> notification."""
    out: dict[str, Any] = {}
    try:
        inv = await call("billing", "POST", "/v1/invoices", as_system=True, json={"patient_id": patient_id, "type": "ipd"})
    except AppError as e:
        if e.code != "NOT_FOUND":
            out["error_code"] = e.code
            return out
        # the billing officer was faster: continue with the existing invoice
        items = (await call("billing", "GET", "/v1/invoices", as_system=True, params={"patient_id": patient_id}))["items"]
        inv = next((i for i in items if i["type"] == "ipd"), None)
        if not inv:
            return {"error_code": "NOT_FOUND"}
    out["invoice_id"] = inv["id"]
    docs = ["invoice", "discharge_summary", "insurance_card"]
    try:
        r = await send_a2a("billing-insurance", "precheck", {"invoice_id": inv["id"], "documents": docs}, auth=await service_token())
    except AppError as e:  # the approval stands; billing staff can run the pre-check by hand
        warn("chain.step_failed", agent="billing-insurance", error_code=e.code)
        return {**out, "error_code": e.code}
    out.update(claim_id=r.data.get("claim_id"), claim_status=r.data.get("claim_status"), precheck=r.text)
    await notify("role", "billing_officer", "staff_message", {
        "message": f"Discharge finished. Invoice {inv['id']}, claim {out['claim_id']}: {out['claim_status']}."}, f"dc:{inv['id']}")
    await notify("patient", patient_id, "bill_explained", {}, f"dcp:{inv['id']}")
    return out


async def audit(s: State) -> dict:
    r = s["reply"]
    log("agent.request_completed", agent=s.get("agent") or "orchestrator", intent=s.get("task"), status=r.get("status"),
        result=(s.get("result") or {}).get("status"), audit=True)
    if s["channel"] != "chat":
        return {}
    # short conversation memory: what was said, without contact details
    turn = [{"role": "user", "text": rules.mask_pii(s["message"])[:600]}, {"role": "assistant", "text": r["text"][:600]}]
    return {"history": (s.get("history", []) + turn)[-12:], "agent_state": r.get("data", {}).get("state") or {}}


def build(saver):
    g = StateGraph(State)
    for fn in (input_guard, route, agent, output_guard, request_approval, approval, execute, audit):
        g.add_node(fn.__name__, fn)
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", lambda s: "audit" if s["blocked"] else "route", ["audit", "route"])
    g.add_conditional_edges("route", lambda s: "agent" if s.get("agent") else "audit", ["agent", "audit"])
    g.add_edge("agent", "output_guard")
    g.add_conditional_edges("output_guard", lambda s: "request_approval" if s["reply"].get("approval") and s["reply"]["status"] == "ok"
                            else "audit", ["request_approval", "audit"])
    g.add_edge("request_approval", "approval")
    g.add_edge("approval", "execute")
    g.add_edge("execute", "audit")
    g.add_edge("audit", END)
    return g.compile(checkpointer=saver)


_graph = None
_lock = asyncio.Lock()


async def graph():
    global _graph
    if _graph is None:
        async with _lock:
            if _graph is None:
                _graph = build(await _saver())
    return _graph


async def _saver():
    if os.environ.get("CHECKPOINTER") == "memory":
        return InMemorySaver()
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool
    url = re.sub(r"^postgresql\+\w+://", "postgresql://", env("DATABASE_URL")).replace("ssl=require", "sslmode=require")
    pool = AsyncConnectionPool(url, min_size=1, max_size=4, open=False, check=AsyncConnectionPool.check_connection,
                               kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
    await pool.open(wait=True, timeout=20)
    saver = AsyncPostgresSaver(pool)
    await saver.setup()
    return saver


def config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}, "recursion_limit": 20}


async def start(thread: str, **values) -> State:
    return await (await graph()).ainvoke({"thread": thread, **values}, config(thread))


async def resume(thread: str, decision: dict) -> State:
    g, cfg = await graph(), config(thread)
    if "approval" in (await g.aget_state(cfg)).next:
        return await g.ainvoke(Command(resume=decision), cfg)
    # an earlier attempt failed while it was carrying out the decision: take the new decision and continue from there
    await g.aupdate_state(cfg, {"decision": decision}, as_node="approval")
    return await g.ainvoke(None, cfg)
