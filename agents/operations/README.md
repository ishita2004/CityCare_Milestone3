# Operations Agent

Operations Agent (L1): daily brief and surge warnings. Every figure carries the tool or query it came from.

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `daily_brief` |
| Who may call it | administrator, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_occupancy` | bed-service |
| `get_waiting_times` | emr-service |
| `get_appointment_stats` | appointment-service |
| `get_stock_alerts` | pharmacy-service |
| `query_metrics` | gateway-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d operations-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
