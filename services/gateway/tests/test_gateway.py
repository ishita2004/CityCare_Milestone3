import httpx
import pytest

from app.dashboards import build
from app.main import RateLimiter, resolve, template


@pytest.mark.parametrize("path,svc", [
    ("/v1/patients/P-1", "patient"), ("/v1/patients/P-1/summary", "emr"), ("/v1/patients/P-1/allergies", "emr"),
    ("/v1/slots", "doctor"), ("/v1/slots/search", "appointment"), ("/v1/admissions/A/encounter", "emr"),
    ("/v1/admissions", "bed"), ("/v1/auth/login", "identity"), ("/v1/auth/service-token", None), ("/v1/secret", None),
    ("/v1/patientsX", None), ("/v1/patients/../auth/service-token", None), ("/v1//auth/service-token", None),
    ("/v1/auth/service-token/", None)])
def test_routing_is_an_allow_list(path, svc):
    assert resolve(path) == svc


def test_operation_names_have_no_identifiers():
    assert template("/v1/patients/P-0001/summary") == "/v1/patients/{id}/summary"


def test_rate_limiter_refills():
    r = RateLimiter(60)
    assert [r.allow("a", 0) for _ in range(16)].count(True) == 15
    assert r.allow("a", 1.1) and r.allow("b", 0)


def test_dashboard_parameters():
    assert build("T | where TimeGenerated {TimeRange} | by bin(x, {bin}) '{Service}'", 24, "*") == \
        "T | where TimeGenerated > ago(24h) | by bin(x, 30m) '*'"


@pytest.fixture
def backend(monkeypatch):
    import app.main as m
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True})
    c = httpx.AsyncClient(transport=httpx.MockTransport(h))
    monkeypatch.setattr(m, "client", lambda: c)
    return seen


async def test_401_without_token_and_before_any_backend_call(client, backend):
    r = await client.get("/v1/patients/P-0001")
    assert r.status_code == 401 and not backend


async def test_forwards_identity_and_correlation(client, as_, backend):
    r = await client.get("/v1/patients/P-0001", headers={**as_("doctor"), "x-correlation-id": "c-abc-1"})
    assert r.status_code == 200 and r.headers["x-correlation-id"] == "c-abc-1"
    h = backend[0].headers
    assert h["x-correlation-id"] == "c-abc-1" and h["authorization"].startswith("Bearer")


async def test_body_limit(client, as_, backend):
    r = await client.post("/v1/chat", content=b"x" * 300_000, headers=as_("patient"))
    assert r.status_code == 413 and not backend


async def test_rate_limit_returns_429(client, as_, backend, monkeypatch):
    import app.main as m
    monkeypatch.setattr(m, "api_limit", RateLimiter(20))
    codes = [(await client.get("/v1/doctors", headers=as_("patient", sub="hammer"))).status_code for _ in range(8)]
    assert codes == [200] * 5 + [429] * 3


async def test_service_outage_is_a_clean_503_and_the_breaker_opens(client, as_, monkeypatch):
    import app.main as m

    def down(req):
        raise httpx.ConnectError("x")
    c = httpx.AsyncClient(transport=httpx.MockTransport(down))
    monkeypatch.setattr(m, "client", lambda: c)
    errs = [(await client.get("/v1/wards/occupancy", headers=as_("nurse"))).json()["error"] for _ in range(10)]
    assert errs[0]["code"] == "DEP_UNAVAILABLE" and "circuit open" in errs[-1]["message"]


async def test_ops_need_an_operator(client, as_, backend):
    assert (await client.get("/v1/ops/queues", headers=as_("doctor"))).status_code == 403
    assert (await client.get("/v1/ops/emr/failed-work", headers=as_("doctor"))).status_code == 403
    assert (await client.get("/v1/ops/emr/failed-work", headers=as_("sre"))).status_code == 200


async def test_ui_is_served_with_a_content_policy(client):
    r = await client.get("/")
    assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
