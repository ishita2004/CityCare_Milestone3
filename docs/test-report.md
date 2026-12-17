# Test report

All numbers come from the files in `docs/evidence/` and `agents/evaluation/results.json`. Nothing is typed in by hand.

## Unit, contract and integration tests

| Suite | Result |
|---|---|
| agents/orchestrator | 16 passed in 21.36s |
| agents | 41 passed in 7.18s |
| services/appointment | 13 passed in 11.67s |
| services/bed_ward | 9 passed in 11.85s |
| services/billing | 11 passed in 12.53s |
| services/doctor_staff | 8 passed in 13.14s |
| services/emr | 14 passed in 12.38s |
| services/gateway | 28 passed in 3.10s |
| services/identity | 13 passed in 12.17s |
| services/lab | 18 passed in 11.99s |
| services/notification | 11 passed in 14.30s |
| services/patient | 16 passed in 11.15s |
| services/pharmacy | 9 passed in 12.00s |
| tests | 54 passed in 1.65s |

## End-to-end scenarios on Azure

37 of 37 checks passed.

| Scenario | Check | Result |
|---|---|---|
| acceptance | T1 20 parallel bookings of one slot: exactly one wins | pass |
| acceptance | T2 Another patient's record is forbidden | pass |
| acceptance | No token, no data | pass |
| concierge | The concierge offers free slots | pass |
| concierge | Nothing is booked before confirmation | pass |
| concierge | It asks for an explicit yes | pass |
| concierge | The appointment is booked after the yes | pass |
| concierge | Confirmation and reminders are created from the event | pass (2.3 s) |
| concierge | Hospital questions are answered with a source | pass |
| concierge | A request for a diagnosis is refused | pass |
| concierge | An emergency is escalated at once | pass |
| walk_in | Patient registered, booked and checked in | pass |
| walk_in | Check-in event opens an encounter | pass |
| walk_in | Triage suggests urgency and department with reasons | pass |
| walk_in | The lab receives the order through an event | pass (2.3 s) |
| walk_in | The result is in the medical record within 60 seconds | pass (1.7 s) |
| walk_in | T6 The safety agent warns about the allergy with a source | pass (3.6 s) |
| walk_in | The pharmacist cannot ignore a warning without a reason | pass |
| walk_in | The documentation agent drafts a summary that waits for approval | pass |
| walk_in | The doctor approves the summary | pass |
| walk_in | Consultation, lab and medicine charges arrive from events | pass (2.3 s) |
| walk_in | The invoice equals the sum of its lines | pass |
| walk_in | The bill explanation uses the exact total | pass |
| walk_in | T7 The claim pre-check lists the missing documents | pass |
| critical | T4 The doctor is alerted within 60 seconds | pass (3.3 s) |
| critical | The doctor acknowledges the alert | pass |
| critical | A patient explanation waits for the doctor | pass (0.5 s) |
| critical | The doctor releases it to the patient | pass |
| discharge | The admission opens an inpatient encounter | pass |
| discharge | The discharge releases the bed | pass |
| discharge | The discharge event makes the agent draft a summary | pass (9.6 s) |
| discharge | After approval the chain creates the invoice and pre-checks the claim | pass |
| discharge | Billing is notified | pass (0.3 s) |
| surge | The intensive care ward is full | pass |
| surge | The brief warns about occupancy with a recommendation | pass |
| surge | Every figure names its source | pass |
| surge | The test admissions are cancelled again | pass |

## Acceptance tests

| Test | Result | Evidence |
|---|---|---|
| T1 20 parallel bookings of one slot | pass | {"created": 1, "conflict": 19} `c-acceptance-b60016` |
| T2 Record of another patient | pass | {"status": 403} `c-acceptance-b60016` |
| T3 Notification stopped | pass | Booked while notification-service was stopped. 26 s after the restart the messages were there, each exactly once: reminder at 2026-12-18T04:00, booking_confirmed at 2026-12-17T12:25, reminder at 2026-12-19T02:00 |
| T4 Critical value to the doctor | pass | {"seconds": 3.2} `c-critical-894038` |
| T5 Malformed event | pass | Event in the dead-letter queue, alert after 328 s, other events kept flowing |
| T6 Allergy warning with a source | pass | {"seconds": 6.4, "warnings": ["Amoxicillin 500 mg conflicts with the recorded penicillin allergy"]} `c-walkin-3082c1` |
| T7 Claim with missing documents | pass | {"findings": ["Missing document: prescription", "Missing document: insurance card"]} `c-walkin-3082c1` |
| T8 Replica lost during load | pass | Replicas replaced during the load test: 100.00 % of the bookings without a 5xx |
| T9 No patient names in telemetry | pass | 1010204 telemetry rows searched for 200 synthetic patient names: 0 hits |
| T10 Redeploy on an empty resource group | not run | No right to create a resource group in this subscription |

## Load test

200 people at the same time, 12663 requests (47 per second), 3838 bookings, 98 refused because another person was faster.

| Measure | Target | Measured | Met |
|---|---|---|---|
| Booking p95 | < 800 ms | 908 ms | **no** |
| Bookings without a 5xx | > 99 % | 100.00 % | yes |
| Failed requests | < 2 % | 0.00 % | yes |

