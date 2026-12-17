# Smart Hospital API Gateway

The only public address: web app, routing, token check, rate limits, operations console, dead-letter tools.

Replaces API Management in this subscription; `infra/bicep/apim.bicep` has the managed equivalent.

| | |
|---|---|
| Name in the cluster | `gateway`, container app `shp-gateway` |
| Database | none |
| Publishes | nothing |
| Consumes | nothing |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/ops/dashboards` | Index |
| `GET` | `/v1/ops/dashboards/{dashboard_id}` | Dashboard |
| `GET` | `/v1/ops/metrics-summary` | Metrics Summary |
| `GET` | `/v1/ops/queues` | Queues |
| `GET` | `/v1/ops/dead-letters/{consumer}` | Dead Letters |
| `POST` | `/v1/ops/dead-letters/{consumer}/replay` | Replay |
| `POST` | `/v1/ops/drill/malformed-event` | Malformed |

## MCP tools (`/mcp`)

| Tool | Purpose |
|---|---|
| `query_metrics` | Platform figures from a fixed list of approved queries. |

## Run and test

```bash
python scripts/test.py gateway          # starts a fresh database for the tests
docker compose up -d --build gateway
```
