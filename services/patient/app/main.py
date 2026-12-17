"""Patient service: registration, demographics, consent, search."""
import base64
import datetime as dt
import hashlib

from cryptography.fernet import Fernet
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Date, Index, String, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, ensure_patient_scope, require_role
from common.config import env
from common.errors import AppError
from common.events import emit
from common.mcp import ToolServer
from common.seed import is_empty, load
from common.service import create_app


class Patient(db.Base):
    __tablename__ = "patients"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    gender: Mapped[str] = mapped_column(String(16))
    dob: Mapped[dt.date] = mapped_column(Date)
    phone: Mapped[str] = mapped_column(String(24))
    email: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(String(240))
    insurance_id_enc: Mapped[str | None] = mapped_column(String(400))  # field-level encryption
    language: Mapped[str] = mapped_column(String(8), default="en")
    reminder_channel: Mapped[str] = mapped_column(String(8), default="sms")
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("uq_patient_identity", func.lower(name), dob, phone, unique=True),)


class Consent(db.Base):
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    granted: Mapped[bool]
    recorded_by: Mapped[str] = mapped_column(String(80))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(env("FIELD_ENCRYPTION_KEY", "local-dev").encode()).digest()))


class Consents(BaseModel):
    treatment: bool = True
    communication: bool = True
    ai_assistance: bool = False


class PatientIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    gender: str = Field(pattern="^(female|male|other|undisclosed)$")
    dob: dt.date
    phone: str = Field(pattern=r"^[+0-9-]{7,24}$")
    email: str | None = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+$")
    address: str | None = Field(None, max_length=240)
    insurance_id: str | None = Field(None, max_length=40)
    language: str = Field("en", max_length=8)
    reminder_channel: str = Field("sms", pattern="^(sms|email)$")
    consent: Consents = Consents()


class ContactUpdate(BaseModel):
    phone: str | None = Field(None, pattern=r"^[+0-9-]{7,24}$")
    email: str | None = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+$")
    address: str | None = Field(None, max_length=240)
    language: str | None = Field(None, max_length=8)
    reminder_channel: str | None = Field(None, pattern="^(sms|email)$")


MINIMAL = {"lab_technician", "pharmacist", "billing_officer"}


def view(p: Patient, user: User) -> dict:
    """Minimum necessary: some roles only need to confirm who the patient is."""
    if user.role in MINIMAL:
        return {"id": p.id, "name": p.name, "dob": p.dob, "gender": p.gender, "has_insurance": bool(p.insurance_id_enc)}
    d = db.row(p, "insurance_id_enc", "created_at")
    plain = _fernet().decrypt(p.insurance_id_enc.encode()).decode() if p.insurance_id_enc else None
    d["insurance_id"] = plain if user.is_patient or user.role == "receptionist" else (f"****{plain[-4:]}" if plain else None)
    return d


router = APIRouter(prefix="/v1", tags=["patients"])
READERS = ("patient", "receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer",
           "administrator", SYSTEM)


@router.post("/patients", status_code=201)
async def register(req: PatientIn, user: User = Depends(require_role("receptionist")), s=Depends(db.get_session)):
    if req.dob > dt.date.today():
        raise AppError("VALIDATION_ERROR", "dob: must not be in the future")
    if not req.consent.treatment:
        raise AppError("VALIDATION_ERROR", "consent.treatment: consent to treatment is required to register")
    dup = await s.scalar(select(Patient.id).where(func.lower(Patient.name) == req.name.lower(), Patient.dob == req.dob,
                                                  Patient.phone == req.phone))
    if dup:
        raise AppError("DB_CONFLICT", f"a patient with this name, date of birth and phone already exists: {dup}")
    p = Patient(id=db.new_id("P"), **req.model_dump(exclude={"consent", "insurance_id"}),
                insurance_id_enc=_fernet().encrypt(req.insurance_id.encode()).decode() if req.insurance_id else None)
    s.add(p)
    s.add_all([Consent(patient_id=p.id, kind=k, granted=v, recorded_by=user.sub)
               for k, v in req.consent.model_dump().items()])
    audit(s, user, "create", "patient", p.id, p.id, "registration")
    emit(s, "PatientRegistered", patient_id=p.id)
    await s.commit()
    return view(p, user)


@router.get("/patients")
async def search(q: str = Query("", max_length=60), limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                 user: User = Depends(require_role("receptionist", "doctor", "nurse", "billing_officer",
                                                   "administrator")), s=Depends(db.get_session)):
    stmt = select(Patient).order_by(Patient.id).limit(limit).offset(offset)
    if q:
        stmt = stmt.where(or_(Patient.name.icontains(q, autoescape=True), Patient.id == q.upper(),
                              Patient.phone.endswith(q, autoescape=True)))
    rows = (await s.scalars(stmt)).all()
    audit(s, user, "search", "patient", "-", purpose="lookup")
    await s.commit()
    return {"items": [{"id": p.id, "name": p.name, "dob": p.dob, "gender": p.gender} for p in rows],
            "limit": limit, "offset": offset}


