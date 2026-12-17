# Pharmacy and Inventory Service

Prescription queue, dispensing, stock and reorder alerts.

Dispensing with an open safety warning needs a written reason.

| | |
|---|---|
| Name in the cluster | `pharmacy-service`, container app `shp-pharmacy` |
| Database | `pharmacy`, with its own login |
| Publishes | `MedicationDispensed`, `StockBelowReorderLevel` |
| Consumes | `PrescriptionIssued` |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/pharmacy/queue` | Queue |
| `POST` | `/v1/pharmacy/queue/{prescription_id}/warnings` | Save Warnings |
| `POST` | `/v1/pharmacy/queue/{prescription_id}/verify` | Verify |
| `POST` | `/v1/dispense` | Dispense |
| `GET` | `/v1/stock` | Stock |
| `POST` | `/v1/stock/{drug_id}/restock` | Restock |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `check_stock` | Stock, class, unit strength and maximum daily dose for the given drug ids. |
| `get_stock_alerts` | Drugs at or below their reorder level. |
| `save_prescription_warnings` | Attach safety warnings to a prescription in the pharmacist's queue. Never approves anything. |

## Run and test

```bash
python scripts/test.py pharmacy          # starts a fresh database for the tests
docker compose up -d --build pharmacy-service
```
