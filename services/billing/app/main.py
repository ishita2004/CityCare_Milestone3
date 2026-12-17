"""Billing and Insurance service: charges from events, invoices, payments, claim pre-check, mock insurer."""
import asyncio
import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import Index, Numeric, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from app import documents
from common import db
from common.audit import audit
from common.auth import SYSTEM, User, ensure_patient_scope, require_role
from common.errors import AppError
from common.events import emit
from common.http import call
from common.mcp import ToolServer
from common.seed import is_empty, load
from common.service import create_app
from common.telemetry import invoices_generated

Money = Numeric(12, 2)
REQUIRED_DOCS = {"opd": ["invoice", "prescription", "insurance_card"],
                 "ipd": ["invoice", "discharge_summary", "lab_reports", "prescription", "insurance_card",
                         "pre_authorisation"]}


class Tariff(db.Base):
    __tablename__ = "tariff"
    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    description: Mapped[str] = mapped_column(String(120))
    price: Mapped[Decimal] = mapped_column(Money)


class Charge(db.Base):
    __tablename__ = "charges"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(32))
    admission_id: Mapped[str | None] = mapped_column(String(32))
    source_event: Mapped[str] = mapped_column(String(64))
    line: Mapped[int] = mapped_column(default=0)
    category: Mapped[str] = mapped_column(String(16))  # consultation | laboratory | medicine | stay
    code: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(120))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Money)
    amount: Mapped[Decimal] = mapped_column(Money)
    invoice_id: Mapped[str | None] = mapped_column(String(32), index=True)
    voided: Mapped[bool] = mapped_column(default=False)
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    __table_args__ = (Index("uq_charge_source", "source_event", "line", unique=True),)


class Invoice(db.Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(32), index=True)
    type: Mapped[str] = mapped_column(String(8))
    total: Mapped[Decimal] = mapped_column(Money)
    paid: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    status: Mapped[str] = mapped_column(String(16), default="issued")  # issued | part_paid | paid
    pdf_path: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Payment(db.Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(32), index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[str] = mapped_column(String(16))
    received_by: Mapped[str] = mapped_column(String(80))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Claim(db.Base):
    __tablename__ = "claims"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(32), index=True)
    patient_id: Mapped[str] = mapped_column(String(32))
    documents: Mapped[list]
    codes: Mapped[list]
    findings: Mapped[list]
    status: Mapped[str] = mapped_column(String(16))  # not_ready | ready | submitted | rejected
    insurer_ref: Mapped[str | None] = mapped_column(String(32))
    at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


def claim_findings(inv_type: str, total: float, documents_: list[str], codes: list[str], insured: bool,
                   has_stay: bool) -> list[dict]:
    """Deterministic claim rules: the agent explains these findings, it does not invent them."""
    f = []
    if not insured:
        f.append({"rule": "INS-01", "severity": "error", "message": "No insurance policy is recorded for the patient"})
    for d in REQUIRED_DOCS[inv_type]:
        if d not in documents_:
            f.append({"rule": "DOC-01", "severity": "error", "message": f"Missing document: {d.replace('_', ' ')}"})
    if not codes:
        f.append({"rule": "COD-01", "severity": "error", "message": "No diagnosis code supplied"})
    for c in codes:
        if not (len(c) >= 3 and c[0].isalpha() and c[1:3].isdigit()):
            f.append({"rule": "COD-02", "severity": "error", "message": f"Diagnosis code {c} is not in ICD-10 format"})
    if inv_type == "ipd" and not has_stay:
        f.append({"rule": "CHG-01", "severity": "warning", "message": "Inpatient claim has no bed charge"})
    if total > 100000:
        f.append({"rule": "AMT-01", "severity": "warning",
                  "message": "Amount is above 100000 INR and needs senior approval"})
    return f


router = APIRouter(prefix="/v1", tags=["billing"])
OFFICER = require_role("billing_officer")


async def _inv(s, iid: str, user: User, lock: bool = False) -> Invoice:
    i = await s.get(Invoice, iid, with_for_update=lock)
    if not i:
        raise AppError("NOT_FOUND", "invoice not found")
    ensure_patient_scope(user, i.patient_id)
    return i


async def _lines(s, iid: str) -> list[dict]:
    rows = await s.scalars(select(Charge).where(Charge.invoice_id == iid).order_by(Charge.category, Charge.at, Charge.line))
    return [{"category": c.category, "code": c.code, "description": c.description, "quantity": c.quantity,
             "unit_price": float(c.unit_price), "amount": float(c.amount)} for c in rows]


def iv(i: Invoice, lines: list[dict] | None = None) -> dict:
    d = {**db.row(i, "pdf_path"), "total": float(i.total), "paid": float(i.paid), "balance": float(i.total - i.paid),
         "currency": "INR", "has_pdf": bool(i.pdf_path)}
    if lines is not None:
        d["lines"] = lines
    return d


