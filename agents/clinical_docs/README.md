# Clinical Documentation Agent

Clinical Documentation Agent (L2): drafts encounter and discharge summaries from recorded facts only.

Every statement must cite a recorded fact. Code verifies the citation and the numbers; what fails is dropped, and facts the
model left out are added verbatim. A doctor edits and approves before anything takes effect.

| | |
|---|---|
| A2A endpoint | `POST /a2a` (JSON-RPC `message/send`), card at `/.well-known/agent-card.json` |
| Skills | `draft_summary` |
| Who may call it | doctor, and the system role for event-triggered work |

## MCP tools it may use

| Tool | Served by |
|---|---|
| `get_encounter_record` | emr-service |
| `save_summary_draft` | emr-service |

Any other tool is refused by the allow-list in `base/agent.py`. Every tool call uses the caller's own token.

## Run and test

```
docker compose up -d clinical-docs-agent
python scripts/test.py agents
```

Without a model (`AOAI_ENDPOINT` not set, or the model is down) the agent falls back to its deterministic path.
