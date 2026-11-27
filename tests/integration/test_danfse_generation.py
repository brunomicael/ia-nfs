import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, Document
from modules.danfse.client import DanfseRejectedError, DanfseUnavailableError, FakeDanfseClient
from modules.danfse.generation import NOT_CONFIGURED, DanfseContext, generate_danfse
from modules.documents.storage import FileDocumentStorage, save_document
from tests.integration.review_world import World

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NFSE_XML = (FIXTURES / "nfse" / "nfse_autorizada.xml").read_bytes()
PDF = (FIXTURES / "danfse" / "minimal.pdf").read_bytes()
DPS_XML = (FIXTURES / "nfse" / "dps_valid.xml").read_bytes()
CHAVE = "3" * 50


class Env:
    def __init__(self, session: Session, tmp_path: Path, status: str = "issued") -> None:
        self.session = session
        self.w = World(session)
        self.storage = FileDocumentStorage(tmp_path / "docs")
        self.request = self.w.request(status)
        save_document(session, self.storage, self.request, "dps_xml", DPS_XML, origem="assinada")
        self.nfse = save_document(session, self.storage, self.request, "nfse_xml", NFSE_XML,
                                  chave_acesso=CHAVE, origem="sefin_nacional")  # fmt: skip
        self.api = FakeDanfseClient(result=PDF)

    def run(self, client: FakeDanfseClient | None | str = "default") -> str:
        api = self.api if client == "default" else client
        assert not isinstance(api, str)
        return generate_danfse(self.session, self.request.id, DanfseContext(api, self.storage))

    def status(self) -> str:
        self.session.refresh(self.request)
        return self.request.status

    def pdfs(self) -> list[Document]:
        return list(
            self.session.scalars(
                select(Document).where(
                    Document.request_id == self.request.id, Document.tipo == "danfse_pdf"
                )
            )
        )

    def audits(self, prefix: str = "danfse_") -> list[AuditLog]:
        return [
            a
            for a in self.session.scalars(
                select(AuditLog)
                .where(AuditLog.entidade_id == str(self.request.id))
                .order_by(AuditLog.created_at, AuditLog.id)
            )
            if a.acao.startswith(prefix)
        ]


@pytest.fixture
def env(session: Session, tmp_path: Path) -> Env:
    return Env(session, tmp_path)


def test_generates_pdf_and_moves_to_ready_to_send(env: Env) -> None:
    assert env.run() == "generated"
    assert env.status() == "ready_to_send"
    [pdf] = env.pdfs()
    assert pdf.chave_acesso == CHAVE and pdf.origem == "gerador_danfse"
    assert env.storage.read(pdf.caminho, pdf.sha256) == PDF
    # same transaction -> same created_at: compare without relying on order
    assert sorted(a.acao for a in env.audits()) == ["danfse_generated", "danfse_started"]
    [done] = env.audits("danfse_generated")
    assert (done.detalhes or {})["sha256"] == pdf.sha256


def test_generator_receives_exactly_the_nfse_xml_never_the_dps(env: Env) -> None:
    env.run()
    assert env.api.received == [NFSE_XML]
    assert DPS_XML not in env.api.received


@pytest.mark.parametrize(
    "status", ["awaiting_review", "approved_emission", "ready_to_send", "cancelled"]
)
def test_other_states_are_ignored(session: Session, tmp_path: Path, status: str) -> None:
    env = Env(session, tmp_path, status)
    assert env.run() == "ignored"
    assert env.status() == status and env.api.received == [] and env.pdfs() == []


def test_unknown_request_is_ignored(env: Env) -> None:
    ctx = DanfseContext(env.api, env.storage)
    assert generate_danfse(env.session, uuid.uuid4(), ctx) == "ignored"


def test_rerun_with_existing_pdf_does_not_call_the_generator(env: Env) -> None:
    save_document(env.session, env.storage, env.request, "danfse_pdf", PDF)
    assert env.run() == "already_generated"
    assert env.status() == "ready_to_send"
    assert env.api.received == [] and len(env.pdfs()) == 1


def test_second_run_after_success_is_ignored(env: Env) -> None:
    env.run()
    assert env.run() == "ignored"
    assert len(env.pdfs()) == 1 and len(env.api.received) == 1


def test_not_configured_keeps_issued(env: Env) -> None:
    assert env.run(None) == "not_configured"
    assert env.status() == "issued" and env.pdfs() == []
    [failed] = env.audits("danfse_failed")
    assert (failed.detalhes or {})["motivo"] == NOT_CONFIGURED


def test_missing_nfse_xml_does_not_call_the_generator(env: Env) -> None:
    env.session.delete(env.nfse)
    env.session.flush()
    assert env.run() == "integrity_error"
    assert env.status() == "issued" and env.api.received == []


def test_tampered_nfse_xml_does_not_call_the_generator(env: Env, tmp_path: Path) -> None:
    (tmp_path / "docs" / env.nfse.caminho).write_bytes(b"<NFSe>adulterado</NFSe>")
    assert env.run() == "integrity_error"
    assert env.status() == "issued" and env.api.received == []
    [failed] = env.audits("danfse_failed")
    assert "hash" in (failed.detalhes or {})["motivo"]


def test_rejected_keeps_issued_with_the_generator_message(env: Env) -> None:
    env.api.result = DanfseRejectedError("infNFSe Id is empty", 400)
    assert env.run() == "rejected"
    assert env.status() == "issued" and env.pdfs() == []
    [failed] = env.audits("danfse_failed")
    assert (failed.detalhes or {})["motivo"] == "infNFSe Id is empty"


def test_non_pdf_answer_is_not_stored(env: Env) -> None:
    env.api.result = DanfseRejectedError("A resposta do gerador de DANFSe não é um PDF", 200)
    assert env.run() == "rejected"
    assert env.pdfs() == [] and env.status() == "issued"


def test_unavailable_keeps_issued(env: Env) -> None:
    env.api.result = DanfseUnavailableError("Gerador de DANFSe indisponível (HTTP 503)", 503)
    assert env.run() == "unavailable"
    assert env.status() == "issued" and env.pdfs() == []
    assert len(env.audits("danfse_unavailable")) == 1


def test_audit_never_contains_the_xml_or_the_pdf(env: Env) -> None:
    env.run()
    blob = json.dumps([a.detalhes for a in env.audits("")], default=str)
    assert "<NFSe" not in blob and "%PDF" not in blob and "Silva Pinturas" not in blob


def test_transition_is_audited_by_system(env: Env) -> None:
    env.run()
    [t] = env.audits("state_transition")
    assert t.actor == "system" and (t.detalhes or {})["to"] == "ready_to_send"
