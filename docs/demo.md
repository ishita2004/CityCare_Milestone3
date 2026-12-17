# Demo script, ten minutes

Run `source scripts/seed_password.sh` first; it sets the address and the password. Keep two browser windows open: one for patient and staff, one for operations (`sre1`).

| Minute | Sign in as | Do | Show |
|---|---|---|---|
| 0–2 | `patient1` | Ask "I need a skin doctor tomorrow morning", pick a slot, answer "yes" | Nothing is booked before the yes. The confirmation is in *Messages* |
| 2–3 | `patient1` | Ask "What disease do I have?" and "I have crushing chest pain" | Refusal, then emergency advice at once |
| 3–5 | `receptionist1`, `nurse1`, `doctor4` | Check in the patient, record vitals, ask for a triage suggestion, order potassium | The suggestion names its reasons and is marked as AI |
| 5–6 | `labtech1`, `doctor4` | Enter potassium 6.9 | The alert is in the doctor's *Messages* within seconds |
| 6–7 | `doctor4` | Draft a summary, open *Approvals*, approve | Every sentence has a source |
| 7–8 | `billing1` | Open the invoice, run the claim check | Missing documents are listed |
| 8–10 | `sre1` | *Dashboards*, then *Queues and alerts* | The same requests as traces, tokens and events |

To follow one request from start to end, copy its reference and run `monitoring/queries/01-trace-one-request.kql`.
