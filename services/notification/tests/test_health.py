"""Every service must pass these before anything else is added."""


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_ready(client):
    assert (await client.get("/ready")).status_code == 200


async def test_correlation_id_is_kept_or_created(client):
    assert (await client.get("/health", headers={"x-correlation-id": "c-test-1"})).headers["x-correlation-id"] == "c-test-1"
    assert (await client.get("/health")).headers["x-correlation-id"].startswith("c-")
    # header injection is refused: a malformed id is replaced
    assert (await client.get("/health", headers={"x-correlation-id": "a b;c"})).headers["x-correlation-id"].startswith("c-")


async def test_unknown_route_uses_the_error_format(client):
    r = await client.get("/v1/nope")
    assert r.status_code == 404 and set(r.json()["error"]) == {"code", "message", "correlation_id"}
