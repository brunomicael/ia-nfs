from collections.abc import Iterator

import pytest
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
