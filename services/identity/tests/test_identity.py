import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.main import JWK, KEY

PW = "SmartHosp#2026"


async def login(client, user="doctor1", pw=PW):
    return await client.post("/v1/auth/login", json={"username": user, "password": pw})


async def test_login_returns_a_short_lived_token_with_role_and_scope(client):
    r = await login(client)
    c = jwt.decode(r.json()["access_token"], KEY.public_key(), ["RS256"], audience="smart-hospital")
    assert (r.status_code, c["role"], c["doctor_id"]) == (200, "doctor", "D-01")
    assert 0 < c["exp"] - c["iat"] <= 3600


async def test_wrong_password_and_unknown_user_look_the_same(client):
    a, b = await login(client, pw="nope"), await login(client, "ghost", "nope")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


async def test_account_locks_after_ten_failures(client):
    for _ in range(10):
        await login(client, "nurse1", "bad")
    assert (await login(client, "nurse1")).status_code == 401


async def test_every_persona_can_sign_in(client):
    for u in ("patient1", "receptionist1", "doctor2", "labtech1", "pharmacist1", "billing1", "admin1", "sre1"):
        assert (await login(client, u)).status_code == 200, u


async def test_me_requires_a_valid_token(client, token):
    assert (await client.get("/v1/auth/me")).status_code == 401
    assert (await client.get("/v1/auth/me", headers={"authorization": "Bearer junk"})).status_code == 401
    assert (await client.get("/v1/auth/me", headers=token("doctor", ttl=-10))).status_code == 401
    forged = token("administrator", key=rsa.generate_private_key(65537, 2048))
    assert (await client.get("/v1/auth/me", headers=forged)).status_code == 401
    assert (await client.get("/v1/auth/me", headers=token("doctor"))).json()["role"] == "doctor"


async def test_unsigned_token_is_rejected(client):
    t = jwt.encode({"sub": "x", "role": "administrator", "iat": 1, "exp": 9999999999}, None, "none", {"kid": "test"})
    assert (await client.get("/v1/auth/me", headers={"authorization": f"Bearer {t}"})).status_code == 401


async def test_roles_are_denied_by_default(client, token):
    assert (await client.get("/v1/roles", headers=token("patient"))).status_code == 403
    assert len((await client.get("/v1/roles", headers=token("administrator"))).json()["items"]) == 9


async def test_service_tokens_need_the_derived_secret(client):
    import hashlib
    import hmac
    good = hmac.new(b"test-key", b"lab-service", hashlib.sha256).hexdigest()
    r = await client.post("/v1/auth/service-token", json={"client_id": "lab-service", "client_secret": good})
    assert r.status_code == 200
    r = await client.post("/v1/auth/service-token", json={"client_id": "emr-service", "client_secret": good})
    assert r.status_code == 401


async def test_jwks_has_no_private_parts(client):
    k = (await client.get("/.well-known/jwks.json")).json()["keys"][0]
    assert k == JWK and not {"d", "p", "q"} & set(k)
