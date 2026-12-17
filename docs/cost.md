# Cost

No invoice figures are available yet: Azure shows cost with a delay of about a day. This page lists what is running and what keeps it cheap.

| Part | Size | Charged |
|---|---|---|
| Container Apps | 19 apps, most with 0.25 CPU and 0.5 GB; gateway, appointment and doctor with 0.5 CPU and 1 GB; gateway and appointment run twice. One broker with 1.5 CPU and 3 GB | By the second while running |
| PostgreSQL | Smallest burstable server | By the hour while running |
| Container registry, storage, Key Vault | Basic or pay per use | Small fixed or per use |
| Log Analytics | Daily cap | Per GB |
| Models | gpt-5-nano, text-embedding-3-small | Per token. The last evaluation round used 314,000 tokens, 0.03 USD |
| AI Search | One index in a service that already existed | No extra fee |

Limits in place: a monthly budget of 25 (subscription currency) with alerts, a daily token budget per agent, a token limit per request, and the daily cap on logs.

**Stop the hourly cost after a demo:** `python infra/deploy.py scale 0`. Start again with `scale 1`. Azure starts a stopped database by itself after seven days, so delete the project when it is no longer needed: `python infra/deploy.py destroy --yes`.
