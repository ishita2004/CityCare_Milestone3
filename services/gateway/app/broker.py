"""Watches every consumer's inbox queue from outside the consumers, so a stopped consumer is still visible.

Publishes queue depth, dead-letter depth and oldest message age, and offers dead-letter inspection and replay.
"""
import asyncio
import datetime as dt
import json
import os
import pathlib

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from common import events
from common.auth import User, require_role
from common.catalogue import CATALOGUE
from common.errors import AppError
from common.logging import error, log, warn
from common.telemetry import events_active, events_dlq, events_oldest_ms

TOPOLOGY = json.loads(pathlib.Path(os.environ.get("TOPOLOGY_FILE") or pathlib.Path(__file__).resolve().parents[3]
                                   / "events/topology.json").read_text())["topics"]
CONSUMERS = sorted({c for subs in TOPOLOGY.values() for c in subs})
PEEK = 100
last: dict[str, dict] = {}


def age_ms(m) -> float:
    t = m.enqueued_time_utc
    return max(0.0, (dt.datetime.now(dt.UTC) - t.replace(tzinfo=t.tzinfo or dt.UTC)).total_seconds() * 1000) if t else 0.0


async def measure(consumer: str) -> dict:
    from azure.servicebus import ServiceBusSubQueue
    q = f"inbox-{consumer}"
    async with events.bus().get_queue_receiver(q) as r:
        active = await r.peek_messages(PEEK)
    async with events.bus().get_queue_receiver(q, sub_queue=ServiceBusSubQueue.DEAD_LETTER) as r:
        dead = await r.peek_messages(PEEK)
    return {"subscription": consumer, "active": len(active), "dead_letter": len(dead),
            "oldest_age_ms": round(max((age_ms(m) for m in active), default=0)),
            "oldest_dead_letter_ms": round(max((age_ms(m) for m in dead), default=0))}


async def monitor_loop() -> None:
    while True:
        for c in CONSUMERS:
            try:
                m = await asyncio.wait_for(measure(c), 20)
                last[c] = m
                dim = {"subscription": c}
                events_active.set(m["active"], dim)
                events_dlq.set(m["dead_letter"], dim)
                events_oldest_ms.set(m["oldest_age_ms"], dim)
                if m["oldest_age_ms"] > 120_000:
                    warn("events.backlog", subscription=c, count=m["active"])
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - keep watching the other queues
                error("broker.measure_failed", e, subscription=c, error_code="DEP_UNAVAILABLE")
        await asyncio.sleep(20)


def background() -> list:
    return [monitor_loop] if events.enabled() else []


router = APIRouter(prefix="/v1/ops", tags=["operations"])
OPS = require_role("sre")


@router.get("/queues")
async def queues(user: User = Depends(OPS)):
    return {"items": list(last.values())}


def known(consumer: str) -> str:
    if consumer not in CONSUMERS:
        raise AppError("NOT_FOUND", "unknown consumer")
    return f"inbox-{consumer}"


def prop(m, key: str):
    p = m.application_properties or {}
    v = p.get(key, p.get(key.encode()))
    return v.decode() if isinstance(v, bytes) else v


@router.get("/dead-letters/{consumer}")
async def dead_letters(consumer: str, user: User = Depends(OPS)):
    """Envelope and reason only; the data block is not shown to operators."""
    from azure.servicebus import ServiceBusSubQueue
    async with events.bus().get_queue_receiver(known(consumer), sub_queue=ServiceBusSubQueue.DEAD_LETTER) as r:
        msgs = await r.peek_messages(50)
    return {"items": [{"event_id": m.message_id, "event_type": prop(m, "event_type"), "reason": m.dead_letter_reason,
                       "correlation_id": m.correlation_id, "enqueued_at": m.enqueued_time_utc} for m in msgs]}


@router.post("/dead-letters/{consumer}/replay")
async def replay(consumer: str, user: User = Depends(OPS)):
    """Valid envelopes go back to the consumer's inbox (it is idempotent); malformed ones are discarded and logged."""
    from azure.servicebus import ServiceBusMessage, ServiceBusSubQueue
    q, replayed, discarded = known(consumer), 0, 0
    async with (events.bus().get_queue_receiver(q, sub_queue=ServiceBusSubQueue.DEAD_LETTER) as r,
                events.bus().get_queue_sender(q) as out):
        while msgs := await r.receive_messages(50, max_wait_time=3):
            for m in msgs:
                raw = b"".join(m.body)
                try:
                    e = events.parse_envelope(raw)
                    await out.send_messages(ServiceBusMessage(raw, message_id=e["event_id"],
                                                              correlation_id=e.get("correlation_id"),
                                                              application_properties={"event_type": e["event_type"]}))
                    replayed += 1
                except events.PoisonMessage:
                    discarded += 1
                    log("event.discarded", subscription=consumer, event_id=str(m.message_id), audit=True)
                await r.complete_message(m)
    log("event.dlq_replayed", subscription=consumer, count=replayed, audit=True)
    return {"replayed": replayed, "discarded": discarded}


class Drill(BaseModel):
    topic: str = Field(max_length=40)
    kind: str = Field("missing_fields", pattern="^(missing_fields|not_json)$")


@router.post("/drill/malformed-event", status_code=202)
async def malformed(req: Drill, user: User = Depends(OPS)):
    """Incident drill 5: put one malformed event on a topic."""
    from azure.servicebus import ServiceBusMessage
    if req.topic not in TOPOLOGY:
        raise AppError("NOT_FOUND", "unknown topic")
    etype = next(t for t, v in CATALOGUE.items() if v[0] == req.topic)
    body = "{not json" if req.kind == "not_json" else json.dumps({"event_id": "drill", "event_type": etype, "data": {}})
    async with events.bus().get_topic_sender(req.topic) as s:
        await s.send_messages(ServiceBusMessage(body, message_id="drill-malformed",
                                                application_properties={"event_type": etype}))
    log("drill.malformed_event", topic=req.topic, audit=True)
    return {"published": True, "topic": req.topic}
