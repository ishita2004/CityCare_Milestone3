"""Public, read-only MCP server with the hospital's claim and tariff rules.

The Billing agent that is hosted in Foundry Agent Service runs outside our private environment, so it needs one tool it can
reach from there. This server offers published rules only: no patient data, no writing, no token needed. The gateway serves it
at /public/billing-rules/mcp. All tools that touch patient data stay inside the services at /mcp and need the caller's token.
"""
import asyncio
import os
import pathlib
import re

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from common.logging import log
from common.telemetry import span

PATH = "/public/billing-rules/mcp"
DOCS = pathlib.Path(os.environ.get("KNOWLEDGE_DIR", pathlib.Path(__file__).resolve().parents[2] / "data/knowledge"))
mcp = FastMCP("billing-rules", stateless_http=True, json_response=True, log_level="WARNING", streamable_http_path=PATH,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


def sections() -> dict[str, str]:
    out = {}
    for name in ("claim-rules", "insurance-policy"):
        for part in (DOCS / f"{name}.md").read_text(encoding="utf-8").split("\n## ")[1:]:
            title, _, text = part.partition("\n")
            out[f"{name}#{title.strip().lower().replace(' ', '-')}"] = text.strip()
    return out


@mcp.tool()
async def lookup_claim_rules(topic: str) -> str:
    """Published claim and tariff rules, for example 'fees', 'bed day', 'inpatient claim documents'. Returns text with its source."""
    with span("tool.call", tool="lookup_claim_rules") as s:
        words = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", topic[:200].lower())}
        score = {k: sum(w in f"{k} {v}".lower() for w in words) for k, v in sections().items()}
        best = [k for k in sorted(score, key=score.get, reverse=True) if score[k]][:2]
        s.set_attribute("status", "ok" if best else "empty")
        log("tool.call", tool="lookup_claim_rules", result="ok" if best else "empty")
        return "\n".join(f"[{k}] {sections()[k]}" for k in best) or "No rule found."


def route():
    return mcp.streamable_http_app().routes[0]


async def run() -> None:
    async with mcp.session_manager.run():
        await asyncio.Event().wait()
