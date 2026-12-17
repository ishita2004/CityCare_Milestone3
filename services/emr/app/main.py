"""Clinical Records (EMR) service: encounters, vitals, notes, allergies, orders, prescriptions, summaries, triage."""
import datetime as dt

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Index, String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column

from common import db
from common.audit import audit
from common.auth import SYSTEM, User, ensure_patient_scope, require_role
from common.errors import AppError
from common.events import emit
from common.http import call
from common.mcp import ToolServer
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import lab_delivery_ms, opd_wait_ms, prescriptions_issued


class Encounter(db.Base):
    __tablename__ = "encounters"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    appointment_id: Mapped[str | None] = mapped_column(String(32))
    admission_id: Mapped[str | None] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32))
    department: Mapped[str] = mapped_column(String(32), default="")
    type: Mapped[str] = mapped_column(String(8))  # opd | ipd
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting | in_consultation | closed
    checked_in_at: Mapped[dt.datetime]
    started_at: Mapped[dt.datetime | None]
    closed_at: Mapped[dt.datetime | None]


class Vitals(db.Base):
    __tablename__ = "vitals"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    encounter_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    temperature_c: Mapped[float]
    pulse: Mapped[int]
    systolic: Mapped[int]
    diastolic: Mapped[int]
    spo2: Mapped[int]
    resp_rate: Mapped[int]
    recorded_by: Mapped[str] = mapped_column(String(80))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Note(db.Base):
    """Notes are never overwritten: an amendment is a new version of the same note."""
    __tablename__ = "notes"
    note_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # complaints | diagnosis | plan | progress
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(80))
    amend_reason: Mapped[str | None] = mapped_column(String(240))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Allergy(db.Base):
    __tablename__ = "allergies"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    allergen: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16), default="unknown")
    __table_args__ = (Index("uq_allergy", "patient_id", "allergen", unique=True),)


class Order(db.Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    doctor_id: Mapped[str] = mapped_column(String(32))
    tests: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="ordered")  # ordered | resulted
    results: Mapped[list | None]
    ordered_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Prescription(db.Base):
    __tablename__ = "prescriptions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    doctor_id: Mapped[str] = mapped_column(String(32))
    items: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="issued")  # issued | dispensed
    issued_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Summary(db.Base):
    __tablename__ = "summaries"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))  # encounter | discharge
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | approved | rejected
    statements: Mapped[list]  # [{text, source}]
    ai_generated: Mapped[bool] = mapped_column(default=True)
    decided_by: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    decided_at: Mapped[dt.datetime | None]


class TriageNote(db.Base):
    __tablename__ = "triage_notes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    urgency: Mapped[str] = mapped_column(String(16))
    department: Mapped[str] = mapped_column(String(32))
    reasons: Mapped[list]
    red_flags: Mapped[list]
    status: Mapped[str] = mapped_column(String(16), default="suggested")  # suggested | accepted | overridden
    decided_by: Mapped[str | None] = mapped_column(String(80))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


router = APIRouter(prefix="/v1", tags=["clinical records"])
CLINICAL = ("doctor", "nurse")


async def _enc(s, eid: str, *, open_only: bool = False) -> Encounter:
    e = await s.get(Encounter, eid)
    if not e:
        raise AppError("NOT_FOUND", "encounter not found")
    if open_only and e.status == "closed":
        raise AppError("DB_CONFLICT", "the encounter is closed")
    return e


class EncounterIn(BaseModel):
    patient_id: str = Field(max_length=32)
    department: str = Field("", max_length=32)
    appointment_id: str | None = None


