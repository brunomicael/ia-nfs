import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.routers.whatsapp import get_job_queue
from database.models import AuditLog, NfseDraft, ServiceRequest
from modules.whatsapp.queue import FakeJobQueue
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        with Session(engine) as s:
            w = World(s)
            self.review = w.request("awaiting_review")
            w.draft(self.review, dps="<legacy/>", errors=["DPS ainda não gerada"])
            self.info = w.request("awaiting_info", minutes=1, missing=["amount"],
                                  extracted={"profile_id": str(w.profile.id)})  # fmt: skip
            self.approved = w.request("approved_emission", minutes=2)
            w.draft(self.approved)
            self.other_client_profile = None
            s.commit()
            self.gestor, self.operador = w.gestor.email, w.operador.email
            self.ids = {
                "review": self.review.id,
                "info": self.info.id,
                "approved": self.approved.id,
            }
            self.profile_id = w.profile.id

    def login(self, email: str) -> dict[str, str]:
        client = TestClient(self.client.app, follow_redirects=False)
        self.session = client
        html = client.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert client.post("/panel/login", data=data).status_code == 303
        return {"X-CSRF-Token": str(client.get("/session").json()["csrf_token"])}

    def patch(self, key: str, body: dict[str, Any], email: str | None = None) -> Any:
        headers = self.login(email or self.gestor)
        return self.session.patch(f"/requests/{self.ids[key]}/draft", json=body, headers=headers)

    def status(self, key: str) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, self.ids[key]).status  # type: ignore[union-attr]

    def count(self, key: str) -> int:
        with Session(self.engine) as s:
            return len(
                s.scalars(select(NfseDraft).where(NfseDraft.request_id == self.ids[key])).all()
            )


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def test_authentication_and_csrf(ctx: Ctx) -> None:
    rid = ctx.ids["review"]
    assert ctx.client.patch(f"/requests/{rid}/draft", json={"valor": "1.00"}).status_code == 401
    ctx.login(ctx.gestor)
    assert ctx.session.patch(f"/requests/{rid}/draft", json={"valor": "1.00"}).status_code == 403
    assert ctx.count("review") == 1


@pytest.mark.parametrize("role", ["gestor", "operador"])
def test_both_roles_can_edit(ctx: Ctx, role: str) -> None:
    resp = ctx.patch("review", {"valor": "1600.00"}, getattr(ctx, role))
    assert resp.status_code == 200
    body = resp.json()
    assert body == {"versao": 2, "valida": True, "erros": [], "dps_gerada": True,
                    "status": "awaiting_review", "previa_enfileirada": True}  # fmt: skip
    assert ctx.count("review") == 2


def test_correcting_the_amount_enables_the_approval_end_to_end(ctx: Ctx) -> None:
    headers = ctx.login(ctx.gestor)
    s = ctx.session
    rid = ctx.ids["review"]
    blocked = s.post(f"/requests/{rid}/approve", headers=headers)
    assert blocked.status_code == 409 and "DPS" in blocked.json()["detail"]
    assert (
        s.patch(f"/requests/{rid}/draft", json={"valor": "1500.00"}, headers=headers).status_code
        == 200
    )
    ok = s.post(f"/requests/{rid}/approve", headers=headers)
    assert ok.status_code == 200 and ok.json()["status"] == "approved_emission"


def test_providing_the_missing_amount_moves_awaiting_info_to_review(ctx: Ctx) -> None:
    resp = ctx.patch("info", {"valor": "1500,00".replace(",", ".")})
    assert resp.status_code == 200 and resp.json()["status"] == "awaiting_review"
    assert ctx.status("info") == "awaiting_review"


def test_invalid_data_is_422_and_creates_no_version(ctx: Ctx) -> None:
    for body in ({"valor": "-5"}, {"valor": "abc"}, {"competencia": "11/2026"},
                 {"tomador_documento": "123"}, {"profile_id": str(uuid.uuid4())}, {}):  # fmt: skip
        assert ctx.patch("review", body).status_code == 422, body
    assert ctx.count("review") == 1


def test_fields_that_are_not_editable_are_rejected(ctx: Ctx) -> None:
    for body in ({"aliquota_iss": "9"}, {"cod_servico": "010101"}, {"retencao_iss": True}):
        assert ctx.patch("review", body).status_code == 422, body
    assert ctx.count("review") == 1


def test_non_editable_state_is_409(ctx: Ctx) -> None:
    resp = ctx.patch("approved", {"valor": "1.00"})
    assert resp.status_code == 409 and "não pode ser editado" in resp.json()["detail"]
    assert ctx.count("approved") == 1 and ctx.status("approved") == "approved_emission"


def test_validation_errors_are_returned_in_portuguese(ctx: Ctx) -> None:
    changes = {"tomador_documento": "529.982.247-25", "tomador_nome": ""}  # document, no name
    resp = ctx.patch("review", changes)
    body = resp.json()
    assert resp.status_code == 200 and body["valida"] is False and body["dps_gerada"] is False
    assert any("nome do tomador" in e for e in body["erros"])


def test_other_office_and_unknown_ids_are_404(ctx: Ctx, engine: Engine) -> None:
    with Session(engine) as s:
        foreign = World(s, cnpj="11444777000161").request("awaiting_review")
        s.commit()
        ctx.ids["foreign"] = foreign.id
    assert ctx.patch("foreign", {"valor": "1.00"}).status_code == 404
    headers = ctx.login(ctx.gestor)
    assert ctx.session.patch(f"/requests/{uuid.uuid4()}/draft", json={"valor": "1.00"},
                             headers=headers).status_code == 404  # fmt: skip


# ---- CBS/IBS preview trigger (step 6b) ----


def test_valid_edit_queues_the_preview_of_the_new_version(
    ctx: Ctx, job_queue: FakeJobQueue
) -> None:
    assert ctx.patch("review", {"valor": "1600.00"}).status_code == 200
    assert job_queue.rtc_previews == [(ctx.ids["review"], 2)]


def test_invalid_edit_queues_nothing(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    assert ctx.patch("review", {"valor": "-1"}).status_code == 422
    assert job_queue.rtc_previews == []


def test_broken_queue_keeps_the_edit_and_is_audited(ctx: Ctx, app_client: TestClient) -> None:
    app_client.app.dependency_overrides[get_job_queue] = lambda: FakeJobQueue(fail=True)  # type: ignore[attr-defined]
    resp = ctx.patch("review", {"valor": "1600.00"})
    assert resp.status_code == 200 and resp.json()["previa_enfileirada"] is False
    assert ctx.count("review") == 2
    with Session(ctx.engine) as s:
        assert s.scalars(
            select(AuditLog).where(AuditLog.acao == "rtc_preview_enqueue_failed")
        ).one()


def test_panel_edit_queues_the_preview(ctx: Ctx, job_queue: FakeJobQueue) -> None:
    ctx.login(ctx.gestor)
    page = f"/panel/requests/{ctx.ids['review']}"
    m = re.search(r'name="csrf_token" value="([^"]+)"', ctx.session.get(page).text)
    assert m
    form = {
        "csrf_token": m[1],
        "valor": "1.700,00",
        "descricao": "Pintura",
        "profile_id": str(ctx.profile_id),
    }
    assert ctx.session.post(f"{page}/draft", data=form).status_code == 303
    assert [v for _, v in job_queue.rtc_previews] == [2]
