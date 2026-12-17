"""JWT validation, role checks and patient-scope checks (defence in depth: every service runs these itself)."""
import asyncio
import time
from dataclasses import dataclass

import httpx
import jwt
from fastapi import Request

from common import context
from common.config import env, service_url
from common.errors import AppError
from common.logging import warn
from common.telemetry import auth_failures

SYSTEM = "system"  # service-to-service calls and event-triggered agent runs
ROLES = ("patient", "receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer",
         "administrator", "sre")


@dataclass(frozen=True)
class User:
    sub: str
    role: str
    patient_id: str | None = None
    doctor_id: str | None = None

    @property
    def is_patient(self) -> bool:
        return self.role == "patient"


class KeyStore:
    """Caches the identity service's public keys (JWKS)."""

    def __init__(self) -> None:
        self.keys: dict[str, object] = {}
        self.fetched = -60.0
        self.lock = asyncio.Lock()

    async def get(self, kid: str):
        if kid not in self.keys and time.monotonic() - self.fetched > 10:  # unknown kids cannot force a fetch storm
            async with self.lock:
                if kid not in self.keys:
                    url = env("JWT_PUBLIC_KEY_URL", service_url("identity") + "/.well-known/jwks.json")
                    doc = await self.fetch(url)
                    self.keys = {k["kid"]: jwt.PyJWK(k).key for k in doc["keys"]}
                    self.fetched = time.monotonic()
        if kid not in self.keys:
            raise AppError("AUTH_INVALID", "unknown signing key")
        return self.keys[kid]

    async def fetch(self, url: str) -> dict:
        """Short attempts: a replica that is just moving answers the next try, not the first one."""
        for attempt in range(4):
            try:
                async with httpx.AsyncClient(timeout=3) as c:
                    return (await c.get(url)).raise_for_status().json()
            except httpx.HTTPError as e:
                if attempt == 3:
                    raise AppError("DEP_UNAVAILABLE", "identity keys unavailable") from e
                await asyncio.sleep(0.3 * 2**attempt)
        raise AssertionError("unreachable")

    async def warm_up(self) -> None:
        """Load the keys when the service starts, so the first request does not depend on the identity service."""
        for _ in range(30):
            try:
                await self.get("")
            except AppError as e:
                if e.code == "AUTH_INVALID":  # the keys are loaded; the empty id is of course unknown
                    return
                await asyncio.sleep(4)


key_store = KeyStore()


async def decode_token(token: str) -> User:
    try:
        key = await key_store.get(jwt.get_unverified_header(token).get("kid", ""))
        c = jwt.decode(token, key, algorithms=["RS256"], audience=env("JWT_AUDIENCE", "smart-hospital"),
                       issuer=env("JWT_ISSUER", "smart-hospital-identity"), options={"require": ["exp", "sub", "iat"]})
    except jwt.ExpiredSignatureError as e:
        raise AppError("AUTH_INVALID", "token expired") from e
    except jwt.PyJWTError as e:
        raise AppError("AUTH_INVALID", "invalid token") from e
    return User(c["sub"], c["role"], c.get("patient_id"), c.get("doctor_id"))


def _service() -> str:
    return env("SERVICE_NAME", "unknown")


async def authenticate(request: Request) -> User:
    header = request.headers.get("authorization", "")
    try:
        if not header.lower().startswith("bearer "):
            raise AppError("AUTH_INVALID", "bearer token required")
        user = await decode_token(header[7:])
    except AppError as e:
        if e.code == "AUTH_INVALID":
            auth_failures.add(1, {"reason": "invalid_token", "service": _service()})
            warn("auth.failed", reason=e.message, audit=True, source=context.client_ip.get(), status=401)
        raise
    context.user_role.set(user.role)
    context.authorization.set(header)
    request.state.user_role = user.role
    return user


def deny(user: User, reason: str, operation: str | None = None) -> AppError:
    auth_failures.add(1, {"reason": "forbidden", "service": _service()})
    warn("access.denied", audit=True, reason=reason, operation=operation, subject=user.sub, status=403,
         source=context.client_ip.get())
    return AppError("AUTH_FORBIDDEN", "you do not have permission for this action")


def require_role(*roles: str):
    """Deny by default: only the listed roles pass."""

    async def dep(request: Request) -> User:
        user = await authenticate(request)
        if user.role not in roles:
            route = request.scope.get("route")
            raise deny(user, "role", f"{request.method} {getattr(route, 'path', '-')}")
        return user

    return dep


def ensure_patient_scope(user: User, patient_id: str | None) -> None:
    """A patient may only touch their own records."""
    if user.is_patient and user.patient_id != patient_id:
        raise deny(user, "patient_scope")
