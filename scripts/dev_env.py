"""Creates .local/*.env with random secrets for docker compose (never committed). Existing secrets are kept.

    python scripts/dev_env.py            optional: AOAI_ENDPOINT + AOAI_API_KEY in the environment enable the model
"""
import base64
import hashlib
import hmac
import json
import os
import pathlib
import secrets

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

OUT = pathlib.Path(__file__).resolve().parents[1] / ".local"
SERVICES = ["identity", "patient", "doctor", "appointment", "emr", "lab", "pharmacy", "billing", "bed", "notification"]


def new() -> dict:
    pem = rsa.generate_private_key(65537, 2048).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                              serialization.NoEncryption()).decode()
    return {"SERVICE_AUTH_KEY": secrets.token_hex(32), "JWT_PRIVATE_KEY": pem.strip().replace("\n", "\\n"),
            "FIELD_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
            "PATIENT_REF_HMAC_KEY": secrets.token_hex(32), "ALERT_WEBHOOK_KEY": secrets.token_urlsafe(24),
            "PG_PASSWORD": secrets.token_hex(16), "SQL_PASSWORD": "Aa1!" + secrets.token_hex(12)}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    f = OUT / "secrets.json"
    s = json.loads(f.read_text()) if f.exists() else new()
    f.write_text(json.dumps(s, indent=1))
    bus = "Endpoint=sb://servicebus;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=SAS_KEY_VALUE;UseDevelopmentEmulator=true;"

    def write(name: str, **kv) -> None:
        (OUT / f"{name}.env").write_text("".join(f"{k}={v}\n" for k, v in kv.items()), newline="\n")

    write("postgres", POSTGRES_PASSWORD=s["PG_PASSWORD"])
    write("broker", MSSQL_SA_PASSWORD=s["SQL_PASSWORD"], ACCEPT_EULA="Y", SQL_SERVER="sql", SQL_WAIT_INTERVAL="15")
    extra = {"identity": ("SERVICE_AUTH_KEY", "JWT_PRIVATE_KEY"), "patient": ("FIELD_ENCRYPTION_KEY",), "notification": ("ALERT_WEBHOOK_KEY",)}
    for n in [*SERVICES, "orchestrator", "gateway"]:
        full = {"orchestrator": "agent-orchestrator", "gateway": "gateway"}.get(n, f"{n}-service")
        kv = {"SERVICE_NAME": full, "PATIENT_REF_HMAC_KEY": s["PATIENT_REF_HMAC_KEY"], "SERVICEBUS_CONNECTION_STRING": bus,
              "SERVICE_CLIENT_SECRET": hmac.new(s["SERVICE_AUTH_KEY"].encode(), full.encode(), hashlib.sha256).hexdigest(),
              **{k: s[k] for k in extra.get(n, ())}}
        if n != "gateway":
            kv |= {"DATABASE_URL": f"postgresql://postgres:{s['PG_PASSWORD']}@postgres:5432/{n}", "SEED_DATA": "true"}
        write(n, **kv)
    write("agent", PATIENT_REF_HMAC_KEY=s["PATIENT_REF_HMAC_KEY"],
          **{k: os.environ[k] for k in ("AOAI_ENDPOINT", "AOAI_API_KEY") if os.environ.get(k)})
    (OUT / "init.sql").write_text("".join(f"CREATE DATABASE {n};\n" for n in [*SERVICES, "orchestrator"]), newline="\n")
    print(f"{len(list(OUT.glob('*.env')))} env files in .local/")


if __name__ == "__main__":
    main()