@router.get("/charges")
async def charges(patient_id: str, user: User = Depends(require_role("billing_officer", SYSTEM)),
                  s=Depends(db.get_session)):
    rows = (await s.scalars(select(Charge).where(Charge.patient_id == patient_id, Charge.invoice_id.is_(None),
                                                 Charge.voided.is_(False)).order_by(Charge.at))).all()
    audit(s, user, "read", "charges", patient_id, patient_id, "billing")
    await s.commit()
    return {"items": [{**db.row(c), "unit_price": float(c.unit_price), "amount": float(c.amount)} for c in rows],
            "total": float(sum((c.amount for c in rows), Decimal(0)))}


class InvoiceIn(BaseModel):
    patient_id: str = Field(max_length=32)
    type: str = Field("opd", pattern="^(opd|ipd)$")


async def make_invoice(s, patient_id: str, kind: str) -> Invoice | None:
    rows = (await s.scalars(select(Charge).where(Charge.patient_id == patient_id, Charge.invoice_id.is_(None),
                                                 Charge.voided.is_(False)).with_for_update())).all()
    if not rows:
        return None
    i = Invoice(id=db.new_id("INV"), patient_id=patient_id, type=kind, paid=Decimal(0), status="issued",
                total=sum((c.amount for c in rows), Decimal(0)), created_at=db.utcnow())
    s.add(i)
    for c in rows:
        c.invoice_id = i.id
    await s.flush()
    pdf = await asyncio.to_thread(documents.render_invoice, iv(i, await _lines(s, i.id)))
    i.pdf_path = await asyncio.to_thread(documents.store, f"{i.id}.pdf", pdf)
    emit(s, "InvoiceGenerated", invoice_id=i.id, patient_id=patient_id, amount=float(i.total), type=kind)
    return i


@router.post("/invoices", status_code=201)
async def create_invoice(req: InvoiceIn, user: User = Depends(require_role("billing_officer", SYSTEM)), s=Depends(db.get_session)):
    i = await make_invoice(s, req.patient_id, req.type)
    if not i:
        raise AppError("NOT_FOUND", "there are no open charges for this patient")
    audit(s, user, "create", "invoice", i.id, i.patient_id, "billing")
    await s.commit()
    invoices_generated.add(1, {"type": req.type})
    return iv(i, await _lines(s, i.id))


@router.get("/invoices")
async def list_invoices(patient_id: str | None = None, user: User = Depends(require_role("patient", "billing_officer",
                                                                                         "administrator", SYSTEM)),
                        s=Depends(db.get_session)):
    if user.is_patient:
        patient_id = user.patient_id
    stmt = select(Invoice).order_by(Invoice.created_at.desc()).limit(100)
    if patient_id:
        stmt = stmt.where(Invoice.patient_id == patient_id)
    return {"items": [iv(i) for i in await s.scalars(stmt)]}


@router.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: str, user: User = Depends(require_role("patient", "billing_officer", SYSTEM)),
                      s=Depends(db.get_session)):
    i = await _inv(s, invoice_id, user)
    r = iv(i, await _lines(s, i.id))
    audit(s, user, "read", "invoice", i.id, i.patient_id, "billing")
    await s.commit()
    return r


@router.get("/invoices/{invoice_id}/pdf")
async def invoice_pdf(invoice_id: str, user: User = Depends(require_role("patient", "billing_officer")),
                      s=Depends(db.get_session)):
    i = await _inv(s, invoice_id, user)
    data = await asyncio.to_thread(documents.fetch, i.pdf_path)
    audit(s, user, "read", "invoice", i.id, i.patient_id, "billing")
    await s.commit()
    return Response(data, media_type="application/pdf",
                    headers={"content-disposition": f'inline; filename="{i.id}.pdf"'})


class PaymentIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(pattern="^(cash|card|upi|insurance)$")


@router.post("/invoices/{invoice_id}/payments", status_code=201)
async def pay(invoice_id: str, req: PaymentIn, user: User = Depends(OFFICER), s=Depends(db.get_session)):
    i = await _inv(s, invoice_id, user, lock=True)
    if req.amount > i.total - i.paid:
        raise AppError("VALIDATION_ERROR", "amount: more than the outstanding balance")
    s.add(Payment(id=db.new_id("PAY"), invoice_id=i.id, amount=req.amount, method=req.method, received_by=user.sub))
    i.paid += req.amount
    i.status = "paid" if i.paid == i.total else "part_paid"
    audit(s, user, "create", "payment", i.id, i.patient_id, "billing")
    emit(s, "PaymentReceived", invoice_id=i.id, patient_id=i.patient_id, amount=float(req.amount))
    await s.commit()
    return iv(i)


# ---------------------------------------------------------------- claims
class Precheck(BaseModel):
    invoice_id: str = Field(max_length=32)
    documents: list[str] = Field(default_factory=list, max_length=20)
    diagnosis_codes: list[str] = Field(default_factory=list, max_length=20)


