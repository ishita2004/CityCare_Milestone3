import datetime as dt

from sqlalchemy import DateTime, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from common.db import Base, utcnow

TS = DateTime(timezone=True)


class Approval(Base):
    """A draft that waits for a person. Nothing takes effect before `status` is approved."""
    __tablename__ = "approval"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    thread: Mapped[str] = mapped_column(String(120))
    agent: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    role: Mapped[str] = mapped_column(String(24))
    reference: Mapped[str] = mapped_column(String(40))
    patient_id: Mapped[str | None] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|deciding|approved|rejected|expired
    escalated: Mapped[bool] = mapped_column(default=False)
    reason: Mapped[str | None] = mapped_column(String(300))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=utcnow)
    decided_at: Mapped[dt.datetime | None] = mapped_column(TS)


class AgentJob(Base):
    """Agent work started by an event. The consumer only writes this row, so a slow model never blocks the queue."""
    __tablename__ = "agent_job"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # event id: one job per event
    agent: Mapped[str] = mapped_column(String(32))
    task: Mapped[str] = mapped_column(String(32))
    input: Mapped[dict] = mapped_column(JSONB)
    chain: Mapped[str] = mapped_column(String(16), default="")
    priority: Mapped[int] = mapped_column(default=5)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|done|failed
    attempts: Mapped[int] = mapped_column(default=0)
    run_at: Mapped[dt.datetime] = mapped_column(TS, default=utcnow)
    correlation_id: Mapped[str] = mapped_column(String(64), default="-")
    traceparent: Mapped[str | None] = mapped_column(String(64))
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(TS, default=utcnow)
    __table_args__ = (Index("ix_agent_job_due", "priority", "run_at", postgresql_where=text("status = 'queued'")),)


class Preference(Base):
    """Non-clinical preferences, stored only with the person's agreement."""
    __tablename__ = "preference"
    sub: Mapped[str] = mapped_column(String(64), primary_key=True)
    language: Mapped[str] = mapped_column(String(2), default="en")
    updated_at: Mapped[dt.datetime] = mapped_column(TS, default=utcnow, onupdate=utcnow)
