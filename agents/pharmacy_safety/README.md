# Pharmacy Safety Agent

Pharmacy Safety Agent (L1): interaction, allergy, dose and stock warnings with a cited source. The pharmacist decides.

Warnings come from structured rules, so none can be missed or invented by a model. The knowledge base supplies the citation
text, and the model only writes a one-paragraph briefing of the warnings that were found.

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `check_prescription` |
| Who may call it | pharmacist, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_prescription_items` | emr-service |
| `get_allergies` | emr-service |
| `check_stock` | pharmacy-service |
| `save_prescription_warnings` | pharmacy-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d pharmacy-safety-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
