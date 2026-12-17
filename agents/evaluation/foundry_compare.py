"""Bill explanation: self-hosted against hosted in Foundry Agent Service, same bills, same checks.

AOAI_ENDPOINT and FOUNDRY_ENDPOINT must be set. python agents/evaluation/foundry_compare.py [number of bills]
"""
import asyncio
import json
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run as ev  # sets the import paths
from billing_insurance import foundry
from billing_insurance.main import Billing, facts
from guardrails import rules

from base import llm


async def one(inv: dict, host: str) -> tuple[bool, int]:
    a = Billing()
    ev.with_tools(a, {"get_invoice_details": inv})
    t = time.perf_counter()
    r = await a.run("explain_bill", {"invoice_id": inv["id"], "hosted": host}, ev.PATIENT)
    good = r.used_model and f"{inv['total']:.2f}" in r.text.replace(",", "") and not rules.ungrounded_numbers(r.text, facts(inv))
    return good, round((time.perf_counter() - t) * 1000)


async def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    bills, rows = ev.load("golden_billing")[:n], []
    for host in ("self-hosted", "foundry"):
        for k in ev.usage:
            ev.usage[k] = 0
        rs = []
        for b in bills:
            rs.append(await one(b, host))
        ms = sorted(m for _, m in rs)
        rows.append({"host": host, "passed": sum(g for g, _ in rs), "total": n, "p50_ms": round(statistics.median(ms)), "p95_ms": ms[int(n * .95) - 1], "tokens": sum(ev.usage.values())})
        print(rows[-1], flush=True)
    s, f = rows
    tool = await llm.guarded("billing-insurance", lambda sp: asyncio.to_thread(lambda: foundry._project().get_openai_client().responses.create(
        input="Use your tool: what is the bed day rule?", extra_body={"agent_reference": {"name": foundry.NAME, "type": "agent_reference"}})))
    used = [x.name for x in tool.output if x.type == "mcp_call"]
    print("MCP tool used by the hosted agent:", used, "|", tool.output_text[:200])
    text = (f"An answer is correct when the model's own text was used, it states the total and every number in it is on the bill. Both hosts use the same model, instruction and {n} bills. "
            f"The hosted agent called its MCP tool in a separate question: {', '.join(used) or 'no'}. "
            f"{'Self-hosted is faster' if s['p50_ms'] < f['p50_ms'] else 'The hosted agent is faster'} at the median. "
            "We keep the self-hosted version in production: it uses the caller's token for its tools, returns typed output and stays inside the private environment. Foundry removes the work of running a container and keeps versions of the agent.")
    out = ev.ROOT / "docs/evidence/foundry.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "mcp_tool_called": used, "conclusion": text}, indent=1), encoding="utf-8")
asyncio.run(main())
