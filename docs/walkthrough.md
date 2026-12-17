# Walkthrough of the 18 phases

| Phase | Where to look | Command that proves it |
|---|---|---|
| 1 Scope and design | `docs/design.md`, `docs/backlog.md` | – |
| 2 Data and shared library | `data/`, `common/` | `python scripts/test.py` |
| 3 Azure foundation | `infra/bicep/foundation.bicep` | `az resource list --tag project=smart-hospital -o table` |
| 4–5 Services | `services/` | `python scripts/test.py` |
| 6 Events | `events/README.md` | `python scripts/export_contracts.py --check` |
| 7 Gateway and web app | `services/gateway` | Open the address from `source scripts/seed_password.sh` |
| 8 Containers | Dockerfiles, `docker-compose.yml` | `docker compose up -d --build` |
| 9 Knowledge base | `data/knowledge`, `agents/rag` | `python infra/deploy.py rag` |
| 10–12 Agents, orchestration, guardrails | `agents/`, `docs/agent-design.md` | `python agents/evaluation/run.py --variants` |
| 13–14 Telemetry and dashboards | `monitoring/`, `infra/monitoring/` | `python scripts/check_dashboards.py` |
| 15 Pipeline | `.github/workflows/ci-cd.yml` | Runs after the repository is pushed |
| 16 Tests | `docs/test-report.md` | `python tests/e2e/scenarios.py --base "$BASE_URL"` |
| 17 Incident drills | `docs/incident-report.md` | `python tests/drills.py` |
| 18 Documents and demo | `README.md`, `docs/demo.md` | – |

## Pictures of each step

| Phase | Pictures |
|---|---|
| 3 Azure foundation | [Azure resources](screenshots/steps/01-azure-resources.png) |
| 4–6 Services and events | [All test suites](screenshots/steps/02-tests.png), [lint and contracts](screenshots/steps/03-lint-contracts.png) |
| 7 Gateway and web app | [Every screen](screenshots/README.md) |
| 8 Containers | [Images in the registry](screenshots/steps/04-images.png) |
| 9–12 Agents and guardrails | [Evaluation](screenshots/steps/05-agent-evaluation.png), [asks before booking](screenshots/app/work-1-chat-asks-for-confirmation.png), [answer with source](screenshots/app/work-3-chat-answer-with-source.png), [refusal and emergency](screenshots/app/work-4-chat-refusal-and-emergency.png) |
| 14 Dashboards | [Platform](screenshots/app/dashboard-platform.png), [API](screenshots/app/dashboard-api.png), [clinical](screenshots/app/dashboard-clinical.png), [messaging](screenshots/app/dashboard-messaging.png), [agents](screenshots/app/dashboard-agents.png), [security](screenshots/app/dashboard-security.png) |
| 17 Incident drills | [Queues and alerts](screenshots/app/operations-queues-and-alerts.png) shows the alerts that arrived; times are in [the report](incident-report.md) |
