"""Deploys everything after infra/foundation.py. Safe to run again; each step can run alone.

    python infra/deploy.py all                 secrets, db, rag, images, broker, apps, monitoring
    python infra/deploy.py images apps --only gateway,emr --tag v2
    python infra/deploy.py scale 0             stop paying for compute (scale 1 starts it again)
    python infra/deploy.py destroy --yes       delete only what carries the tag project=smart-hospital
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import pathlib
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
RG = os.environ.get("RESOURCE_GROUP", "Azure")
SUF = (HERE / ".suffix").read_text().strip()
OUT = {k: v["value"] for k, v in json.loads((HERE / "outputs.json").read_text()).items()}
AZ, DOCKER = shutil.which("az"), shutil.which("docker")
SERVICES = {"identity": "identity", "patient": "patient", "doctor": "doctor_staff", "appointment": "appointment", "emr": "emr", "lab": "lab",
            "pharmacy": "pharmacy", "billing": "billing", "bed": "bed_ward", "notification": "notification"}
AGENTS = ["concierge", "triage", "clinical-docs", "lab-results", "pharmacy-safety", "billing-insurance", "operations"]
DATABASES = [*SERVICES, "orchestrator"]
RAG_AGENTS = ["concierge", "triage", "lab-results", "billing-insurance"]


def run(*a: str, ok: bool = False, **kw) -> str:
    r = subprocess.run(a, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode and not ok:
        sys.exit(f"{' '.join(a[:6])} failed:\n{r.stderr[-3500:]}")
    return r.stdout.strip()


def az(*a: str, **kw) -> str:
    return run(AZ, *a, "--only-show-errors", **kw)


class Vault:
    def __init__(self) -> None:
        self.base = f"https://{OUT['keyVault']}.vault.azure.net/secrets/"
        tok = az("account", "get-access-token", "--resource", "https://vault.azure.net", "--query", "accessToken", "-o", "tsv")
        self.http = httpx.Client(headers={"authorization": f"Bearer {tok}"}, params={"api-version": "7.4"}, timeout=30)

    def get(self, name: str) -> str | None:
        r = self.http.get(self.base + name)
        if r.status_code == 404:
            return None
        return r.raise_for_status().json()["value"]

    def put(self, name: str, value: str) -> str:
        self.http.put(self.base + name, json={"value": value}).raise_for_status()
        return value

    def ensure(self, name: str, make) -> str:
        v = self.get(name)
        return v if v is not None else self.put(name, make())


def step_secrets(a) -> None:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa
    kv = Vault()
    pg_file = HERE / ".secrets-pg"
    pg = kv.ensure("pg-admin-password", lambda: pg_file.read_text().strip())
    master = kv.ensure("service-auth-key", lambda: secrets.token_hex(32))
    pem = lambda: rsa.generate_private_key(65537, 2048).private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()).decode()  # noqa: E731
    kv.ensure("jwt-private-key", pem)
    kv.ensure("field-encryption-key", lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    kv.ensure("patient-ref-key", lambda: secrets.token_hex(32))
    kv.ensure("alert-webhook-key", lambda: secrets.token_urlsafe(32))
    kv.ensure("seed-password", lambda: "Demo-" + secrets.token_urlsafe(12))
    kv.ensure("sql-password", lambda: "Aa1!" + secrets.token_hex(14))
    kv.put("servicebus-connection", "Endpoint=sb://shp-broker;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;")
    kv.put("appinsights-connection", az("monitor", "app-insights", "component", "show", "-g", RG, "-a", f"appi-smarthosp-{SUF}", "--query", "connectionString", "-o", "tsv", ok=True)
           or az("resource", "show", "-g", RG, "-n", f"appi-smarthosp-{SUF}", "--resource-type", "Microsoft.Insights/components", "--query", "properties.ConnectionString", "-o", "tsv"))
    for n in [*SERVICES, "orchestrator", "gateway"]:
        full = {"orchestrator": "agent-orchestrator", "gateway": "gateway"}.get(n, f"{n}-service")
        kv.put(f"client-{n}", hmac.new(master.encode(), full.encode(), hashlib.sha256).hexdigest())
    for n in DATABASES:
        kv.ensure(f"db-{n}", lambda n=n: f"postgresql://svc_{n}:{secrets.token_hex(20)}@{OUT['pgHost']}:5432/{n}?ssl=require")
    if pg_file.exists() and kv.get("pg-admin-password") == pg == pg_file.read_text().strip():
        pg_file.unlink()  # the vault holds the only copy from here on
    print("secrets: in Key Vault", OUT["keyVault"])


def step_db(a) -> None:
    """One database and one login per service; a login can open only its own database."""
    import asyncpg
    kv, server, rule = Vault(), OUT["pgHost"].split(".")[0], "deployer-temporary"
    if az("postgres", "flexible-server", "parameter", "show", "-g", RG, "-s", server, "-n", "max_connections", "--query", "value", "-o", "tsv") != "150":
        az("postgres", "flexible-server", "parameter", "set", "-g", RG, "-s", server, "-n", "max_connections", "-v", "150")
        az("postgres", "flexible-server", "restart", "-g", RG, "-n", server)
    ip = httpx.get("https://api.ipify.org", timeout=15).text.strip()
    az("postgres", "flexible-server", "firewall-rule", "create", "-g", RG, "--server-name", server, "--name", rule, "--start-ip-address", ip, "--end-ip-address", ip)

    async def go() -> None:
        c = None
        for _ in range(20):
            try:
                c = await asyncpg.connect(host=OUT["pgHost"], user="pgadmin", password=kv.get("pg-admin-password"), database="postgres", ssl="require", timeout=15)
                break
            except (OSError, asyncpg.PostgresError, TimeoutError):
                await asyncio.sleep(6)
        assert c, "database not reachable"
        for n in DATABASES:
            pw = kv.get(f"db-{n}").split(":")[2].split("@")[0]
            assert pw.isalnum()
            exists = await c.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", f"svc_{n}")
            await c.execute(f"{'ALTER' if exists else 'CREATE'} ROLE svc_{n} LOGIN PASSWORD '{pw}' CONNECTION LIMIT 30")
            if not await c.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", n):
                await c.execute(f"GRANT svc_{n} TO pgadmin")
                await c.execute(f'CREATE DATABASE "{n}" OWNER svc_{n}')
            await c.execute(f'REVOKE CONNECT ON DATABASE "{n}" FROM PUBLIC')
            own = await asyncpg.connect(host=OUT["pgHost"], user="pgadmin", password=kv.get("pg-admin-password"), database=n, ssl="require", timeout=15)
            await own.execute(f"GRANT ALL ON SCHEMA public TO svc_{n}")  # on Azure the schema belongs to the server administrators
            await own.close()
        await c.close()
    try:
        asyncio.run(go())
    finally:
        az("postgres", "flexible-server", "firewall-rule", "delete", "-g", RG, "--server-name", server, "--name", rule, "--yes")
    print(f"db: {len(DATABASES)} databases with their own login; temporary firewall rule removed")


def step_rag(a) -> None:
    name = OUT["searchEndpoint"].split("//")[1].split(".")[0]
    sid = az("resource", "show", "-g", RG, "-n", name, "--resource-type", "Microsoft.Search/searchServices", "--query", "id", "-o", "tsv")
    key = json.loads(az("rest", "--method", "post", "--url", f"https://management.azure.com{sid}/listAdminKeys?api-version=2023-11-01"))["primaryKey"]
    env = {**os.environ, "SEARCH_ENDPOINT": OUT["searchEndpoint"], "SEARCH_API_KEY": key, "AOAI_ENDPOINT": OUT["aoaiEndpoint"], "PYTHONIOENCODING": "utf-8"}
    print(run(sys.executable, str(ROOT / "agents/rag/ingest.py"), env=env).splitlines()[-1])
    for agent in RAG_AGENTS:  # read access to this one index, nothing else on the service
        pid = az("identity", "show", "-g", RG, "-n", f"id-smarthosp-{agent}-{SUF}", "--query", "principalId", "-o", "tsv")
        az("role", "assignment", "create", "--assignee-object-id", pid, "--assignee-principal-type", "ServicePrincipal", "--role", "Search Index Data Reader",
           "--scope", f"{sid}/indexes/smarthosp-kb")
    print("rag: index smarthosp-kb loaded, 4 agents may read it")


def wanted(a) -> list[str]:
    every = [*SERVICES, "orchestrator", "gateway", *AGENTS]
    return [x for x in every if not a.only or x in a.only.split(",")]


def dockerfile(n: str) -> str:
    return f"services/{SERVICES.get(n, n)}/Dockerfile" if n in SERVICES or n == "gateway" else f"agents/{n.replace('-', '_')}/Dockerfile"


def step_images(a) -> None:
    run(AZ, "acr", "login", "-n", OUT["acrServer"].split(".")[0])
    names = wanted(a)
    if not a.only:
        tag = f"{OUT['acrServer']}/broker:{a.tag}"
        run(DOCKER, "build", "-q", "-t", tag, str(HERE / "broker"))
        run(DOCKER, "push", "-q", tag)

    def one(n: str) -> None:
        tag = f"{OUT['acrServer']}/{n}:{a.tag}"
        run(DOCKER, "build", "-q", "--provenance=false", "-f", dockerfile(n), "-t", tag, ".", cwd=ROOT)
        run(DOCKER, "push", "-q", tag)
        print(f"  pushed {n}:{a.tag}", flush=True)

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one, names))
    print(f"images: {len(names)} pushed")


def bicep(name: str, deployment: str, params: dict) -> dict:
    """Parameters (some are secrets) travel in a temporary file, never on the command line."""
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#", "contentVersion": "1.0.0.0",
                       "parameters": {k: {"value": v} for k, v in params.items()}}, f)
        out = az("deployment", "group", "create", "-g", RG, "-n", deployment, "-f", str(HERE / f"bicep/{name}.bicep"), "-p", "@" + path, "--query", "properties.outputs", "-o", "json")
    finally:
        os.unlink(path)
    return {k: v["value"] for k, v in (json.loads(out or "{}") or {}).items()}


def step_broker(a) -> None:
    bicep("broker", "shp-broker", {"suffix": SUF, "imageTag": a.tag, "sqlPassword": Vault().get("sql-password")})
    print("broker: deployed")


def url() -> str:
    return f"https://shp-gateway.{OUT['envDomain']}"


def step_apps(a) -> None:
    bicep("apps", "shp-apps", {"suffix": SUF, "imageTag": a.tag, "searchEndpoint": OUT["searchEndpoint"], "only": a.only.split(",") if a.only else []})
    (HERE / ".tag").write_text(a.tag)
    for _ in range(60):
        try:
            if httpx.get(url() + "/ready", timeout=10).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(5)
    print("apps:", url())


def step_monitoring(a) -> None:
    bicep("monitoring", "shp-monitoring", {"suffix": SUF, "gatewayUrl": url(), "webhookKey": Vault().get("alert-webhook-key"), "alertEmail": os.environ.get("ALERT_EMAIL", "")})
    print("monitoring: alerts, workbooks, availability tests, budget")


def apps() -> list[str]:
    rows = json.loads(az("containerapp", "list", "-g", RG, "--query", "[?tags.project=='smart-hospital'].name", "-o", "json"))
    return sorted(rows, key=lambda n: (n != "shp-broker", n))


def step_scale(a, n: int) -> None:
    for name in apps():
        az("containerapp", "update", "-g", RG, "-n", name, "--min-replicas", str(n), "--max-replicas", "1" if n == 0 or name == "shp-broker" else "2")
    state = "stop" if n == 0 else "start"
    az("postgres", "flexible-server", state, "-g", RG, "-n", OUT["pgHost"].split(".")[0], ok=True)
    print(f"scale: {n}; database {state}")


def step_destroy(a) -> None:
    ids = json.loads(az("resource", "list", "-g", RG, "--tag", "project=smart-hospital", "--query", "[].id", "-o", "json"))
    print("\n".join(ids))
    if not a.yes:
        sys.exit("nothing deleted: add --yes")
    for group in ("containerApps", "managedEnvironments", ""):  # dependants first
        for i in [i for i in ids if group in i]:
            az("resource", "delete", "--ids", i, ok=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("steps", nargs="+")
    ap.add_argument("--tag", default=(HERE / ".tag").read_text().strip() if (HERE / ".tag").exists() else time.strftime("r%m%d%H%M"))
    ap.add_argument("--only", default="")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    todo = ["secrets", "db", "rag", "images", "broker", "apps", "monitoring"] if a.steps == ["all"] else a.steps
    if todo[0] == "scale":
        return step_scale(a, int(todo[1]))
    for s in todo:
        globals()[f"step_{s}"](a)


if __name__ == "__main__":
    main()
