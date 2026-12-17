# Backlog, ownership and definition of done

## Ownership

The brief describes a team. This table keeps its five roles, so the work can be handed over; in this project one person, helped by an AI coding assistant, filled all of them.

| Role | Owns | Reviews |
|---|---|---|
| Platform | Bicep, Container Apps, Key Vault, broker, pipeline, cost | Monitoring |
| Core services | identity, patient, doctor, appointment, gateway | Clinical services |
| Clinical and business services | EMR, lab, pharmacy, billing, bed, notification | Core services |
| AI | Agents, orchestrator, guardrails, knowledge base, evaluation | Platform |
| Reliability | Telemetry, dashboards, alerts, runbook, drills, load test | AI |

## Backlog by phase

| Phase | Work | Result |
|---|---|---|
| 1 | Scope, domain boundaries, backlog | This file, `docs/design.md` |
| 2 | Synthetic data, shared library | `data/`, `common/` |
| 3 | Azure foundation | `infra/bicep/foundation.bicep` |
| 4 | Core services | `services/` |
| 5 | Clinical and business services | `services/` |
| 6 | Events, outbox, dead letters | `events/`, `common/events.py` |
| 7 | Gateway and web app | `services/gateway` |
| 8 | Containers | Dockerfile per workload, `docker-compose.yml` |
| 9 | Knowledge base | `data/knowledge`, `agents/rag` |
| 10 | Agents and tools | `agents/` |
| 11 | Orchestration, approvals, chains | `agents/orchestrator` |
| 12 | Guardrails | `agents/guardrails` |
| 13 | Telemetry | `common/telemetry.py`, `common/logging.py` |
| 14 | Dashboards, queries, alerts, runbook | `monitoring/`, `infra/monitoring/` |
| 15 | Pipeline | `.github/workflows/ci-cd.yml` |
| 16 | Tests and evaluation | `tests/`, `agents/evaluation` |
| 17 | Incident drills | `docs/incident-report.md` |
| 18 | Documents and demo | `README.md`, `docs/` |

## Definition of done

A service or agent is done when:

1. Its tests pass, including one refused role and one refused patient.
2. `openapi.json` and the event schemas match the code (`scripts/export_contracts.py --check`).
3. It has `/health` and `/ready`, and stops cleanly.
4. Its requests, events and errors appear in Application Insights under one correlation id.
5. Its logs contain no patient data.
6. It runs as a normal user, with secrets from Key Vault.
7. It runs on Azure and one scenario uses it.

## Not done

| Item | Why |
|---|---|
| Managed Service Bus, API Management, Redis | Not available in this subscription |
| Redeploy on an empty resource group (T10) | No right to create a group |
| GitHub Actions run | Needs the repository to be pushed |
| Operations agent in Microsoft Agent Framework | Optional in the brief, left out |
| Restore the deleted Azure registry, 12 container apps, alerts and workbooks, with the latest release | The whole resource group was deleted on 17 December 2026. Needs a new resource group |
| Repeat drills 1, 3 and 4 | Needs the alerts above |
| Triage suggestion without a model | By design the triage agent then asks for an assessment in person. The other agents have a rule-based answer |
| Pictures of the Application Map, an end-to-end trace and Live Metrics in the Azure portal, and one set per drill | Not taken before the resource group was deleted. The service map table is in the platform dashboard picture |
| Proof that every alert fires | 7 of 12 alert types are in the [alerts picture](screenshots/app/operations-queues-and-alerts.png). Not shown: failure-rate, critical-lab-late, database-pressure, llm-throttled, token-budget |
