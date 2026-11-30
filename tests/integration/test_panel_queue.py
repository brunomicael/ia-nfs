import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from core.workflow.machine import transition
from database.models import ServiceRequest
from tests.integration.review_world import PASSWORD, World


class Ctx:
    def __init__(self, app_client: TestClient, engine: Engine) -> None:
        self.app, self.engine = app_client, engine
        with Session(engine) as s:
            w = World(s)
            self.old = w.request("needs_human", minutes=0, texts=("pedido mais antigo",),
                                 notes="Serviço sem perfil cadastrado")  # fmt: skip
            self.review = w.request(
                "awaiting_review", minutes=10, texts=("Olá", "nota de R$ 1.500,00 de pintura"),
                extracted={"profile_id": str(w.profile.id), "amount": "1500.00",
                           "parsed_amounts": ["1500.00"], "service_profile_hint": "pintura",
                           "tomador": {"nome": "João"}, "alerts": ["Atenção: valor conferido"],
                           "summary_for_manager": "Pedido de NFS-e de pintura"},
            )  # fmt: skip
            self.draft = w.draft(self.review, dps=None, errors=["DPS ainda não gerada"])
            self.info = w.request(
                "awaiting_info", minutes=20, missing=["amount"], texts=("quero nota",)
            )
            self.other_client = w.request("needs_human", minutes=30, client=w.other_client)
            self.done = w.request("cancelled", minutes=5)
            unknown = w.request("needs_human", minutes=40, intent="unknown_sender",
                                notes="Remetente desconhecido")  # fmt: skip
            unknown.client_id = None
            s.commit()
            self.ids = {
                k: getattr(self, k).id for k in ("old", "review", "info", "other_client", "done")
            }
            self.unknown_id = unknown.id
            self.gestor_email, self.operador_email = w.gestor.email, w.operador.email
            self.other_client_id = w.other_client.id
            self.client_id = w.client.id

    def session(self, email: str) -> TestClient:
        client = TestClient(self.app.app, follow_redirects=False)
        html = client.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert client.post("/panel/login", data=data).status_code == 303
        return client

    def status(self, request_id: uuid.UUID) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, request_id).status  # type: ignore[union-attr]

    def make_dps_valid(self) -> None:
        with Session(self.engine) as s:
            from database.models import NfseDraft

            d = s.scalars(select(NfseDraft)).one()
            d.dps_xml, d.validation_errors = "<DPS>ok</DPS>", []
            s.commit()


@pytest.fixture
def ctx(app_client: TestClient, engine: Engine) -> Ctx:
    return Ctx(app_client, engine)


def token(c: TestClient, path: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).text)
    assert m
    return str(m[1])


def position(html: str, needle: str) -> int:
    assert needle in html, needle
    return html.index(needle)


# ---- queue ----


def test_queue_is_oldest_first_hides_final_states_and_formats_local_time(ctx: Ctx) -> None:
    html = ctx.session(ctx.gestor_email).get("/panel/queue").text
    order = [f"/panel/requests/{ctx.ids[k]}" for k in ("old", "review", "info", "other_client")]
    positions = [position(html, o) for o in order]
    assert positions == sorted(positions)
    assert f"/panel/requests/{ctx.ids['done']}" not in html  # cancelled is hidden by default
    assert "01/11/2026 09:00" in html  # 12:00 UTC shown as America/Sao_Paulo
    assert "Remetente desconhecido" in html and "Aguardando revisão" in html and "93%" in html


