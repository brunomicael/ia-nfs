"""Integration fixtures: a throw-away PostgreSQL database migrated with Alembic."""

import os
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from modules.whatsapp.queue import FakeJobQueue

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+psycopg://contabil:contabil@localhost:5432/postgres"
)
BASE_URL = ADMIN_URL.rsplit("/", 1)[0]


def alembic_config(url: str) -> Config:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def recreate_database(name: str) -> str:
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"PostgreSQL not available: {exc}")
    finally:
        admin.dispose()
    return f"{BASE_URL}/{name}"


@pytest.fixture
def empty_db_url() -> str:
    return recreate_database("contabil_test_empty")


@pytest.fixture
def engine() -> Iterator[Engine]:
    url = recreate_database("contabil_test")
    command.upgrade(alembic_config(url), "head")
    eng = create_engine(url)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as s:
        yield s
        s.rollback()


@pytest.fixture
def app_client(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator["TestClient"]:
    """TestClient wired to the migrated test database."""
    from fastapi.testclient import TestClient

    from apps.api.main import app
    from core.config import get_settings
    from database.session import get_session

    monkeypatch.setenv("DATABASE_URL", str(engine.url.render_as_string(hide_password=False)))
    get_settings.cache_clear()

    def override() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as s:
            try:
                yield s
                s.commit()
            except Exception:
                s.rollback()
                raise

    from apps.api.routers.whatsapp import get_job_queue
    from modules.whatsapp.queue import FakeJobQueue

    fake_queue = FakeJobQueue()  # never touch the real Redis queue from API tests
    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_job_queue] = lambda: fake_queue
    app.state.job_queue = fake_queue
    with TestClient(app, follow_redirects=False) as client:
        yield client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def job_queue(app_client: "TestClient") -> "FakeJobQueue":
    """The fake queue the API test client enqueues into."""
    queue: FakeJobQueue = app_client.app.state.job_queue  # type: ignore[attr-defined]
    return queue
