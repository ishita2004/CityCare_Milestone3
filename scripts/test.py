"""Run the unit, integration and contract tests of every service, each in its own process (own app, own database).

    python scripts/test.py [service ...]      needs PostgreSQL: docker compose up -d --wait postgres-test
"""
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
targets = [p.parent for p in sorted([*ROOT.glob("services/*/tests"), *ROOT.glob("agents/tests"),
                                     *ROOT.glob("agents/orchestrator/tests"), *ROOT.glob("tests/contract")])]
if len(sys.argv) > 1:
    targets = [t for t in targets if t.name in sys.argv[1:]]
failed, total = [], 0
for t in targets:
    contract = t.name == "tests"
    args = [sys.executable, "-m", "pytest", "contract" if contract else "tests", "-c", str(ROOT / "pyproject.toml"), "--rootdir", str(t)]
    if not contract and t.name != "agents":
        args += ["-p", "common.testing"]
    path = os.pathsep.join([str(t), str(ROOT), str(ROOT / "agents")])
    r = subprocess.run(args, cwd=t, env={**os.environ, "PYTHONPATH": path}, capture_output=True, text=True)
    last = next((x for x in reversed(r.stdout.splitlines()) if re.search(r"passed|failed|error", x)), "no tests ran")
    total += int((re.search(r"(\d+) passed", last) or [0, 0])[1])
    print(f"{'PASS' if r.returncode == 0 else 'FAIL'}  {t.relative_to(ROOT)!s:26} {last}", flush=True)
    if r.returncode:
        failed.append(t.name)
        print(r.stdout[-6000:], r.stderr[-2000:])
print(f"\n{total} tests passed; failing suites: {failed or 'none'}")
sys.exit(bool(failed))
