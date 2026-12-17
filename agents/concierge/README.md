# Appointment Concierge Agent

Appointment Concierge Agent (L3 after explicit confirmation).

The model understands the request and talks; code controls the action. The model can only *propose* a booking. The booking
tool is called by this module, with confirmed=True, only when the patient's next message is a plain yes.

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `chat` |
| Who may call it | patient, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `search_free_slots` | appointment-service |
| `book_appointment` | appointment-service |
| `reschedule_appointment` | appointment-service |
| `cancel_appointment` | appointment-service |
| `list_my_appointments` | appointment-service |
| `get_patient_contact` | patient-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d concierge-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
