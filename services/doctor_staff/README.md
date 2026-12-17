# Doctor and Staff Service

Departments, doctors, duty roster and the slots that can be booked.

Slot search results are cached for a short time in the process (the managed design uses Redis).

| | |
|---|---|
| Name in the cluster | `doctor-service`, container app `shp-doctor` |
| Database | `doctor`, with its own login |
| Publishes | nothing |
| Consumes | `AppointmentBooked`, `AppointmentRescheduled`, `AppointmentCancelled` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/departments` | Departments |
| `GET` | `/v1/doctors` | Doctors |
| `POST` | `/v1/doctors` | Add Doctor |
| `GET` | `/v1/slots` | Slots |
| `POST` | `/v1/slots` | Create Slots |
| `GET` | `/v1/doctors/{doctor_id}/slots` | Doctor Slots |
| `GET` | `/v1/slots/{slot_id}` | Get Slot |
| `PATCH` | `/v1/slots/{slot_id}` | Set Slot |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## Run and test

```bash
python scripts/test.py doctor_staff          # starts a fresh database for the tests
docker compose up -d --build doctor-service
```
