# Lab Service

Lab orders, samples, results and critical values.

A result outside the critical limits publishes `CriticalLabValueDetected` in the same transaction.

| | |
|---|---|
| Name in the cluster | `lab-service`, container app `shp-lab` |
| Database | `lab`, with its own login |
| Publishes | `CriticalLabValueDetected`, `LabResultReady` |
| Consumes | `LabOrdered` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/lab/reference-ranges` | Ranges |
| `GET` | `/v1/lab/orders` | Orders |
| `GET` | `/v1/lab/orders/{order_id}` | Get Order |
| `POST` | `/v1/lab/orders/{order_id}/sample` | Sample |
| `POST` | `/v1/lab/orders/{order_id}/results` | Enter Results |
| `GET` | `/v1/lab/alerts` | Alerts |
| `POST` | `/v1/lab/alerts/{alert_id}/sent` | Alert Sent |
| `POST` | `/v1/lab/alerts/{alert_id}/acknowledge` | Acknowledge |
| `POST` | `/v1/lab/orders/{order_id}/explanation` | Save Explanation |
| `POST` | `/v1/lab/explanations/{explanation_id}/decision` | Release |
| `GET` | `/v1/lab/patients/{patient_id}/reports` | Patient Reports |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `get_result` | Results of a lab order with reference ranges and flags computed by the laboratory rules. |
| `get_reference_range` | Reference and critical limits of one test code. |
| `mark_alert_sent` | Record that the ordering doctor has been notified of a critical value. |
| `save_explanation_draft` | Save a patient-friendly explanation as a draft. The patient cannot see it until a doctor releases it. |

## Run and test

```bash
python scripts/test.py lab          # starts a fresh database for the tests
docker compose up -d --build lab-service
```
