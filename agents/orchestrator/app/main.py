"""Agent Orchestrator: one entry point for all agents, human approvals, event-triggered agent work and workflow chains."""
import asyncio
import datetime as dt

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app import flow
from app.models import AgentJob, Approval, Preference
from common import context, db
from common.auth import ROLES, User, require_role
from common.config import env, env_float, env_int
from common.errors import AppError
from common.events import record_failed_work
from common.http import call, service_token
from common.logging import error, log
from common.service import create_app
from common.telemetry import agent_approvals, approval_wait_ms, context_from, span

router = APIRouter(prefix="/v1", tags=["agents"])
NOTICE = "This answer was prepared by an AI assistant. It is not medical advice."


# ---------------------------------------------------------------- chat
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str = Field("default", pattern=r"^[A-Za-z0-9-]{1,40}$")


def view(s: dict) -> dict:
    r = s["reply"]
    return {"reply": r["text"], "agent": s.get("agent") or "orchestrator", "status": r["status"], "sources": r.get("sources", []),
            "data": {k: v for k, v in r.get("data", {}).items() if k != "state"}, "ai_generated": r.get("ai_generated", True),
            "used_model": r.get("used_model", False), "tools": r.get("tools", []), "approval_id": s.get("approval_id"),
            "notice": NOTICE if r.get("ai_generated", True) else None}


@router.post("/chat")
async def chat(req: ChatIn, user: User = Depends(require_role(*ROLES)), s=Depends(db.get_session)):
    pref = await s.get(Preference, user.sub)
    await s.close()
    # the thread id contains the signed-in subject: nobody can open another person's conversation
    out = await flow.start(f"chat:{user.sub}:{req.session_id}", channel="chat", message=req.message, role=user.role, sub=user.sub,
                           patient_id=user.patient_id, language=pref.language if pref else "en", agent="", task="", input={}, chain="")
    return view(out)


class PreferenceIn(BaseModel):
    consent: bool
    language: str = Field("en", pattern="^(en|hi|ta)$")


@router.get("/chat/preferences")
async def get_preferences(user: User = Depends(require_role(*ROLES)), s=Depends(db.get_session)):
    p = await s.get(Preference, user.sub)
    return {"stored": bool(p), "language": p.language if p else "en"}


@router.put("/chat/preferences")
async def set_preferences(req: PreferenceIn, user: User = Depends(require_role(*ROLES)), s=Depends(db.get_session)):
    p = await s.get(Preference, user.sub)
    if not req.consent:
        if p:
            await s.delete(p)
    elif p:
        p.language = req.language
    else:
        s.add(Preference(sub=user.sub, language=req.language))
    await s.commit()
    return {"stored": req.consent, "language": req.language if req.consent else "en"}


# ---------------------------------------------------------------- agents on the work screens
WORKFLOWS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "triage": ("triage", "assess", ("nurse", "doctor")),
    "summary": ("clinical-docs", "draft_summary", ("doctor",)),
    "lab-explanation": ("lab-results", "explain", ("doctor",)),
    "prescription-check": ("pharmacy-safety", "check_prescription", ("pharmacist",)),
    "claim-precheck": ("billing-insurance", "precheck", ("billing_officer",)),
    "bill-explanation": ("billing-insurance", "explain_bill", ("patient", "billing_officer")),
    "operations-brief": ("operations", "daily_brief", ("administrator",)),
}


class WorkflowIn(BaseModel):
    input: dict = Field(default_factory=dict)


REQUIRED = {"triage": ("symptoms", "patient_id"), "summary": ("encounter_id",), "lab-explanation": ("order_id",),
            "prescription-check": ("prescription_id",), "claim-precheck": ("invoice_id",), "bill-explanation": ("invoice_id",)}


@router.post("/workflows/{name}")
async def workflow(name: str, req: WorkflowIn, user: User = Depends(require_role(*ROLES))):
    if name not in WORKFLOWS:
        raise AppError("NOT_FOUND", "unknown workflow")
    agent, task, roles = WORKFLOWS[name]
    if user.role not in roles:
        raise AppError("AUTH_FORBIDDEN", "your role cannot use this assistant")
    if missing := [k for k in REQUIRED.get(name, ()) if not req.input.get(k)]:
        raise AppError("VALIDATION_ERROR", f"input: missing {', '.join(missing)}")
    return view(await flow.start(f"wf:{db.new_id('T')}", channel="workflow", agent=agent, task=task, input=req.input, role=user.role,
                                 sub=user.sub, patient_id=user.patient_id, message="", chain=""))


