# Agent orchestrator

The one way in to all agents. It checks the input, picks the agent, checks the answer, waits for a person where needed, and only then carries out the action.

| | |
|---|---|
| Name in the cluster | `agent-orchestrator`, container app `shp-orchestrator` |
| Database | `orchestrator`: graph state, approvals, jobs, chat history, audit |
| Calls agents | A2A, JSON-RPC `message/send` |
| Contract | [openapi.json](openapi.json) |

| Endpoint | Purpose |
|---|---|
| `POST /v1/chat` | Patient chat, handled by the concierge |
| `POST /v1/workflows/{name}` | Staff tasks: triage, summary, lab-explanation, prescription-check, claim-precheck, bill-explanation, operations-brief |
| `GET /v1/approvals`, `POST /v1/approvals/{id}/decision` | Approval queue |
| `GET /v1/agents`, `GET /v1/agents/jobs` | Agent list and event-triggered work |

Events start work as a row in the job table. Critical lab alerts go first. After five failed attempts a job moves to the failed work list.

Tests: `python scripts/test.py orchestrator`. Design: [docs/agent-design.md](../../docs/agent-design.md).
