"""Identity and Access service: sign-in, RS256 token issue, JWKS, roles, sign-in audit."""
import asyncio
import datetime as dt
import hashlib
import hmac
import json
import time
import uuid

import bcrypt
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import String, select
from sqlalchemy.orm import Mapped, mapped_column

from common import auth, context, db
from common.audit import audit
from common.auth import ROLES, SYSTEM, User, require_role
from common.config import env, env_int, service_url
from common.errors import AppError
from common.logging import log, warn
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import auth_failures

PERMISSIONS = {
    "patient": "own record, own appointments, own released reports and bills, concierge chat",
    "receptionist": "register patients, manage appointments and check-in, view beds",
    "doctor": "read patients, write and approve EMR, order tests, prescribe, release explanations",
    "nurse": "vitals, triage, appointments, beds and admissions",
    "lab_technician": "lab orders and results",
    "pharmacist": "prescriptions, verification, dispensing, stock",
    "billing_officer": "charges, invoices, payments, claims",
    "administrator": "doctors, departments, beds, operations brief, aggregates",
    "sre": "telemetry and platform operations, no patient content",
}


class UserRow(db.Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(32))
    patient_id: Mapped[str | None] = mapped_column(String(32))
    doctor_id: Mapped[str | None] = mapped_column(String(32))
    active: Mapped[bool] = mapped_column(default=True)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[dt.datetime | None]


def _load_key():
    pem = env("JWT_PRIVATE_KEY", "-")
    if pem == "-":  # local development and tests: a fresh key per process
        return rsa.generate_private_key(65537, 2048)
    return serialization.load_pem_private_key(pem.replace("\\n", "\n").encode(), None)


KEY = _load_key()
_PUB = KEY.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
KID = hashlib.sha256(_PUB).hexdigest()[:16]
JWK = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": KID, "use": "sig", "alg": "RS256"}
auth.key_store.keys[KID] = KEY.public_key()


def issue(sub: str, role: str, ttl_s: int, **claims) -> str:
    now = int(time.time())
    return jwt.encode({"sub": sub, "role": role, "iat": now, "exp": now + ttl_s, "jti": uuid.uuid4().hex,
                       "iss": env("JWT_ISSUER", "smart-hospital-identity"), "aud": env("JWT_AUDIENCE", "smart-hospital"),
                       **{k: v for k, v in claims.items() if v}}, KEY, algorithm="RS256", headers={"kid": KID})


router = APIRouter()


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


class ServiceLogin(BaseModel):
    client_id: str = Field(max_length=64)
    client_secret: str = Field(max_length=128)


_DUMMY = bcrypt.hashpw(b"x", bcrypt.gensalt(10))


@router.post("/v1/auth/login", tags=["auth"])
async def login(req: Login, s=Depends(db.get_session)):
    u = await s.get(UserRow, req.username, with_for_update=True)
    locked = bool(u and u.locked_until and u.locked_until > db.utcnow())
    # always run one hash so timing does not reveal whether the user exists
    ok = await asyncio.to_thread(bcrypt.checkpw, req.password.encode()[:72],
                                 u.password_hash.encode() if u else _DUMMY)
    if not (u and ok and u.active) or locked:
        if u and not locked:
            u.failed_logins += 1
            if u.failed_logins >= 10:
                u.locked_until, u.failed_logins = db.utcnow() + dt.timedelta(minutes=5), 0
        audit(s, User(req.username if u else "unknown-user", u.role if u else "-"), "login_failed", "session", "-",
              purpose="sign-in")
        await s.commit()
        auth_failures.add(1, {"reason": "locked" if locked else "bad_credentials", "service": "identity-service"})
        warn("auth.login_failed", audit=True, status=401, source=context.client_ip.get())
        raise AppError("AUTH_INVALID", "invalid username or password")
    u.failed_logins = 0
    ttl = env_int("TOKEN_TTL_S", 3600)
    audit(s, User(u.username, u.role), "login", "session", "-", purpose="sign-in")
    await s.commit()
    log("auth.login", user_role=u.role, status=200)
    return {"access_token": issue(u.username, u.role, ttl, patient_id=u.patient_id, doctor_id=u.doctor_id),
            "token_type": "bearer", "expires_in": ttl, "role": u.role, "username": u.username,
            "patient_id": u.patient_id, "doctor_id": u.doctor_id}


@router.post("/v1/auth/service-token", tags=["auth"])
async def service_token(req: ServiceLogin):
    """Client credentials for services. Each secret is derived from one master key, so a leak affects one caller."""
    expected = hmac.new(env("SERVICE_AUTH_KEY").encode(), req.client_id.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, req.client_secret):
        auth_failures.add(1, {"reason": "bad_client", "service": "identity-service"})
        warn("auth.client_failed", audit=True, status=401)
        raise AppError("AUTH_INVALID", "invalid client")
    return {"access_token": issue(f"svc:{req.client_id}", SYSTEM, 900), "token_type": "bearer", "expires_in": 900}


@router.get("/v1/auth/me", tags=["auth"])
async def me(user: User = Depends(require_role(*ROLES))):
    return {"username": user.sub, "role": user.role, "patient_id": user.patient_id, "doctor_id": user.doctor_id,
            "permissions": PERMISSIONS[user.role]}


@router.get("/v1/roles", tags=["auth"])
async def roles(user: User = Depends(require_role("administrator", "sre"))):
    return {"items": [{"role": r, "permissions": p} for r, p in PERMISSIONS.items()]}


@router.get("/v1/audit/sign-ins", tags=["audit"])
async def sign_ins(user: User = Depends(require_role("sre", "administrator")), s=Depends(db.get_session)):
    rows = await s.scalars(select(db.AuditLog).order_by(db.AuditLog.id.desc()).limit(100))
    return {"items": [db.row(x, "patient_id") for x in rows]}


@router.get("/.well-known/openid-configuration", tags=["auth"])
async def metadata():
    """Lets a managed gateway (infra/bicep/apim.bicep) find the signing keys."""
    return {"issuer": env("JWT_ISSUER", "smart-hospital-identity"), "id_token_signing_alg_values_supported": ["RS256"],
            "jwks_uri": service_url("identity") + "/.well-known/jwks.json"}


@router.get("/.well-known/jwks.json", tags=["auth"])
async def jwks():
    return {"keys": [JWK]}


async def seed(s) -> None:
    if not await is_empty(s, UserRow):
        return
    # one hash for all synthetic accounts: they share the demo password and contain no real data
    h = bcrypt.hashpw(env("SEED_PASSWORD", "SmartHosp#2026").encode(), bcrypt.gensalt(10)).decode()
    s.add_all([UserRow(password_hash=h, **u) for u in load("users")])


app = create_app("identity-service", "Identity and Access Service", routers=[router], seed=seed)
