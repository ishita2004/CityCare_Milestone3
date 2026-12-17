"""The bill explanation step hosted in Foundry Agent Service.

The hosted agent has one MCP tool (claim and tariff rules) and gets the invoice facts in the request. Its answer passes
the same number check as the self-hosted version. `python agents/billing_insurance/foundry.py` creates the agent version.
"""
import asyncio
import os
import pathlib
import sys
from functools import lru_cache

if __name__ == "__main__":
    sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[n]) for n in (2, 1)]

from base import llm
from common.config import env

NAME = "smarthosp-billing"


@lru_cache
def _project():
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential
    return AIProjectClient(endpoint=env("FOUNDRY_ENDPOINT"), credential=DefaultAzureCredential())


def create(instructions: str) -> str:
    """Create a new version of the hosted agent. Without BILLING_MCP_URL it is created without the MCP tool."""
    from azure.ai.projects.models import MCPTool, PromptAgentDefinition
    tools = [MCPTool(server_label="billing_rules", server_url=url, require_approval="never",
                     allowed_tools=["lookup_claim_rules"])] if (url := os.environ.get("BILLING_MCP_URL")) else []
    a = _project().agents.create_version(agent_name=NAME, definition=PromptAgentDefinition(
        model=env("CHAT_DEPLOYMENT", "chat"), instructions=instructions, tools=tools))
    return f"{a.name}:{a.version}"


async def explain(data: str) -> str:
    async def go(s):
        s.set_attribute("host", "foundry")
        client = _project().get_openai_client()
        r = await asyncio.to_thread(lambda: client.responses.create(
            input=f"Explain this bill to the patient.\n{data}", timeout=60,
            extra_body={"agent_reference": {"name": NAME, "type": "agent_reference"}}))
        llm.count("billing-insurance", {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens}, s)
        return r.output_text
    return await llm.guarded("billing-insurance", go, attempts=2)


if __name__ == "__main__":
    from billing_insurance.main import EXPLAIN
    print(create(EXPLAIN))
