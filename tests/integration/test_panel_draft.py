import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from database.models import NfseDraft, ServiceRequest
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(self, app_client: TestClient, engine: Engine) -> None:
        self.app, self.engine = app_client, engine
        with Session(engine) as s:
            w = World(s)
            self.review = w.request("awaiting_review")
            w.draft(self.review, dps="<legacy/>", errors=["DPS ainda não gerada"])
            self.info = w.request("awaiting_info", minutes=1, missing=["amount"],
                                  extracted={"profile_id": str(w.profile.id)})  # fmt: skip
            self.approved = w.request("approved_emission", minutes=2)
            w.draft(self.approved)
            s.commit()
            self.gestor, self.operador = w.gestor.email, w.operador.email
            self.ids = {
                "review": self.review.id,
                "info": self.info.id,
                "approved": self.approved.id,
            }
            self.profile_id = str(w.profile.id)

    def session(self, email: str) -> TestClient:
        client = TestClient(self.app.app, follow_redirects=False)
        html = client.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert client.post("/panel/login", data=data).status_code == 303
        return client

    def status(self, key: str) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, self.ids[key]).status  # type: ignore[union-attr]

    def versions(self, key: str) -> int:
        with Session(self.engine) as s:
            return len(
                s.scalars(select(NfseDraft).where(NfseDraft.request_id == self.ids[key])).all()
            )


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def token(c: TestClient, path: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text)
    assert m
    return str(m[1])


def post_draft(c: TestClient, rid: uuid.UUID, **data: str):  # type: ignore[no-untyped-def]
    path = f"/panel/requests/{rid}"
    return c.post(f"{path}/draft", data={**data, "csrf_token": token(c, path)})


APPROVE_DISABLED = re.compile(r"<button[^>]*disabled[^>]*>Aprovar emissão")


def test_both_roles_see_the_edit_form_but_only_the_gestor_sees_actions(ctx: Ctx) -> None:
    rid = ctx.ids["review"]
    for email, can_act in ((ctx.operador, False), (ctx.gestor, True)):
        page = ctx.session(email).get(f"/panel/requests/{rid}").text
        assert "Editar rascunho" in page and "Salvar rascunho" in page
        assert ("Aprovar emissão" in page) is can_act


def test_editing_the_amount_regenerates_a_valid_dps_and_shows_it(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["review"]
    resp = post_draft(gestor, rid, valor="1.600,50")
    assert (
        resp.status_code == 303 and resp.headers["location"] == f"/panel/requests/{rid}?done=draft"
    )
    page = gestor.get(resp.headers["location"]).text
    assert "Rascunho atualizado e DPS regenerada." in page
    assert "R$ 1.600,50" in page and "versão 2" in page
    assert "DPS válida pelos esquemas oficiais." in page and "série 1 · nº 1" in page
    assert "&lt;vServ&gt;1600.50&lt;/vServ&gt;" in page  # XML shown escaped, not interpreted
    assert "Versões do rascunho (2)" in page
    assert not APPROVE_DISABLED.search(page)  # a valid DPS enables the approval
    assert ctx.versions("review") == 2


def test_correct_then_approve_through_the_panel(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["review"]
    assert post_draft(gestor, rid, valor="1500,00").status_code == 303
    resp = gestor.post(
        f"/panel/requests/{rid}/approve",
        data={"csrf_token": token(gestor, f"/panel/requests/{rid}")},
    )
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=approved")
    assert ctx.status("review") == "approved_emission"
    assert "Editar rascunho" not in gestor.get(f"/panel/requests/{rid}").text  # no longer editable


def test_invalid_data_shows_the_error_and_keeps_what_was_typed(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    resp = post_draft(gestor, ctx.ids["review"], valor="-5", descricao="Texto digitado")
    assert resp.status_code == 422 and "Valor deve ser positivo" in resp.text
    assert "Texto digitado" in resp.text and ctx.versions("review") == 1


def test_competence_accepts_month_slash_year(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    assert post_draft(gestor, ctx.ids["review"], competencia="10/2026").status_code == 303
    page = gestor.get(f"/panel/requests/{ctx.ids['review']}").text
    assert "dCompet&gt;2026-10-01&lt;" in page and "10/2026" in page
    bad = post_draft(gestor, ctx.ids["review"], competencia="2026/10")
    assert bad.status_code == 422 and "AAAA-MM" in bad.text


def test_dps_errors_are_listed_in_portuguese_and_block_the_approval(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["review"]
    assert (
        post_draft(gestor, rid, tomador_documento="529.982.247-25", tomador_nome="").status_code
        == 303
    )
    page = gestor.get(f"/panel/requests/{rid}").text
    assert "Erros de validação da DPS" in page and "nome do tomador" in page
    assert APPROVE_DISABLED.search(page)
    assert "ainda não gerada" in page


def test_saving_without_changes_regenerates_a_missing_dps_but_is_refused_when_valid(
    ctx: Ctx,
) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["review"]
    page = f"/panel/requests/{rid}"

    def submit() -> object:
        data = {"csrf_token": token(gestor, page), "valor": "1.500,00"}
        return gestor.post(f"{page}/draft", data=data)

    first = submit()  # the legacy draft has no real DPS: saving again regenerates it
    assert first.status_code == 303  # type: ignore[attr-defined]
    assert ctx.versions("review") == 2
    second = submit()  # the DPS is valid now: an unchanged form is refused
    assert second.status_code == 422 and "Nenhuma alteração" in second.text  # type: ignore[attr-defined]
    assert ctx.versions("review") == 2


def test_awaiting_info_gets_a_draft_and_returns_to_review(ctx: Ctx) -> None:
    operador = ctx.session(ctx.operador)
    rid = ctx.ids["info"]
    page = operador.get(f"/panel/requests/{rid}").text
    assert "Criar rascunho da nota" in page and "Texto sugerido" in page
    resp = post_draft(operador, rid, valor="1.500,00", profile_id=ctx.profile_id)
    assert resp.status_code == 303
    assert ctx.status("info") == "awaiting_review" and ctx.versions("info") == 1
    assert "Aguardando revisão" in operador.get(f"/panel/requests/{rid}").text


def test_non_editable_request_has_no_form_and_refuses_posts(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["approved"]
    assert "Editar rascunho" not in gestor.get(f"/panel/requests/{rid}").text
    resp = post_draft(gestor, rid, valor="1,00")
    assert resp.status_code == 409 and "não pode ser editado" in resp.text
    assert ctx.versions("approved") == 1


def test_form_needs_csrf_and_login(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor)
    rid = ctx.ids["review"]
    assert gestor.post(f"/panel/requests/{rid}/draft", data={"valor": "1,00"}).status_code == 403
    anonymous = TestClient(ctx.app.app, follow_redirects=False)
    assert anonymous.post(f"/panel/requests/{rid}/draft", data={"valor": "1,00"}).status_code == 303
