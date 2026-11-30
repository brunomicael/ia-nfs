"""POST /requests/{id}/send and the panel form: the manager's explicit act (rule 1)."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apps.api.deps.whatsapp import get_whatsapp_client
from core.config import get_settings
from database.models import Approval, AuditLog, Message, ServiceRequest
from modules.documents.storage import FileDocumentStorage, save_document
from modules.whatsapp.client import FakeWhatsAppClient, WhatsAppRejectedError
from tests.integration.review_world import PASSWORD, World

PDF = b"%PDF-1.4\n% nota\n%%EOF\n"


def fresh_inbound(s: Session, w: World, request: ServiceRequest, wa_id: str) -> None:
    """An inbound message from now: keeps the request's 24 h window open."""
    first = s.get(Message, request.message_ids[0])
    assert first is not None
    s.add(Message(tenant_id=w.tenant.id, conversation_id=first.conversation_id,
                  wa_message_id=wa_id, direcao="in", tipo="text", conteudo="oi",
                  created_at=datetime.now(UTC)))  # fmt: skip


class Ctx:
    def __init__(self, client: TestClient, engine: Engine, root: Path) -> None:
        self.client, self.engine = client, engine
        self.wa = FakeWhatsAppClient()
        client.app.dependency_overrides[get_whatsapp_client] = lambda: self.wa  # type: ignore[attr-defined]
        storage = FileDocumentStorage(root)
        with Session(engine) as s:
            w = World(s)
            self.ready = w.request("ready_to_send")
            w.draft(self.ready)
            save_document(s, storage, self.ready, "danfse_pdf", PDF, chave_acesso="K" * 50)
            # a fresh inbound message keeps the 24 h window open for `ready`
            fresh_inbound(s, w, self.ready, "wamid.fresh")
            self.closed = w.request(
                "ready_to_send", minutes=1
            )  # window closed (message in 2026-11-01)
            w.draft(self.closed)
            save_document(s, storage, self.closed, "danfse_pdf", PDF, chave_acesso="J" * 50)
            self.info = w.request("awaiting_info", minutes=2, missing=["amount"])
            fresh_inbound(s, w, self.info, "wamid.fresh2")
            self.review = w.request("awaiting_review", minutes=3)
            w.draft(self.review)
            s.commit()
            self.ids = {"ready": self.ready.id, "closed": self.closed.id,
                        "info": self.info.id, "review": self.review.id}  # fmt: skip
            self.gestor, self.operador = w.gestor.email, w.operador.email

    def login(self, email: str) -> tuple[TestClient, str]:
        c = TestClient(self.client.app, follow_redirects=False)
        html = c.get("/panel/login").text
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        assert m
        data = {"email": email, "password": PASSWORD, "csrf_token": m[1]}
        assert c.post("/panel/login", data=data).status_code == 303
        return c, str(c.get("/session").json()["csrf_token"])

    def api(self, key: str, body: dict[str, object], email: str | None = None, csrf: bool = True):  # type: ignore[no-untyped-def]
        c, token = self.login(email or self.gestor)
        headers = {"X-CSRF-Token": token} if csrf else {}
        return c.post(f"/requests/{self.ids[key]}/send", json=body, headers=headers)

    def status(self, key: str) -> str:
        with Session(self.engine) as s:
            return s.get(ServiceRequest, self.ids[key]).status  # type: ignore[union-attr]

    def outbound(self) -> list[Message]:
        with Session(self.engine) as s:
            return list(s.scalars(select(Message).where(Message.direcao == "out")))


