import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Approval, AuditLog, Message
from modules.delivery.service import (
    ApprovalInvalidError,
    DeliveryRefusedError,
    SendResult,
    build_send_snapshot,
    send_to_client,
)
from modules.documents.storage import FileDocumentStorage, save_document
from modules.whatsapp.client import (
    FakeWhatsAppClient,
    WhatsAppRejectedError,
    WhatsAppUnavailableError,
)
from tests.integration.review_world import BASE, World

PDF = b"%PDF-1.4\n% nota\n%%EOF\n"
NOW = BASE + timedelta(hours=2)  # the world's inbound message is at BASE: window open
LATE = BASE + timedelta(hours=30)  # window closed


class Env:
    def __init__(self, session: Session, tmp_path: Path, status: str = "ready_to_send") -> None:
        self.session = session
        self.w = World(session)
        self.storage = FileDocumentStorage(tmp_path / "docs")
        self.request = self.w.request(status)
        self.doc = None
        if status == "ready_to_send":
            self.doc = save_document(session, self.storage, self.request, "danfse_pdf", PDF,
                                     chave_acesso="K" * 50)  # fmt: skip
        self.wa = FakeWhatsAppClient()
        session.commit()

    def approval(
        self, kind: str = "document", text: str = "Segue sua nota", sha: str | None = "auto"
    ) -> Approval:
        if sha == "auto":
            sha = self.doc.sha256 if (self.doc and kind == "document") else None
        a = Approval(tenant_id=self.w.tenant.id, request_id=self.request.id,
                     user_id=self.w.gestor.id, acao="approve_send", usado=False,
                     payload_snapshot=build_send_snapshot(kind, text, sha))  # type: ignore[arg-type]  # fmt: skip
        self.session.add(a)
        self.session.commit()
        return a

    def send(
        self,
        approval: Approval | None,
        *,
        kind: str = "document",
        text: str = "Segue sua nota",
        now: datetime = NOW,
        template: str = "",
    ) -> SendResult:
        return send_to_client(
            self.session, self.request, approval_id=approval.id if approval else None,
            kind=kind, text=text, wa=self.wa, storage=self.storage,  # type: ignore[arg-type]
            template_name=template, now=now,
        )  # fmt: skip

    def status(self) -> str:
        self.session.refresh(self.request)
        return self.request.status

    def audits(self) -> list[AuditLog]:
        return [
            a
            for a in self.session.scalars(
                select(AuditLog).where(AuditLog.entidade_id == str(self.request.id))
            )
            if a.acao.startswith("delivery_")
        ]

    def outbound(self) -> list[Message]:
        return list(self.session.scalars(select(Message).where(Message.direcao == "out")))


@pytest.fixture
def env(session: Session, tmp_path: Path) -> Env:
    return Env(session, tmp_path)


def test_window_open_sends_text_and_pdf_and_marks_sent(env: Env) -> None:
    result = env.send(env.approval())
    assert result.outcome == "sent"
    assert [c[0] for c in env.wa.calls] == ["upload", "document"]
    document = env.wa.calls[1][1]
    assert document["caption"] == "Segue sua nota"
    assert str(document["to"]).startswith("+55319999")
    assert env.status() == "sent"
    [out] = env.outbound()
    assert out.wa_message_id == result.wa_message_id
    assert (out.tipo, out.delivery_status) == ("document", "sent")
    [audit] = env.audits()
    assert audit.acao == "delivery_sent"
    assert "Segue sua nota" not in str(audit.detalhes)  # no body in the audit


def test_window_closed_with_template_sends_only_the_template(env: Env) -> None:
    result = env.send(env.approval(), now=LATE, template="doc_pronto")
    assert result.outcome == "template_sent"
    assert [c[0] for c in env.wa.calls] == ["template"]
    assert env.wa.calls[0][1]["params"] == ["Pinturas Silva Ltda"]
    assert env.status() == "ready_to_send"
    assert env.outbound()[0].tipo == "template"


def test_window_closed_without_template_is_refused(env: Env) -> None:
    approval = env.approval()
    with pytest.raises(DeliveryRefusedError, match="template"):
        env.send(approval, now=LATE)
    assert env.wa.calls == []
    env.session.refresh(approval)
    assert approval.usado is False  # nothing sent, nothing consumed


def test_question_in_awaiting_info_keeps_the_state(session: Session, tmp_path: Path) -> None:
    env = Env(session, tmp_path, status="awaiting_info")
    result = env.send(
        env.approval("question", "Qual o valor?"), kind="question", text="Qual o valor?"
    )
    assert result.outcome == "question_sent"
    assert env.wa.calls[0][0] == "text"
    assert env.status() == "awaiting_info"


def test_question_with_closed_window_is_refused(session: Session, tmp_path: Path) -> None:
    env = Env(session, tmp_path, status="awaiting_info")
    with pytest.raises(DeliveryRefusedError, match="Janela"):
        env.send(env.approval("question", "Qual?"), kind="question", text="Qual?", now=LATE)
    assert env.wa.calls == []


