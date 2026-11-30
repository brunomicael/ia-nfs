"""F10 / rule 6: every action leaves an audit trail, and the trail never holds secrets.

Four sweeps: every possible state transition; 1:1 correspondence between what the happy path
produced and what was audited; planted secret markers; and a watcher that fails any committed
transaction that changed business rows without writing an audit entry (so a new unaudited write
anywhere in the exercised flows cannot slip in).
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from apps.api.deps.ai import get_credential_store, get_provider_factory
from core.ai.provider import FakeLLMProvider
from core.workflow.machine import InvalidTransitionError, can_transition, transition
from core.workflow.states import ALL_STATES
from database.models import (
    Approval,
    AuditLog,
    Document,
    LlmCall,
    Message,
    ServiceRequest,
    Tenant,
)
from modules.nfse.client import FakeNfseClient, authorized
from modules.nfse.response_handler import NfseError, Rejected
from modules.review import service as review
from tests.integration.demo_world import (
    CHAVE,
    SECRET_MARKERS,
    TOMADOR_DOC,
    Demo,
    extraction,
)


@pytest.fixture
def demo(
    engine: Engine,
    app_client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Demo:
    return Demo(engine, app_client, tmp_path, monkeypatch)


def audits(engine: Engine, request_id: Any = None) -> list[AuditLog]:
    with Session(engine) as s:
        rows = list(s.scalars(select(AuditLog).order_by(AuditLog.created_at, AuditLog.id)))
    if request_id is not None:
        rows = [r for r in rows if r.entidade_id == str(request_id)]
    return rows


# ---- 1.1 every transition ----------------------------------------------------------------


def test_every_state_pair_is_audited_exactly_once(session: Session) -> None:
    tenant = Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    pairs = [(a, b) for a in sorted(ALL_STATES) for b in sorted(ALL_STATES)]
    for source, target in pairs:
        request = ServiceRequest(tenant_id=tenant.id, status=source)
        session.add(request)
        session.flush()
        allowed = can_transition(source, target)
        if allowed:
            transition(session, request, target, actor="system", reason="varredura")
        else:
            with pytest.raises(InvalidTransitionError):
                transition(session, request, target, actor="system", reason="varredura")
        rows = list(
            session.scalars(
                select(AuditLog).where(
                    AuditLog.entidade_id == str(request.id), AuditLog.acao == "state_transition"
                )
            )
        )
        assert len(rows) == 1, (source, target)
        assert rows[0].resultado == ("ok" if allowed else "invalid_transition"), (source, target)
        assert rows[0].actor == "system"
        assert (rows[0].detalhes or {})["from"] == source
        assert (rows[0].detalhes or {})["to"] == target
    assert len(pairs) == len(ALL_STATES) ** 2


# ---- 1.2 happy path: what was produced is what was audited --------------------------------


def test_happy_path_every_artifact_has_its_audit_entry(demo: Demo) -> None:
    rid = demo.happy_path()
    entries = audits(demo.engine)
    by_action: dict[str, list[AuditLog]] = {}
    for e in entries:
        by_action.setdefault(e.acao, []).append(e)

    with Session(demo.engine) as s:
        llm_calls = s.scalars(select(LlmCall).where(LlmCall.request_id == rid)).all()
        approvals = s.scalars(select(Approval)).all()
        documents = s.scalars(select(Document).where(Document.request_id == rid)).all()
        outbound = s.scalars(select(Message).where(Message.direcao == "out")).all()

    assert len(llm_calls) >= 1
    assert len(by_action["llm_call"]) == len(llm_calls)  # every LLM call, 1:1
    assert all(e.actor == "llm" for e in by_action["llm_call"])

    audited_approvals = {(e.detalhes or {})["approval_id"] for e in by_action["approval_recorded"]}
    assert audited_approvals == {str(a.id) for a in approvals}  # approve_emission + approve_send
    assert {a.acao for a in approvals} == {"approve_emission", "approve_send"}

    assert len(by_action["nfse_emission_authorized"]) == 1  # the issued NFS-e
    assert {d.tipo for d in documents} == {"dps_xml", "nfse_xml", "danfse_pdf"}
    assert len(by_action["danfse_generated"]) == sum(d.tipo == "danfse_pdf" for d in documents)

    sent = {(e.detalhes or {})["message_id"] for e in by_action["delivery_sent"]}
    assert sent == {str(m.id) for m in outbound}  # every outbound message

    # the status chain of the request is continuous and ends where the request ended
    chain = [e for e in audits(demo.engine, rid) if e.acao == "state_transition"]
    assert all(e.resultado == "ok" for e in chain)
    for before, after in zip(chain, chain[1:], strict=False):
        assert (before.detalhes or {})["to"] == (after.detalhes or {})["from"]
    assert (chain[-1].detalhes or {})["to"] == demo.status(rid) == "sent"

    # every entry has an author: the system, the model or the manager (never empty)
    with Session(demo.engine) as s:
        from database.models import User

        manager = str(s.scalars(select(User.id)).one())
    assert {e.actor for e in entries} <= {"system", "llm", manager}
    assert manager in {e.actor for e in audits(demo.engine, rid)}  # approvals and the send


def test_every_audited_action_is_known_to_the_timeline(demo: Demo) -> None:
    """The timeline falls back to the raw action name for unknown events: none may fall back."""
    rid = demo.happy_path()
    with Session(demo.engine) as s:
        from database.models import User

        user = s.scalars(select(User)).one()
        detail = review.get_detail(s, user, rid)
    raw_names = {e.acao for e in audits(demo.engine)}
    fallbacks = [t.text for t in detail.timeline if t.text in raw_names]
    assert fallbacks == []


def test_entries_of_one_transaction_keep_their_real_order(session: Session) -> None:
    tenant = Tenant(nome="E", cnpj="11222333000181")
    session.add(tenant)
    session.flush()
    request = ServiceRequest(tenant_id=tenant.id, status="received")
    session.add(request)
    session.flush()
    for step in ("received", "processing", "awaiting_review"):  # one transaction, three entries
        session.add(AuditLog(tenant_id=tenant.id, actor="system", acao=step,
                             entidade="service_requests", entidade_id=str(request.id)))  # fmt: skip
        session.flush()
    rows = session.scalars(
        select(AuditLog)
        .where(AuditLog.entidade_id == str(request.id))
        .order_by(AuditLog.created_at, AuditLog.id)
    )
    assert [r.acao for r in rows] == ["received", "processing", "awaiting_review"]


# ---- 1.3 no secrets, no bodies -------------------------------------------------------------


def test_audit_trail_holds_no_secret_and_no_body(demo: Demo) -> None:
    demo.happy_path()
    # a rejection and a question exercise the other audited paths
    rid2 = demo.inbound("Nota de R$ 900,00 de pintura")
    demo.analyze(rid2, extraction(amount="900.00", tomador={"nome": "João"}))
    demo.approve(rid2)
    rejected = Rejected([NfseError("E1", "falhou", None)], 400)
    demo.emit(rid2, FakeNfseClient(submit_results=[rejected]))
    dump = json.dumps(
        [[e.actor, e.acao, e.entidade, e.entidade_id, e.detalhes, e.resultado]
         for e in audits(demo.engine)],
        default=str, ensure_ascii=False,
    )  # fmt: skip
    leaked = [m for m in SECRET_MARKERS if m in dump]
    assert leaked == []
    assert TOMADOR_DOC[:6] not in dump  # not even a recognizable part of the taker's document


# ---- 1.4 writes of any kind are audited (watcher) ------------------------------------------


EXEMPT = {"AuditLog", "LlmCall", "Conversation", "DpsSequence"}


@pytest.fixture
def watch() -> Iterator[list[tuple[str, ...]]]:
    """Fail-list of committed transactions that changed business rows without an audit entry."""
    violations: list[tuple[str, ...]] = []

    def before_flush(session: Session, ctx: Any, instances: Any) -> None:
        info = session.info.setdefault("audit_watch", {"biz": set(), "audit": False})
        for obj in session.new:
            name = type(obj).__name__
            if name == "AuditLog":
                info["audit"] = True
            elif name not in EXEMPT:
                info["biz"].add(name)
        for obj in (*session.dirty, *session.deleted):
            name = type(obj).__name__
            if name not in EXEMPT and (obj in session.deleted or session.is_modified(obj)):
                info["biz"].add(name)

    def after_commit(session: Session) -> None:
        if session.in_transaction():  # a SAVEPOINT release: the outer transaction is still open
            return
        info = session.info.pop("audit_watch", None)
        if info and info["biz"] and not info["audit"]:
            violations.append(tuple(sorted(info["biz"])))

    def after_rollback(session: Session) -> None:
        session.info.pop("audit_watch", None)

    event.listen(Session, "before_flush", before_flush)
    event.listen(Session, "after_commit", after_commit)
    event.listen(Session, "after_soft_rollback", lambda s, prev: after_rollback(s))
    yield violations
    event.remove(Session, "before_flush", before_flush)
    event.remove(Session, "after_commit", after_commit)


def register_everything(demo: Demo) -> None:
    """Exercise every kind of write: requests, approvals, cadastros, rates and AI settings."""
    demo.happy_path()
    # rejected -> corrected -> reissued, reject and cancel
    rid = demo.inbound("Nota de R$ 1.500,00 de pintura")
    demo.analyze(rid, extraction())
    demo.approve(rid)
    rejected = Rejected([NfseError("E0123", "CNPJ inválido", None)], 400)
    demo.emit(rid, FakeNfseClient(submit_results=[rejected]))
    demo.edit(rid, {"valor": "1600.00"})
    demo.approve(rid)
    demo.emit(rid, FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe/>")]))
    demo.danfse(rid)
    info = demo.inbound("Preciso de uma nota de pintura")
    demo.analyze(info, extraction(amount=None, missing_fields=["amount"]))
    assert demo.send(info, "Qual o valor?").status_code == 200
    r3 = demo.inbound("Outra nota de R$ 100,00 de pintura")
    demo.analyze(r3, extraction(amount="100.00"))
    assert demo.post(f"/requests/{r3}/reject", {"reason": "valor errado"}).status_code == 200
    r4 = demo.inbound("Mais uma nota de R$ 50,00 de pintura")
    demo.analyze(r4, extraction(amount="50.00"))
    assert demo.post(f"/requests/{r4}/cancel", {"reason": "desistiu"}).status_code == 200
    with Session(demo.engine) as s:  # a manager recalculation of the informational preview
        from database.models import User

        review.request_rtc_preview(s, s.scalars(select(User)).one(), rid)
        s.commit()

    # cadastros and configuration through the real API
    app = demo.fastapi
    from core.security.credentials import InMemoryCredentialStore

    store, provider = InMemoryCredentialStore(), FakeLLMProvider()
    app.dependency_overrides[get_credential_store] = lambda: store
    app.dependency_overrides[get_provider_factory] = lambda: lambda key: provider
    new_client = {"cnpj": "11.222.333/0001-81", "razao_social": "Design Lima",
                  "regime_tributario": "simples_nacional", "municipio_ibge": "3106200",
                  "uf": "MG"}  # fmt: skip
    cid = demo.post("/clients", new_client).json()["id"]
    assert demo.http.put(f"/clients/{cid}", json={**new_client, "razao_social": "Design Lima 2"},
                         headers={"X-CSRF-Token": demo.csrf}).status_code == 200  # fmt: skip
    contact = demo.post(f"/clients/{cid}/contacts", {"telefone": "31988887777"}).json()["id"]
    assert demo.http.delete(f"/clients/{cid}/contacts/{contact}",
                            headers={"X-CSRF-Token": demo.csrf}).status_code == 204  # fmt: skip
    profile = demo.post(f"/clients/{cid}/invoice-profiles", {
        "nome": "Design", "palavras_chave": ["design"], "cod_servico_nacional": "17.06.01",
        "descricao_padrao": "Design gráfico", "aliquota_iss": "2.5"}).json()["id"]  # fmt: skip
    assert demo.http.delete(f"/clients/{cid}/invoice-profiles/{profile}",
                            headers={"X-CSRF-Token": demo.csrf}).status_code == 200  # fmt: skip
    rates = {"competencia": "2027-01", "anexos": {"III": {
        "p_cbs": "2.3874", "p_ibs": "0.0263",
        "sem_redistribuicao_iss": {"p_cbs": "2.3591", "p_ibs": "0.0260"}}}}  # fmt: skip
    resp = demo.http.put(f"/clients/{cid}/sn-rates", json=rates,
                         headers={"X-CSRF-Token": demo.csrf})  # fmt: skip
    assert resp.status_code == 201
    assert demo.http.delete(f"/clients/{cid}/sn-rates/{resp.json()['id']}",
                            headers={"X-CSRF-Token": demo.csrf}).status_code == 204  # fmt: skip
    ai = demo.http.put("/settings/ai", json={"api_key": "sk-ant-api03-OUTRA-CHAVE-1234"},
                       headers={"X-CSRF-Token": demo.csrf})  # fmt: skip
    assert ai.status_code == 200
    assert (
        demo.http.delete(f"/clients/{cid}", headers={"X-CSRF-Token": demo.csrf}).status_code == 200
    )


def test_no_committed_write_goes_without_an_audit_entry(
    demo: Demo, watch: list[tuple[str, ...]]
) -> None:
    register_everything(demo)
    assert watch == [], f"transações com escrita sem auditoria: {watch}"
    seen = {(e.acao, e.entidade) for e in audits(demo.engine)}
    for expected in (
        ("login", "users"),
        ("message_received", "messages"),
        ("request_created", "service_requests"),
        ("ai_decision", "service_requests"),
        ("approval_recorded", "service_requests"),
        ("nfse_emission_authorized", "service_requests"),
        ("nfse_emission_rejected", "service_requests"),
        ("danfse_generated", "service_requests"),
        ("delivery_sent", "service_requests"),
        ("delivery_status", "messages"),
        ("state_transition", "service_requests"),
        ("draft_edited", "service_requests"),
        ("rtc_preview_requested", "service_requests"),
        ("create", "clients"),
        ("update", "clients"),
        ("deactivate", "clients"),
        ("create", "client_contacts"),
        ("delete", "client_contacts"),
        ("create", "invoice_profiles"),
        ("deactivate", "invoice_profiles"),
        ("ai_settings_updated", "tenant_settings"),
        ("certificate_registered", "client_credentials"),
    ):
        assert expected in seen, (expected, sorted(seen))
