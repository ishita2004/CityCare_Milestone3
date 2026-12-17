"""Structured JSON logs (section 7.4).

Only an allow-list of fields can be logged, so a name, phone number or note text cannot slip in through a keyword
argument. Exception *messages* are never logged (drivers put row values in them); the type and code locations are.
"""
import json
import logging
import sys
import traceback
from datetime import UTC, datetime

from opentelemetry import trace

from common import context

ALLOWED = {
    "patient_ref", "user_role", "operation", "duration_ms", "status", "error_code", "audit", "event_type", "event_id",
    "delivery_count", "agent", "intent", "tool", "rule", "result", "resource", "resource_id", "action", "purpose",
    "outcome", "attempt", "dependency", "count", "department", "channel", "reason", "topic", "subscription",
    "approval_id", "tokens_in", "tokens_out", "deployment", "alert", "severity", "source", "wait_ms", "subject",
    "after_hours", "hits", "state",
}
_service = "unknown"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span().get_span_context()
        doc = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": _service,
            "event": record.getMessage(),
            "trace_id": format(span.trace_id, "032x") if span.is_valid else "-",
            "correlation_id": context.correlation_id.get(),
        }
        doc.update(getattr(record, "fields", {}))
        if record.exc_info and record.exc_info[0]:
            frames = traceback.extract_tb(record.exc_info[2])[-6:]
            doc["exception"] = {
                "type": record.exc_info[0].__name__,
                "stack": [f"{f.filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in frames],
            }
        return json.dumps(doc, default=str)


class DropForeign(logging.Filter):
    """Third-party records are kept from WARNING up and reduced to the logger name (their text may hold values)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith("smarthospital"):
            return True
        if record.levelno < logging.WARNING:
            return False
        record.msg, record.args = f"lib.{record.name}", ()
        return True


logger = logging.getLogger("smarthospital")


def setup_logging(service: str, level: str = "INFO") -> None:
    global _service
    _service = service
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(DropForeign())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.WARNING)
    logger.setLevel(level)


def log(event: str, level: int = logging.INFO, exc: BaseException | None = None, **fields) -> None:
    bad = set(fields) - ALLOWED
    if bad:
        raise ValueError(f"log fields not on the privacy allow-list: {sorted(bad)}")
    fields = {k: v for k, v in fields.items() if v is not None}
    fields.setdefault("user_role", context.user_role.get())
    # "extra" keys become Application Insights custom dimensions; the JSON line goes to stdout.
    extra = {"fields": fields, "correlation_id": context.correlation_id.get(), "service_name": _service,
             **{k: (v if isinstance(v, (int, float, bool)) else str(v)) for k, v in fields.items()}}
    logger.log(level, event, extra=extra, exc_info=(type(exc), exc, exc.__traceback__) if exc else None)


def warn(event: str, **fields) -> None:
    log(event, logging.WARNING, **fields)


def error(event: str, exc: BaseException | None = None, **fields) -> None:
    log(event, logging.ERROR, exc=exc, **fields)
