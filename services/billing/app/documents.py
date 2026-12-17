"""Invoice PDFs: rendered with fpdf2; stored in Blob Storage (BLOB_ENDPOINT) or on local disk for development."""
import os
import pathlib
from functools import lru_cache

from fpdf import FPDF

from common.errors import AppError

LOCAL = pathlib.Path(os.environ.get("DOCUMENT_DIR", "/tmp/invoices"))  # noqa: S108 - local runs only


def render_invoice(inv: dict) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "CityCare Multi-Specialty Hospital (fictional)", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    for line in (f"Invoice {inv['id']}   Type {inv['type'].upper()}   Patient {inv['patient_id']}",
                 f"Date {str(inv['created_at'])[:10]}   SYNTHETIC DATA - TRAINING ONLY"):
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    widths = (30, 82, 18, 28, 30)
    pdf.set_font("Helvetica", "B", 9)
    for w, h in zip(widths, ("Category", "Description", "Qty", "Unit price", "Amount"), strict=True):
        pdf.cell(w, 7, h, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for x in inv["lines"]:
        cells = (x["category"], x["description"][:48], str(x["quantity"]), f"{x['unit_price']:.2f}", f"{x['amount']:.2f}")
        for w, v in zip(widths, cells, strict=True):
            pdf.cell(w, 7, v, border=1)
        pdf.ln()
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 10, f"Total: INR {inv['total']:.2f}", align="R")
    return bytes(pdf.output())


@lru_cache
def _container():
    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import BlobServiceClient
    return BlobServiceClient(os.environ["BLOB_ENDPOINT"], DefaultAzureCredential()).get_container_client("invoices")


def store(name: str, data: bytes) -> str:
    if os.environ.get("BLOB_ENDPOINT"):
        _container().upload_blob(name, data, overwrite=True)
        return f"blob:{name}"
    LOCAL.mkdir(parents=True, exist_ok=True)
    (LOCAL / name).write_bytes(data)
    return f"file:{name}"


def fetch(path: str | None) -> bytes:
    if not path:
        raise AppError("NOT_FOUND", "no document stored for this invoice")
    kind, name = path.split(":", 1)
    return _container().download_blob(name).readall() if kind == "blob" else (LOCAL / name).read_bytes()
