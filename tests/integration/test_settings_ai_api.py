import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.deps.ai import UnavailableStore, get_credential_store, get_provider_factory
from core.ai.keys import api_key_ref
from core.ai.provider import FakeLLMProvider, KeyCheck
from core.security.credentials import InMemoryCredentialStore, MasterKeyError
from core.security.passwords import hash_password
from database.models import AuditLog, LlmCall, Tenant, TenantSettings, User

PASSWORD = "senha-segura-123"
KEY = "sk-ant-api03-ABCDEFGHIJKLMNOP-wxyz"


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        self.store = InMemoryCredentialStore()
        self.provider = FakeLLMProvider()
        client.app.dependency_overrides[get_credential_store] = lambda: self.store  # type: ignore[attr-defined]
        client.app.dependency_overrides[get_provider_factory] = lambda: lambda key: self.provider  # type: ignore[attr-defined]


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


def login(c: TestClient, email: str) -> dict[str, str]:
    html = c.get("/panel/login").text
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m
    assert c.post("/panel/login", data={"email": email, "password": PASSWORD,
                                        "csrf_token": m[1]}).status_code == 303  # fmt: skip
    return {"X-CSRF-Token": str(c.get("/session").json()["csrf_token"])}


def settings_row(engine: Engine) -> TenantSettings | None:
    with Session(engine) as s:
        return s.scalar(select(TenantSettings))


def test_requires_authentication_and_csrf(ctx: Ctx) -> None:
    assert ctx.client.get("/settings/ai").status_code == 401
    headers = login(ctx.client, "gestor@x.com")
    assert ctx.client.put("/settings/ai", json={"api_key": KEY}).status_code == 403  # no CSRF
    assert ctx.client.get("/settings/ai", headers=headers).status_code == 200


def test_operador_is_forbidden(ctx: Ctx) -> None:
    headers = login(ctx.client, "operador@x.com")
    responses = [
        ctx.client.get("/settings/ai", headers=headers),
        ctx.client.put("/settings/ai", json={"api_key": KEY}, headers=headers),
        ctx.client.get("/settings/ai/usage", headers=headers),
    ]
    assert [r.status_code for r in responses] == [403, 403, 403]
    assert settings_row(ctx.engine) is None and ctx.store._data == {}


def test_initial_state_is_not_configured_with_defaults(ctx: Ctx) -> None:
    body = ctx.client.get("/settings/ai", headers=login(ctx.client, "gestor@x.com")).json()
    assert body["configured"] is False and body["key_last4"] is None
    assert body["model_primary"] == "claude-haiku-5-5" and body["confidence_threshold"] == 0.8


