# Billing and Insurance Service

Charges from events, invoices, payments, claims and their pre-check.

Every event adds a charge once, also when it is delivered twice. Invoices are stored as PDF in Blob Storage.

| | |
|---|---|
| Name in the cluster | `billing-service`, container app `shp-billing` |
| Database | `billing`, with its own login |
| Publishes | `InvoiceGenerated`, `PaymentReceived` |
| Consumes | `EncounterClosed`, `LabResultReady`, `MedicationDispensed`, `PatientDischarged`, `AdmissionCancelled` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/charges` | Charges |
| `POST` | `/v1/invoices` | Create Invoice |
| `GET` | `/v1/invoices` | List Invoices |
| `GET` | `/v1/invoices/{invoice_id}` | Get Invoice |
| `GET` | `/v1/invoices/{invoice_id}/pdf` | Invoice Pdf |
| `POST` | `/v1/invoices/{invoice_id}/payments` | Pay |
| `POST` | `/v1/claims/precheck` | Precheck |
| `GET` | `/v1/claims` | Claims |
| `POST` | `/v1/claims/{claim_id}/submit` | Submit |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `get_invoice_details` | Itemised invoice with lines, total, paid and balance. |
| `get_open_charges` | Charges that are not on an invoice yet. |
| `precheck_claim` | Run the claim rules and list missing documents and coding issues. Does not submit anything. |

## Run and test

```bash
python scripts/test.py billing          # starts a fresh database for the tests
docker compose up -d --build billing-service
```
