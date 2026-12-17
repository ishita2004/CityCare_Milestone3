# Billing and Insurance Agent

Billing and Insurance Agent (L2): claim pre-check and plain-language bill explanation.

Runs self-hosted (default) or with the explanation step hosted in Foundry Agent Service (hosted="foundry").

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `precheck`, `explain_bill` |
| Who may call it | billing_officer, patient, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_invoice_details` | billing-service |
| `get_open_charges` | billing-service |
| `precheck_claim` | billing-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d billing-insurance-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