@pytest.fixture
def ctx(
    app_client: TestClient, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Ctx:
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO", "doc_pronto")
    get_settings.cache_clear()
    return Ctx(app_client, engine, tmp_path)


def test_gestor_sends_the_danfse_and_the_request_becomes_sent(ctx: Ctx) -> None:
    resp = ctx.api("ready", {"text": "Segue a nota"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["outcome"] == "sent"
    assert [c[0] for c in ctx.wa.calls] == ["upload", "document"]
    assert ctx.wa.calls[1][1]["caption"] == "Segue a nota"
    assert ctx.status("ready") == "sent"
    with Session(ctx.engine) as s:
        approvals = s.scalars(select(Approval).where(Approval.acao == "approve_send")).all()
        assert len(approvals) == 1 and approvals[0].usado is True


def test_empty_text_uses_the_default_message(ctx: Ctx) -> None:
    assert ctx.api("ready", {}).status_code == 200
    assert "Segue a NFS-e" in str(ctx.wa.calls[1][1]["caption"])


def test_window_closed_sends_only_the_template(ctx: Ctx) -> None:
    resp = ctx.api("closed", {"text": "x"})
    assert resp.status_code == 200 and resp.json()["outcome"] == "template_sent"
    assert [c[0] for c in ctx.wa.calls] == ["template"]
    assert ctx.status("closed") == "ready_to_send"


def test_window_closed_without_template_is_a_409_with_the_reason(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO", "")
    get_settings.cache_clear()
    resp = ctx.api("closed", {"text": "x"})
    assert resp.status_code == 409 and "template" in resp.json()["detail"]
    assert ctx.wa.calls == []
    with Session(ctx.engine) as s:
        refused = s.scalars(select(AuditLog).where(AuditLog.acao == "delivery_refused")).all()
        assert len(refused) == 1  # the refusal is audited (and committed)


def test_question_in_awaiting_info(ctx: Ctx) -> None:
    resp = ctx.api("info", {"text": "Qual é o valor?"})
    assert resp.status_code == 200 and resp.json()["outcome"] == "question_sent"
    assert ctx.wa.calls[0][0] == "text" and ctx.status("info") == "awaiting_info"


def test_wrong_state_is_409_and_sends_nothing(ctx: Ctx) -> None:
    resp = ctx.api("review", {"text": "x"})
    assert resp.status_code == 409
    assert ctx.wa.calls == [] and ctx.outbound() == []


def test_operator_cannot_send(ctx: Ctx) -> None:
    assert ctx.api("ready", {"text": "x"}, email=ctx.operador).status_code == 403
    assert ctx.wa.calls == []


def test_csrf_and_authentication_are_required(ctx: Ctx) -> None:
    assert ctx.api("ready", {"text": "x"}, csrf=False).status_code == 403
    anonymous = TestClient(ctx.client.app).post(f"/requests/{ctx.ids['ready']}/send", json={})
    assert anonymous.status_code == 401
    assert ctx.wa.calls == []


def test_text_over_the_limit_is_422(ctx: Ctx) -> None:
    assert ctx.api("ready", {"text": "a" * 1025}).status_code == 422
    assert ctx.wa.calls == []


def test_meta_failure_is_502_and_keeps_the_state(ctx: Ctx) -> None:
    ctx.wa.error = WhatsAppRejectedError("Número inválido")
    resp = ctx.api("ready", {"text": "x"})
    assert resp.status_code == 502 and resp.json()["detail"] == "Número inválido"
    assert ctx.status("ready") == "ready_to_send"
    assert [m.delivery_status for m in ctx.outbound()] == ["failed"]


def test_unknown_request_is_404(ctx: Ctx) -> None:
    c, token = ctx.login(ctx.gestor)
    resp = c.post(
        "/requests/00000000-0000-0000-0000-000000000000/send",
        json={}, headers={"X-CSRF-Token": token},
    )  # fmt: skip
    assert resp.status_code == 404


# ---- panel ----------------------------------------------------------------------------------


def _page(ctx: Ctx, email: str, key: str) -> tuple[TestClient, str, str]:
    c, _ = ctx.login(email)
    html = c.get(f"/panel/requests/{ctx.ids[key]}").text
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return c, html, m[1] if m else ""


def test_panel_shows_the_send_block_to_the_gestor_only(ctx: Ctx) -> None:
    _, html, _ = _page(ctx, ctx.gestor, "ready")
    assert "Enviar ao cliente" in html and "Janela de 24 h <strong>aberta</strong>" in html
    assert 'name="texto"' in html and "Segue a NFS-e" in html
    _, op_html, _ = _page(ctx, ctx.operador, "ready")
    assert "Enviar ao cliente" not in op_html and 'name="texto"' not in op_html


def test_panel_warns_when_the_window_is_closed(ctx: Ctx) -> None:
    _, html, _ = _page(ctx, ctx.gestor, "closed")
    assert "Janela de 24 h <strong>fechada</strong>" in html and "template" in html


def test_panel_form_sends_and_then_shows_the_delivery_status(ctx: Ctx) -> None:
    c, _, token = _page(ctx, ctx.gestor, "ready")
    resp = c.post(
        f"/panel/requests/{ctx.ids['ready']}/send",
        data={"texto": "Olá, segue", "csrf_token": token},
    )
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=sent")
    assert ctx.status("ready") == "sent"
    html = c.get(resp.headers["location"]).text
    assert "DANFSe enviado ao cliente" in html and "Mensagens enviadas" in html
    assert "enviada" in html and "Enviar ao cliente</button>" not in html
    # the Meta reports delivery and reading
    from modules.whatsapp.ingestion import apply_status
    from modules.whatsapp.parser import StatusEvent

    with Session(ctx.engine) as s:
        wa_id = s.scalars(select(Message.wa_message_id).where(Message.direcao == "out")).one()
        for status in ("delivered", "read"):
            apply_status(s, StatusEvent(wa_id, status, None, datetime.now(UTC)))
        s.commit()
    assert "lida" in c.get(f"/panel/requests/{ctx.ids['ready']}").text
    timeline = c.get(f"/panel/requests/{ctx.ids['ready']}").text
    assert "enviado(a) ao cliente" in timeline


def test_panel_refusal_shows_the_error_with_409(ctx: Ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WHATSAPP_TEMPLATE_DOCUMENTO_PRONTO", "")
    get_settings.cache_clear()
    c, _, token = _page(ctx, ctx.gestor, "closed")
    resp = c.post(
        f"/panel/requests/{ctx.ids['closed']}/send", data={"texto": "x", "csrf_token": token}
    )
    assert resp.status_code == 409 and "nenhum template configurado" in resp.text
    assert ctx.wa.calls == []


def test_panel_send_without_csrf_or_as_operator_is_forbidden(ctx: Ctx) -> None:
    c, _, token = _page(ctx, ctx.gestor, "ready")
    assert (
        c.post(f"/panel/requests/{ctx.ids['ready']}/send", data={"texto": "x"}).status_code == 403
    )
    op, _, op_token = _page(ctx, ctx.operador, "ready")
    resp = op.post(
        f"/panel/requests/{ctx.ids['ready']}/send", data={"texto": "x", "csrf_token": op_token}
    )
    assert resp.status_code == 403 and ctx.wa.calls == []


def test_panel_question_form_for_awaiting_info(ctx: Ctx) -> None:
    c, html, token = _page(ctx, ctx.gestor, "info")
    assert "Enviar pergunta ao cliente" in html
    resp = c.post(
        f"/panel/requests/{ctx.ids['info']}/send",
        data={"texto": "Qual o valor da nota?", "csrf_token": token},
    )
    assert resp.status_code == 303 and resp.headers["location"].endswith("?done=question_sent")
    assert ctx.wa.calls[0][1]["body"] == "Qual o valor da nota?"