def test_queue_filters(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    html = gestor.get("/panel/queue", params={"status": "needs_human"}).text
    assert f"/panel/requests/{ctx.ids['old']}" in html
    assert f"/panel/requests/{ctx.ids['review']}" not in html
    html = gestor.get("/panel/queue", params={"client": str(ctx.other_client_id)}).text
    assert (
        f"/panel/requests/{ctx.ids['other_client']}" in html
        and f"/panel/requests/{ctx.ids['old']}" not in html
    )
    html = gestor.get("/panel/queue", params={"status": "all"}).text
    assert f"/panel/requests/{ctx.ids['done']}" in html
    assert gestor.get("/panel/queue", params={"client": "não-é-uuid"}).status_code == 200


def test_operator_sees_the_queue_without_actions(ctx: Ctx) -> None:
    op = ctx.session(ctx.operador_email)
    assert op.get("/panel/queue").status_code == 200
    page = op.get(f"/panel/requests/{ctx.ids['review']}")
    assert page.status_code == 200 and "nota de R$ 1.500,00 de pintura" in page.text
    for label in ("Aprovar emissão", "Rejeitar", "Cancelar solicitação"):
        assert label not in page.text


def test_requires_login(ctx: Ctx) -> None:
    anonymous = TestClient(ctx.app.app, follow_redirects=False)
    assert anonymous.get("/panel/queue").headers["location"] == "/panel/login"
    assert anonymous.get(f"/panel/requests/{ctx.ids['old']}").status_code == 303


# ---- detail ----


def test_detail_shows_every_section(ctx: Ctx) -> None:
    with Session(ctx.engine) as s:
        req = s.get(ServiceRequest, ctx.ids["review"])
        assert req is not None
        transition(s, req, "approved_emission", actor="system", reason="teste de linha do tempo")
        s.commit()
    html = ctx.session(ctx.gestor_email).get(f"/panel/requests/{ctx.ids['review']}").text
    for expected in (
        "Pinturas Silva Ltda",
        "Olá",
        "nota de R$ 1.500,00 de pintura",  # client + messages
        "Pedido de NFS-e de pintura",  # AI summary
        "93%",  # confidence
        "R$ 1.500,00",
        "pintura",
        "João",  # extracted fields
        "Serviço de pintura",
        "07.02.01",
        "2,50%",  # applied profile
        "Prévia da nota",
        "ainda não gerada",  # draft + DPS state
        "Atenção: valor conferido",  # alert
        "Linha do tempo",
        "Status: awaiting_review → approved_emission — teste de linha do tempo",
    ):
        assert expected in html, expected


def test_unknown_sender_and_other_office_detail(ctx: Ctx, engine: Engine) -> None:
    gestor = ctx.session(ctx.gestor_email)
    page = gestor.get(f"/panel/requests/{ctx.unknown_id}")
    assert page.status_code == 200 and "Remetente desconhecido" in page.text
    with Session(engine) as s:
        foreign = World(s, cnpj="11444777000161").request("needs_human")
        s.commit()
        foreign_id = foreign.id
    assert gestor.get(f"/panel/requests/{foreign_id}").status_code == 404


def test_awaiting_info_shows_missing_fields_and_a_suggested_text_that_is_not_sent(ctx: Ctx) -> None:
    html = ctx.session(ctx.gestor_email).get(f"/panel/requests/{ctx.ids['info']}").text
    assert "Campos faltantes" in html and "amount" in html
    assert "valor da nota" in html and "Pergunta ao cliente (editável)" in html
    assert "nada é enviado automaticamente" in html
    operator = ctx.session(ctx.operador_email).get(f"/panel/requests/{ctx.ids['info']}").text
    assert "Texto sugerido" in operator and "Enviar pergunta" not in operator


def test_approve_button_is_disabled_with_the_reason_until_the_dps_is_valid(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    html = gestor.get(f"/panel/requests/{ctx.ids['review']}").text
    assert re.search(r"<button[^>]*disabled[^>]*>Aprovar emissão", html)
    assert "DPS ainda não gerada" in html
    ctx.make_dps_valid()
    html = gestor.get(f"/panel/requests/{ctx.ids['review']}").text
    assert not re.search(r"<button[^>]*disabled[^>]*>Aprovar emissão", html)


# ---- actions ----


def post(c: TestClient, request_id: uuid.UUID, action: str, **data: str):  # type: ignore[no-untyped-def]
    path = f"/panel/requests/{request_id}"
    return c.post(f"{path}/{action}", data={**data, "csrf_token": token(c, path)})


def test_reject_without_reason_shows_an_error_then_works_with_one(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    rid = ctx.ids["review"]
    bad = post(gestor, rid, "reject", reason="  ")
    assert bad.status_code == 422 and "Informe o motivo da rejeição" in bad.text
    assert ctx.status(rid) == "awaiting_review"
    ok = post(gestor, rid, "reject", reason="Valor diferente do combinado")
    assert (
        ok.status_code == 303 and ok.headers["location"] == f"/panel/requests/{rid}?done=rejected"
    )
    page = gestor.get(ok.headers["location"]).text
    assert (
        "Solicitação rejeitada." in page
        and "Rejeitada" in page
        and "Valor diferente do combinado" in page
    )
    assert "Rejeitar (motivo" not in page  # final state: no more actions


def test_cancel_removes_the_request_from_the_default_queue(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    rid = ctx.ids["old"]
    resp = post(gestor, rid, "cancel", reason="tratado manualmente")
    assert resp.status_code == 303 and resp.headers["location"] == "/panel/queue?done=cancelled"
    queue = gestor.get(resp.headers["location"]).text
    assert "Solicitação cancelada." in queue and f"/panel/requests/{rid}" not in queue
    assert ctx.status(rid) == "cancelled"


def test_approve_without_dps_shows_the_reason_and_changes_nothing(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    resp = post(gestor, ctx.ids["review"], "approve")
    assert resp.status_code == 409 and "DPS ainda não gerada" in resp.text
    assert ctx.status(ctx.ids["review"]) == "awaiting_review"


def test_approve_with_a_valid_dps(ctx: Ctx) -> None:
    ctx.make_dps_valid()
    gestor = ctx.session(ctx.gestor_email)
    resp = post(gestor, ctx.ids["review"], "approve")
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=approved")
    assert "Emissão aprovada" in gestor.get(resp.headers["location"]).text
    assert ctx.status(ctx.ids["review"]) == "approved_emission"


def test_actions_need_csrf_and_the_gestor_role(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    rid = ctx.ids["old"]
    assert gestor.post(f"/panel/requests/{rid}/cancel", data={"reason": "x"}).status_code == 403
    op = ctx.session(ctx.operador_email)
    for action in ("approve", "reject", "cancel"):
        assert post(op, rid, action, reason="x").status_code == 403
    assert ctx.status(rid) == "needs_human"


def test_stale_page_actions_are_refused_cleanly(ctx: Ctx) -> None:
    gestor = ctx.session(ctx.gestor_email)
    rid = ctx.ids["old"]
    assert post(gestor, rid, "cancel").status_code == 303
    again = post(gestor, rid, "cancel")
    assert again.status_code == 409 and "transição inválida" in again.text


def test_home_shows_pending_count_and_nav_link(ctx: Ctx) -> None:
    home = ctx.session(ctx.gestor_email).get("/panel/").text
    # needs_human x3 + awaiting_info + awaiting_review = 5; cancelled does not count
    assert "<strong>5</strong>" in home and 'href="/panel/queue"' in home
    assert 'href="/panel/queue">Fila</a>' in home
