# Smart Hospital Platform

A hospital built from ten services and seven AI agents, built for Azure Container Apps. Patients book by chat, lab results reach the doctor in seconds, and every step can be followed in the dashboards.

> **Synthetic data only.** All patients are made up. The agents support staff and must never be used for real clinical decisions.

![Booking by chat](docs/screenshots/app/work-2-chat-booked.png)

## Demo video

**[Watch the demo (7 minutes, with voice and captions)](https://github.com/ishita2004/CityCare_Milestone3/blob/main/docs/demo-video.mp4)**

It shows the five scenarios and a live fault on the local set-up. The dashboards in it are pictures from Azure and are marked as such. If the player does not start, use [the direct download](https://github.com/ishita2004/CityCare_Milestone3/raw/main/docs/demo-video.mp4).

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
pip install -r common/requirements.txt -r agents/requirements.txt -r services/billing/requirements.txt -r requirements-dev.txt
python scripts/dev_env.py                           # writes local settings and keys to .local/
docker compose up -d --build
```

Open <http://localhost:8088>. Choose a demo account and enter `SmartHosp#2026`. This password is for local use; on Azure a random one is in Key Vault.

`python scripts/demo_day.py` fills the hospital with a made-up working day: patients in beds, people waiting, lab orders and a prescription.

Without a model the agents use their rules. Only the triage agent then gives no suggestion and asks for an assessment in person. The dashboards need Azure Log Analytics and stay empty locally. To use a model, set `AOAI_ENDPOINT` and `AOAI_API_KEY` before you run `scripts/dev_env.py`.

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
| All suites | `docker compose up -d --wait postgres-test`, then `python scripts/test.py` |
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
| [Demo video](docs/demo-video.mp4) | The whole demo in seven minutes |
| [Repository link](docs/evidence/github-link.txt) | Where this project is on GitHub |
| [Demo script](docs/demo.md) | Thirty minutes, step by step, with a live fault |
| [Cost](docs/cost.md) | What it costs, and how to keep it low |
| [Backlog](docs/backlog.md) | Plan, ownership, definition of done, open items |

## Known limits

- The broker is Microsoft's Service Bus **emulator** in a container, and the gateway is our own. The managed Service Bus and API Management are not available in this subscription. Templates for both are in `infra/bicep/`.
- The redeploy on an empty resource group (T10) was not run: we had no right to create a group.
- **The platform no longer runs on Azure.** On 17 December 2026 the owner of the shared resource group deleted the whole group. All Azure results and dashboard pictures were made before that. The demo runs locally. See the [incident report](docs/incident-report.md#real-incident-monitoring-resources-deleted-from-the-shared-resource-group).
- Only drills 2 and 5 have complete, valid results.
- The GitHub workflow has not run on GitHub yet. The same steps were run from a terminal.
- A booking took 0.9 seconds at p95 on Azure for 200 people over the internet; the target is 0.8. At the gateway it was 0.56. The full ten minutes were run on one local computer only: no failed request, p95 1.7 seconds.
- The login limit counts per gateway copy, so two copies allow twice as many attempts. An account locks after ten wrong passwords on any copy.
- Messages to patients are simulated. Nothing is sent by SMS or e-mail.
