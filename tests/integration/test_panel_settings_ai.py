import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.deps.ai import get_credential_store, get_provider_factory
from core.ai.keys import api_key_ref
from core.ai.provider import FakeLLMProvider, KeyCheck
from core.security.credentials import InMemoryCredentialStore
from core.security.passwords import hash_password
from database.models import LlmCall, Tenant, TenantSettings, User

PASSWORD = "senha-segura-123"
KEY = "sk-ant-api03-SEGREDO-DE-TESTE-9z9z"


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        self.store = InMemoryCredentialStore()
        self.provider = FakeLLMProvider()
        overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
        overrides[get_credential_store] = lambda: self.store
        overrides[get_provider_factory] = lambda: lambda key: self.provider


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    with Session(engine) as s:
        t = Tenant(nome="E", cnpj="11222333000181")
        s.add(t)
        s.flush()
        for papel in ("gestor", "operador"):
            s.add(User(tenant_id=t.id, nome=papel, email=f"{papel}@x.com",
                       hash_senha=hash_password(PASSWORD), papel=papel))  # fmt: skip
        s.commit()
    return Ctx(app_client, engine)


def token(c: TestClient, path: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text)
    assert m
    return str(m[1])


def login(c: TestClient, email: str) -> None:
    r = c.post("/panel/login", data={"email": email, "password": PASSWORD,
                                     "csrf_token": token(c, "/panel/login")})  # fmt: skip
    assert r.status_code == 303


def save(c: TestClient, **fields: str):  # type: ignore[no-untyped-def]
    data = {"model_primary": "claude-haiku-5-5", "model_fallback": "claude-sonnet-5-5",
            "fallback_enabled": "on", "confidence_threshold": "0,85", "monthly_token_cap": "",
            **fields, "csrf_token": token(c, "/panel/settings/ai")}  # fmt: skip
    return c.post("/panel/settings/ai", data=data)


def test_gestor_sees_the_screen_and_the_not_configured_alert(ctx: Ctx) -> None:
    login(ctx.client, "gestor@x.com")
    page = ctx.client.get("/panel/settings/ai")
    assert page.status_code == 200 and "Inteligência artificial" in page.text
    assert "não configurada" in page.text and "IA não configurada" in page.text
    assert "Nenhuma chamada à IA neste mês" in page.text
    home = ctx.client.get("/panel/")
    assert "IA não configurada" in home.text and "/panel/settings/ai" in home.text


def test_operador_cannot_open_the_screen_and_sees_no_ai_alert(ctx: Ctx) -> None:
    login(ctx.client, "operador@x.com")
    assert ctx.client.get("/panel/settings/ai").status_code == 403
    assert "IA não configurada" not in ctx.client.get("/panel/").text


def test_valid_key_is_saved_confirmed_and_never_shown_again(ctx: Ctx) -> None:
    login(ctx.client, "gestor@x.com")
    resp = save(ctx.client, api_key=KEY)
    assert (
        resp.status_code == 303 and resp.headers["location"] == "/panel/settings/ai?saved=1&key=ok"
    )
    page = ctx.client.get(resp.headers["location"])
    assert "Chave válida" in page.text and "····9z9z" in page.text
    assert KEY not in page.text and "SEGREDO-DE-TESTE" not in page.text
    assert "IA não configurada" not in page.text
    with Session(ctx.engine) as s:
        row = s.scalars(select(TenantSettings)).one()
        assert ctx.store.get(api_key_ref(row.tenant_id)) == KEY
        assert row.llm_confidence_threshold == Decimal("0.85")  # comma accepted


def test_rejected_key_shows_the_reason_and_is_not_echoed(ctx: Ctx) -> None:
    ctx.provider.key_check = KeyCheck(
        False, "Chave recusada pela Anthropic (inválida ou sem permissão)"
    )
    login(ctx.client, "gestor@x.com")
    resp = save(ctx.client, api_key=KEY)
    assert resp.status_code == 422 and "Chave recusada pela Anthropic" in resp.text
    assert KEY not in resp.text
    assert ctx.store._data == {}


def test_invalid_threshold_redisplays_with_errors_and_keeps_other_values(ctx: Ctx) -> None:
    login(ctx.client, "gestor@x.com")
    resp = save(ctx.client, confidence_threshold="1,5", model_primary="meu-modelo")
    assert resp.status_code == 422 and "Corrija os campos" in resp.text
    assert 'value="meu-modelo"' in resp.text and "1,5" in resp.text


def test_form_without_csrf_is_forbidden(ctx: Ctx) -> None:
    login(ctx.client, "gestor@x.com")
    assert ctx.client.post("/panel/settings/ai", data={"api_key": KEY}).status_code == 403
    assert ctx.store._data == {}


def test_usage_table_and_alerts_reflect_the_state(ctx: Ctx) -> None:
    with Session(ctx.engine) as s:
        tenant = s.scalars(select(Tenant)).one()
        s.add(TenantSettings(tenant_id=tenant.id, llm_api_key_ref=api_key_ref(tenant.id),
                             llm_key_last4="9z9z", llm_monthly_token_cap=100))  # fmt: skip
        s.add(LlmCall(tenant_id=tenant.id, provider="anthropic", modelo="haiku-x",
                      input_tokens=90, output_tokens=40, status="auth_error"))  # fmt: skip
        s.commit()
    login(ctx.client, "gestor@x.com")
    page = ctx.client.get("/panel/settings/ai").text
    assert "haiku-x" in page and ">90<" in page and ">40<" in page
    assert "recusou a chave" in page and "Limite mensal de tokens" in page
    assert "recusou a chave" in ctx.client.get("/panel/").text
