"""pytest plugin shared by all services: fresh migrated database, signed tokens, outbox inspection, event delivery.

Run from a service directory:  pytest -p common.testing      (scripts/test.py does this for every service)
"""
import asyncio
import json
import os
import pathlib
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

SVC = pathlib.Path.cwd().name
PG = os.environ.get("TEST_PG", "postgresql://postgres:postgres@localhost:55432")
os.environ.update(DATABASE_URL=f"{PG}/test_{SVC}", SEED_DATA="true", MOCK_FAILURE_RATE="0", SERVICE_AUTH_KEY="test-key",
                  SERVICE_CLIENT_SECRET="x", ALERT_WEBHOOK_KEY="hook-key", DB_POOL_SIZE="10", DB_MAX_OVERFLOW="15",
                  DOCUMENT_DIR=str(pathlib.Path(os.environ.get("TEMP", "/tmp")) / "shp-test-docs"))
for k in ("SERVICEBUS_CONNECTION_STRING", "SERVICEBUS_NAMESPACE", "APPLICATIONINSIGHTS_CONNECTION_STRING"):
    os.environ.pop(k, None)
KEY = rsa.generate_private_key(65537, 2048)


def make_token(role: str, *, key=KEY, ttl: int = 600, kid: str = "test", **claims) -> dict:
    now = int(time.time())
    t = jwt.encode({"sub": claims.pop("sub", f"{role}-test"), "role": role, "iat": now, "exp": now + ttl,
                    "iss": "smart-hospital-identity", "aud": "smart-hospital", **claims}, key, "RS256", {"kid": kid})
    return {"authorization": f"Bearer {t}"}


@pytest.fixture(scope="session")
def token():
    return make_token


@pytest.fixture(scope="session")
def as_():
    """as_('doctor') -> headers; the usual claims are filled in."""
    claims = {"patient": {"patient_id": "P-0001"}, "doctor": {"doctor_id": "D-04"}}
    return lambda role, **kw: make_token(role, **{**claims.get(role, {}), **kw})


async def _recreate() -> None:
    import asyncpg
    c = await asyncpg.connect(f"{PG}/postgres")
    await c.execute(f'DROP DATABASE IF EXISTS "test_{SVC}" WITH (FORCE)')
    await c.execute(f'CREATE DATABASE "test_{SVC}"')
    await c.close()


@pytest.fixture(scope="session")
async def app():
    if pathlib.Path("migrations").is_dir():
        await _recreate()
        import sys
        p = await asyncio.create_subprocess_exec(sys.executable, "-m", "common.migrate", env=os.environ.copy(),
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await p.communicate()
        assert p.returncode == 0, out.decode()[-1500:]
    from app.main import app as application
    from common import auth
    auth.key_store.keys["test"] = KEY.public_key()
    started, stop = asyncio.Event(), asyncio.Event()

    async def lifespan() -> None:  # entered and left in one task, as anyio requires
        async with application.router.lifespan_context(application):
            started.set()
            await stop.wait()

    task = asyncio.create_task(lifespan())
    done, _ = await asyncio.wait([task, waiter := asyncio.create_task(started.wait())],
                                 return_when=asyncio.FIRST_COMPLETED)
    waiter.cancel()
    if task in done:
        task.result()
    yield application
    stop.set()
    await task


@pytest.fixture(scope="session")
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app, raise_app_exceptions=False),
                                 base_url="http://test") as c:
        yield c


@pytest.fixture
def outbox(app):
    """Events of one type written so far (full envelopes), oldest first."""
    from sqlalchemy import select

    from common import db

    async def get(event_type: str) -> list[dict]:
        async with db.session() as s:
            return list(await s.scalars(select(db.Outbox.payload).where(db.Outbox.event_type == event_type)
                                        .order_by(db.Outbox.seq)))
    return get


@pytest.fixture
def deliver(app):
    """Deliver an event to this service the way the consumer loop would; returns the disposition."""
    import app.main as m  # noqa: F401
    from common import events

    async def go(event_type: str, event: dict | None = None, delivery_count: int = 1, **data) -> str:
        handlers = app.state.handlers
        e = event or events.build_envelope(event_type, data)
        # a new task, so the consumer's context variables do not leak into the test
        return (await asyncio.create_task(events.process_message(handlers, json.dumps(e), delivery_count)))[0]
    return go


@pytest.fixture
def mock_call(monkeypatch):
    """Replace calls to other services: mock_call({('lab', '/v1/lab/orders/O-1'): {...}})."""
    def install(replies: dict):
        async def fake(service, method, path, **kw):
            from common.errors import AppError
            r = replies.get((service, path), replies.get(service))
            if r is None:
                raise AppError("NOT_FOUND", f"{service}{path}")
            if isinstance(r, Exception):
                raise r
            return r(path, kw) if callable(r) else r
        import app.main as m
        monkeypatch.setattr(m, "call", fake)
    return install
