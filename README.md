# Smart Hospital Platform

A hospital built from ten services and seven AI agents, running on Azure Container Apps. Patients book by chat, lab results reach the doctor in seconds, and every step can be followed in the dashboards.

> **Synthetic data only.** All patients are made up. The agents support staff and must never be used for real clinical decisions.

![Booking by chat](docs/screenshots/app/work-2-chat-booked.png)

## What it does

| You are | You can |
|---|---|
| Patient | Book, move or cancel by chat, read released results and bills |
| Nurse | Check patients in, record vitals, get a triage suggestion, admit and discharge |
| Doctor | Work with the record, approve AI drafts, receive critical lab values |
| Pharmacist, lab, billing | Work through their queue, with safety and claim checks |
| Administrator, operations | See the daily brief, dashboards, queues and alerts |

## Try it on your computer

You need Docker and Python 3.12.

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r common/requirements.txt -r agents/requirements.txt -r requirements-dev.txt
python scripts/dev_env.py                           # writes local settings and keys to .local/
docker compose up -d --build
```

Open <http://localhost:8088>. Choose a demo account and enter `SmartHosp#2026`. This password is for local use; on Azure a random one is in Key Vault.

`python scripts/demo_day.py` fills the hospital with a made-up working day: patients in beds, people waiting, lab orders and a prescription.

Without a model the agents use their rules, so everything still works. To use a model, set `AOAI_ENDPOINT` and `AOAI_API_KEY` before you run `scripts/dev_env.py`.

## Deploy to Azure

```bash
az login
export RESOURCE_GROUP=<your group>
python infra/foundation.py --with-models     # registry, vault, database, logs, environment, models
python infra/deploy.py all                   # secrets, databases, knowledge base, images, broker, apps, monitoring
source scripts/seed_password.sh              # demo password and address, for the tests below
python tests/e2e/scenarios.py --base "$BASE_URL"
```

| Task | Command |
|---|---|
| Deploy one service | `python infra/deploy.py images apps --only lab --tag v2` |
| Roll back | `python infra/deploy.py apps --tag <previous tag>` |
| Stop everything that costs by the hour | `python infra/deploy.py scale 0` |
| Start again | `python infra/deploy.py scale 1` |
| Delete the project | `python infra/deploy.py destroy --yes` |

## Test

| What | Command |
|---|---|
| All suites | `python scripts/test.py` |
| Five scenarios | `python tests/e2e/scenarios.py --base "$BASE_URL"` |
| Load, 200 people | `scripts/load_test.sh "$BASE_URL" 200 10` |
| Security | `python tests/security/checks.py --base "$BASE_URL"` |
| Agents | `python agents/evaluation/run.py --variants` |
| Incident drills | `python tests/drills.py` |
| Every dashboard query | `python scripts/check_dashboards.py` |

Results are in the [test report](docs/test-report.md).

## Find your way

| Folder | Content |
|---|---|
| `services/` | Ten services and the gateway, each with a README, tests and `openapi.json` |
| `agents/` | Orchestrator, seven agents, guardrails, knowledge base, MCP, evaluation |
| `common/` | Shared library: security, events, telemetry, errors |
| `events/` | [Event catalogue](events/README.md), schemas, examples |
| `infra/` | Bicep, deployment, workbooks |
| `monitoring/` | [Runbook](monitoring/runbook.md), [error catalogue](monitoring/error_catalogue.md), queries, alerts |
| `data/` | Synthetic data and the knowledge base |
| `docs/` | Design, reports, screenshots |

| Document | Answers |
|---|---|
| [Design note](docs/design.md) | How it is built, and where it differs from the brief |
| [Agent design](docs/agent-design.md) | What each agent may do, and who decides |
| [Test report](docs/test-report.md) | What was tested, with results |
| [Incident report](docs/incident-report.md) | Five drills, one review and one real incident |
| [Walkthrough](docs/walkthrough.md) | Every phase: where to look and what proves it |
| [Screenshots](docs/screenshots/README.md) | The running system, and real command output |
| [Demo script](docs/demo.md) | Ten minutes, step by step |
| [Cost](docs/cost.md) | What it costs, and how to keep it low |
| [Backlog](docs/backlog.md) | Plan, ownership, definition of done, open items |

## Known limits

- The broker is Microsoft's Service Bus **emulator** in a container, and the gateway is our own. The managed Service Bus and API Management are not available in this subscription. Templates for both are in `infra/bicep/`.
- The platform shares a resource group, so the redeploy on an empty group (T10) was not run.
- On 17 December 2026 another account deleted the image registry and most alerts from the shared resource group. The Azure site runs release r6 and may stop at a restart. The latest fixes run locally only. See the [incident report](docs/incident-report.md#real-incident-monitoring-resources-deleted-from-the-shared-resource-group).
- Only drills 2 and 5 have complete, valid results.
- The GitHub workflow has not run on GitHub yet. The same steps were run from a terminal.
- A booking takes 0.9 seconds at p95 for 200 people over the internet; the target is 0.8. At the gateway it is 0.56. The full ten minutes were run on one local computer only, where the p95 was 6.1 seconds.
- The login limit counts per gateway copy, so two copies allow twice as many attempts. An account locks after ten wrong passwords on any copy.
- Messages to patients are simulated. Nothing is sent by SMS or e-mail.