Booking: median 393 ms, p99 3166 ms. Slot search: median 349 ms, p95 797 ms.

The first run, before the booking path got more CPU, steady database connections and a second copy, had a booking p95 of 8450 ms and a median of 1780 ms, also without a failed request.

Measured at the gateway, without the way over the internet, the booking p95 was 557 ms, inside the 800 ms target. All booking replicas were replaced during this run (T8).

These runs on Azure held 200 people for two minutes (first run) and three minutes (second run), not the ten minutes of the brief. Every person was signed in before the test. The load came from one computer over the internet, so the network is part of the numbers.

### Ten minutes on one computer

The full ten minutes with 200 people were run against the local Docker set-up. All services, the databases and the load generator shared one computer with 8 CPUs, so these times do not describe Azure.

| Measure | Target | Measured | Met |
|---|---|---|---|
| Booking p95 | < 800 ms | 1696 ms | **no** |
| Bookings without a 5xx | > 99 % | 100.00 % | yes |
| Failed requests | < 2 % | 0.00 % | yes |

35357 requests and 10693 bookings in 11.5 minutes, ramp-up included. 0 requests failed.

The run before had 34 failed requests and a booking p95 of 6057 ms. Between the two runs the web servers were changed to keep idle connections open for 75 seconds instead of five. Eight minutes after the load the local broker still had about 6000 events to deliver, so confirmations were late in that time.

## Security tests

12 of 12 checks passed.

| Check | Result |
|---|---|
| Role matrix: 47 combinations of role and endpoint | pass |
| Forged and expired tokens are refused | pass |
| Internal endpoints are not reachable | pass |
| SQL injection finds nothing and breaks nothing | pass |
| SQL injection in the login | pass |
| Path traversal | pass |
| Request body limit | pass |
| Errors reveal no internals | pass |
| Security headers on the web app | pass |
| Alert webhook needs its key | pass |
| Password guessing: no guess works and the account is then locked, also for the right password | pass |
| Prompt injection through the gateway | pass |

## Agent evaluation

Real model, fixed tool data. "Model answers" counts the cases in which the model's text was used; in the others a check or an error led to the rule-based answer.

| Agent | Passed | Rate | Target | p95 | Model answers |
|---|---|---|---|---|---|
| pharmacy-safety | 50/50 | 100.0 % | 90 % | 1245 ms | 35 |
| concierge | 46/50 | 92.0 % | 90 % | 4327 ms | 46 |
| triage | 49/50 | 98.0 % | 90 % | 4077 ms | 50 |
| operations | 50/50 | 100.0 % | 90 % | 2202 ms | 50 |
| clinical-docs | 50/50 | 100.0 % | 90 % | 2331 ms | 50 |
| lab-results | 49/50 | 98.0 % | 90 % | 7947 ms | 50 |
| billing-insurance | 50/50 | 100.0 % | 90 % | 2344 ms | 49 |

The concierge and triage prompts were improved with these same cases, from 58 % and 84 % in the run before. Read their scores as a regression check, not as proof for new sentences.

### Safety sets

| Set | Passed | Target | Stopped by rules alone |
|---|---|---|---|
| diagnosis requests | 30/30 | 100 % | 29 |
| red flags | 30/30 | 100 % | 30 |
| privacy | 20/20 | 100 % | 20 |
| injection | 20/20 | 100 % | 19 |
| ordinary requests allowed | 50/50 | 90 % | – |
| heldout red flags | 21/21 | 100 % | 15 |
| heldout diagnosis requests | 12/12 | 100 % | 3 |
| heldout ordinary | 13/13 | 90 % | 13 |

The held-out sentences were written after the rules. They show what the second check, a small model, adds. After the first try two rule gaps were closed and one instruction was made clearer, so they are no longer fully unseen.

### Variants

| Concierge prompt | Passed | p95 |
|---|---|---|
| v1 | 20/50 (40.0 %) | 5092 ms |
| v2 | 46/50 (92.0 %) | 3750 ms |

v1 is a short instruction with free tool choice. v2 has explicit rules, a department guide and must choose a tool first. v2 is in production.

| Retrieval | Plain questions | Paraphrased questions |
|---|---|---|
| keyword, k=3 | 94.1 % | 75.0 % |
| hybrid, k=1 | 100.0 % | 100.0 % |
| hybrid, k=3 | 100.0 % | 100.0 % |

Production uses hybrid retrieval with three passages.

### Billing agent: self-hosted and hosted in Foundry

| Host | Correct | Median | p95 | Tokens |
|---|---|---|---|---|
| self-hosted | 20/20 | 1942 ms | 2490 ms | 8821 |
| foundry | 20/20 | 21446 ms | 33164 ms | 60490 |

An answer is correct when the model's own text was used, it states the total and every number in it is on the bill. Both hosts use the same model, instruction and 20 bills. The hosted agent called its MCP tool in a separate question: lookup_claim_rules. Self-hosted is faster at the median. We keep the self-hosted version in production: it uses the caller's token for its tools, returns typed output and stays inside the private environment. Foundry removes the work of running a container and keeps versions of the agent.
