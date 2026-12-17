"""Request-scoped context shared by logs, spans, outgoing calls and events."""
from contextvars import ContextVar

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")
user_role: ContextVar[str] = ContextVar("user_role", default="-")
authorization: ContextVar[str] = ContextVar("authorization", default="")
client_ip: ContextVar[str] = ContextVar("client_ip", default="-")
