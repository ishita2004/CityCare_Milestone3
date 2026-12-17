"""Contracts between services: event schemas on both sides, OpenAPI conventions, broker topology, MCP allow-lists."""
import ast
import json
import pathlib
import re

import pytest

from common.catalogue import CATALOGUE, FORBIDDEN_FIELDS
from common.events import build_envelope, parse_envelope

ROOT = pathlib.Path(__file__).resolve().parents[2]
TOPO = json.loads((ROOT / "events/topology.json").read_text())["topics"]
SPECS = {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in [*ROOT.glob("services/*/openapi.json"), ROOT / "agents/orchestrator/openapi.json"]}
MAINS = [*ROOT.glob("services/*/app/main.py"), ROOT / "agents/orchestrator/app/main.py"]


@pytest.mark.parametrize("name", CATALOGUE)
def test_example_is_accepted_by_the_real_parser(name):
    doc = json.loads((ROOT / f"events/examples/{name}.json").read_text())
    assert parse_envelope(json.dumps(doc))["event_type"] == name
    assert build_envelope(name, doc["data"])["data"] == doc["data"]


@pytest.mark.parametrize("name", CATALOGUE)
def test_a_missing_field_is_rejected(name):
    doc = json.loads((ROOT / f"events/examples/{name}.json").read_text())
    doc["data"].pop(next(iter(doc["data"])))
    with pytest.raises(Exception):  # noqa: B017 - the type is private to the parser
        parse_envelope(json.dumps(doc))


def test_no_event_carries_identity_or_free_text():
    assert not [n for n, (_, _, f) in CATALOGUE.items() if set(f) & FORBIDDEN_FIELDS]


def test_every_handler_listens_to_a_topic_it_is_subscribed_to():
    for p in MAINS:
        src = p.read_text(encoding="utf-8")
        if "handlers={" not in src:
            continue
        svc = re.search(r'create_app\("([\w-]+)"', src)[1]
        block = src[src.index("handlers={"):]
        for event in re.findall(r'"([A-Z]\w+)":', block):
            assert svc in TOPO[CATALOGUE[event][0]], f"{svc} handles {event} but is not subscribed"


def test_every_published_event_is_in_the_catalogue():
    for p in ROOT.glob("services/*/app/main.py"):
        for event in re.findall(r'emit\(s, "(\w+)"', p.read_text(encoding="utf-8")):
            assert event in CATALOGUE


@pytest.mark.parametrize("name", SPECS)
def test_openapi_conventions(name):
    paths = SPECS[name]["paths"]
    assert "/health" in paths and "/ready" in paths
    for p in paths:
        assert p.startswith(("/v1/", "/health", "/ready", "/.well-known/")), p


def test_agents_only_use_tools_that_exist():
    offered = {}
    for p in [*ROOT.glob("services/*/app/*.py")]:
        src = p.read_text(encoding="utf-8")
        if "ToolServer(" in src:
            for t in re.findall(r"@tools\.tool\(\)\s+async def (\w+)", src):
                offered[t] = p.parts[-3].replace("doctor_staff", "doctor").replace("bed_ward", "bed")
    for p in ROOT.glob("agents/*/main.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "tools" and isinstance(node.value, ast.Dict):
                for tool, svc in ast.literal_eval(node.value).items():
                    assert offered.get(tool) == svc, f"{p.parent.name}: {tool}"
