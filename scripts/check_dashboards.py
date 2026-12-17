"""Runs every dashboard panel, alert query and reference query against the workspace:  python scripts/check_dashboards.py"""
import json
import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import kql as k

sys.stdout.reconfigure(encoding="utf-8")
boards = json.loads((ROOT / "monitoring/dashboards.json").read_text(encoding="utf-8"))
boards = boards if isinstance(boards, list) else boards["dashboards"]


def fill(q: str) -> str:
    for a, b in (("{since}", "ago(6h)"), ("{hours}", "6"), ("{bin}", "5m"), ("{grain}", "5m"), ("{Service}", "*"), ("{TimeRange}", "> ago(6h)")):
        q = q.replace(a, b)
    return q


jobs = [(b["id"], p.get("title"), fill(p["kql"])) for b in boards for p in b["panels"] if p.get("kql")]
jobs += [("alert", a["name"], a["query"]) for a in json.loads((ROOT / "monitoring/alerts/alerts.json").read_text(encoding="utf-8"))]
jobs += [("query", p.stem, p.read_text(encoding="utf-8")) for p in sorted((ROOT / "monitoring/queries").glob("*.kql"))]
bad, empty = [], []


def one(j):
    import contextlib
    import io
    e = io.StringIO()
    with contextlib.redirect_stderr(e):
        rows = k.kql(j[2])
    if e.getvalue():
        bad.append((*j[:2], e.getvalue()[:260]))
    elif not rows or all(v in (None, 0, "", "NaN") for r in rows for v in r.values()):
        empty.append(j[:2])


with ThreadPoolExecutor(4) as t:
    list(t.map(one, jobs))
print(f"{len(jobs)} queries: {len(jobs) - len(bad) - len(empty)} with data, {len(empty)} without rows, {len(bad)} broken")
for b in sorted(bad):
    print("BROKEN", *b)
print("no rows:", "; ".join(f"{a}/{b}" for a, b in sorted(empty)))
sys.exit(bool(bad))
