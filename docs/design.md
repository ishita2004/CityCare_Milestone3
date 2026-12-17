# Design note

The platform runs a synthetic hospital: ten services, one gateway, seven AI agents and an orchestrator on Azure Container Apps. Staff and patients use one web app. Agents prepare work; people decide.

## Architecture

```mermaid
flowchart LR
  U[Patients and staff] -->|HTTPS| G[Gateway and web app]
  G --> S[10 services]
  G --> O[Agent orchestrator]
  S -->|outbox| B[(Service Bus topics)]
  B --> S
  B --> O
  O -->|A2A| A[7 agents]
  A -->|MCP tools, caller's token| S
  A --> M[Azure OpenAI gpt-5-nano]
  A --> K[(AI Search, knowledge base)]
  A -.-> F[Foundry Agent Service: billing]
  F -.->|public rules only| G
  S --> D[(PostgreSQL, one database per service)]
  S & O & A & G --> T[Application Insights and Log Analytics]
  T --> W[6 workbooks, 12 alerts]
```

Only the gateway has a public address. Services, agents and the broker are reachable inside the environment only.

## Main decisions

| Decision | Why | Price we pay |
|---|---|---|
| One database and one login per service on one PostgreSQL server | Services stay independent, the cost stays low | A server outage stops all of them |
| Outbox table and idempotent consumers | No event is lost when a process dies, none counts twice | One more table and a relay loop per service |
| Booking is synchronous, everything after it is an event | The patient needs an immediate answer; the rest may take seconds | Reminder and record appear slightly later |
| A unique index decides who gets a slot | Correct for any number of replicas, without locks in code | The losers get a 409 and must pick again |
| Tools call the service's own REST API | An agent meets the same role, patient and audit checks as a person | One more hop inside the process |
| Rules decide safety, the model writes text | Emergencies, allergies, doses and amounts must be predictable | Rules need upkeep |
| Every agent has a path without a model | A model outage must not stop a booking | Two code paths to test |
| Small model (gpt-5-nano) with code checks around it | The whole evaluation costs a few cents | Prompts need more structure, see the evaluation |

## Discharge, step by step

```mermaid
sequenceDiagram
  participant N as Nurse
  participant Bed as bed-service
  participant Orc as Orchestrator
  participant Doc as Clinical docs agent
  participant D as Doctor
  participant Bil as billing-service
  participant Not as notification-service
  N->>Bed: discharge
  Bed-->>Orc: PatientDischarged
  Orc->>Doc: draft the summary
  Doc-->>Orc: draft with a source per sentence
  Orc->>D: approval request
  D->>Orc: approve
  Orc->>Bil: create invoice, pre-check the claim
  Bil-->>Not: InvoiceCreated
  Not->>Not: tell patient and billing
```

## Differences from the brief

| Brief | Built | Reason |
|---|---|---|
| Azure Service Bus | Microsoft's Service Bus emulator as a container; same SDK, topics, subscriptions, dead-letter queues | The provider cannot be registered in this subscription. `infra/bicep/servicebus.bicep` creates the managed version |
| API Management | Own gateway: token check, rate limit, routing, security headers | Same reason. `infra/bicep/apim.bicep` holds the policies |
| Azure Cache for Redis | Short cache in the process | Not available here. Each replica has its own copy |
| Own resource group | Shared group `Azure`, resources tagged `project=smart-hospital` | No right to create a group, so acceptance test T10 on an empty group was not run |
| Own AI Search service | One extra index, `smarthosp-kb`, in an existing Basic service | Avoids a second monthly fee. Agents can read this index only |

The emulator keeps messages while it runs, but loses undelivered ones when it restarts. The outbox can send them again: `POST /v1/ops/<service>/outbox/replay`. The emulator's connection key is a public constant, so the broker accepts connections from inside the environment only.

## Security

- Tokens are RS256 with one hour of life. Each service checks them itself and denies by default.
- Patients reach their own record only. Refused attempts are logged with user, resource and reason.
- Every secret is in Key Vault, read through a managed identity per app with access to its own secrets only.
- Telemetry holds a keyed hash instead of the patient id. A log field that is not on the allow-list raises an error in development.
- Images run as a normal user. The pipeline scans them and the repository for secrets.

## Cost

Apps use a quarter of a CPU each, the database is the smallest burstable size, one model serves all agents, and logs have a daily cap. `python infra/deploy.py scale 0` stops everything that costs by the hour. Measured cost is in [cost.md](cost.md).
