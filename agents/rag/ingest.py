"""Creates the Azure AI Search index and loads the knowledge base (idempotent).

    SEARCH_ENDPOINT=... AOAI_ENDPOINT=... python agents/rag/ingest.py
"""
import asyncio
import os
import pathlib
import sys

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[2]), str(pathlib.Path(__file__).resolve().parents[1])]

from azure.core.credentials import AzureKeyCredential
from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from rag.knowledge import chunks, slug

from base.llm import embeddings
from common.config import env


async def main() -> None:
    name, endpoint, cred = env("SEARCH_INDEX", "smarthosp-kb"), env("SEARCH_ENDPOINT"), (
        AzureKeyCredential(os.environ["SEARCH_API_KEY"]) if os.environ.get("SEARCH_API_KEY") else DefaultAzureCredential())
    text = SearchFieldDataType.String
    SearchIndexClient(endpoint, cred).create_or_update_index(SearchIndex(name=name, fields=[
        SimpleField(name="id", type=text, key=True), SimpleField(name="source", type=text),
        SearchableField(name="title", type=text), SearchableField(name="content", type=text),
        SimpleField(name="document", type=text, filterable=True), SimpleField(name="audience", type=text, filterable=True),
        SearchField(name="vector", type=SearchFieldDataType.Collection(SearchFieldDataType.Single), searchable=True,
                    vector_search_dimensions=1536, vector_search_profile_name="p")],
        vector_search=VectorSearch(algorithms=[HnswAlgorithmConfiguration(name="h")],
                                   profiles=[VectorSearchProfile(name="p", algorithm_configuration_name="h")])))
    docs = chunks()
    vecs = await embeddings().aembed_documents([d["title"] + "\n" + d["content"] for d in docs])
    r = SearchClient(endpoint, name, cred).upload_documents(
        [{**d, "id": slug(d["source"]), "vector": v} for d, v in zip(docs, vecs, strict=True)])
    print(f"index {name}: {sum(x.succeeded for x in r)}/{len(docs)} chunks from {len({d['document'] for d in docs})} documents")


if __name__ == "__main__":
    asyncio.run(main())