@router.get("/agents")
async def agents(user: User = Depends(require_role(*ROLES))):
    """Discovery: the live A2A agent card of every agent."""
    async def one(name: str) -> dict:
        url = env(f"A2A_{name.upper().replace('-', '_')}_URL", f"http://{name}-agent:8000")
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                card = (await c.get(url + "/.well-known/agent-card.json")).raise_for_status().json()
            return {"name": name, "available": True, "description": card["description"], "skills": [x["id"] for x in card["skills"]]}
        except (httpx.HTTPError, KeyError, ValueError):
            return {"name": name, "available": False, "description": "", "skills": []}
    return {"items": await asyncio.gather(*(one(n) for n in flow.AGENTS))}


# ---------------------------------------------------------------- approvals
class DecisionIn(BaseModel):
    approve: bool
    reason: str | None = Field(None, max_length=300)
    text: str | None = Field(None, min_length=10, max_length=4000)  # edited explanation
    statements: list[dict] | None = Field(None, max_length=40)  # edited summary


@router.get("/approvals")
async def list_approvals(status: str = "pending", user: User = Depends(require_role("doctor", "billing_officer", "administrator")),
                         s=Depends(db.get_session)):
    stmt = select(Approval).where(Approval.status == status).order_by(Approval.escalated.desc(), Approval.created_at.desc()).limit(100)
    if user.role == "administrator":  # sees the queue, not the clinical content
        return {"items": [db.row(a, "payload", "patient_id", "thread") for a in await s.scalars(stmt)]}
    return {"items": [db.row(a, "thread") for a in await s.scalars(stmt.where(Approval.role == user.role))]}


@router.post("/approvals/{approval_id}/decision")
async def decide(approval_id: str, req: DecisionIn, user: User = Depends(require_role("doctor", "billing_officer")),
                 s=Depends(db.get_session)):
    a = await s.get(Approval, approval_id)
    if not a:
        raise AppError("NOT_FOUND", "approval not found")
    if a.role != user.role:
        raise AppError("AUTH_FORBIDDEN", f"this needs a {a.role.replace('_', ' ')}")
    if not req.approve and not req.reason:
        raise AppError("VALIDATION_ERROR", "reason: required when you reject a draft")
    # compare-and-set: two people pressing the button at once cannot both win
    won = await s.execute(update(Approval).where(Approval.id == approval_id, Approval.status == "pending").values(status="deciding"))
    await s.commit()
    if not won.rowcount:
        raise AppError("DB_CONFLICT", "this draft has already been decided")
    wait = (db.utcnow() - a.created_at).total_seconds() * 1000
    status = "approved" if req.approve else "rejected"
    try:
        with span("approval.wait", agent=a.agent, kind=a.kind, status=status, wait_ms=round(wait)):
            out = await flow.resume(a.thread, req.model_dump())
    except Exception:
        a.status = "pending"  # nothing took effect: the draft stays in the queue and can be decided again
        await s.commit()
        raise
    a.status, a.reason, a.decided_by, a.decided_at = status, req.reason, user.sub, db.utcnow()
    await s.commit()
    agent_approvals.add(1, {"agent": a.agent, "status": status})
    approval_wait_ms.record(wait, {"agent": a.agent})
    log("approval.decided", agent=a.agent, resource=a.kind, approval_id=a.id, status=status, duration_ms=round(wait), audit=True)
    return {"id": a.id, "status": status, "result": out.get("result")}


async def sweep_approvals() -> tuple[int, int]:
    """After APPROVAL_TIMEOUT_MIN a draft is escalated; after twice the time it expires. It is never approved by default."""
    limit, now = dt.timedelta(minutes=env_float("APPROVAL_TIMEOUT_MIN", 60)), db.utcnow()
    async with db.session() as s:
        rows = (await s.scalars(select(Approval).where(Approval.status == "pending", Approval.created_at < now - limit)
                                .with_for_update(skip_locked=True))).all()
        fresh = []
        expired = 0
        for a in rows:
            if a.created_at < now - 2 * limit:
                a.status, a.decided_at = "expired", now
                expired += 1
                agent_approvals.add(1, {"agent": a.agent, "status": "expired"})
            elif not a.escalated:
                a.escalated = True
                fresh.append((a.id, a.role, a.agent, a.kind))
        await s.commit()
    for aid, role, agent, kind in fresh:
        agent_approvals.add(1, {"agent": agent, "status": "escalated"})
        await flow.notify("role", role, "staff_message", {"message": f"An AI draft ({kind}) is waiting for approval: {aid}."}, f"esc:{aid}")
    return len(fresh), expired


async def approval_loop() -> None:
    while True:
        try:
            await sweep_approvals()
        except Exception as e:  # noqa: BLE001
            error("approval.sweep_failed", e, error_code="DB_ERROR")
        await asyncio.sleep(30)


