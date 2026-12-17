# Identity and Access Service

Signs people and services in and issues RS256 tokens. Publishes the public keys at `/.well-known/jwks.json`, so every service checks tokens on its own.

Passwords are hashed, login is rate limited, and the private key lives only in Key Vault.

| | |
|---|---|
| Name in the cluster | `identity-service`, container app `shp-identity` |
| Database | `identity`, with its own login |
| Publishes | nothing |
| Consumes | nothing |
| Health | `GET /health` (process), `GET /ready` (database and dependencies) |

## Endpoints

The full contract with roles and schemas is in [openapi.json](openapi.json).

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/auth/login` | Login |
| `POST` | `/v1/auth/service-token` | Service Token |
| `GET` | `/v1/auth/me` | Me |
| `GET` | `/v1/roles` | Roles |
| `GET` | `/v1/audit/sign-ins` | Sign Ins |
| `GET` | `/.well-known/openid-configuration` | Metadata |
| `GET` | `/.well-known/jwks.json` | Jwks |
| `GET` | `/v1/ops/failed-work` | List Failed |
| `POST` | `/v1/ops/failed-work/{work_id}/redrive` | Redrive |
| `POST` | `/v1/ops/outbox/replay` | Replay |

## Run and test

```bash
python scripts/test.py identity          # starts a fresh database for the tests
docker compose up -d --build identity-service
```
