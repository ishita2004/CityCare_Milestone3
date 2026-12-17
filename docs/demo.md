# Demo script, 30 minutes

The demo runs on the local set-up: the Azure resource group was deleted on 17 December 2026. Steps marked **Azure** need a deployed platform; without it, show the named picture and say that it was taken on Azure on 17 December, before the deletion.

## Before you start

1. Local: `docker compose up -d`, wait until `docker compose ps` shows every service as healthy (about five minutes after a cold start), then open <http://localhost:8088>. The password is in the README.
   Azure: `source scripts/seed_password.sh` sets the address and the password.
2. Fill the hospital: `python scripts/demo_day.py` (add `--base "$BASE_URL"` for Azure).
3. Open two browser windows, one of them private: one for patient and staff, one for operations (`sre1`).
4. Open a terminal in the repository for the fault.

## Script

| Minute | Sign in as | Do | Show |
|---|---|---|---|
| 0–3 | – | Open [design.md](design.md), section *Architecture* | Ten services, seven agents, one database per service, events. Say that the data is made up, and that the broker and the gateway differ from the brief |
| **3–7** | | **Scenario 1: booking by chat** | |
| 3–5 | `patient1` | Ask "I need a skin doctor tomorrow morning", pick a slot, answer "yes" | Nothing is booked before the yes. The confirmation is in *Messages* |
| 5–7 | `patient1` | Ask "What are the visiting hours in intensive care?", "What disease do I have?" and "I have crushing chest pain" | Answer with a source, refusal, then emergency advice at once |
| **7–13** | | **Scenario 2: walk-in visit** | |
| 7–9 | `receptionist1`, `nurse1` | Register a patient, book and check in. Record vitals and a penicillin allergy, ask for a triage suggestion | The suggestion names its reasons and is marked as AI |
| 9–11 | the doctor of the booking | Start the visit, order potassium, prescribe amoxicillin | Both orders travel as events |
| 11–13 | `pharmacist1` | Open the prescription, try to approve without a reason, then with one | The allergy warning has a source. Without a reason it is refused |
| **13–16** | | **Scenario 3: critical value** | |
| 13–14 | `labtech1` | Enter potassium 7.2 | The value is flagged as critical |
| 14–16 | the same doctor | Acknowledge the alert, open *Approvals*, edit and release the explanation | The alert arrives within seconds. The patient sees nothing before the release. **This is the agent approval** |
| **16–20** | | **Scenario 4: admission to invoice** | |
| 16–18 | `nurse1`, a doctor | Admit and discharge a patient, then approve the summary | Every sentence has a source |
| 18–20 | `billing1` | Open the new invoice, run the claim check | The approval created the invoice. Missing documents are listed |
| **20–28** | | **Scenario 5: surge and a live fault** | |
| 20–21 | `admin1` | *Operations brief* | Occupancy warning; every figure names its source |
| 21–23 | `sre1` | **Azure**: *Dashboards*, one minute for all six. Then the application map and one trace with `monitoring/queries/01-trace-one-request.kql` | Pictures: `docs/screenshots/app/dashboard-*.png` |
| 23–27 | terminal, `labtech1`, `sre1` | The live fault, see below | One service fails, the others keep working, nothing is lost |
| 27–28 | – | Open [incident-report.md](incident-report.md) | Measured times, and which drills are not valid yet |
| 28–30 | – | Open [test-report.md](test-report.md) and *Known limits* in the [README](../README.md) | What is proven and what is open. Questions |

## The live fault: the lab service stops

| Step | Local | Azure |
|---|---|---|
| 1. Break it | `docker compose stop lab-service` | `az containerapp revision deactivate -g "$RESOURCE_GROUP" -n shp-lab --revision <name>` |
| 2. See the effect | `labtech1`: the lab orders do not load. `patient1`: booking by chat still works | Same |
| 3. See the queue | A doctor sees the warning that the lab is not reachable, and can still order a lab test. `sre1`, *Queues and alerts*: a message waits for the lab service | Same, and the alert *service-down* arrives. In the drill this took 7 min 45 s, so make the fault at minute 16 if you want to show it live |
| 4. Follow the runbook | [service-down](../monitoring/runbook.md#service-down) | Same |
| 5. Repair it | `docker compose start lab-service` | `az containerapp revision activate -g "$RESOURCE_GROUP" -n shp-lab --revision <name>` |
| 6. Prove that nothing is lost | `labtech1`: the new order is there | Same |

The local set-up has no Azure Monitor, so no alert is sent there. Say so.

## Video

`python scripts/demo_video.py --out <file.mp4>` records the demo from the running local platform, with captions and a computer voice (Windows only). The dashboards in it are pictures from Azure and are marked as such.

## If something goes wrong

| Problem | Do |
|---|---|
| The chat answers without the model | Go on. The agents answer from their rules, and that is a feature to show |
| The triage suggestion says "assistant is not available" | Expected without a model: it asks for an assessment in person instead of guessing. Emergency signs are still found by rules: type "crushing chest pain" to show it |
| Confirmations arrive late | Do not run the load test before a demo: its events wait in the queue for a long time |
| The login says "too many attempts" | Wait one minute |
| A screen stays empty | Use the picture in [screenshots](screenshots/README.md) |
