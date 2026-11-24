import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Approval, AuditLog, Document, NfseEmission
from modules.documents.storage import FileDocumentStorage
from modules.nfse.certificates import env_password_name
from modules.nfse.client import FakeNfseClient, NfseDocument, authorized
from modules.nfse.emission import EmissionContext, emit_nfse
from modules.nfse.response_handler import (
    NfseCommunicationError,
    NfseError,
    NfseNotAuthorizedError,
    NotAuthorized,
    Rejected,
    Unavailable,
)
from modules.nfse.signer import verify_signed_dps
from modules.review import service as review
from scripts.register_certificate import register_certificate
from tests.cert_factory import make_cert, write_pfx
from tests.integration.review_world import World

DPS = (Path(__file__).resolve().parents[1] / "fixtures/nfse/dps_valid.xml").read_text().strip()
DPS_ID = "DPS310620021122233300018100001000000000000001"
PASSWORD = "senha-do-pfx"  # noqa: S105 - test password
CHAVE = "3" * 50
BASE_URL = "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional"


class Env:
    def __init__(self, session: Session, tmp_path: Path, *, with_cert: bool = True) -> None:
        self.session = session
        self.w = World(session)
        self.certs = tmp_path / "certs"
        self.cert = make_cert(self.w.client.cnpj)
        self.env = {env_password_name("silva"): PASSWORD}
        if with_cert:
            write_pfx(self.certs, "silva", self.cert, PASSWORD)
            register_certificate(session, client_cnpj=self.w.client.cnpj, ref="silva",
                                 certs_dir=self.certs, environ=self.env)  # fmt: skip
        self.storage = FileDocumentStorage(tmp_path / "docs")
        self.request = self.w.request("awaiting_review")
        self.draft = self.w.draft(self.request, dps=DPS)
        self.approval = review.approve(session, self.w.gestor, self.request.id)

    def ctx(self, api: FakeNfseClient, base_url: str = BASE_URL) -> EmissionContext:
        return EmissionContext(base_url, self.certs, lambda cert: api, self.storage, self.env)

    def run(self, api: FakeNfseClient, base_url: str = BASE_URL) -> str:
        return emit_nfse(self.session, self.request.id, self.ctx(api, base_url))

    def status(self) -> str:
        self.session.refresh(self.request)
        return self.request.status

    def emissions(self) -> list[NfseEmission]:
        return list(self.session.scalars(select(NfseEmission)))

    def used(self) -> bool:
        self.session.refresh(self.approval)
        return self.approval.usado


@pytest.fixture
def env(session: Session, tmp_path: Path) -> Env:
    return Env(session, tmp_path)


def test_authorized_stores_documents_key_and_marks_the_approval_used(env: Env) -> None:
    api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe>ok</NFSe>")])
    assert env.run(api) == "authorized" and env.status() == "issued" and env.used()
    docs = {d.tipo: d for d in env.session.scalars(select(Document))}
    assert set(docs) == {"dps_xml", "nfse_xml"} and docs["nfse_xml"].chave_acesso == CHAVE
    stored = env.storage.read(docs["nfse_xml"].caminho, docs["nfse_xml"].sha256)
    assert stored == b"<NFSe>ok</NFSe>"
    signed = env.storage.read(docs["dps_xml"].caminho, docs["dps_xml"].sha256).decode()
    assert verify_signed_dps(signed, env.cert.cert_pem()) and signed == api.sent[0]
    (row,) = env.emissions()
    assert (row.situacao, row.chave_acesso, row.tentativas) == ("authorized", CHAVE, 1)
    assert row.dps_id == DPS_ID
    assert api.calls[:2] == [f"dps_exists:{DPS_ID}", "submit"]  # looked up before sending


def test_audit_trail_has_no_secrets_or_xml(env: Env) -> None:
    env.run(FakeNfseClient(submit_results=[authorized(CHAVE)]))
    logs = env.session.scalars(select(AuditLog).where(AuditLog.acao.like("nfse_emission_%"))).all()
    assert {entry.acao for entry in logs} == {"nfse_emission_started", "nfse_emission_authorized"}
    blob = json.dumps([entry.detalhes for entry in logs])
    assert PASSWORD not in blob and "PRIVATE" not in blob and "<DPS" not in blob


def test_a_dps_already_authorized_is_recovered_without_sending(env: Env) -> None:
    api = FakeNfseClient(exists=True, chave=CHAVE, nfse=NfseDocument(CHAVE, "<NFSe>ja</NFSe>"))
    assert env.run(api) == "authorized" and env.status() == "issued"
    assert "submit" not in api.calls and api.sent == []
    assert {d.tipo for d in env.session.scalars(select(Document))} == {"nfse_xml"}


def test_existing_nfse_with_unrecoverable_key_goes_to_error_without_sending(env: Env) -> None:
    api = FakeNfseClient(exists=True, chave=None)
    assert env.run(api) == "error" and env.status() == "emission_error" and env.used()
    assert "submit" not in api.calls
    assert "portal" in (env.emissions()[0].mensagem or "")