@router.post("/claims/precheck")
async def precheck(req: Precheck, user: User = Depends(require_role("billing_officer", SYSTEM)),
                   s=Depends(db.get_session)):
    i = await _inv(s, req.invoice_id, user)
    lines = await _lines(s, i.id)
    p = await call("patient", "GET", f"/v1/patients/{i.patient_id}", as_system=True)
    f = claim_findings(i.type, float(i.total), req.documents, req.diagnosis_codes, bool(p.get("insurance_id")),
                       any(x["category"] == "stay" for x in lines))
    c = Claim(id=db.new_id("CLM"), invoice_id=i.id, patient_id=i.patient_id, documents=req.documents,
              codes=req.diagnosis_codes, findings=f,
              status="not_ready" if any(x["severity"] == "error" for x in f) else "ready")
    s.add(c)
    audit(s, user, "create", "claim", c.id, i.patient_id, "claim-precheck")
    await s.commit()
    return db.row(c)


@router.get("/claims")
async def claims(user: User = Depends(OFFICER), s=Depends(db.get_session)):
    return {"items": [db.row(c) for c in await s.scalars(select(Claim).order_by(Claim.at.desc()).limit(50))]}


@router.post("/claims/{claim_id}/submit")
async def submit(claim_id: str, user: User = Depends(OFFICER), s=Depends(db.get_session)):
    """Only a person can submit, and only a claim that passed the pre-check."""
    c = await s.get(Claim, claim_id, with_for_update=True)
    if not c:
        raise AppError("NOT_FOUND", "claim not found")
    if c.status != "ready":
        raise AppError("DB_CONFLICT", f"a {c.status} claim cannot be submitted")
    i = await _inv(s, c.invoice_id, user)
    reply = mock_insurer({"amount": float(i.total), "documents": c.documents})
    c.status, c.insurer_ref = "submitted" if reply["accepted"] else "rejected", reply["reference"]
    audit(s, user, "approve", "claim", c.id, c.patient_id, "claim-submission")
    await s.commit()
    return db.row(c)


def mock_insurer(claim: dict) -> dict:
    """Stands in for the insurer's API (real insurers are out of scope)."""
    return {"accepted": claim["amount"] < 500000, "reference": db.new_id("MOCK")}


# ---------------------------------------------------------------- charges from events
async def _tariff(s, code: str) -> Tariff:
    t = await s.get(Tariff, code)
    if not t:
        raise AppError("VALIDATION_ERROR", f"no tariff for {code}")
    return t


async def _charge(s, e, line, category, code, desc, qty, price, admission_id=None) -> None:
    price = Decimal(str(price))
    s.add(Charge(id=db.new_id("CH"), patient_id=e["data"]["patient_id"], encounter_id=e["data"].get("encounter_id"),
                 admission_id=admission_id, source_event=e["event_id"], line=line, category=category, code=code,
                 description=desc, quantity=qty, unit_price=price, amount=price * qty))


async def on_encounter_closed(s, e):
    for n, code in enumerate(e["data"]["services"]):
        t = await _tariff(s, code)
        await _charge(s, e, n, "consultation", code, t.description, 1, t.price)


async def on_result(s, e):
    for n, test in enumerate(e["data"]["tests"]):
        t = await _tariff(s, f"LAB-{test}")
        await _charge(s, e, n, "laboratory", t.code, t.description, 1, t.price)


async def on_dispensed(s, e):
    for n, i in enumerate(e["data"]["items"]):
        await _charge(s, e, n, "medicine", i["drug_id"], i["description"], i["quantity"], i["unit_price"])


async def on_discharged(s, e):
    """Last step of the admission saga: stay charge. The consultant fee arrives with EncounterClosed."""
    d = e["data"]
    t = await _tariff(s, f"BED-{d['ward'].upper()}")
    await _charge(s, e, 0, "stay", t.code, t.description, d["days"], t.price, d["admission_id"])


async def on_admission_cancelled(s, e):
    """Compensation: unbilled stay charges of a cancelled admission are voided."""
    for c in await s.scalars(select(Charge).where(Charge.admission_id == e["data"]["admission_id"],
                                                  Charge.invoice_id.is_(None))):
        c.voided = True


tools = ToolServer("billing-mcp")


@tools.tool()
async def get_invoice_details(invoice_id: str) -> dict:
    """Itemised invoice with lines, total, paid and balance."""
    return await tools.api("GET", f"/v1/invoices/{invoice_id}")


@tools.tool()
async def get_open_charges(patient_id: str) -> dict:
    """Charges that are not on an invoice yet."""
    return await tools.api("GET", "/v1/charges", params={"patient_id": patient_id})


@tools.tool()
async def precheck_claim(invoice_id: str, documents: list[str], diagnosis_codes: list[str]) -> dict:
    """Run the claim rules and list missing documents and coding issues. Does not submit anything."""
    return await tools.api("POST", "/v1/claims/precheck", json={
        "invoice_id": invoice_id, "documents": documents, "diagnosis_codes": diagnosis_codes})


async def seed(s) -> None:
    if await is_empty(s, Tariff):
        s.add_all([Tariff(**t) for t in load("tariff")])


app = create_app("billing-service", "Billing and Insurance Service", routers=[router], tools=tools, seed=seed, handlers={
    "EncounterClosed": on_encounter_closed, "LabResultReady": on_result, "MedicationDispensed": on_dispensed,
    "PatientDischarged": on_discharged, "AdmissionCancelled": on_admission_cancelled})