async def _get(s, pid: str) -> Patient:
    p = await s.get(Patient, pid)
    if not p:
        raise AppError("NOT_FOUND", "patient not found")
    return p


@router.get("/patients/{patient_id}")
async def get_patient(patient_id: str, user: User = Depends(require_role(*READERS)), s=Depends(db.get_session)):
    ensure_patient_scope(user, patient_id)
    p = await _get(s, patient_id)
    audit(s, user, "read", "patient", patient_id, patient_id)
    await s.commit()
    return view(p, user)


@router.get("/patients/{patient_id}/contact")
async def contact(patient_id: str, user: User = Depends(require_role("patient", "receptionist", SYSTEM)),
                  s=Depends(db.get_session)):
    """Preferred channel and consent: what the notification service needs and nothing more."""
    ensure_patient_scope(user, patient_id)
    p = await _get(s, patient_id)
    ok = await s.scalar(select(Consent.granted).where(Consent.patient_id == patient_id, Consent.kind == "communication")
                        .order_by(Consent.id.desc()).limit(1))
    audit(s, user, "read", "contact", patient_id, patient_id, "notification")
    await s.commit()
    return {"patient_id": p.id, "channel": p.reminder_channel, "language": p.language, "consented": ok is not False,
            "address": p.phone if p.reminder_channel == "sms" else p.email}


@router.put("/patients/{patient_id}")
async def update(patient_id: str, req: ContactUpdate, user: User = Depends(require_role("patient", "receptionist")),
                 s=Depends(db.get_session)):
    ensure_patient_scope(user, patient_id)
    p = await _get(s, patient_id)
    for k, v in req.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(p, k, v)
    audit(s, user, "update", "patient", patient_id, patient_id, "contact-details")
    await s.commit()
    return view(p, user)


@router.get("/patients/{patient_id}/consents")
async def consents(patient_id: str, user: User = Depends(require_role("patient", "receptionist", "doctor", SYSTEM)),
                   s=Depends(db.get_session)):
    ensure_patient_scope(user, patient_id)
    rows = await s.scalars(select(Consent).where(Consent.patient_id == patient_id).order_by(Consent.id))
    return {"items": {c.kind: c.granted for c in rows}}


@router.put("/patients/{patient_id}/consents")
async def set_consents(patient_id: str, req: Consents, user: User = Depends(require_role("patient", "receptionist")),
                       s=Depends(db.get_session)):
    ensure_patient_scope(user, patient_id)
    await _get(s, patient_id)
    s.add_all([Consent(patient_id=patient_id, kind=k, granted=v, recorded_by=user.sub)
               for k, v in req.model_dump().items()])
    audit(s, user, "update", "consent", patient_id, patient_id, "consent")
    await s.commit()
    return {"items": req.model_dump()}


@router.get("/patients/{patient_id}/audit")
async def access_history(patient_id: str, user: User = Depends(require_role("patient", "administrator")),
                         s=Depends(db.get_session)):
    """Who has looked at this record."""
    ensure_patient_scope(user, patient_id)
    rows = await s.scalars(select(db.AuditLog).where(db.AuditLog.patient_id == patient_id)
                           .order_by(db.AuditLog.id.desc()).limit(50))
    return {"items": [{"at": r.at, "role": r.role, "action": r.action, "resource": r.resource, "purpose": r.purpose}
                      for r in rows]}


tools = ToolServer("patient-mcp")


@tools.tool()
async def get_patient_contact(patient_id: str) -> dict:
    """Preferred reminder channel and language of a patient (masked; no phone number or address is returned)."""
    c = await tools.api("GET", f"/v1/patients/{patient_id}/contact")
    c.pop("address", None)
    return c


async def seed(s) -> None:
    if not await is_empty(s, Patient):
        return
    for p in load("patients"):
        ins = p.pop("insurance_id")
        p.pop("allergies")
        s.add(Patient(**{**p, "dob": dt.date.fromisoformat(p["dob"])},
                      insurance_id_enc=_fernet().encrypt(ins.encode()).decode() if ins else None))
        s.add_all([Consent(patient_id=p["id"], kind=k, granted=True, recorded_by="seed")
                   for k in ("treatment", "communication", "ai_assistance")])


app = create_app("patient-service", "Patient Service", routers=[router], tools=tools, seed=seed)
