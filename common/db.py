"""Async SQLAlchemy engine plus the tables every service owns: outbox, processed events, audit log, failed work."""
import datetime as dt
import secrets

from sqlalchemy import BigInteger, DateTime, Identity, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from common.config import env, env_int


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSONB, list: JSONB, dt.datetime: DateTime(timezone=True)}


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(5).upper()}"


class Outbox(Base):
    __tablename__ = "outbox"
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    topic: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict]
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[dt.datetime | None]
    __table_args__ = (Index("ix_outbox_pending", "seq", postgresql_where=text("status = 'pending'")),)


class ProcessedEvent(Base):
    __tablename__ = "processed_events"
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64))
    processed_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class AuditLog(Base):
    """Append-only: a database trigger rejects UPDATE and DELETE (see common/migrate.py)."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now(), index=True)
    subject: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(16))
    resource: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str | None] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(64))
    source_ip: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[str] = mapped_column(String(64))


class FailedWork(Base):
    """Failures that need follow-up; re-driven through POST /v1/ops/failed-work/{id}/redrive."""
    __tablename__ = "failed_work"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(80))
    error_code: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict]
    status: Mapped[str] = mapped_column(String(16), default="open")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[dt.datetime | None]


_engine = None
_maker: async_sessionmaker[AsyncSession] | None = None


def engine():
    global _engine, _maker
    if _engine is None:
        _engine = create_async_engine(
            env("DATABASE_URL").replace("postgresql://", "postgresql+asyncpg://", 1),
            pool_size=env_int("DB_POOL_SIZE", 2), max_overflow=env_int("DB_MAX_OVERFLOW", 1), pool_timeout=10,
            pool_pre_ping=True, pool_recycle=1200, hide_parameters=True, connect_args={"command_timeout": 15})
        _maker = async_sessionmaker(_engine, expire_on_commit=False)
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        SQLAlchemyInstrumentor().instrument(engine=_engine.sync_engine, skip_dep_check=True)
        if delay := env_int("DRILL_DB_DELAY_MS", 0):  # incident drill 2: every query gets slower inside the database
            from sqlalchemy import event

            @event.listens_for(_engine.sync_engine, "before_cursor_execute")
            def slow(conn, cursor, statement, parameters, context, executemany):
                if not statement.lower().startswith("select 1"):
                    cursor.execute(f"select pg_sleep({delay / 1000})")
    return _engine


def session() -> AsyncSession:
    engine()
    assert _maker
    return _maker()


async def get_session():
    """FastAPI dependency: the route commits; anything uncommitted is rolled back."""
    async with session() as s:
        yield s


async def check_database() -> None:
    async with engine().connect() as c:
        await c.execute(text("select 1"))


def row(obj, *exclude: str) -> dict:
    return {c.key: getattr(obj, c.key) for c in obj.__mapper__.column_attrs if c.key not in exclude}
