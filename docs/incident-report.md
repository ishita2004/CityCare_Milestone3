# Incident drills and post-incident review

Five faults were made on purpose on Azure with `tests/drills.py`, while a small stream of normal bookings kept running. The times are measured by the script and stored in `docs/evidence/drills.json`.

## Measured times

<!-- times -->
| Drill | Alert | Detected after | Cause known after | Recovered after |
|---|---|---|---|---|
| 1. The lab service stops | service-down | – | 7 min 16 s | 35 s |
| 2. The appointment database answers slowly | booking-slow | 6 min 23 s | 11 s | 1 min 41 s |
| 3. The concierge points to a model deployment that does not exist | llm-throttled | – | 10 min 59 s | 1 min 4 s |
| 4. Twenty requests with forged tokens | suspicious-access | – | 10 min 48 s | 1 s |
| 5. A malformed event reaches four consumers | dead-letter | 5 min 28 s | 14 s | 3 min 2 s |
<!-- /times -->

**How to read this table.** Drills 2 and 5 are valid: both alerts arrived, but later than the five-minute target. In drill 1 the script stopped waiting after seven minutes; Azure shows that the alert fired after 7 min 45 s. The runs of drills 3 and 4 are **not valid**, because the log store was losing data at that time (see the last section). A dash means that no alert was received.

"Detected" is the time from the fault to the alert in the operations console. "Cause known" is the time from the alert to the first query result that names the cause. "Recovered" is the time from the repair to healthy answers.

## Post-incident review: lab service outage (drill 1, first run)

**Summary.** On 17 December 2026 the lab service was stopped for seven minutes. Staff could not open lab orders. No result was lost, because events wait in the queue. The outage alert did not arrive; the fault was found with a query.

**Impact.** Every lab request got a 503 or a 504. Bookings, records and chat kept working.

| Time (UTC) | What happened |
|---|---|
| 11:08:00 | Lab service stopped. Its last telemetry is from this moment |
| 11:15:00 | Seven minutes passed without an alert. The drill script stopped waiting |
| 11:15:06 | The query on failed gateway requests names the lab route |
| 11:15:53 | Lab service started again and healthy |

**Root cause of the late detection.** The rule waited for four minutes of silence and runs every five minutes. Together with the delay of the log store this is longer than our target of five minutes.

**What went well.** The failure stayed inside one service. The first query pointed at the right place. Recovery took 47 seconds.

**What we changed**

| Action | State |
|---|---|
| The rule fires after two and a half minutes of silence | Done |
| Second run with that rule (11:38:19) | Still late: the alert fired at 11:46:04, after 7 min 45 s. The drill script had stopped waiting at 7 minutes, so it counted as missed |
| The rule is checked every minute. Azure refused this for the first query, so the query was made simpler | Done, 11:55 |
| Third run with the one-minute check (12:27:20) | Not valid: the log store was losing data, and the alert had stayed in the state "fired" since 11:46, so a new one could not be sent |

## Finding from the load test

With 200 people at the same time no request failed, but a booking took 8.4 seconds at p95. Traces showed up to 3.3 seconds of waiting for a new database connection, on containers with a quarter of a CPU. The booking path now keeps its connections open, has half a CPU per container and starts with two copies. The result after the change is in the [test report](test-report.md).

## Finding from drills 3 and 4: the cost cap made us blind

**What happened.** At 11:46 the log store reached its daily limit of 1 GB, because the load tests had filled it. It took almost no data until the limit was reset at 12:00. After the reset it still lost most records: at 12:33 Azure accepted 20 of 20 test records with code 200, but only 4 could be found. The containers wrote every record to their own output, so the loss was not in our code.

**Effect.** The platform kept working, and the concierge answered from its rules while its model was missing. But alerts and dashboards could not be trusted. Drills 3 and 4 and the third run of drill 1 fell into this time.

| Action | State |
|---|---|
| Daily limit raised from 1 GB to 10 GB | Done |
| Before a load test, check the size of the logs or lower `TRACE_SAMPLING_RATIO` | Rule for the team |
| If all dashboards go quiet at once, look at the `Operation` table first | Rule for the team |
| Repeat drills 1, 3 and 4 | Open. The alerts must be deployed again first (see the next section). Then `python tests/drills.py --only 1,3,4` |

**Lesson.** A cost cap on logs is also a limit on detection.

## Real incident: monitoring resources deleted from the shared resource group

**What happened.** On 17 December 2026, between 12:33 and 12:41 UTC, another account deleted resources in the shared resource group through the Azure portal. A second round between 13:23 and 13:26 UTC removed 12 of our container apps. Other projects were affected too. We do not know the reason; a general clean-up is likely.

| Item | State at 12:46 UTC |
|---|---|
| Container registry with all images | Deleted |
| Alert notification group | Deleted |
| Alert rules | Only "service down" and "suspicious access" are left, and they have nobody to notify |
| Dashboard workbooks | 2 left. The dashboards in the web app do not depend on them |
| 20 container apps, database, Key Vault, log store | Still there |

| Item | State at 14:32 UTC |
|---|---|
| Container apps | 8 left: notification, operations, orchestrator, lab-results, patient, pharmacy, pharmacy-safety, triage |
| Deleted between 13:23 and 13:26 | gateway, identity, appointment, bed, billing, billing-insurance, broker, clinical-docs, concierge, doctor, emr, lab |
| Container registry, alert notification group | None in the resource group |
| Dashboard workbooks | 1 left |
| Database server, Key Vault, log store | Still there |

**Effect.** The site still answered at 12:46. Since 13:25 it is down: the gateway was its only public address, and sign-in, booking and the broker are gone too. The 8 apps that are left cannot download their image if they restart. Release r7 (staff account in the audit log, corrected administrator menu) could not be published.

**How it was found.** Not by an alert: the upload of the new release was refused. The activity log then showed the deletions. The second round was found by a manual check at 14:32.

| Action | State |
|---|---|
| Get a new, separate resource group | Open |
| Deploy the registry, the 12 apps, alerts and workbooks again from `infra/`, with the latest release | Open, needs the new group. A first try at 15:01 was stopped by the deletion of the group |
| Put a delete lock on the resource group of the project | Proposed |

**Final state.** At 15:02 UTC the owner of the shared resource group deleted the whole group, with the projects of all teams. Nothing of the platform is left on Azure, including its database and logs. The code, the infrastructure templates, the measured results and the pictures are in this repository, and the platform runs locally.

**Lesson.** Monitoring cannot report its own removal. Production needs its own resource group with a delete lock.
