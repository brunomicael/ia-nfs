"""Office opt-in of the automatic menu: manager only, CSRF, audited, off by default."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.config import Settings
from database.models import AuditLog
from modules.intake_flow.settings import get_state
from tests.integration.test_clients_api import h, login, seeded  # noqa: F401
from tests.integration.test_panel_clients import gestor, post  # noqa: F401


def test_default_off_toggle_and_audit(
    app_client: TestClient,
    seeded: None,  # noqa: F811
    session: Session,
) -> None:
    tok = login(app_client, "gestor.a@x.com")
    assert app_client.get("/settings/auto-replies").json() == {
        "master_enabled": False, "enabled": False, "active": False,
    }  # fmt: skip
    on = app_client.put("/settings/auto-replies", json={"enabled": True}, headers=h(tok)).json()
    assert on["enabled"] is True and on["active"] is False  # master switch still off
    session.expire_all()
    logs = session.scalars(select(AuditLog).where(AuditLog.acao == "auto_replies_toggled")).all()
    assert (
        len(logs) == 1
        and (logs[0].detalhes or {}).get("de") is False
        and (logs[0].detalhes or {}).get("para") is True
    )


def test_master_and_office_must_both_be_on(session: Session, seeded: None) -> None:  # noqa: F811
    from database.models import Tenant, TenantSettings

    tenant = session.scalars(select(Tenant)).first()
    assert tenant is not None
    settings = Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/d")
    assert get_state(session, tenant.id, settings).active is False
    session.add(TenantSettings(tenant_id=tenant.id, auto_replies_enabled=True))
    session.flush()
    on_office = get_state(session, tenant.id, settings)
    assert on_office.office_enabled and not on_office.active
    assert get_state(
        session, tenant.id, settings.model_copy(update={"auto_replies_enabled": True})
    ).active


def test_operator_forbidden_csrf_and_other_office(app_client: TestClient, seeded: None) -> None:  # noqa: F811
    tok = login(app_client, "gestor.a@x.com")
    assert app_client.put("/settings/auto-replies", json={"enabled": True}).status_code == 403
    op = TestClient(app_client.app, follow_redirects=False)
    ot = login(op, "operador.a@x.com")
    assert (
        op.put("/settings/auto-replies", json={"enabled": True}, headers=h(ot)).status_code == 403
    )
    assert op.get("/settings/auto-replies").status_code == 403
    other = TestClient(app_client.app, follow_redirects=False)
    bt = login(other, "gestor.b@x.com")
    app_client.put("/settings/auto-replies", json={"enabled": True}, headers=h(tok))
    assert other.get("/settings/auto-replies").json()["enabled"] is False  # per office
    assert bt


def test_panel_screen_saves_and_blocks_operator(gestor: TestClient, app_client: TestClient) -> None:  # noqa: F811
    from tests.integration.test_panel_clients import login as panel_login

    page = "/panel/settings/auto-replies"
    assert "desligada" in gestor.get(page).text
    assert post(gestor, page, {"enabled": "on"}, page).status_code == 303
    html = gestor.get(page).text
    assert "checked" in html and "nada é enviado enquanto o ambiente estiver desligado" in html
    op = TestClient(app_client.app, follow_redirects=False)
    panel_login(op, "o@x.com")
    assert op.get(page).status_code == 403