@router.post("/encounters", status_code=201)
async def open_encounter(req: EncounterIn, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    """Opens an unscheduled encounter (scheduled ones open by themselves at check-in)."""
    now = db.utcnow()
    e = Encounter(id=db.new_id("E"), patient_id=req.patient_id, appointment_id=req.appointment_id, admission_id=None,
                  doctor_id=user.doctor_id or user.sub, department=req.department, type="opd", status="in_consultation",
                  checked_in_at=now, started_at=now)
    s.add(e)
    audit(s, user, "create", "encounter", e.id, e.patient_id, "consultation")
    await s.commit()
    return db.row(e)


@router.get("/encounters")
async def list_encounters(patient_id: str | None = None, status: str | None = None, mine: bool = False,
                          limit: int = Query(50, ge=1, le=200), user: User = Depends(require_role(*CLINICAL)),
                          s=Depends(db.get_session)):
    stmt = select(Encounter).order_by(Encounter.checked_in_at.desc()).limit(limit)
    if patient_id:
        stmt = stmt.where(Encounter.patient_id == patient_id)
    if status:
        stmt = stmt.where(Encounter.status == status)
    if mine and user.doctor_id:
        stmt = stmt.where(Encounter.doctor_id == user.doctor_id)
    rows = (await s.scalars(stmt)).all()
    audit(s, user, "list", "encounter", "-", patient_id, "worklist")
    await s.commit()
    return {"items": [db.row(e) for e in rows]}


@router.post("/encounters/{encounter_id}/start")
async def start(encounter_id: str, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    e = await _enc(s, encounter_id, open_only=True)
    if e.status == "waiting":
        e.status, e.started_at = "in_consultation", db.utcnow()
        e.doctor_id = user.doctor_id or e.doctor_id
        if e.type == "opd":
            opd_wait_ms.record((e.started_at - e.checked_in_at).total_seconds() * 1000,
                               {"department": e.department or "unknown"})
        audit(s, user, "update", "encounter", e.id, e.patient_id, "start-consultation")
        await s.commit()
    return db.row(e)


async def _record(s, e: Encounter) -> dict:
    """Everything recorded for one encounter. Allergies come first so they are never missed."""
    notes = (await s.scalars(select(Note).where(Note.encounter_id == e.id).order_by(Note.note_id, Note.version))).all()
    latest = {n.note_id: n for n in notes}
    q = lambda m, *w: select(m).where(*w)  # noqa: E731
    return {
        "allergies": [a.allergen for a in await s.scalars(q(Allergy, Allergy.patient_id == e.patient_id))],
        "encounter": db.row(e),
        "vitals": [db.row(v) for v in await s.scalars(q(Vitals, Vitals.encounter_id == e.id).order_by(Vitals.id))],
        "notes": [{**db.row(n), "amended": n.version > 1} for n in latest.values()],
        "orders": [db.row(o) for o in await s.scalars(q(Order, Order.encounter_id == e.id))],
        "prescriptions": [db.row(p) for p in await s.scalars(q(Prescription, Prescription.encounter_id == e.id))],
        "summaries": [db.row(x) for x in await s.scalars(q(Summary, Summary.encounter_id == e.id)
                                                         .order_by(Summary.created_at))],
    }


@router.get("/encounters/{encounter_id}")
async def get_encounter(encounter_id: str, user: User = Depends(require_role(*CLINICAL, SYSTEM)),
                        s=Depends(db.get_session)):
    e = await _enc(s, encounter_id)
    r = await _record(s, e)
    audit(s, user, "read", "encounter", e.id, e.patient_id)
    await s.commit()
    return r


@router.get("/admissions/{admission_id}/encounter")
async def encounter_for_admission(admission_id: str, user: User = Depends(require_role(*CLINICAL, SYSTEM)),
                                  s=Depends(db.get_session)):
    e = await s.scalar(select(Encounter).where(Encounter.admission_id == admission_id))
    if not e:
        raise AppError("NOT_FOUND", "no encounter for this admission yet")
    audit(s, user, "read", "encounter", e.id, e.patient_id)
    await s.commit()
    return db.row(e)


class VitalsIn(BaseModel):
    temperature_c: float = Field(ge=25, le=45)
    pulse: int = Field(ge=20, le=250)
    systolic: int = Field(ge=40, le=280)
    diastolic: int = Field(ge=20, le=180)
    spo2: int = Field(ge=40, le=100)
    resp_rate: int = Field(ge=4, le=80)


@router.post("/encounters/{encounter_id}/vitals", status_code=201)
async def add_vitals(encounter_id: str, req: VitalsIn, user: User = Depends(require_role(*CLINICAL)),
                     s=Depends(db.get_session)):
    e = await _enc(s, encounter_id, open_only=True)
    v = Vitals(encounter_id=e.id, patient_id=e.patient_id, recorded_by=user.sub, **req.model_dump())
    s.add(v)
    audit(s, user, "create", "vitals", e.id, e.patient_id)
    await s.commit()
    return db.row(v)


class NoteIn(BaseModel):
    kind: str = Field(pattern="^(complaints|diagnosis|plan|progress)$")
    text: str = Field(min_length=2, max_length=4000)


class Amend(BaseModel):
    text: str = Field(min_length=2, max_length=4000)
    reason: str = Field(min_length=3, max_length=240)


@router.post("/encounters/{encounter_id}/notes", status_code=201)
async def add_note(encounter_id: str, req: NoteIn, user: User = Depends(require_role("doctor")),
                   s=Depends(db.get_session)):
    e = await _enc(s, encounter_id, open_only=True)
    n = Note(note_id=db.new_id("N"), version=1, encounter_id=e.id, author=user.sub, **req.model_dump())
    s.add(n)
    audit(s, user, "create", "note", n.note_id, e.patient_id)
    await s.commit()
    return db.row(n)


@router.put("/notes/{note_id}")
async def amend_note(note_id: str, req: Amend, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    last = await s.scalar(select(Note).where(Note.note_id == note_id).order_by(Note.version.desc()).limit(1))
    if not last:
        raise AppError("NOT_FOUND", "note not found")
    e = await _enc(s, last.encounter_id)
    n = Note(note_id=note_id, version=last.version + 1, encounter_id=e.id, kind=last.kind, text=req.text,
             author=user.sub, amend_reason=req.reason)
    s.add(n)
    audit(s, user, "update", "note", note_id, e.patient_id, "amendment")
    await s.commit()
    return db.row(n)


@router.get("/notes/{note_id}/history")
async def note_history(note_id: str, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    rows = (await s.scalars(select(Note).where(Note.note_id == note_id).order_by(Note.version))).all()
    if not rows:
        raise AppError("NOT_FOUND", "note not found")
    e = await _enc(s, rows[0].encounter_id)
    audit(s, user, "read", "note", note_id, e.patient_id)
    await s.commit()
    return {"items": [db.row(n) for n in rows]}


class AllergyIn(BaseModel):
    allergen: str = Field(min_length=2, max_length=64)
    severity: str = Field("unknown", pattern="^(mild|moderate|severe|unknown)$")


@router.get("/patients/{patient_id}/allergies")
async def allergies(patient_id: str, user: User = Depends(require_role("patient", *CLINICAL, "pharmacist", SYSTEM)),
                    s=Depends(db.get_session)):
    ensure_patient_scope(user, patient_id)
    rows = (await s.scalars(select(Allergy).where(Allergy.patient_id == patient_id))).all()
    audit(s, user, "read", "allergies", patient_id, patient_id, "safety-check")
    await s.commit()
    return {"items": [{"allergen": a.allergen, "severity": a.severity} for a in rows]}


@router.post("/patients/{patient_id}/allergies", status_code=201)
async def add_allergy(patient_id: str, req: AllergyIn, user: User = Depends(require_role(*CLINICAL)),
                      s=Depends(db.get_session)):
    s.add(Allergy(patient_id=patient_id, allergen=req.allergen.lower(), severity=req.severity))
    audit(s, user, "create", "allergies", patient_id, patient_id)
    await s.commit()
    return req.model_dump()


@router.get("/patients/{patient_id}/vitals/latest")
async def latest_vitals(patient_id: str, user: User = Depends(require_role(*CLINICAL, SYSTEM)),
                        s=Depends(db.get_session)):
    v = await s.scalar(select(Vitals).where(Vitals.patient_id == patient_id).order_by(Vitals.id.desc()).limit(1))
    audit(s, user, "read", "vitals", patient_id, patient_id)
    await s.commit()
    return db.row(v) if v else {}


class OrderIn(BaseModel):
    tests: list[str] = Field(min_length=1, max_length=20)


@router.post("/encounters/{encounter_id}/orders", status_code=201)
async def order_tests(encounter_id: str, req: OrderIn, user: User = Depends(require_role("doctor")),
                      s=Depends(db.get_session)):
    e = await _enc(s, encounter_id, open_only=True)
    known = {t["code"] for t in load("lab_tests")}
    if bad := set(req.tests) - known:
        raise AppError("VALIDATION_ERROR", f"tests: unknown test codes {sorted(bad)}")
    o = Order(id=db.new_id("O"), encounter_id=e.id, patient_id=e.patient_id, doctor_id=user.doctor_id or e.doctor_id,
              tests=sorted(set(req.tests)))
    s.add(o)
    audit(s, user, "create", "order", o.id, e.patient_id)
    emit(s, "LabOrdered", order_id=o.id, patient_id=e.patient_id, doctor_id=o.doctor_id, encounter_id=e.id,
         tests=o.tests)
    await s.commit()
    return db.row(o)


class Item(BaseModel):
    drug_id: str = Field(max_length=32)
    dose_mg: float = Field(gt=0, le=10000)
    times_per_day: int = Field(ge=1, le=8)
    days: int = Field(ge=1, le=90)
    quantity: int = Field(ge=1, le=500)


class PrescriptionIn(BaseModel):
    encounter_id: str
    items: list[Item] = Field(min_length=1, max_length=15)


@router.post("/prescriptions", status_code=201)
async def prescribe(req: PrescriptionIn, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    e = await _enc(s, req.encounter_id, open_only=True)
    drugs = {d["id"]: d["name"] for d in load("drugs")}
    if bad := {i.drug_id for i in req.items} - set(drugs):
        raise AppError("VALIDATION_ERROR", f"items: unknown drugs {sorted(bad)}")
    items = [{**i.model_dump(), "drug_name": drugs[i.drug_id]} for i in req.items]
    p = Prescription(id=db.new_id("RX"), encounter_id=e.id, patient_id=e.patient_id,
                     doctor_id=user.doctor_id or e.doctor_id, items=items)
    s.add(p)
    audit(s, user, "create", "prescription", p.id, e.patient_id)
    emit(s, "PrescriptionIssued", prescription_id=p.id, patient_id=e.patient_id, doctor_id=p.doctor_id,
         encounter_id=e.id, items=[i.model_dump() for i in req.items])
    await s.commit()
    prescriptions_issued.add(1)
    return db.row(p)


@router.get("/prescriptions/{prescription_id}")
async def get_prescription(prescription_id: str,
                           user: User = Depends(require_role("patient", *CLINICAL, "pharmacist", SYSTEM)),
                           s=Depends(db.get_session)):
    p = await s.get(Prescription, prescription_id)
    if not p:
        raise AppError("NOT_FOUND", "prescription not found")
    ensure_patient_scope(user, p.patient_id)
    audit(s, user, "read", "prescription", p.id, p.patient_id)
    await s.commit()
    return db.row(p)


@router.post("/encounters/{encounter_id}/close")
async def close(encounter_id: str, user: User = Depends(require_role("doctor")), s=Depends(db.get_session)):
    e = await _enc(s, encounter_id, open_only=True)
    if e.type == "ipd":
        raise AppError("DB_CONFLICT", "an inpatient encounter closes when the patient is discharged")
    await _close(s, e)
    audit(s, user, "update", "encounter", e.id, e.patient_id, "close")
    await s.commit()
    return db.row(e)


async def _close(s, e: Encounter) -> None:
    e.status, e.closed_at = "closed", db.utcnow()
    emit(s, "EncounterClosed", encounter_id=e.id, patient_id=e.patient_id, doctor_id=e.doctor_id,
         encounter_type=e.type, services=["CONSULT-OPD" if e.type == "opd" else "CONSULT-IPD"])


# ---------------------------------------------------------------- AI drafts: saved as drafts, effective only on approval
class Statement(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    source: str = Field(max_length=64)


class SummaryIn(BaseModel):
    kind: str = Field(pattern="^(encounter|discharge)$")
    statements: list[Statement] = Field(min_length=1, max_length=40)


class Decision(BaseModel):
    approve: bool
    statements: list[Statement] | None = None


@router.post("/encounters/{encounter_id}/summaries", status_code=201)
async def save_draft(encounter_id: str, req: SummaryIn, user: User = Depends(require_role("doctor", SYSTEM)),
                     s=Depends(db.get_session)):
    e = await _enc(s, encounter_id)
    x = Summary(id=db.new_id("SUM"), encounter_id=e.id, patient_id=e.patient_id, kind=req.kind,
                statements=[t.model_dump() for t in req.statements])
    s.add(x)
    audit(s, user, "create", "summary-draft", x.id, e.patient_id, "ai-draft")
    await s.commit()
    return db.row(x)


@router.post("/summaries/{summary_id}/decision")
async def decide_summary(summary_id: str, req: Decision, user: User = Depends(require_role("doctor")),
                         s=Depends(db.get_session)):
    x = await s.get(Summary, summary_id, with_for_update=True)
    if not x:
        raise AppError("NOT_FOUND", "summary not found")
    if x.status != "draft":
        raise AppError("DB_CONFLICT", f"the summary is already {x.status}")
    if req.statements:
        x.statements = [t.model_dump() for t in req.statements]
    x.status, x.decided_by, x.decided_at = "approved" if req.approve else "rejected", user.sub, db.utcnow()
    audit(s, user, "approve" if req.approve else "reject", "summary", x.id, x.patient_id, "clinical-sign-off")
    await s.commit()
    return db.row(x)


@router.get("/patients/{patient_id}/summary")
async def patient_summary(patient_id: str, user: User = Depends(require_role("patient", *CLINICAL)),
                          s=Depends(db.get_session)):
    """History for clinicians; a patient sees only approved summaries of their own record."""
    ensure_patient_scope(user, patient_id)
    al = [a.allergen for a in await s.scalars(select(Allergy).where(Allergy.patient_id == patient_id))]
    sums = await s.scalars(select(Summary).where(Summary.patient_id == patient_id, Summary.status == "approved")
                           .order_by(Summary.created_at.desc()).limit(20))
    enc = await s.scalars(select(Encounter).where(Encounter.patient_id == patient_id)
                          .order_by(Encounter.checked_in_at.desc()).limit(20))
    r = {"patient_id": patient_id, "allergies": al, "summaries": [db.row(x, "decided_by") for x in sums],
         "encounters": [{"id": e.id, "type": e.type, "department": e.department, "status": e.status,
                         "date": e.checked_in_at} for e in enc]}
    audit(s, user, "read", "history", patient_id, patient_id)
    await s.commit()
    return r


class TriageIn(BaseModel):
    patient_id: str = Field(max_length=32)
    urgency: str = Field(pattern="^(emergency|urgent|soon|routine)$")
    department: str = Field(max_length=32)
    reasons: list[str] = Field(max_length=10)
    red_flags: list[str] = Field(default_factory=list, max_length=10)


@router.post("/triage-notes", status_code=201)
async def add_triage(req: TriageIn, user: User = Depends(require_role("nurse", "doctor", SYSTEM)),
                     s=Depends(db.get_session)):
    t = TriageNote(id=db.new_id("T"), **req.model_dump())
    s.add(t)
    audit(s, user, "create", "triage-note", t.id, t.patient_id, "ai-suggestion")
    await s.commit()
    return db.row(t)


@router.get("/triage-notes")
async def list_triage(user: User = Depends(require_role(*CLINICAL)), s=Depends(db.get_session)):
    rows = (await s.scalars(select(TriageNote).order_by(TriageNote.at.desc()).limit(50))).all()
    audit(s, user, "list", "triage-note", "-", purpose="worklist")
    await s.commit()
    return {"items": [db.row(t) for t in rows]}


class TriageDecision(BaseModel):
    accept: bool
    urgency: str | None = Field(None, pattern="^(emergency|urgent|soon|routine)$")
    department: str | None = None


@router.post("/triage-notes/{note_id}/decision")
async def decide_triage(note_id: str, req: TriageDecision, user: User = Depends(require_role(*CLINICAL)),
                        s=Depends(db.get_session)):
    t = await s.get(TriageNote, note_id)
    if not t:
        raise AppError("NOT_FOUND", "triage note not found")
    t.status, t.decided_by = "accepted" if req.accept else "overridden", user.sub
    if not req.accept:
        t.urgency, t.department = req.urgency or t.urgency, req.department or t.department
    audit(s, user, "approve" if req.accept else "override", "triage-note", t.id, t.patient_id)
    await s.commit()
    return db.row(t)


@router.get("/operations/waiting-times")
async def waiting_times(user: User = Depends(require_role("administrator", "nurse", SYSTEM)),
                        s=Depends(db.get_session)):
    """Aggregates only: patients waiting now and average wait today by department."""
    now = db.utcnow()
    waiting = (await s.execute(select(Encounter.department, func.count(), func.min(Encounter.checked_in_at)).where(
        Encounter.status == "waiting", Encounter.type == "opd").group_by(Encounter.department))).all()
    done = (await s.execute(select(Encounter.department, func.count(), func.avg(
        func.extract("epoch", Encounter.started_at - Encounter.checked_in_at))).where(
        Encounter.type == "opd", Encounter.started_at >= now - dt.timedelta(hours=24)).group_by(
        Encounter.department))).all()
    return {"waiting_now": {d: {"patients": n, "longest_wait_min": round((now - t).total_seconds() / 60, 1)}
                            for d, n, t in waiting},
            "last_24h": {d: {"seen": n, "avg_wait_min": round(float(a) / 60, 1)} for d, n, a in done}}


# ---------------------------------------------------------------- events
async def on_checked_in(s, e):
    d = e["data"]
    s.add(Encounter(id=db.new_id("E"), patient_id=d["patient_id"], appointment_id=d["appointment_id"],
                    doctor_id=d["doctor_id"], department=d["department"], type="opd",
                    checked_in_at=dt.datetime.fromisoformat(d["time"])))


async def on_admitted(s, e):
    d, now = e["data"], db.utcnow()
    s.add(Encounter(id=db.new_id("E"), patient_id=d["patient_id"], admission_id=d["admission_id"],
                    doctor_id=d["doctor_id"], department=d["ward"], type="ipd", status="in_consultation",
                    checked_in_at=now, started_at=now))


async def on_discharged(s, e):
    enc = await s.scalar(select(Encounter).where(Encounter.admission_id == e["data"]["admission_id"],
                                                 Encounter.status != "closed"))
    if enc:
        await _close(s, enc)


async def on_admission_cancelled(s, e):
    """Compensation: the inpatient encounter is closed without an EncounterClosed event, so nothing is charged."""
    enc = await s.scalar(select(Encounter).where(Encounter.admission_id == e["data"]["admission_id"]))
    if enc:
        enc.status, enc.closed_at = "closed", db.utcnow()


async def on_result(s, e):
    """The event carries only a reference; the values are read from the Lab API."""
    d = e["data"]
    o = await s.get(Order, d["order_id"])
    if o:
        r = await call("lab", "GET", f"/v1/lab/orders/{d['order_id']}", as_system=True)
        o.status, o.results = "resulted", r["results"]
        lag = (db.utcnow() - dt.datetime.fromisoformat(e["occurred_at"])).total_seconds() * 1000
        lab_delivery_ms.record(max(0, lag))


async def on_dispensed(s, e):
    p = await s.get(Prescription, e["data"]["prescription_id"])
    if p:
        p.status = "dispensed"


# ---------------------------------------------------------------- MCP tools (EMR-read plus drafts)
tools = ToolServer("emr-mcp")


@tools.tool()
async def get_encounter_record(encounter_id: str) -> dict:
    """Recorded facts of one encounter: allergies, vitals, notes, orders, results and prescriptions."""
    return await tools.api("GET", f"/v1/encounters/{encounter_id}")


@tools.tool()
async def get_vitals(patient_id: str) -> dict:
    """Latest recorded vitals of a patient."""
    return await tools.api("GET", f"/v1/patients/{patient_id}/vitals/latest")


@tools.tool()
async def get_allergies(patient_id: str) -> dict:
    """Recorded allergies of a patient."""
    return await tools.api("GET", f"/v1/patients/{patient_id}/allergies")


@tools.tool()
async def get_prescription_items(prescription_id: str) -> dict:
    """Items of one prescription."""
    return await tools.api("GET", f"/v1/prescriptions/{prescription_id}")


@tools.tool()
async def create_triage_note(patient_id: str, urgency: str, department: str, reasons: list[str],
                             red_flags: list[str]) -> dict:
    """Store a triage suggestion for a nurse to accept or override."""
    return await tools.api("POST", "/v1/triage-notes", json={
        "patient_id": patient_id, "urgency": urgency, "department": department, "reasons": reasons,
        "red_flags": red_flags})


@tools.tool()
async def save_summary_draft(encounter_id: str, kind: str, statements: list[dict]) -> dict:
    """Save a draft summary. It has no effect until a doctor approves it."""
    return await tools.api("POST", f"/v1/encounters/{encounter_id}/summaries",
                           json={"kind": kind, "statements": statements})


@tools.tool()
async def get_waiting_times() -> dict:
    """Current outpatient queue and average waiting time by department (aggregates)."""
    return await tools.api("GET", "/v1/operations/waiting-times")


async def seed(s) -> None:
    if await is_empty(s, Allergy):
        s.add_all([Allergy(patient_id=p["id"], allergen=a, severity="moderate") for p in load("patients")
                   for a in p["allergies"]])


app = create_app("emr-service", "Clinical Records (EMR) Service", routers=[router], tools=tools, seed=seed, handlers={
    "PatientCheckedIn": on_checked_in, "PatientAdmitted": on_admitted, "PatientDischarged": on_discharged,
    "AdmissionCancelled": on_admission_cancelled, "LabResultReady": on_result, "MedicationDispensed": on_dispensed})
