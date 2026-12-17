# Error catalogue

Every error leaves a service in one format: `{"error": {"code", "message", "correlation_id"}}`. The list lives in `common/errors.py`.
"Retry" says whether a caller may send the same request again.

| Code | HTTP | Retry | Meaning | What the operator does |
|---|---|---|---|---|
| DEP_TIMEOUT | 504 | yes | A called service or tool did not answer in time | Look at the called service first: runbook `failure-rate` |
| DEP_UNAVAILABLE | 503 | yes | A called service is down or its circuit breaker is open | Runbook `service-down` for that service |
| DB_ERROR | 503 | yes | The database refused or lost a connection | Runbook `database-pressure` |
| DB_CONFLICT | 409 | no | A business rule or unique key refused the change, such as a slot that is already taken | Normal in booking. Investigate only a sudden rise |
| EVENT_PUBLISH_FAILED | 503 | yes | The outbox relay cannot reach the broker | Events stay in the outbox. Check the broker; the relay continues by itself |
| EVENT_DEAD_LETTER | 500 | yes | An event was given up after 5 attempts or is malformed | Runbook `dead-letter` |
| AUTH_INVALID | 401 | no | Missing, expired or forged token | Many from one address: runbook `suspicious-access` |
| AUTH_FORBIDDEN | 403 | no | Valid user, but the role or patient scope does not allow it; audited | Same |
| VALIDATION_ERROR | 422 | no | The request does not match the schema | Fix the caller |
| NOT_FOUND | 404 | no | No such record or route | Fix the caller |
| RATE_LIMITED | 429 | yes | The gateway or login limiter slowed the caller down | Wait. Repeated on login: possible password guessing |
| PAYLOAD_TOO_LARGE | 413 | no | Body above the gateway limit | Fix the caller |
| LLM_RATE_LIMIT | 503 | yes | Model quota or the daily token budget is reached | Runbook `llm-throttled` or `token-budget` |
| LLM_TIMEOUT | 504 | yes | The model did not answer in time | Agents fall back to rules; runbook `llm-throttled` |
| LLM_ERROR | 502 | no | Wrong deployment name, missing role or unusable answer | Check `CHAT_DEPLOYMENT` and the role of the agent identity |
| GUARDRAIL_BLOCKED | 400 | no | A safety rule stopped the text; audited | Runbook `guardrail-spike` |
| APPROVAL_EXPIRED | 410 | no | Nobody decided in time | Start the workflow again; check the approval queue |
| CONFIG_ERROR | 500 | no | A setting or secret is missing | Compare the container settings with `infra/bicep/apps.bicep` |
| INTERNAL_ERROR | 500 | no | A code fault | Find the stack trace by correlation id; roll back after a release |
