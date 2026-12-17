# Bed and Ward Service

Wards, beds, admission, transfer and discharge, occupancy.

Assigning a bed locks it, so two admissions cannot take the same bed.

| | |
|---|---|
| Name in the cluster | `bed-service`, container app `shp-bed` |
| Database | `bed`, with its own login |
| Publishes | `AdmissionCancelled`, `PatientAdmitted`, `PatientDischarged`, `PatientTransferred` |
| Consumes | nothing |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/wards/occupancy` | Occupancy |
| `GET` | `/v1/beds` | Beds |
| `PUT` | `/v1/beds/{bed_id}` | Set Bed |
| `GET` | `/v1/admissions` | Admissions |
| `POST` | `/v1/admissions` | Admit |
| `POST` | `/v1/admissions/{admission_id}/transfer` | Transfer |
| `POST` | `/v1/admissions/{admission_id}/discharge` | Discharge |
| `POST` | `/v1/admissions/{admission_id}/cancel` | Cancel |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `get_occupancy` | Beds, occupied beds and occupancy ratio by ward (aggregates). |

## Run and test

```bash
python scripts/test.py bed_ward          # starts a fresh database for the tests
docker compose up -d --build bed-service
```
