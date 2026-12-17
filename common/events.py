"""Outbox relay and idempotent consumers on Azure Service Bus topics (section 4.3).

The same azure-servicebus SDK code runs against a managed namespace (SERVICEBUS_NAMESPACE + managed identity) or the
Service Bus emulator (SERVICEBUS_CONNECTION_STRING).
"""
import asyncio
import datetime as dt
import json
import os
import random
import uuid
from collections.abc import Awaitable, Callable
from functools import lru_cache

from opentelemetry.trace import SpanKind
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from common import context, db
from common.catalogue import CATALOGUE, FORBIDDEN_FIELDS
from common.config import env, env_float
from common.errors import AppError
from common.logging import error, log, warn
from common.pseudo import patient_ref
from common.telemetry import (
    context_from,
    current_traceparent,
    events_consumed,
    events_dead_lettered,
    events_latency_ms,
    events_published,
    outbox_backlog,
    span,
)

MAX_DELIVERY = 5
Handler = Callable[[AsyncSession, dict], Awaitable[None]]


class PoisonMessage(Exception):
    """The message can never succeed: dead-letter at once."""


def enabled() -> bool:
    return bool(os.environ.get("SERVICEBUS_CONNECTION_STRING") or os.environ.get("SERVICEBUS_NAMESPACE"))


@lru_cache
def bus():
    from azure.servicebus.aio import ServiceBusClient
    if cs := os.environ.get("SERVICEBUS_CONNECTION_STRING"):
        return ServiceBusClient.from_connection_string(cs)
    from azure.identity.aio import DefaultAzureCredential
    return ServiceBusClient(env("SERVICEBUS_NAMESPACE"), DefaultAzureCredential())


# ---------------------------------------------------------------- producing
def build_envelope(event_type: str, data: dict, patient_id: str | None = None) -> dict:
    topic_producer_fields = CATALOGUE[event_type]
    missing = [f for f in topic_producer_fields[2] if f not in data]
    leaked = FORBIDDEN_FIELDS & set(data)
    if missing or leaked:
        raise ValueError(f"{event_type}: missing {missing}, forbidden {sorted(leaked)}")
    return {
        "event_id": str(uuid.uuid4()), "event_type": event_type, "event_version": 1,
        "occurred_at": dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "producer": topic_producer_fields[1], "correlation_id": context.correlation_id.get(),
        "traceparent": current_traceparent(), "patient_ref": patient_ref(patient_id or data.get("patient_id")),
        "data": json.loads(json.dumps(data, default=str)),
    }


def emit(s: AsyncSession, event_type: str, **data) -> dict:
    """Write the event to the outbox in the caller's transaction."""
    e = build_envelope(event_type, data)
    s.add(db.Outbox(event_id=e["event_id"], topic=CATALOGUE[event_type][0], event_type=event_type, payload=e))
    return e


async def relay_once(send: Callable[[str, dict], Awaitable[None]]) -> int:
    """Publish up to 50 pending rows. SKIP LOCKED lets several replicas relay without sending twice."""
    async with db.session() as s, s.begin():
        rows = (await s.scalars(select(db.Outbox).where(db.Outbox.status == "pending").order_by(db.Outbox.seq)
                                .limit(50).with_for_update(skip_locked=True))).all()
        for r in rows:
            context.correlation_id.set(r.payload["correlation_id"])
            with span("event.publish", SpanKind.PRODUCER, context_from(r.payload["traceparent"]),
                      event_type=r.event_type, event_id=r.event_id, topic=r.topic):
                await send(r.topic, r.payload)
            r.status, r.sent_at = "sent", db.utcnow()
            events_published.add(1, {"event_type": r.event_type, "service": env("SERVICE_NAME", "unknown")})
        return len(rows)


async def relay_loop() -> None:
    """Relay for as long as the service lives. Senders are opened on demand and closed when idle, so a quiet producer
    holds no broker connection."""
    from azure.servicebus import ServiceBusMessage
    senders: dict = {}

    async def send(topic: str, e: dict) -> None:
        if topic not in senders:
            sender = bus().get_topic_sender(topic)
            await asyncio.wait_for(sender.__aenter__(), 15)
            senders[topic] = sender
        await asyncio.wait_for(senders[topic].send_messages(ServiceBusMessage(
            json.dumps(e), message_id=e["event_id"], correlation_id=e["correlation_id"],
            content_type="application/json", application_properties={"event_type": e["event_type"]})), 15)

    async def close_senders() -> None:
        for sender in senders.values():
            try:
                await sender.close()
            except Exception:  # noqa: BLE001 - the link is already broken; it is rebuilt on the next publish
                warn("event.sender_close_failed")
        senders.clear()

    failures, idle, ticks, svc = 0, 0, 0, env("SERVICE_NAME", "unknown")
    while True:
        n = 0
        try:
            n = await relay_once(send)
            failures = 0
        except asyncio.CancelledError:
            await close_senders()
            raise
        except Exception as e:  # noqa: BLE001 - rows stay pending and are retried
            failures += 1
            error("event.publish_failed", e, error_code="EVENT_PUBLISH_FAILED", attempt=failures)
            await close_senders()
            await asyncio.sleep(min(20, 0.5 * 2**failures) * (0.5 + random.random()))
        idle = 0 if n else idle + 1
        if idle == 6:
            await close_senders()
        ticks += 1
        if ticks % 40 == 1 or failures:
            await _report_backlog(svc)
        if not n:
            await asyncio.sleep(0.5)


