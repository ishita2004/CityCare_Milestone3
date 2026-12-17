"""Retrieval: Azure AI Search (hybrid keyword + vector) with a local keyword fallback for tests and offline work."""
import asyncio
import math
import os
import pathlib
import re
import time
from collections import Counter
from functools import lru_cache

from common.config import env
from common.logging import log, warn
from common.telemetry import rag_latency_ms, rag_requests, span

DIR = pathlib.Path(os.environ.get("KNOWLEDGE_DIR") or pathlib.Path(__file__).resolve().parents[2] / "data/knowledge")


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


@lru_cache
def chunks() -> list[dict]:
    """One chunk per section: sections are short and self-contained, so a citation points at exactly one topic."""
    out = []
    for f in sorted(DIR.glob("*.md")):
        _, meta, body = f.read_text(encoding="utf-8").split("---", 2)
        m = dict(line.split(": ", 1) for line in meta.strip().splitlines())
        for sec in body.split("\n## ")[1:]:
            head, text = sec.split("\n", 1)
            out.append({"source": f"{f.stem}#{slug(head)}", "title": f"{m['title']} - {head}", "audience": m["audience"],
                        "document": f.stem, "content": text.strip()})
    return out


_STOP = set("a an and are at be by can do for from have how i in is it me my of on or the to what when where which with you".split())


def words(t: str) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in _STOP]


def local_search(query: str, k: int, documents: tuple[str, ...], audience: str | None) -> list[dict]:
    docs = [c for c in chunks() if (not documents or c["document"] in documents) and (not audience or c["audience"] == audience)]
    tf = [Counter(words(c["title"] + " " + c["content"])) for c in docs]
    df = Counter(w for t in tf for w in t)
    q = words(query)
    score = [sum((t[w] / (t[w] + 1.2)) * math.log(1 + len(docs) / (1 + df[w])) for w in q if w in t) for t in tf]
    best = sorted(zip(score, range(len(docs)), strict=True), reverse=True)[:k]
    return [docs[i] for s, i in best if s > 0]


async def search_azure(query: str, k: int, documents: tuple[str, ...], audience: str | None) -> list[dict]:
    from azure.search.documents.models import VectorizedQuery

    from base.llm import embeddings
    vec = await embeddings().aembed_query(query)
    f = " or ".join(f"document eq '{d}'" for d in documents)
    if audience:
        f = f"({f}) and audience eq '{audience}'" if f else f"audience eq '{audience}'"
    r = await _client().search(search_text=query, vector_queries=[VectorizedQuery(vector=vec, k_nearest_neighbors=k, fields="vector")],
                               top=k, filter=f or None, select=["source", "title", "content", "document", "audience"])
    return [{x: d[x] for x in ("source", "title", "content", "document", "audience")} async for d in r]


@lru_cache
def _client():
    from azure.identity.aio import DefaultAzureCredential
    from azure.search.documents.aio import SearchClient
    return SearchClient(env("SEARCH_ENDPOINT"), env("SEARCH_INDEX", "smarthosp-kb"), DefaultAzureCredential())


async def retrieve(query: str, *, k: int = 3, documents: tuple[str, ...] = (), audience: str | None = None) -> list[dict]:
    """Top passages with a citable source. If Azure AI Search fails, the packaged copy of the same documents is used."""
    start, index = time.perf_counter(), env("SEARCH_INDEX", "smarthosp-kb")
    with span("rag.retrieve", index=index, k=k) as s:
        hits, backend = None, "azure"
        if os.environ.get("SEARCH_ENDPOINT"):
            try:
                hits = await asyncio.wait_for(search_azure(query, k, documents, audience), 8)
            except Exception as e:  # noqa: BLE001 - degrade, never fail the conversation because of search
                warn("rag.fallback_local", error_code=type(e).__name__, dependency="search")
        if hits is None:
            hits, backend = local_search(query, k, documents, audience), "local"
        ms = (time.perf_counter() - start) * 1000
        s.set_attribute("hits", len(hits))
        s.set_attribute("latency_ms", round(ms))
        s.set_attribute("backend", backend)
    rag_latency_ms.record(ms, {"backend": backend})
    rag_requests.add(1, {"result": "hit" if hits else "empty", "backend": backend})
    log("rag.retrieve", hits=len(hits), duration_ms=round(ms), source=backend)
    return hits
