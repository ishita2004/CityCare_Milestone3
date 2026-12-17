# Appointment Service

Booking, moving, cancelling, check-in and reminders.

A unique index lets exactly one of many parallel requests win a slot. Booking needs `confirmed=true` when an agent calls it.

| | |
|---|---|
| Name in the cluster | `appointment-service`, container app `shp-appointment` |
| Database | `appointment`, with its own login |
| Publishes | `AppointmentBooked`, `AppointmentCancelled`, `AppointmentRescheduled`, `PatientCheckedIn`, `WaitingListOffered` |
| Consumes | nothing |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/slots/search` | Search Slots |
| `POST` | `/v1/appointments` | Book |
| `GET` | `/v1/appointments` | List Appointments |
| `GET` | `/v1/appointments/stats` | Stats |
| `GET` | `/v1/appointments/{appointment_id}` | Get Appointment |
| `PUT` | `/v1/appointments/{appointment_id}` | Reschedule |
| `POST` | `/v1/appointments/{appointment_id}/cancel` | Cancel |
| `POST` | `/v1/appointments/{appointment_id}/checkin` | Checkin |
| `POST` | `/v1/appointments/{appointment_id}/no-show` | No Show |
| `GET` | `/v1/waiting-list` | Waiting |
| `POST` | `/v1/waiting-list` | Join Waiting |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `search_free_slots` | Free appointment slots for a department code (e.g. dermatology) on a date (YYYY-MM-DD). |
| `book_appointment` | Book a slot. Only allowed when the patient has explicitly confirmed this slot. |
| `reschedule_appointment` | Move an appointment to another slot. Only allowed when the patient has explicitly confirmed. |
| `cancel_appointment` | Cancel an appointment. Only allowed when the patient has explicitly confirmed. |
| `list_my_appointments` | Upcoming appointments of the signed-in patient. |
| `get_appointment_stats` | Aggregated booking and no-show figures for the last 7 days (no patient data). |

## Run and test

```bash
python scripts/test.py appointment          # starts a fresh database for the tests
docker compose up -d --build appointment-service
```