async def _report_backlog(svc: str) -> None:
    try:
        async with db.session() as s:
            n = await s.scalar(select(func.count()).select_from(db.Outbox).where(db.Outbox.status == "pending"))
        outbox_backlog.set(n or 0, {"service": svc})
    except Exception as e:  # noqa: BLE001 - a gauge is not worth failing the relay for
        warn("outbox.backlog_unavailable", error_code=type(e).__name__)


# ---------------------------------------------------------------- consuming
def parse_envelope(raw: str | bytes) -> dict:
    try:
        e = json.loads(raw)
        _, _, fields = CATALOGUE[e["event_type"]]
        dt.datetime.fromisoformat(e["occurred_at"])
        if not (isinstance(e["event_id"], str) and e["event_id"] and isinstance(e["data"], dict)):
            raise ValueError("envelope")
        if e.get("event_version", 1) > 1:
            raise ValueError("unsupported version")
        if missing := [f for f in fields if f not in e["data"]]:
            raise ValueError(f"missing fields {missing}")
        return e
    except (ValueError, KeyError, TypeError) as ex:
        raise PoisonMessage(f"malformed event: {type(ex).__name__}") from ex


async def process_message(handlers: dict[str, Handler], raw: str | bytes, delivery_count: int = 1) -> tuple[str, str]:
    """Returns (disposition, reason) where disposition is complete, abandon or dead_letter.

    The idempotency row and the handler's writes share one transaction, so a redelivery can never apply twice.
    """
    svc = env("SERVICE_NAME", "unknown")
    try:
        e = parse_envelope(raw)
    except PoisonMessage as ex:
        events_dead_lettered.add(1, {"event_type": "malformed", "service": svc})
        with span("event.consume", SpanKind.CONSUMER, event_type="malformed", status="dead_letter"):
            error("event.dead_lettered", error_code="EVENT_DEAD_LETTER", reason=str(ex), event_type="malformed")
        return "dead_letter", str(ex)
    etype = e["event_type"]
    if etype not in handlers:
        return "complete", "not subscribed"
    context.correlation_id.set(e.get("correlation_id", "-"))
    context.user_role.set("system")
    context.authorization.set("")
    try:
        with span("event.consume", SpanKind.CONSUMER, context_from(e.get("traceparent")), event_type=etype,
                  event_id=e["event_id"], delivery_count=delivery_count):
            async with db.session() as s:
                fresh = await s.scalar(insert(db.ProcessedEvent).values(event_id=e["event_id"], event_type=etype)
                                       .on_conflict_do_nothing().returning(db.ProcessedEvent.event_id))
                if not fresh:
                    log("event.duplicate_ignored", event_type=etype, event_id=e["event_id"])
                    return "complete", "duplicate"
                await handlers[etype](s, e)
                await s.commit()
            latency = (dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(e["occurred_at"])).total_seconds() * 1000
            events_latency_ms.record(max(latency, 0), {"event_type": etype})
            events_consumed.add(1, {"event_type": etype, "service": svc})
            log("event.consumed", event_type=etype, event_id=e["event_id"], delivery_count=delivery_count,
                patient_ref=e.get("patient_ref"))
        return "complete", "processed"
    except Exception as ex:  # noqa: BLE001 - every failure must end in retry or dead-letter
        code = ex.code if isinstance(ex, AppError) else type(ex).__name__
        if isinstance(ex, PoisonMessage) or delivery_count >= MAX_DELIVERY:
            events_dead_lettered.add(1, {"event_type": etype, "service": svc})
            error("event.dead_lettered", ex, error_code="EVENT_DEAD_LETTER", event_type=etype, event_id=e["event_id"],
                  delivery_count=delivery_count, reason=code)
            await record_failed_work("dead_letter", e["event_id"], "EVENT_DEAD_LETTER", e)
            return "dead_letter", code
        error("event.retry", ex, error_code=code, event_type=etype, event_id=e["event_id"],
              delivery_count=delivery_count)
        return "abandon", code


async def record_failed_work(kind: str, reference: str, code: str, payload: dict) -> None:
    try:
        async with db.session() as s:
            s.add(db.FailedWork(kind=kind, reference=reference, error_code=code, payload=payload))
            await s.commit()
    except Exception as e:  # noqa: BLE001 - the database may be the thing that is down; the DLQ still has the message
        error("failed_work.not_saved", e, error_code="DB_ERROR")


async def consume_loop(inbox: str, handlers: dict[str, Handler]) -> None:
    """One inbox queue per consumer: every topic subscription of this service auto-forwards into it."""
    backoff_base = env_float("EVENT_RETRY_BASE_S", 1.0)
    failures = 0
    while True:
        try:
            async with bus().get_queue_receiver(inbox) as r:
                log("consumer.connected", subscription=inbox)
                while True:
                    for m in await r.receive_messages(max_message_count=5, max_wait_time=20):
                        failures = 0
                        # a child task per message keeps correlation ids from leaking between messages
                        verdict, reason = await asyncio.create_task(
                            process_message(handlers, b"".join(m.body), (m.delivery_count or 0) + 1))
                        if verdict == "complete":
                            await r.complete_message(m)
                        elif verdict == "dead_letter":
                            await r.dead_letter_message(m, reason=reason[:100], error_description="see trace")
                        else:
                            await asyncio.sleep(min(15, backoff_base * 2 ** (m.delivery_count or 0)))
                            await r.abandon_message(m)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - reconnect for as long as the service lives
            failures += 1
            error("consumer.disconnected", e, subscription=inbox, error_code="DEP_UNAVAILABLE", attempt=failures)
            await asyncio.sleep(min(20, 2**failures) * (0.5 + random.random()))
