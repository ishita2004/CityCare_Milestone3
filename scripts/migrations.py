"""Autogenerate a migration:  python scripts/migrations.py <service dir> "message" [revision id]

Needs an empty scratch database; TEST_PG points at the server (default: the compose PostgreSQL on port 55432).
"""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
svc, msg = sys.argv[1], sys.argv[2]
rev = sys.argv[3] if len(sys.argv) > 3 else None
base = ROOT / ("agents" if svc == "orchestrator" else "services") / svc
env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "agents")]), "DATABASE_URL": f"{os.environ.get('TEST_PG', 'postgresql://postgres:postgres@localhost:55432')}/mig_{svc}"}
subprocess.run([sys.executable, "-m", "common.migrate", "revision", msg, *([rev] if rev else [])], cwd=base, env=env, check=True)
