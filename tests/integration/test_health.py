from collections.abc import Iterator

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from apps.api.main import app
from core.config import Settings, get_settings
from database.models import Tenant

GOOD_DB = "postgresql+psycopg://contabil:contabil@localhost:5432/contabil"
BAD_DB = "postgresql+psycopg://contabil:s3cr3tpass@localhost:1/contabil"
REDIS = "redis://localhost:6379/0"


def client_with(**overrides: object) -> TestClient:
    settings = Settings(_env_file=None, **overrides)  # type: ignore[arg-type]
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    yield
    app.dependency_overrides.clear()


def test_health_ok_with_optional_services_not_configured() -> None:
    resp = client_with(database_url=GOOD_DB, redis_url=REDIS).get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"] == "ok"
    assert body["checks"]["danfse"] == "not_configured"
    assert body["checks"]["rtc_simples"] == "not_configured"


def test_health_503_when_database_down_without_leaking_details() -> None:
    resp = client_with(database_url=BAD_DB, redis_url=REDIS).get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["checks"]["database"] == "unavailable"
    assert body["checks"]["redis"] == "ok"
    for leaked in ("s3cr3tpass", "localhost:1", "contabil@"):
        assert leaked not in resp.text


def test_health_503_when_redis_down() -> None:
    resp = client_with(database_url=GOOD_DB, redis_url="redis://localhost:1/0").get("/health")
    assert resp.status_code == 503
    assert resp.json()["checks"]["redis"] == "unavailable"


def test_health_office_not_configured_keeps_200(engine: Engine) -> None:
    url = engine.url.render_as_string(hide_password=False)
    resp = client_with(database_url=url, redis_url=REDIS).get("/health")
    assert resp.status_code == 200
    assert resp.json()["checks"]["office"] == "not_configured"


def test_health_office_ok_with_single_office(engine: Engine) -> None:
    with Session(engine) as s:
        s.add(Tenant(nome="Escritório", cnpj="11222333000181"))
        s.commit()
    url = engine.url.render_as_string(hide_password=False)
    resp = client_with(database_url=url, redis_url=REDIS).get("/health")
    assert resp.status_code == 200 and resp.json()["checks"]["office"] == "ok"
    with Session(engine) as s:
        s.add(Tenant(nome="Outro", cnpj="11444777000161"))
        s.commit()
    again = client_with(database_url=url, redis_url=REDIS).get("/health")
    assert again.status_code == 200 and again.json()["checks"]["office"] == "not_configured"


DANFSE = "http://danfse:8080"


@pytest.fixture
def generator() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.route(host="testserver").pass_through()
        yield router


def test_danfse_ready_is_ok(generator: respx.MockRouter) -> None:
    route = generator.get(f"{DANFSE}/health/ready").respond(200, json={"status": "ok"})
    resp = client_with(database_url=GOOD_DB, redis_url=REDIS, danfse_url=DANFSE + "/").get(
        "/health"
    )
    assert resp.status_code == 200 and resp.json()["checks"]["danfse"] == "ok"
    assert route.called


@pytest.mark.parametrize("failure", ["503", "timeout"])
def test_danfse_unavailable_keeps_overall_200(generator: respx.MockRouter, failure: str) -> None:
    route = generator.get(f"{DANFSE}/health/ready")
    if failure == "503":
        route.respond(503, json={"status": "unavailable"})
    else:
        route.side_effect = httpx.ConnectTimeout("no answer")
    resp = client_with(database_url=GOOD_DB, redis_url=REDIS, danfse_url=DANFSE).get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok" and resp.json()["checks"]["danfse"] == "unavailable"


RTC = "http://rtc-simples:8082"


def test_rtc_ready_is_ok(generator: respx.MockRouter) -> None:
    route = generator.get(f"{RTC}/api/versao").respond(200, json={"versaoApp": "1.0.2"})
    resp = client_with(database_url=GOOD_DB, redis_url=REDIS, rtc_simples_url=RTC).get("/health")
    assert resp.status_code == 200 and resp.json()["checks"]["rtc_simples"] == "ok"
    assert route.called


def test_rtc_unavailable_keeps_overall_200(generator: respx.MockRouter) -> None:
    generator.get(f"{RTC}/api/versao").mock(side_effect=httpx.ConnectError("down"))
    resp = client_with(database_url=GOOD_DB, redis_url=REDIS, rtc_simples_url=RTC).get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok" and resp.json()["checks"]["rtc_simples"] == "unavailable"