def test_no_approval_sends_nothing_and_is_audited(env: Env) -> None:
    with pytest.raises(ApprovalInvalidError):
        env.send(None)
    assert env.wa.calls == []
    assert env.audits()[0].resultado == "refused"
    assert env.status() == "ready_to_send"


def test_unknown_approval_id_sends_nothing(env: Env) -> None:
    ghost = Approval(id=uuid.uuid4())
    with pytest.raises(ApprovalInvalidError):
        env.send(ghost)
    assert env.wa.calls == []


def test_reused_approval_sends_at_most_once(env: Env) -> None:
    approval = env.approval()
    env.send(approval)
    env.request.status = "ready_to_send"  # even if the state were somehow back
    env.session.commit()
    with pytest.raises(ApprovalInvalidError, match="utilizada"):
        env.send(approval)
    assert len([c for c in env.wa.calls if c[0] == "document"]) == 1


@pytest.mark.parametrize("acao", ["approve_emission", "reject"])
def test_wrong_kind_of_approval_is_refused(env: Env, acao: str) -> None:
    approval = env.approval()
    approval.acao = acao
    env.session.commit()
    with pytest.raises(ApprovalInvalidError):
        env.send(approval)
    assert env.wa.calls == []


def test_approval_of_another_request_is_refused(env: Env) -> None:
    other = env.w.request("ready_to_send")
    approval = env.approval()
    approval.request_id = other.id
    env.session.commit()
    with pytest.raises(ApprovalInvalidError):
        env.send(approval)


def test_text_changed_after_approval_is_refused(env: Env) -> None:
    approval = env.approval(text="Segue sua nota")
    with pytest.raises(ApprovalInvalidError, match="mudou"):
        env.send(approval, text="Outro texto")
    assert env.wa.calls == []


def test_pdf_changed_after_approval_is_refused(env: Env) -> None:
    approval = env.approval(sha="0" * 64)
    with pytest.raises(ApprovalInvalidError):
        env.send(approval)
    assert env.wa.calls == []


def test_tampered_pdf_file_is_refused(env: Env, tmp_path: Path) -> None:
    approval = env.approval()
    assert env.doc is not None
    (tmp_path / "docs" / env.doc.caminho).write_bytes(b"%PDF-adulterado")
    with pytest.raises(DeliveryRefusedError, match="PDF inválido"):
        env.send(approval)
    assert env.wa.calls == []
    assert env.status() == "ready_to_send"


def test_missing_pdf_is_refused(session: Session, tmp_path: Path) -> None:
    env = Env(session, tmp_path)
    env.doc = None
    from sqlalchemy import delete

    from database.models import Document

    session.execute(delete(Document))
    session.commit()
    with pytest.raises(DeliveryRefusedError, match="DANFSe"):
        env.send(env.approval(sha=None))


@pytest.mark.parametrize(
    "status", ["issued", "awaiting_review", "sent", "cancelled", "needs_human"]
)
def test_wrong_state_is_refused(session: Session, tmp_path: Path, status: str) -> None:
    env = Env(session, tmp_path)
    env.request.status = status
    session.commit()
    with pytest.raises(DeliveryRefusedError, match="estado"):
        env.send(env.approval())
    assert env.wa.calls == []


def test_empty_text_is_refused(env: Env) -> None:
    with pytest.raises(DeliveryRefusedError, match="vazio"):
        env.send(env.approval(text="  "), text="  ")


@pytest.mark.parametrize(
    "error", [WhatsAppRejectedError("Número inválido"), WhatsAppUnavailableError("Sem rede")]
)
def test_meta_failure_records_failed_and_keeps_the_state(env: Env, error: Exception) -> None:
    env.wa.error = error
    approval = env.approval()
    result = env.send(approval)
    assert result.outcome == "failed"
    assert result.error in ("Número inválido", "Sem rede")
    assert env.status() == "ready_to_send"
    [out] = env.outbound()
    assert out.delivery_status == "failed"
    env.session.refresh(approval)
    assert approval.usado is True  # at most once: a retry needs a new approval
    assert env.audits()[-1].acao == "delivery_failed"
    # retry with a fresh approval works
    env.wa.error = None
    assert env.send(env.approval()).outcome == "sent"


def test_request_without_origin_conversation_is_refused(env: Env) -> None:
    env.request.message_ids = []
    env.session.commit()
    with pytest.raises(DeliveryRefusedError, match="conversa"):
        env.send(env.approval())


def test_delivery_status_events_update_the_sent_message_without_regressing(env: Env) -> None:
    from modules.whatsapp.ingestion import apply_status
    from modules.whatsapp.parser import StatusEvent

    result = env.send(env.approval())
    wa_id = result.wa_message_id
    assert wa_id is not None

    def event(status: str) -> StatusEvent:
        return StatusEvent(wa_message_id=wa_id, status=status, timestamp=NOW, recipient_phone=None)

    assert apply_status(env.session, event("delivered")) is True
    assert apply_status(env.session, event("read")) is True
    assert apply_status(env.session, event("delivered")) is False  # no regression
    assert apply_status(env.session, event("failed")) is False  # failed never overrides read
    env.session.commit()
    [out] = env.outbound()
    assert out.delivery_status == "read"
