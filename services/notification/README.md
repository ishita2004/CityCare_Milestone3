# Notification Service

Confirmations, reminders, staff alerts and the inbox. Delivery is simulated.

Templates hold no clinical details. One event makes one message. Also receives the webhook of Azure Monitor alerts.

| | |
|---|---|
| Name in the cluster | `notification-service`, container app `shp-notification` |
| Database | `notification`, with its own login |
| Publishes | nothing |
| Consumes | `PatientRegistered`, `AppointmentBooked`, `AppointmentRescheduled`, `AppointmentCancelled`, `WaitingListOffered`, `LabResultReady`, `StockBelowReorderLevel`, `InvoiceGenerated`, `PaymentReceived`, `PatientAdmitted`, `PatientDischarged` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/notifications` | Send |
| `GET` | `/v1/notifications` | Inbox |
| `GET` | `/v1/notifications/by-reference/{reference}` | By Reference |
| `GET` | `/v1/notifications/{notification_id}` | Get One |
| `POST` | `/v1/platform-alerts/webhook` | Azure Alert |
| `GET` | `/v1/platform-alerts` | Platform Alerts |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `notify_doctor` | Send a templated message to a doctor's inbox. The same dedupe_key is delivered once. |

## Run and test

```bash
python scripts/test.py notification          # starts a fresh database for the tests
docker compose up -d --build notification-service
```
