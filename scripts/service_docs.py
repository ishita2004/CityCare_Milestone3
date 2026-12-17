"""Writes the README of every service and events/README.md from the code and contracts:  python scripts/service_docs.py"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.catalogue import CATALOGUE

ABOUT = {
    "identity": ("Signs people and services in and issues RS256 tokens. Publishes the public keys at `/.well-known/jwks.json`, so every service checks tokens on its own.", "Passwords are hashed, login is rate limited, and the private key lives only in Key Vault."),
    "patient": ("Master data of patients: registration, contact, consent, preferences, insurance.", "The insurance number is encrypted in the database. A patient reads only their own record; a refused attempt is audited."),
    "doctor_staff": ("Departments, doctors, duty roster and the slots that can be booked.", "Slot search results are cached for a short time in the process (the managed design uses Redis)."),
    "appointment": ("Booking, moving, cancelling, check-in and reminders.", "A unique index lets exactly one of many parallel requests win a slot. Booking needs `confirmed=true` when an agent calls it."),
    "emr": ("Encounters, vitals, notes, allergies, orders and prescriptions, the medical record.", "Only clinical roles read it. Summaries written by an agent stay a draft until a doctor approves them."),
    "lab": ("Lab orders, samples, results and critical values.", "A result outside the critical limits publishes `CriticalLabValueDetected` in the same transaction."),
    "pharmacy": ("Prescription queue, dispensing, stock and reorder alerts.", "Dispensing with an open safety warning needs a written reason."),
    "billing": ("Charges from events, invoices, payments, claims and their pre-check.", "Every event adds a charge once, also when it is delivered twice. Invoices are stored as PDF in Blob Storage."),
    "bed_ward": ("Wards, beds, admission, transfer and discharge, occupancy.", "Assigning a bed locks it, so two admissions cannot take the same bed."),
    "notification": ("Confirmations, reminders, staff alerts and the inbox. Delivery is simulated.", "Templates hold no clinical details. One event makes one message. Also receives the webhook of Azure Monitor alerts."),
    "gateway": ("The only public address: web app, routing, token check, rate limits, operations console, dead-letter tools.", "Replaces API Management in this subscription; `infra/bicep/apim.bicep` has the managed equivalent."),
}
TOPO = json.loads((ROOT / "events/topology.json").read_text())
for d, (about, note) in ABOUT.items():
    p = ROOT / "services" / d
    spec = json.loads((p / "openapi.json").read_text(encoding="utf-8"))
    src = "\n".join(f.read_text(encoding="utf-8") for f in (p / "app").glob("*.py"))
    svc = re.search(r'create_app\("([\w-]+)"', src)[1]
    out = sorted(set(re.findall(r'emit\(s, "(\w+)"', src)))
    block = src[src.index("handlers={"):] if "handlers={" in src else ""
    inn = re.findall(r'"([A-Z]\w+)":', block[:block.find("}")]) if block else []
    tools = re.findall(r'@tools\.tool\(\)\s+async def (\w+)\([^)]*\)[^:]*:\s+"""(.+?)(?:"""|\n)', src, re.S)
    rows = "\n".join(f"| `{m.upper()}` | `{path}` | {op.get('summary', '')} |" for path, ops in spec["paths"].items() for m, op in ops.items() if not path.startswith(("/health", "/ready")))
    short = {"doctor_staff": "doctor", "bed_ward": "bed"}.get(d, d)
    text = f"""# {spec['info']['title']}

{about}

{note}

| | |
|---|---|
| Name in the cluster | `{svc}`, container app `shp-{short}` |
| Database | {'none' if d == 'gateway' else f'`{short}`, with its own login'} |
| Publishes | {', '.join(f'`{e}`' for e in out) or 'nothing'} |
| Consumes | {', '.join(f'`{e}`' for e in inn) or 'nothing'} |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
{rows}
"""
    if tools:
        text += "\n## MCP tools (`/mcp`)\n\n| Tool | Purpose |\n|---|---|\n" + "\n".join(f"| `{n}` | {t.strip()} |" for n, t in tools) + "\n"
    text += f"""
## Run and test

```bash
python scripts/test.py {d}          # starts a fresh database for the tests
docker compose up -d --build {svc}
```
"""
    (p / "README.md").write_text(text, encoding="utf-8", newline="\n")

rows = "\n".join(f"| `{n}` | {t} | {src} | {', '.join(f'`{x}`' for x in f)} | {', '.join(TOPO['topics'][t])} |" for n, (t, src, f) in CATALOGUE.items())
(ROOT / "events/README.md").write_text(f"""# Event catalogue

{len(CATALOGUE)} events on {len(TOPO['topics'])} topics. JSON Schemas are in `schemas/`, valid examples in `examples/`.

Rules for every event:

- **Envelope**: `event_id`, `event_type`, `occurred_at`, `source`, `correlation_id`, `traceparent`, `data`.
- **Outbox**: the event is saved in the same transaction as the change, then published by a relay. A crash cannot lose it.
- **Idempotent**: each consumer stores the event id. A second delivery changes nothing.
- **Retry**: {TOPO['max_delivery_count']} attempts, then the dead-letter queue. A malformed event goes there at once.
- **Privacy**: ids only. No names, contact details, lab values or notes. The contract tests check this.

| Event | Topic | Publisher | Data | Consumers of the topic |
|---|---|---|---|---|
{rows}
""", encoding="utf-8", newline="\n")
print("written")
