"""Signs in the 200 synthetic patients at the speed the login limiter allows: python tests/load/tokens.py <base url>"""
import json
import os
import pathlib
import sys
import time

import httpx

base, out = sys.argv[1], pathlib.Path(__file__).resolve().parents[2] / ".local/load"
out.mkdir(parents=True, exist_ok=True)
tokens = []
with httpx.Client(base_url=base, timeout=30) as c:
    while len(tokens) < 200:
        r = c.post("/v1/auth/login", json={"username": f"patient{len(tokens) + 1}", "password": os.environ.get("SEED_PASSWORD", "SmartHosp#2026")})
        if r.status_code in (429, 503, 504):
            time.sleep(2)
            continue
        tokens.append(r.raise_for_status().json()["access_token"])
(out / "tokens.json").write_text(json.dumps(tokens))
print(len(tokens), "tokens")
