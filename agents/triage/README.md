# Triage Assistant Agent

Triage Assistant Agent (L1). Rules decide emergencies; the model only suggests urgency and department for the rest.

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `assess` |
| Who may call it | nurse, doctor, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_vitals` | emr-service |
| `get_allergies` | emr-service |
| `create_triage_note` | emr-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d triage-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
