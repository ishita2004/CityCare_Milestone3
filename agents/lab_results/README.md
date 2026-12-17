# Lab Results Agent

Lab Results Agent: critical-value alert (L3, no model involved) and patient-friendly explanations (L2, doctor releases).

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `critical_alert`, `explain` |
| Who may call it | doctor, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_result` | lab-service |
| `get_reference_range` | lab-service |
| `mark_alert_sent` | lab-service |
| `save_explanation_draft` | lab-service |
| `notify_doctor` | notification-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d lab-results-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
