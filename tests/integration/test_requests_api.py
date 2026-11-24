import re
import uuid

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from database.models import Approval, AuditLog, ServiceRequest
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        with Session(engine) as s:
            self.w = World(s)
            self.dps_request = self.w.request("awaiting_review")
            self.w.draft(self.dps_request)
            self.no_dps_request = self.w.request("awaiting_review", minutes=1)
            self.w.draft(self.no_dps_request, dps=None, errors=["DPS ainda não gerada"])
            self.human = self.w.request("needs_human", minutes=2)
            s.commit()
            self.gestor_email = self.w.gestor.email
            self.operador_email = self.w.operador.email
            self.ids = {
                "dps": self.dps_request.id,
                "no_dps": self.no_dps_request.id,
                "human": self.human.id,
            }

    def login(self, email: str, client: TestClient | None = None) -> dict[str, str]:
        client = client or self.client
        html = client.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert client.post("/panel/login", data=data).status_code == 303
        return {"X-CSRF-Token": str(client.get("/session").json()["csrf_token"])}

    def status(self, request_id: uuid.UUID) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, request_id).status  # type: ignore[union-attr]


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def url(request_id: uuid.UUID, action: str) -> str:
    return f"/requests/{request_id}/{action}"


def test_authentication_roles_and_csrf(ctx: Ctx) -> None:
    rid = ctx.ids["dps"]
    assert ctx.client.post(url(rid, "approve")).status_code == 401
    op = ctx.login(ctx.operador_email)
    for action in ("approve", "reject", "cancel"):
        assert (
            ctx.client.post(url(rid, action), json={"reason": "x"}, headers=op).status_code == 403
        )
    assert ctx.status(rid) == "awaiting_review"
    manager = TestClient(ctx.client.app, follow_redirects=False)
    ctx.login(ctx.gestor_email, manager)
    assert manager.post(url(rid, "approve")).status_code == 403  # missing CSRF header


def test_approve_without_a_valid_dps_is_409_and_changes_nothing(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    resp = ctx.client.post(url(ctx.ids["no_dps"], "approve"), headers=headers)
    assert resp.status_code == 409 and "DPS" in resp.json()["detail"]
    assert ctx.status(ctx.ids["no_dps"]) == "awaiting_review"
    with Session(ctx.engine) as s:
        assert s.scalars(select(Approval)).all() == []


def test_approve_with_a_valid_dps_records_the_approval_only(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    with respx.mock(assert_all_called=False) as router:
        resp = ctx.client.post(url(ctx.ids["dps"], "approve"), headers=headers)
        assert router.calls.call_count == 0  # nothing emitted, nothing sent to the client
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved_emission" and resp.json()["approval_id"]
    assert ctx.status(ctx.ids["dps"]) == "approved_emission"
    with Session(ctx.engine) as s:
        approval = s.scalars(select(Approval)).one()
        assert (
            approval.acao == "approve_emission" and approval.payload_snapshot["valor"] == "1500.00"
        )


def test_second_approval_is_a_409(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    assert ctx.client.post(url(ctx.ids["dps"], "approve"), headers=headers).status_code == 200
    again = ctx.client.post(url(ctx.ids["dps"], "approve"), headers=headers)
    assert again.status_code == 409


def test_reject_requires_a_reason_and_then_works(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    rid = ctx.ids["dps"]
    assert ctx.client.post(url(rid, "reject"), json={}, headers=headers).status_code == 422
    assert (
        ctx.client.post(url(rid, "reject"), json={"reason": "  "}, headers=headers).status_code
        == 422
    )
    assert ctx.status(rid) == "awaiting_review"
    ok = ctx.client.post(url(rid, "reject"), json={"reason": "Valor errado"}, headers=headers)
    assert ok.status_code == 200 and ok.json()["status"] == "rejected"
    assert ctx.status(rid) == "rejected"


def test_cancel_works_and_the_refused_second_attempt_stays_audited(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    rid = ctx.ids["human"]
    ok = ctx.client.post(
        url(rid, "cancel"), json={"reason": "tratado manualmente"}, headers=headers
    )
    assert ok.status_code == 200 and ok.json()["status"] == "cancelled"
    again = ctx.client.post(url(rid, "cancel"), json={}, headers=headers)
    assert again.status_code == 409
    with Session(ctx.engine) as s:  # the refusal was committed, not rolled back
        results = [
            a.resultado
            for a in s.scalars(
                select(AuditLog).where(
                    AuditLog.acao == "state_transition", AuditLog.entidade_id == str(rid)
                )
            )  # fmt: skip
        ]
        assert sorted(r or "" for r in results) == ["invalid_transition", "ok"]


def test_other_office_and_unknown_ids_are_404(ctx: Ctx, engine: Engine) -> None:
    with Session(engine) as s:
        other = World(s, cnpj="11444777000161")
        foreign = other.request("needs_human")
        s.commit()
        foreign_id = foreign.id
    headers = ctx.login(ctx.gestor_email)
    for action in ("approve", "reject", "cancel"):
        assert (
            ctx.client.post(
                url(foreign_id, action), json={"reason": "x"}, headers=headers
            ).status_code
            == 404
        )
        assert (
            ctx.client.post(
                url(uuid.uuid4(), action), json={"reason": "x"}, headers=headers
            ).status_code
            == 404
        )


def test_actions_never_make_outbound_requests(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor_email)
    with respx.mock(assert_all_called=False) as router:
        ctx.client.post(url(ctx.ids["dps"], "approve"), headers=headers)
        ctx.client.post(url(ctx.ids["no_dps"], "reject"), json={"reason": "x"}, headers=headers)
        ctx.client.post(url(ctx.ids["human"], "cancel"), json={}, headers=headers)
        assert router.calls.call_count == 0
    with respx.mock(assert_all_called=False):
        with pytest.raises(respx.models.AllMockedAssertionError):
            httpx.post("https://graph.facebook.com/v20.0/x/messages", json={})  # detector sanity