def test_valid_key_goes_to_the_vault_and_never_comes_back(ctx: Ctx) -> None:
    headers = login(ctx.client, "gestor@x.com")
    resp = ctx.client.put("/settings/ai", json={"api_key": KEY}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True and body["key_last4"] == "wxyz"
    assert KEY not in resp.text and KEY not in ctx.client.get("/settings/ai", headers=headers).text
    assert "api_key" not in body
    row = settings_row(ctx.engine)
    assert row and row.llm_api_key_ref == api_key_ref(row.tenant_id) and row.llm_key_last4 == "wxyz"
    assert ctx.store.get(row.llm_api_key_ref) == KEY
    with Session(ctx.engine) as s:  # the key is nowhere in the database
        dump = json.dumps(
            [[str(v) for v in vars(r).values()] for r in s.scalars(select(TenantSettings))]
            + [a.detalhes for a in s.scalars(select(AuditLog))],
            default=str,
        )
        assert KEY not in dump and "ABCDEFGHIJKLMNOP" not in dump
        audit = s.scalars(select(AuditLog).where(AuditLog.acao == "ai_settings_updated")).one()
        assert "api_key" in (audit.detalhes or {})["campos"]
    assert ctx.provider.calls[0] == {"check_key": "claude-haiku-5-5"}  # tested before saving


def test_rejected_key_is_not_saved_and_explains_why(ctx: Ctx) -> None:
    ctx.provider.key_check = KeyCheck(
        False, "Chave recusada pela Anthropic (inválida ou sem permissão)"
    )
    resp = ctx.client.put(
        "/settings/ai", json={"api_key": KEY}, headers=login(ctx.client, "gestor@x.com")
    )
    assert resp.status_code == 422 and "recusada" in resp.json()["detail"]
    assert KEY not in resp.text
    assert ctx.store._data == {}
    row = settings_row(ctx.engine)
    assert row is None or (row.llm_api_key_ref is None and row.llm_key_last4 is None)


def test_unknown_model_is_rejected_before_saving(ctx: Ctx) -> None:
    ctx.provider.key_check = KeyCheck(False, "Modelo 'inventado' não encontrado para esta chave")
    resp = ctx.client.put("/settings/ai", headers=login(ctx.client, "gestor@x.com"),
                          json={"api_key": KEY, "model_primary": "inventado"})  # fmt: skip
    assert resp.status_code == 422 and "não encontrado" in resp.json()["detail"]
    assert ctx.store._data == {}


def test_update_models_and_limits_keeps_the_stored_key(ctx: Ctx) -> None:
    headers = login(ctx.client, "gestor@x.com")
    ctx.client.put("/settings/ai", json={"api_key": KEY}, headers=headers)
    resp = ctx.client.put("/settings/ai", headers=headers, json={
        "model_primary": "modelo-novo", "model_fallback": "modelo-b", "fallback_enabled": False,
        "monthly_token_cap": 500000, "confidence_threshold": 0.9})  # fmt: skip
    body = resp.json()
    assert resp.status_code == 200 and body["configured"] and body["key_last4"] == "wxyz"
    assert (body["model_primary"], body["model_fallback"], body["fallback_enabled"]) == (
        "modelo-novo", "modelo-b", False,
    )  # fmt: skip
    assert (body["monthly_token_cap"], body["confidence_threshold"]) == (500000, 0.9)
    row = settings_row(ctx.engine)
    assert row and ctx.store.get(row.llm_api_key_ref or "") == KEY  # key untouched


@pytest.mark.parametrize("bad", [{"confidence_threshold": 1.5}, {"confidence_threshold": -0.1},
                                 {"monthly_token_cap": 0}, {"monthly_token_cap": -5},
                                 {"model_primary": ""}])  # fmt: skip
def test_invalid_values_are_rejected(ctx: Ctx, bad: dict[str, Any]) -> None:
    resp = ctx.client.put("/settings/ai", json=bad, headers=login(ctx.client, "gestor@x.com"))
    assert resp.status_code == 422


def test_vault_without_master_key_is_a_clear_503(ctx: Ctx) -> None:
    err = MasterKeyError("CREDENTIAL_MASTER_KEY não configurada")
    ctx.client.app.dependency_overrides[get_credential_store] = lambda: UnavailableStore(err)  # type: ignore[attr-defined]
    resp = ctx.client.put(
        "/settings/ai", json={"api_key": KEY}, headers=login(ctx.client, "gestor@x.com")
    )
    assert resp.status_code == 503 and "CREDENTIAL_MASTER_KEY" in resp.json()["detail"]
    assert KEY not in resp.text


def test_usage_sums_the_current_month_by_model(ctx: Ctx) -> None:
    headers = login(ctx.client, "gestor@x.com")
    now = datetime.now(UTC)
    with Session(ctx.engine) as s:
        tenant = s.scalars(select(Tenant)).one()
        calls = [
            ("haiku", 100, 10, now),
            ("haiku", 200, 20, now),
            ("sonnet", 50, 5, now),
            ("haiku", 9999, 9999, now - timedelta(days=45)),
        ]
        for model, i, o, when in calls:
            s.add(
                LlmCall(
                    tenant_id=tenant.id,
                    provider="anthropic",
                    modelo=model,
                    input_tokens=i,
                    output_tokens=o,
                    status="ok",
                    created_at=when,
                )
            )
        s.commit()
    body = ctx.client.get("/settings/ai/usage", headers=headers).json()
    assert body["month"] == now.strftime("%Y-%m") and body["total_tokens"] == 385
    by = {m["model"]: m for m in body["models"]}
    assert by["haiku"] == {"model": "haiku", "calls": 2, "input_tokens": 300, "output_tokens": 30}
    assert by["sonnet"]["calls"] == 1
