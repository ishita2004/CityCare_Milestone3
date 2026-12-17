# Clinical Records (EMR) Service

Encounters, vitals, notes, allergies, orders and prescriptions, the medical record.

Only clinical roles read it. Summaries written by an agent stay a draft until a doctor approves them.

| | |
|---|---|
| Name in the cluster | `emr-service`, container app `shp-emr` |
| Database | `emr`, with its own login |
| Publishes | `EncounterClosed`, `LabOrdered`, `PrescriptionIssued` |
| Consumes | `PatientCheckedIn`, `PatientAdmitted`, `PatientDischarged`, `AdmissionCancelled`, `LabResultReady`, `MedicationDispensed` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/encounters` | Open Encounter |
| `GET` | `/v1/encounters` | List Encounters |
| `POST` | `/v1/encounters/{encounter_id}/start` | Start |
| `GET` | `/v1/encounters/{encounter_id}` | Get Encounter |
| `GET` | `/v1/admissions/{admission_id}/encounter` | Encounter For Admission |
| `POST` | `/v1/encounters/{encounter_id}/vitals` | Add Vitals |
| `POST` | `/v1/encounters/{encounter_id}/notes` | Add Note |
| `PUT` | `/v1/notes/{note_id}` | Amend Note |
| `GET` | `/v1/notes/{note_id}/history` | Note History |
| `GET` | `/v1/patients/{patient_id}/allergies` | Allergies |
| `POST` | `/v1/patients/{patient_id}/allergies` | Add Allergy |
| `GET` | `/v1/patients/{patient_id}/vitals/latest` | Latest Vitals |
| `POST` | `/v1/encounters/{encounter_id}/orders` | Order Tests |
| `POST` | `/v1/prescriptions` | Prescribe |
| `GET` | `/v1/prescriptions/{prescription_id}` | Get Prescription |
| `POST` | `/v1/encounters/{encounter_id}/close` | Close |
| `POST` | `/v1/encounters/{encounter_id}/summaries` | Save Draft |
| `POST` | `/v1/summaries/{summary_id}/decision` | Decide Summary |
| `GET` | `/v1/patients/{patient_id}/summary` | Patient Summary |
| `GET` | `/v1/triage-notes` | List Triage |
| `POST` | `/v1/triage-notes` | Add Triage |
| `POST` | `/v1/triage-notes/{note_id}/decision` | Decide Triage |
| `GET` | `/v1/operations/waiting-times` | Waiting Times |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `get_encounter_record` | Recorded facts of one encounter: allergies, vitals, notes, orders, results and prescriptions. |
| `get_vitals` | Latest recorded vitals of a patient. |
| `get_allergies` | Recorded allergies of a patient. |
| `get_prescription_items` | Items of one prescription. |
| `create_triage_note` | Store a triage suggestion for a nurse to accept or override. |
| `save_summary_draft` | Save a draft summary. It has no effect until a doctor approves it. |
| `get_waiting_times` | Current outpatient queue and average waiting time by department (aggregates). |

## Run and test

```bash
python scripts/test.py emr          # starts a fresh database for the tests
docker compose up -d --build emr-service
```