# ---------------------------------------------------------------- event-triggered agents
def trigger(agent: str, task: str, *fields: str, chain: str = "", priority: int = 5, delay_s: float = 0):
    async def handler(s, e) -> None:
        s.add(AgentJob(id=e["event_id"], agent=agent, task=task, chain=chain, priority=priority, correlation_id=e.get("correlation_id", "-"),
                       traceparent=e.get("traceparent"), input={f: e["data"][f] for f in fields},
                       run_at=db.utcnow() + dt.timedelta(seconds=delay_s)))
    return handler


MAX_ATTEMPTS = 5


async def run_one_job() -> bool:
    """Claim the next due job (critical alerts first) and run it. Returns False when there is nothing to do."""
    async with db.session() as s:
        j = await s.scalar(select(AgentJob).where(AgentJob.status == "queued", AgentJob.run_at <= db.utcnow())
                           .order_by(AgentJob.priority, AgentJob.run_at).limit(1).with_for_update(skip_locked=True))
        if not j:
            return False
        j.attempts += 1
        # visibility timeout: if this replica dies, another one picks the job up again
        j.run_at = db.utcnow() + dt.timedelta(seconds=120)
        await s.commit()
        job = db.row(j)
    context.correlation_id.set(job["correlation_id"])
    context.user_role.set("system")
    values, code, result = {}, "", {}
    try:
        context.authorization.set(await service_token())
        with span("agent.job", parent=context_from(job["traceparent"]), agent=job["agent"], intent=job["task"], attempt=job["attempts"]):
            inp = dict(job["input"])
            if job["chain"] == "discharge":
                enc = await call("emr", "GET", f"/v1/admissions/{inp['admission_id']}/encounter", as_system=True)
                inp = {"encounter_id": enc["id"], "kind": "discharge"}
            out = await flow.start(f"job:{job['id']}:{job['attempts']}", channel="event", agent=job["agent"], task=job["task"], input=inp,
                                   role="system", sub="system", patient_id=None, message="", chain=job["chain"])
        result = {"status": out["reply"]["status"], "approval_id": out.get("approval_id"), **{
            k: v for k, v in out["reply"]["data"].items() if k in ("error_code", "notification_id", "alert_status")}}
        code = "" if result["status"] == "ok" else result.get("error_code", "INTERNAL_ERROR")
    except Exception as e:  # noqa: BLE001 - every failure is retried, then recorded
        code = e.code if isinstance(e, AppError) else "INTERNAL_ERROR"
        error("agent.job_failed", e, agent=job["agent"], error_code=code, attempt=job["attempts"])
    final = not code or job["attempts"] >= MAX_ATTEMPTS
    values = {"status": "done" if not code else "failed"} if final else {
        "run_at": db.utcnow() + dt.timedelta(seconds=min(60, 2 ** job["attempts"]))}
    async with db.session() as s:
        await s.execute(update(AgentJob).where(AgentJob.id == job["id"]).values(result=result or {"error_code": code}, **values))
        await s.commit()
    if code and final:
        await record_failed_work("agent_job", job["id"], code, {"agent": job["agent"], "task": job["task"], "input": job["input"]})
    return True


async def job_loop() -> None:
    async def worker() -> None:
        while True:
            try:
                busy = await asyncio.create_task(run_one_job())
            except Exception as e:  # noqa: BLE001
                error("agent.worker_failed", e, error_code="DB_ERROR")
                busy = False
            if not busy:
                await asyncio.sleep(env_float("JOB_POLL_S", 1))
    await asyncio.gather(*(worker() for _ in range(env_int("JOB_WORKERS", 3))))


@router.get("/agents/jobs")
async def jobs(user: User = Depends(require_role("sre", "administrator")), s=Depends(db.get_session)):
    rows = await s.scalars(select(AgentJob).order_by(AgentJob.created_at.desc()).limit(50))
    return {"items": [db.row(j, "input", "traceparent") for j in rows]}


app = create_app("agent-orchestrator", "Agent Orchestrator", routers=[router], background=[approval_loop, job_loop], handlers={
    "CriticalLabValueDetected": trigger("lab-results", "critical_alert", "alert_id", "order_id", "doctor_id", "test", priority=0),
    "LabResultReady": trigger("lab-results", "explain", "order_id"),
    "PrescriptionIssued": trigger("pharmacy-safety", "check_prescription", "prescription_id", priority=3, delay_s=2),
    # a short delay lets the record and the charges of the stay arrive first
    "PatientDischarged": trigger("clinical-docs", "draft_summary", "admission_id", chain="discharge", delay_s=5),
})
