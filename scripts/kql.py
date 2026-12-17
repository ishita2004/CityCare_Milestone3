"""Runs a KQL query on the project workspace:  python scripts/kql.py "<query>" | file.kql   [--param name=value]"""
import json
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def kql(q: str) -> list[dict]:
    ws = json.loads((ROOT / "infra/outputs.json").read_text())["workspaceId"]["value"]
    tok = subprocess.run([shutil.which("az"), "account", "get-access-token", "--resource", "https://api.loganalytics.io", "--query", "accessToken", "-o", "tsv"], capture_output=True, text=True).stdout.strip()
    import httpx
    r = httpx.post(f"https://api.loganalytics.io/v1/workspaces/{ws}/query", json={"query": q}, headers={"authorization": f"Bearer {tok}"}, timeout=90)
    if r.status_code != 200:
        print("query failed:", r.text[:400], file=sys.stderr)
        return []
    t = r.json()["tables"][0]
    cols = [c["name"] for c in t["columns"]]
    return [dict(zip(cols, row, strict=True)) for row in t["rows"]]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1]
    q = pathlib.Path(a).read_text(encoding="utf-8") if a.endswith(".kql") else a
    for p in sys.argv[3:]:
        k, _, v = p.partition("=")
        q = q.replace(k, v)
    rows = kql(q)
    if rows:
        cols = list(rows[0])
        cells = [[str(r[c] if r[c] is not None else "")[:60] for c in cols] for r in rows[:40]]
        w = [max(len(c), *(len(x[i]) for x in cells)) for i, c in enumerate(cols)]
        for line in ([cols, ["-" * n for n in w], *cells]):
            print("  ".join(x.ljust(n) for x, n in zip(line, w, strict=True)).rstrip())
    print(f"\n{len(rows)} rows")
