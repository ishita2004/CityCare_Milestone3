# Patient Service

Master data of patients: registration, contact, consent, preferences, insurance.

The insurance number is encrypted in the database. A patient reads only their own record; a refused attempt is audited.

| | |
|---|---|
| Name in the cluster | `patient-service`, container app `shp-patient` |
| Database | `patient`, with its own login |
| Publishes | `PatientRegistered` |
| Consumes | nothing |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/patients` | Register |
| `GET` | `/v1/patients` | Search |
| `GET` | `/v1/patients/{patient_id}` | Get Patient |
| `PUT` | `/v1/patients/{patient_id}` | Update |
| `GET` | `/v1/patients/{patient_id}/contact` | Contact |
| `GET` | `/v1/patients/{patient_id}/consents` | Consents |
| `PUT` | `/v1/patients/{patient_id}/consents` | Set Consents |
| `GET` | `/v1/patients/{patient_id}/audit` | Access History |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `get_patient_contact` | Preferred reminder channel and language of a patient (masked; no phone number or address is returned). |

## Run and test

```bash
python scripts/test.py patient          # starts a fresh database for the tests
docker compose up -d --build patient-service
```