def test_rejection_records_codes_and_returns_to_the_queue(env: Env) -> None:
    rejected = Rejected([NfseError("E0123", "CNPJ inválido", "prest"), NfseError("E9", "x")], 400)
    assert env.run(FakeNfseClient(submit_results=[rejected])) == "rejected"
    assert env.status() == "emission_error" and env.used()
    (row,) = env.emissions()
    assert row.situacao == "rejected" and row.http_status == 400
    assert row.erros[0] == {"codigo": "E0123", "descricao": "CNPJ inválido", "complemento": "prest"}
    assert "E0123: CNPJ inválido (prest)" in (row.mensagem or "")
    assert not list(env.session.scalars(select(Document)))


def test_a_used_approval_cannot_emit_again(env: Env) -> None:
    env.run(FakeNfseClient(submit_results=[Rejected([NfseError("E1", "x")], 400)]))
    env.request.status = "approved_emission"  # noqa: SLF001 - simulate a wrong re-queue
    api = FakeNfseClient(submit_results=[authorized(CHAVE)])
    assert env.run(api) == "error" and api.calls == []


def test_communication_failure_keeps_the_state_and_the_retry_looks_up_first(env: Env) -> None:
    down = FakeNfseClient(submit_results=[Unavailable("tempo esgotado", None)])
    assert env.run(down) == "unavailable" and env.status() == "approved_emission"
    assert not env.used()
    (row,) = env.emissions()
    assert (row.situacao, row.tentativas, row.mensagem) == ("unavailable", 1, "tempo esgotado")
    # the first POST may have been processed: the retry finds the NFS-e and does not resend
    again = FakeNfseClient(exists=True, chave=CHAVE, nfse=NfseDocument(CHAVE, "<NFSe/>"))
    assert env.run(again) == "authorized" and again.sent == []
    (row,) = env.emissions()
    assert (row.situacao, row.tentativas) == ("authorized", 2)  # one row, resumed


def test_lookup_failure_means_no_sending_at_all(env: Env) -> None:
    api = FakeNfseClient(exists=NfseCommunicationError("API indisponível", 503))
    assert env.run(api) == "unavailable" and env.status() == "approved_emission"
    assert api.sent == [] and "submit" not in api.calls


@pytest.mark.parametrize("via", ["lookup", "submit"])
def test_credentialing_refusal_blocks_the_request(env: Env, via: str) -> None:
    api = (
        FakeNfseClient(exists=NfseNotAuthorizedError(403))
        if via == "lookup"
        else FakeNfseClient(submit_results=[NotAuthorized(401, "x")])
    )
    assert env.run(api) == "blocked" and env.status() == "blocked_credentialing"
    assert not env.used()  # the approval stays valid for the retry
    assert "HTTP" in (env.emissions()[0].mensagem or "")


def test_missing_url_blocks_without_calling_the_api(env: Env) -> None:
    api = FakeNfseClient()
    assert env.run(api, base_url="") == "blocked" and env.status() == "blocked_credentialing"
    assert api.calls == [] and "NFSE_BASE_URL" in (env.emissions()[0].mensagem or "")


def test_no_certificate_blocks_with_the_reason(session: Session, tmp_path: Path) -> None:
    env = Env(session, tmp_path, with_cert=False)
    api = FakeNfseClient()
    assert env.run(api) == "blocked" and env.status() == "blocked_credentialing"
    assert api.calls == [] and "sem certificado" in (env.emissions()[0].mensagem or "")


def test_a_changed_draft_invalidates_the_approval(env: Env) -> None:
    env.w.draft(env.request, dps=DPS.replace("1500.00", "1600.00")).versao = 2
    api = FakeNfseClient(submit_results=[authorized(CHAVE)])
    assert env.run(api) == "error" and env.status() == "emission_error"
    assert api.calls == [] and env.used()
    log = env.session.scalars(select(AuditLog).where(AuditLog.acao == "nfse_emission_error")).one()
    assert "mudou" in (log.detalhes or {})["motivo"]


@pytest.mark.parametrize("status", ["awaiting_review", "needs_human", "issued", "cancelled"])
def test_only_approved_requests_are_ever_transmitted(env: Env, status: str) -> None:
    env.request.status = status  # noqa: SLF001 - arrange a non-approved state
    api = FakeNfseClient(submit_results=[authorized(CHAVE)])
    assert env.run(api) == "ignored" and api.calls == [] and env.status() == status


def test_no_approval_at_all_never_transmits(env: Env) -> None:
    for approval in env.session.scalars(select(Approval)):
        env.session.delete(approval)
    env.session.flush()
    api = FakeNfseClient(submit_results=[authorized(CHAVE)])
    assert env.run(api) == "error" and api.calls == []
