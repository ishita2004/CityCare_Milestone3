"""Application factory: every service gets the same health checks, errors, telemetry, events and ops endpoints."""
import asyncio
import os
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException

from common import context, db, events
from common.auth import authenticate, key_store, require_role
from common.config import env, env_bool
from common.errors import AppError, error_body
from common.logging import error, log, setup_logging
from common.middleware import CorrelationIdMiddleware
from common.telemetry import setup_telemetry


def _respond(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse(error_body(code, message, context.correlation_id.get()), status)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(request: Request, e: AppError):
        if e.status >= 500:
            error("request.failed", e, error_code=e.code)
        return _respond(e.code, e.message, e.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, e: RequestValidationError):
        # field names and reasons only: the rejected value may be personal data
        detail = "; ".join(f"{'.'.join(str(p) for p in x['loc'][1:])}: {x['msg']}" for x in e.errors()[:5])
        return _respond("VALIDATION_ERROR", detail, 422)

    @app.exception_handler(HTTPException)
    async def _http(request: Request, e: HTTPException):
        return _respond("NOT_FOUND" if e.status_code == 404 else "VALIDATION_ERROR", str(e.detail), e.status_code)

    @app.exception_handler(IntegrityError)
    async def _integrity(request: Request, e: IntegrityError):
        return _respond("DB_CONFLICT", "the change conflicts with existing data", 409)

    async def _db(request: Request, e: Exception):
        error("request.failed", e, error_code="DB_ERROR")
        return _respond("DB_ERROR", "database unavailable, please retry", 503)

    for cls in (DBAPIError, PoolTimeout, SQLAlchemyError):
        app.add_exception_handler(cls, _db)

    @app.exception_handler(Exception)
    async def _any(request: Request, e: Exception):
        error("request.failed", e, error_code="INTERNAL_ERROR")
        return _respond("INTERNAL_ERROR", "unexpected error", 500)


def ops_router(handlers: dict) -> APIRouter:
    r = APIRouter(prefix="/v1/ops", tags=["operations"])
    ops = require_role("sre", "administrator")

    @r.get("/failed-work")
    async def list_failed(user=Depends(ops), s=Depends(db.get_session)):
        rows = await s.scalars(select(db.FailedWork).order_by(db.FailedWork.id.desc()).limit(100))
        return {"items": [db.row(x, "payload") for x in rows]}

    @r.post("/failed-work/{work_id}/redrive")
    async def redrive(work_id: int, user=Depends(ops), s=Depends(db.get_session)):
        w = await s.get(db.FailedWork, work_id)
        if not w or w.status != "open" or w.kind != "dead_letter":
            raise AppError("NOT_FOUND", "no open dead-letter work item with this id")
        import json
        verdict, reason = await asyncio.create_task(events.process_message(handlers, json.dumps(w.payload)))
        if verdict == "complete":
            w.status, w.resolved_at, w.note = "resolved", db.utcnow(), f"re-driven by {user.sub}"
            await s.commit()
        log("failed_work.redrive", result=verdict, reason=reason, audit=True)
        return {"result": verdict, "reason": reason}

    @r.post("/outbox/replay")
    async def replay(event_ids: list[str], user=Depends(ops), s=Depends(db.get_session)):
        """Send already-published events again (consumers are idempotent). Used after a broker loss."""
        rows = (await s.scalars(select(db.Outbox).where(db.Outbox.event_id.in_(event_ids[:500])))).all()
        for x in rows:
            x.status = "pending"
        await s.commit()
        return {"requeued": len(rows)}

    return r


def create_app(name: str, title: str, *, routers: list[APIRouter], handlers: dict | None = None, tools=None,
               background: list | None = None, seed=None, database: bool = True, ready_checks: list | None = None,
               span_name: str = "http.server") -> FastAPI:
    os.environ.setdefault("SERVICE_NAME", name)
    setup_logging(name, env("LOG_LEVEL", "INFO"))
    setup_telemetry(name)
    handlers = handlers or {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            if tools:
                tools.app = app
                await stack.enter_async_context(tools.mcp.session_manager.run())
            if seed and env_bool("SEED_DATA"):
                async with db.session() as s:
                    await seed(s)
                    await s.commit()
            jobs = list(background or [])
            if env_bool("WARM_UP_KEYS"):
                jobs.append(key_store.warm_up)
            if events.enabled() and database:
                jobs.append(events.relay_loop)
                if handlers:
                    jobs.append(lambda: events.consume_loop(f"inbox-{name}", handlers))
            tasks = [asyncio.create_task(j()) for j in jobs]
            log("service.started", count=len(tasks))
            yield
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if database:
                await db.engine().dispose()

    app = FastAPI(title=title, version="1.0.0", lifespan=lifespan, docs_url="/docs", redoc_url=None)
    add_error_handlers(app)

    @app.get("/health", tags=["health"])
    async def health():
        return {"status": "ok", "service": name}

    @app.get("/ready", tags=["health"])
    async def ready():
        if database:
            await asyncio.wait_for(db.check_database(), 5)
        for check in ready_checks or []:
            await check()
        return {"status": "ready", "service": name, "messaging": "on" if events.enabled() else "off"}

    for r in routers:
        app.include_router(r)
    if database:
        app.include_router(ops_router(handlers))
    if tools:
        app.router.routes.extend(tools.mcp.streamable_http_app().routes)

        @app.middleware("http")
        async def mcp_auth(request: Request, call_next):
            if request.url.path.rstrip("/") == "/mcp":
                request.state.route_template = "/mcp"
                try:
                    await authenticate(request)
                except AppError as e:
                    return _respond(e.code, e.message, e.status)
            return await call_next(request)

    app.state.handlers = handlers
    app.add_middleware(CorrelationIdMiddleware, span_name=span_name)
    return app
