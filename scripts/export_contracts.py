"""Writes openapi.json of every service and the JSON schema and example of every event.

    python scripts/export_contracts.py [--check]     --check fails when a committed contract is out of date (used in CI)
"""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
check, stale = "--check" in sys.argv, []


def write(path: pathlib.Path, doc) -> None:
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    if check:
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            stale.append(str(path.relative_to(ROOT)))
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


from common.catalogue import CATALOGUE, FORBIDDEN_FIELDS

TYPES = {"abnormal": {"type": "boolean"}, "tests": {"type": "array", "items": {"type": "string"}}, "services": {"type": "array", "items": {"type": "string"}},
         "items": {"type": "array", "items": {"type": "object"}}, "days": {"type": "integer"}, "level": {"type": "integer"}, "reorder_level": {"type": "integer"},
         "amount": {"type": "number"}, "time": {"type": "string", "format": "date-time"}, "slot": {"type": "string", "format": "date-time"}}
EX = {"boolean": False, "integer": 3, "number": 946.5}


def example(field: str):
    t = TYPES.get(field, {"type": "string"})
    if field == "items":
        return [{"drug_id": "DRG-PARA", "quantity": 10}]
    if t["type"] == "array":
        return ["K"] if field == "tests" else ["CONSULT-OPD"]
    if t.get("format"):
        return "2026-12-18T04:30:00+00:00"
    return EX.get(t["type"], {"patient_id": "P-0001", "doctor_id": "D-04", "ward": "general", "department": "dermatology", "test": "K", "encounter_type": "opd"}.get(field, f"{field.split('_')[0].upper()}-EXAMPLE"))


for name, (topic, producer, fields) in CATALOGUE.items():
    env = {"event_id": "3f0c1f6a-0000-4000-8000-000000000001", "event_type": name, "occurred_at": "2026-12-17T09:00:00+00:00", "source": producer, "correlation_id": "c-example"}
    write(ROOT / f"events/schemas/{name}.json", {
        "$schema": "https://json-schema.org/draft/2020-12/schema", "title": name, "description": f"Topic {topic}, published by {producer}", "type": "object",
        "required": ["event_id", "event_type", "occurred_at", "data"],
        "properties": {**{k: {"type": "string"} for k in (*env, "traceparent", "patient_ref")}, "event_type": {"const": name},
                       "data": {"type": "object", "required": list(fields), "properties": {f: TYPES.get(f, {"type": "string"}) for f in fields},
                                "propertyNames": {"not": {"enum": sorted(FORBIDDEN_FIELDS)}}}}})
    write(ROOT / f"events/examples/{name}.json", {**env, "data": {f: example(f) for f in fields}})

CODE = "import json,app.main as m;print('@@'+json.dumps(m.app.openapi()))"
targets = [*sorted(p.parent.parent for p in ROOT.glob("services/*/app/main.py")), ROOT / "agents/orchestrator"]
for d in targets:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(d), str(ROOT), str(ROOT / "agents")]), "DATABASE_URL": "postgresql://x/x", "SERVICE_AUTH_KEY": "x", "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-c", CODE], cwd=d, env=env, capture_output=True, text=True, encoding="utf-8")
    if "@@" not in r.stdout:
        sys.exit(f"{d}: {r.stderr[-800:]}")
    write(d / "openapi.json", json.loads(r.stdout.split("@@")[-1]))
print(f"{len(CATALOGUE)} event schemas, {len(targets)} OpenAPI documents" + (f"; OUT OF DATE: {stale}" if stale else " up to date" if check else " written"))
sys.exit(bool(stale))
