# Runbook

One entry per alert rule in `alerts/alerts.json`. Every entry answers four questions: what it means, how to confirm it, how to mitigate it, when to escalate.

**Start here for any alert**

1. Open the operations console (`/`, sign in as `sre1`) and look at *Queues and alerts*, then *Dashboards → Platform and Service Health*.
2. Take the correlation id from an affected request and run `queries/01-trace-one-request.kql`.
3. Write down three times: alert fired, cause known, service recovered. They go into the incident report.

Commands use `RG` for the resource group. Container apps are named `shp-<service>`.

| Alert | Severity | Response time |
|---|---|---|
| service-down, critical-lab-late | 1 | 5 minutes, at any hour |
| failure-rate, dead-letter, event-backlog, container-restarts, suspicious-access | 2 | 15 minutes |
| booking-slow, database-pressure, llm-throttled, guardrail-spike, token-budget | 3 | next working hour |

## service-down
- **Meaning** A service sent no telemetry for two and a half minutes, or the public availability test fails.
- **Confirm** `az containerapp replica list -g $RG -n shp-<service>`. Panel *Running replicas*. Query `02-failure-rate-by-service`.
- **Mitigate** Restart: `az containerapp revision restart -g $RG -n shp-<service> --revision <name>`. If the last release caused it, roll back: `python infra/deploy.py apps --only <service> --tag <previous tag>`. If it was scaled to zero: `--min-replicas 1`. Events wait in the queue and are handled after the restart, so nothing is lost while messages are younger than one hour.
- **Escalate** To the platform owner after 15 minutes. Tell the ward staff at once if lab, EMR or notification is affected: critical values must then be phoned.

## failure-rate
- **Meaning** More than 5 percent of the requests of one service end in a 5xx.
- **Confirm** Query `04-errors-by-code`. `DEP_*` points to a service it calls, `DB_ERROR` to the database, `INTERNAL_ERROR` to a code fault.
- **Mitigate** Dependency: follow the entry of that dependency, the circuit breaker protects the caller meanwhile. Database: see *database-pressure*. Code fault after a release: roll back.
- **Escalate** To the service owner when the code is `INTERNAL_ERROR`, or after 30 minutes.

## booking-slow
- **Meaning** The p95 of `POST /v1/appointments` is above 800 ms for 10 minutes.
- **Confirm** Query `07-slow-trace-breakdown` shows which span takes the time: `db.query`, the call to doctor-service, or waiting for a replica.
- **Mitigate** Database: look for locks and a missing index, see *database-pressure*. Load: raise `--max-replicas` of `shp-appointment`. Doctor service slow: restart it; search falls back to the cached slots.
- **Escalate** To the database owner when query time is the cause.

## dead-letter
- **Meaning** A consumer gave up on an event after 5 attempts, or the event was malformed.
- **Confirm** Console *Queues and alerts → Inspect* shows id, type and reason. Query `08-dead-letter-causes`.
- **Mitigate** Reason is a dependency: fix it first, then *Replay valid, discard malformed*. Reason is *malformed*: find the producer by event type, keep the event id, discard. Consumers are idempotent, so a replay is safe.
- **Escalate** To the producer's owner when malformed events repeat. To the clinical lead when a `LabResultReady` or `CriticalLabValueDetected` is affected.

## event-backlog
- **Meaning** The oldest event of a consumer waits for more than 2 minutes.
- **Confirm** Panel *Active messages by consumer*. Is the consumer running? Are its logs full of `event.retry`?
- **Mitigate** Restart the consumer. If it is only slow, add a replica. If the broker lost messages after a restart, resend them: `POST /v1/ops/<service>/outbox/replay` with the event ids.
- **Escalate** After 15 minutes, or at once for `lab-service`, `emr-service` or `agent-orchestrator`.

## critical-lab-late
- **Meaning** A critical value did not reach the doctor in one minute, or nobody acknowledged it in time. **Patient safety comes first.**
- **Confirm** Query `09-critical-alert-timeline`.
- **Mitigate** Phone the ward and the ordering doctor now, then look at the technology: orchestrator job list (`GET /v1/agents/jobs`), lab-results agent, notification service.
- **Escalate** To the doctor on duty immediately.

## container-restarts
- **Meaning** A container restarted more than 3 times in 15 minutes.
- **Confirm** Panel *Container restarts and failures*; `az containerapp logs show -g $RG -n shp-<service> --type system`.
- **Mitigate** Memory: raise it to 1 Gi. Failing probe: check the database and the configuration. New release: roll back.
- **Escalate** To the service owner after one hour.

## database-pressure
- **Meaning** CPU above 85 percent or more than 80 percent of the 150 connections for 10 minutes.
- **Confirm** Two rules watch the server's own metrics; a third reads the log store, which did not receive these metrics in our tests, so the panel *Database CPU and connections* may be empty. Then use `az monitor metrics list --resource <server id> --metric cpu_percent active_connections`. In the database: `SELECT pid, state, wait_event_type, left(query, 80) FROM pg_stat_activity ORDER BY query_start`.
- **Mitigate** End a blocking session with `pg_terminate_backend(pid)`. Reduce replicas of the loudest service. Scale up for a short time: `az postgres flexible-server update --sku-name Standard_B2s`.
- **Escalate** To the database owner when the same query returns.

## llm-throttled
- **Meaning** More than 10 percent of the model calls are throttled or fail.
- **Confirm** Panel *Model errors by code*. 429 is a quota limit, 404 a wrong deployment name, 401 or 403 a missing role.
- **Mitigate** 429: wait, or raise the capacity of the `chat` deployment. 404: correct `CHAT_DEPLOYMENT` and deploy again. The agents keep working with rules and templates meanwhile; booking does not stop.
- **Escalate** To the AI owner after one hour.

## guardrail-spike
- **Meaning** Guardrails block more than 3 times the usual number of requests.
- **Confirm** Query `11-guardrail-trend`. One account or many? Which rule?
- **Mitigate** One account with `injection` or `other_patient`: treat as *suspicious-access*. Many accounts with `diagnosis_request`: a rule may be too strict after a release, compare with the evaluation results.
- **Escalate** To the security officer when one person tries repeatedly. If `red_flag` rises, inform the emergency department.

## suspicious-access
- **Meaning** More than 10 refused requests from one address in 5 minutes, or staff records opened outside working hours by a role that has no night duty.
- **Confirm** Query `10-suspicious-access`. Panels *Forbidden requests by role and service* and *Accounts with the most record access*.
- **Mitigate** Deactivate the account in identity-service. If a token leaked, rotate `jwt-private-key` in Key Vault and restart `shp-identity`: every token becomes invalid.
- **Escalate** To the security officer at once. Keep the logs, do not restart the affected service before they are exported.

## token-budget
- **Meaning** An agent used 80 percent of its daily token budget.
- **Confirm** Panel *Tokens and cost per agent and day*.
- **Mitigate** At 100 percent the agent switches to its rule-based path by itself. Raise `DAILY_TOKEN_BUDGET` only after the cause is known.
- **Escalate** To the AI owner when the use cannot be explained.

## After a broker restart
The emulator keeps messages in its own database and starts empty after a new revision. Events that were already accepted but not delivered are still in each service's outbox table. Find them with query `08` and by comparing published and consumed events, then replay them by id.
