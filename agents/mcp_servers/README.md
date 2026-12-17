# MCP servers

| Server | Where it runs | Who may call it | Tools |
|---|---|---|---|
| One per service (`common/mcp.py`) | `http://shp-<service>/mcp`, private | Agents, with the user's or the agent's own token | See the table in `docs/agent-design.md` |
| `billing_rules.py` | `/public/billing-rules/mcp` on the gateway | Anyone; published rules only | `lookup_claim_rules` |

Tools live next to the service that owns the data. A tool is a thin wrapper over the service's own REST endpoint, so an agent passes exactly the same role check, patient check, validation and audit as a person. Each agent has an allow-list (`tools = {...}` in its `main.py`), and `tests/contract` proves that every tool on a list exists.
