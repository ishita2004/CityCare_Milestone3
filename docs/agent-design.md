# Agent design note

All agents support staff. None of them makes a clinical decision, and the data is synthetic.

| Agent | Autonomy | Does | Decided by code, not by the model | Person who decides |
|---|---|---|---|---|
| Concierge | L3 after a "yes" | Books, moves, cancels; answers hospital questions | Emergency check, the booking call, the text of the confirmation question | Patient |
| Triage | L1 | Suggests urgency and department | Red flags, vital limits, the disclaimer | Nurse |
| Clinical documentation | L2 | Drafts summaries | Every sentence needs a source; numbers must match it | Doctor |
| Lab results | L3 for the alert, L2 for the text | Alerts the doctor about a critical value; explains results | The alert contains no model text at all | Doctor |
| Pharmacy safety | L1 | Warns about allergy, interaction, dose, stock | All findings come from the reference table | Pharmacist |
| Billing and insurance | L2 | Pre-checks claims, explains bills | Claim rules; amounts must match the invoice | Billing officer |
| Operations | L1 | Daily brief with recommendations | Every figure and threshold | Administrator |

L1 suggests, L2 drafts for approval, L3 acts inside a fixed limit.

## One request through the orchestrator

```mermaid
flowchart LR
  I[Input guard] -->|ok| R[Route] --> A[Agent over A2A] --> O[Output guard]
  I -->|red flag| E[Emergency advice and nurse note]
  I -->|blocked| B[Safe reply]
  O -->|draft| P[Approval: graph pauses] -->|approved| X[Execute] --> U[Audit]
  P -->|rejected or expired| U
  O -->|answer| U
```

The graph is built with LangGraph. Its state is saved in PostgreSQL, so an approval survives a restart. After the timeout an approval expires and is escalated. The action runs with the token of the person who approved it.

Work that starts from an event becomes a row in `agent_job` first. Workers run critical alerts before everything else, retry with a growing pause and move a job to `failed_work` after five attempts.

## Guardrails

1. **Rules on the input**: emergency signs, requests for a diagnosis or a dose, other people's data, prompt injection.
2. **Second check by a small model** on patient text that the rules let pass. It can only make the result stricter. Without a model the rules still work.
3. **Tool allow-list** per agent, with the caller's token. The model can only *propose* a booking.
4. **Output check**: no diagnosis, no dosing advice, no contact details, no number without a source.
5. **Approval** for everything that enters a record.

The second check was added after a test with sentences the rules had never seen: rules alone found 12 of 15 emergencies and 3 of 8 requests for a diagnosis.

## Knowledge base

Eight documents were written for this project, so there are no licence or privacy questions. The public documents are visible to patients, the staff documents only to staff agents.

| Source | Audience | Used by |
|---|---|---|
| hospital-faq, visiting-policy, departments, insurance-policy | public | Concierge |
| triage-protocol | staff | Triage |
| lab-reference | staff | Lab results |
| claim-rules | staff | Billing and insurance |
| drug-reference, drug_rules.json | staff | Pharmacy safety |

They are split by heading into 104 chunks, with the heading as the citation (`visiting-policy#visiting-hours`). Search is hybrid: keywords and vectors together.

## Hosting in Foundry

The bill explanation also runs as a hosted agent in Foundry Agent Service. Its one tool, `lookup_claim_rules`, comes from an MCP server that offers published rules only, because the hosted agent runs outside our private environment. The invoice facts travel in the request, and the answer passes the same number check as the self-hosted version. The comparison is in the [test report](test-report.md).
