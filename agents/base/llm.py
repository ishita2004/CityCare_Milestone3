"""Azure OpenAI access through LangChain: managed identity, retries, token budget, metrics. Prompts are never logged."""
import asyncio
import datetime as dt
import os
import random
import time
from functools import lru_cache

import openai
from langchain_openai import AzureChatOpenAI, AzureOpenAIEmbeddings
from pydantic import BaseModel

from common.config import env, env_int
from common.errors import AppError
from common.logging import log, warn
from common.telemetry import llm_errors, llm_latency_ms, llm_tokens, span

_used: dict[tuple[str, dt.date], int] = {}


def enabled() -> bool:
    return bool(os.environ.get("AOAI_ENDPOINT"))


def _auth() -> dict:
    if key := os.environ.get("AOAI_API_KEY"):  # local development in containers only
        return {"api_key": key}
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    return {"azure_ad_token_provider": get_bearer_token_provider(_credential(DefaultAzureCredential),
                                                                 "https://cognitiveservices.azure.com/.default")}


@lru_cache
def _credential(cls):
    return cls()


@lru_cache
def model(effort: str = "minimal", max_tokens: int | None = None) -> AzureChatOpenAI:
    """gpt-5-nano is a reasoning model: temperature is fixed by the service, so determinism comes from low effort,
    typed output and the code checks around every answer."""
    return AzureChatOpenAI(azure_endpoint=env("AOAI_ENDPOINT"), azure_deployment=env("CHAT_DEPLOYMENT", "chat"),
                           api_version=env("AOAI_API_VERSION", "2025-04-01-preview"), reasoning_effort=effort, max_retries=0,
                           timeout=25, max_tokens=max_tokens or env_int("MAX_TOKENS_PER_REQUEST", 1500), **_auth())


@lru_cache
def embeddings() -> AzureOpenAIEmbeddings:
    return AzureOpenAIEmbeddings(azure_endpoint=env("AOAI_ENDPOINT"), azure_deployment=env("EMBED_DEPLOYMENT", "embed"),
                                 api_version=env("AOAI_API_VERSION", "2025-04-01-preview"), model="text-embedding-3-small",
                                 max_retries=4, **_auth())


def check_budget(agent: str) -> None:
    key = (agent, dt.datetime.now(dt.UTC).date())
    if _used.get(key, 0) >= env_int("DAILY_TOKEN_BUDGET", 400_000):
        llm_errors.add(1, {"code": "budget", "deployment": env("CHAT_DEPLOYMENT", "chat")})
        raise AppError("LLM_RATE_LIMIT", "daily token budget reached")


def count(agent: str, usage: dict | None, sp=None) -> None:
    tin, tout = (usage or {}).get("input_tokens", 0), (usage or {}).get("output_tokens", 0)
    key = (agent, dt.datetime.now(dt.UTC).date())
    _used[key] = _used.get(key, 0) + tin + tout
    dep = env("CHAT_DEPLOYMENT", "chat")
    for kind, n in (("input", tin), ("output", tout)):
        llm_tokens.add(n, {"deployment": dep, "kind": kind, "agent": agent})
    if sp:
        sp.set_attribute("tokens_in", tin)
        sp.set_attribute("tokens_out", tout)


def translate(e: Exception) -> tuple[AppError, str, bool]:
    """(typed error, metric code, worth retrying)"""
    if isinstance(e, openai.RateLimitError):
        return AppError("LLM_RATE_LIMIT", "model is busy"), "429", True
    if isinstance(e, (openai.APITimeoutError, TimeoutError)):
        return AppError("LLM_TIMEOUT", "model did not answer in time"), "timeout", True
    if isinstance(e, openai.BadRequestError) and "content" in str(e).lower() and "filter" in str(e).lower():
        return AppError("GUARDRAIL_BLOCKED", "stopped by the content filter"), "filter", False
    if isinstance(e, openai.APIConnectionError):
        return AppError("LLM_TIMEOUT", "model is not reachable"), "connection", True
    if isinstance(e, openai.APIStatusError):
        return AppError("LLM_ERROR", "model call failed"), str(e.status_code), e.status_code >= 500
    return AppError("LLM_ERROR", "model answer could not be used"), type(e).__name__, False


async def guarded(agent: str, fn, *, attempts: int = 3):
    """Run one model interaction with span, latency, error metric and backoff. `fn(span)` returns the result."""
    if not enabled():
        raise AppError("LLM_ERROR", "no model configured")
    check_budget(agent)
    dep = env("CHAT_DEPLOYMENT", "chat")
    for attempt in range(1, attempts + 1):
        start = time.perf_counter()
        with span("llm.call", deployment=dep, agent=agent, attempt=attempt) as s:
            try:
                out = await fn(s)
                llm_latency_ms.record((time.perf_counter() - start) * 1000, {"deployment": dep, "agent": agent})
                return out
            except AppError:
                raise
            except Exception as e:  # noqa: BLE001 - every provider error is translated to the taxonomy
                err, code, retry = translate(e)
                llm_errors.add(1, {"code": code, "deployment": dep})
                s.set_attribute("error_code", err.code)
                warn("llm.error", error_code=err.code, reason=code, agent=agent, attempt=attempt, deployment=dep)
                if not retry or attempt == attempts:
                    raise err from e
        await asyncio.sleep(0.6 * 2**attempt + random.random())
    raise AssertionError("unreachable")


async def structured[T: BaseModel](agent: str, system: str, user: str, schema: type[T], effort: str = "minimal") -> T:
    """One typed answer. The schema is enforced by the service (json_schema) and again by pydantic."""
    async def go(s):
        r = await model(effort).with_structured_output(schema, method="json_schema", include_raw=True).ainvoke(
            [("system", system), ("user", user)])
        count(agent, r["raw"].usage_metadata, s)
        if r["parsed"] is None:
            raise ValueError("unparsed")
        return r["parsed"]
    out = await guarded(agent, go)
    log("llm.structured", agent=agent)
    return out
