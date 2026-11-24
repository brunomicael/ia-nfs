import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from core.security.passwords import hash_password
from database.models import AuditLog, Tenant, User

PASSWORD = "senha-segura-123"


@pytest.fixture
def users(engine: Engine) -> None:
    with Session(engine) as s:
        tenant = Tenant(nome="Escritório", cnpj="11222333000181")
        s.add(tenant)
        s.flush()
        for papel in ("gestor", "operador"):
            s.add(
                User(
                    tenant_id=tenant.id,
                    nome=papel.title(),
                    email=f"{papel}@x.com",
                    hash_senha=hash_password(PASSWORD),
                    papel=papel,
                )  # fmt: skip
            )
        s.commit()


def csrf_of(client: TestClient, path: str = "/panel/login") -> str:
    html = client.get(path).text
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def login(client: TestClient, email: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    token = csrf_of(client)
    return client.post(
        "/panel/login", data={"email": email, "password": password, "csrf_token": token}
    )


def test_login_ok_and_session_cookie_flags(app_client: TestClient, users: None) -> None:
    resp = login(app_client, "gestor@x.com")
    assert resp.status_code == 303 and resp.headers["location"] == "/panel/"
    cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert "Olá, Gestor" in app_client.get("/panel/").text


def test_login_failures_share_one_generic_message(app_client: TestClient, users: None) -> None:
    wrong_pw = login(app_client, "gestor@x.com", "errada")
    unknown = login(app_client, "naoexiste@x.com")
    assert wrong_pw.status_code == unknown.status_code == 401
    msg = re.search(r'class="errors">([^<]+)<', wrong_pw.text)
    assert msg and msg.group(1) in unknown.text
    assert "user_id" not in (app_client.cookies.get("session") or "")
    assert app_client.get("/panel/").status_code == 303  # still anonymous


def test_logout_ends_session(app_client: TestClient, users: None) -> None:
    login(app_client, "gestor@x.com")
    token = csrf_of(app_client, "/panel/")
    resp = app_client.post("/panel/logout", data={"csrf_token": token})
    assert resp.status_code == 303
    after = app_client.get("/panel/")
    assert after.status_code == 303 and after.headers["location"] == "/panel/login"


def test_panel_redirects_without_session(app_client: TestClient) -> None:
    resp = app_client.get("/panel/")
    assert resp.status_code == 303 and resp.headers["location"] == "/panel/login"


def test_post_without_csrf_token_is_forbidden(app_client: TestClient, users: None) -> None:
    app_client.get("/panel/login")
    resp = app_client.post("/panel/login", data={"email": "gestor@x.com", "password": PASSWORD})
    assert resp.status_code == 403
    bad = app_client.post(
        "/panel/login", data={"email": "gestor@x.com", "password": PASSWORD, "csrf_token": "x"}
    )
    assert bad.status_code == 403


def test_login_is_audited_without_password(
    app_client: TestClient, users: None, engine: Engine
) -> None:
    login(app_client, "gestor@x.com")
    with Session(engine) as s:
        row = s.scalars(select(AuditLog).where(AuditLog.acao == "login")).one()
        assert PASSWORD not in str(row.detalhes) and row.entidade == "users"


def test_header_shows_office_name(app_client: TestClient, users: None) -> None:
    login(app_client, "gestor@x.com")
    header = app_client.get("/panel/").text.split("<main>")[0]
    assert "Escritório" in header
