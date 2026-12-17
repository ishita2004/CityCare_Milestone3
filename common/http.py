"""Outbound HTTP: timeout, retry with backoff for idempotent calls, circuit breaker, context propagation."""
import asyncio
import random
import time

import httpx

from common import context
from common.config import env, env_float, service_url
from common.errors import TAXONOMY, AppError
from common.logging import warn
from common.telemetry import circuit_events, current_traceparent

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(env_float("HTTP_TIMEOUT_S", 5), connect=3),
                                    limits=httpx.Limits(max_connections=100, max_keepalive_connections=30))
    return _client


class Breaker:
    """Opens after `threshold` consecutive failures; lets one probe through after `cooldown` seconds."""

    def __init__(self, name: str, threshold: int = 5, cooldown: float = 15) -> None:
        self.name, self.threshold, self.cooldown = name, threshold, cooldown
        self.failures, self.opened_at = 0, 0.0

    def check(self) -> None:
        if self.failures >= self.threshold:
            if time.monotonic() - self.opened_at < self.cooldown:
                raise AppError("DEP_UNAVAILABLE", f"{self.name} circuit open")
            self.opened_at = time.monotonic()  # half-open: this caller probes, the others keep failing fast

    def record(self, ok: bool) -> None:
        if ok:
            if self.failures >= self.threshold:
                circuit_events.add(1, {"dependency": self.name, "state": "closed"})
            self.failures = 0
            return
        self.failures += 1
        if self.failures == self.threshold:
            self.opened_at = time.monotonic()
            circuit_events.add(1, {"dependency": self.name, "state": "open"})
            warn("circuit.open", dependency=self.name)


breakers: dict[str, Breaker] = {}
_token: dict = {"value": "", "exp": 0.0}


async def service_token() -> str:
    """Client-credentials token for calls that no user initiated (event consumers, schedulers)."""
    if time.time() > _token["exp"] - 60:
        try:
            r = await client().post(service_url("identity") + "/v1/auth/service-token", json={
                "client_id": env("SERVICE_NAME"), "client_secret": env("SERVICE_CLIENT_SECRET")})
        except httpx.HTTPError as e:
            raise AppError("DEP_UNAVAILABLE", "identity unreachable") from e
        if r.status_code != 200:
            raise AppError("DEP_UNAVAILABLE", "service token refused")
        _token.update(value=r.json()["access_token"], exp=time.time() + r.json()["expires_in"])
    return "Bearer " + _token["value"]


async def call(service: str, method: str, path: str, *, as_system: bool = False, auth: str | None = None,
               retries: int | None = None, timeout: float | None = None, headers: dict | None = None, **kw):  # noqa: ASYNC109
    """Call another service; returns parsed JSON. 4xx are raised as typed errors and never retried."""
    brk = breakers.setdefault(service, Breaker(service))
    attempts = 1 + (retries if retries is not None else (2 if method == "GET" else 0))
    last = AppError("DEP_UNAVAILABLE", service)
    for attempt in range(attempts):
        brk.check()
        user_auth = auth or context.authorization.get()
        h = {"authorization": await service_token() if as_system or not user_auth else user_auth,
             "x-correlation-id": context.correlation_id.get(), **(headers or {})}
        if tp := current_traceparent():
            h["traceparent"] = tp
        try:
            r = await client().request(method, service_url(service) + path, headers=h,
                                       **({"timeout": timeout} if timeout else {}), **kw)
            if r.status_code < 500:
                brk.record(True)
                if r.status_code >= 400:
                    raise _typed(service, r)
                return r.json() if r.content else None
            last = AppError("DEP_UNAVAILABLE", f"{service} returned {r.status_code}")
        except httpx.TimeoutException:
            last = AppError("DEP_TIMEOUT", f"{service} timed out")
        except httpx.HTTPError:
            last = AppError("DEP_UNAVAILABLE", f"{service} unreachable")
        brk.record(False)
        warn("dependency.failed", dependency=service, error_code=last.code, attempt=attempt + 1)
        if attempt + 1 < attempts:
            await asyncio.sleep(0.2 * 2**attempt + random.random() * 0.1)
    raise last


def _typed(service: str, r: httpx.Response) -> AppError:
    try:
        err = r.json()["error"]
        if err["code"] in TAXONOMY:
            return AppError(err["code"], err["message"])
    except (ValueError, KeyError, TypeError):
        pass
    return AppError("NOT_FOUND" if r.status_code == 404 else "VALIDATION_ERROR", f"{service} returned {r.status_code}")
