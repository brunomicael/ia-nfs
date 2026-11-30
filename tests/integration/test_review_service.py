import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.workflow.machine import InvalidTransitionError, transition
from database.models import Approval, AuditLog, LlmCall, ServiceRequest, TaxCalculation
from modules.documents.storage import FileDocumentStorage, save_document
from modules.review import service
from modules.review.service import (
    ApprovalBlockedError,
    ReasonRequiredError,
    RequestNotFoundError,
    approval_still_valid,
)
from tests.integration.review_world import World


@pytest.fixture
def w(session: Session) -> World:
    return World(session)


def ids(items: list[service.QueueItem]) -> list[uuid.UUID]:
    return [i.id for i in items]


# ---- queue ----


def test_queue_is_oldest_first_and_hides_final_states_by_default(w: World) -> None:
    newer = w.request("needs_human", minutes=30)
    oldest = w.request("awaiting_review", minutes=0)
    middle = w.request("awaiting_info", minutes=10)
    for status in ("rejected", "cancelled", "sent"):
        w.request(status, minutes=5)
    assert ids(service.list_queue(w.session, w.gestor)) == [oldest.id, middle.id, newer.id]


def test_queue_filters_by_status_and_client(w: World) -> None:
    a = w.request("needs_human", minutes=1)
    b = w.request("awaiting_review", minutes=2)
    c = w.request("needs_human", minutes=3, client=w.other_client)
    assert ids(service.list_queue(w.session, w.gestor, status="needs_human")) == [a.id, c.id]
    assert ids(service.list_queue(w.session, w.gestor, client_id=w.other_client.id)) == [c.id]
    both = service.list_queue(w.session, w.gestor, status="needs_human", client_id=w.client.id)
    assert ids(both) == [a.id] and b.id not in ids(both)


def test_queue_can_show_final_states_explicitly(w: World) -> None:
    w.request("cancelled", minutes=1)
    done = w.request("awaiting_review", minutes=2)
    assert len(service.list_queue(w.session, w.gestor, status="all")) == 2
    assert ids(service.list_queue(w.session, w.gestor, status="cancelled")) != [done.id]
    assert len(service.list_queue(w.session, w.gestor, status="cancelled")) == 1


def test_queue_item_fields_and_unknown_sender(w: World) -> None:
    r = w.request("awaiting_review")
    unknown = w.request(
        "needs_human", minutes=1, intent="unknown_sender", notes="Remetente desconhecido"
    )
    unknown.client_id = None
    w.session.flush()
    items = {i.id: i for i in service.list_queue(w.session, w.gestor)}
    assert items[r.id].client_name == "Pinturas Silva Ltda" and items[r.id].confidence == 0.93
    assert items[r.id].intent == "emitir_nota_fiscal" and items[r.id].message_count == 1
    assert items[unknown.id].client_name is None and items[unknown.id].intent == "unknown_sender"


def test_queue_is_isolated_by_office(w: World) -> None:
    other = World(w.session, cnpj="11444777000161")
    mine = w.request("needs_human")
    other.request("needs_human")
    assert ids(service.list_queue(w.session, w.gestor)) == [mine.id]
    assert ids(service.list_queue(w.session, other.gestor)) != [mine.id]
    with pytest.raises(RequestNotFoundError):
        service.get_detail(w.session, other.gestor, mine.id)


# ---- detail ----


def test_detail_has_everything_the_manager_needs(w: World) -> None:
    r = w.request(
        "awaiting_review",
        texts=("Olá", "nota de R$ 1.500,00 de pintura"),
        extracted={
            "profile_id": str(w.profile.id),
            "alerts": ["Divergência X"],
            "amount": "1500.00",
        },
    )
    w.draft(r)
    detail = service.get_detail(w.session, w.gestor, r.id)
    assert [m.conteudo for m in detail.messages] == ["Olá", "nota de R$ 1.500,00 de pintura"]
    assert detail.client is not None and detail.client.razao_social == "Pinturas Silva Ltda"
    assert detail.profile is not None and detail.profile.nome == "Serviço de pintura"
    assert detail.draft is not None and detail.draft.valor is not None
    assert detail.alerts == ["Divergência X"] and detail.extracted["amount"] == "1500.00"
    assert detail.suggested_question is None
    assert detail.approve.allowed is True and detail.can_reject and detail.can_cancel


def test_detail_without_dps_explains_why_approval_is_blocked(w: World) -> None:
    r = w.request("awaiting_review")
    w.draft(r, dps=None, errors=["DPS ainda não gerada"])
    detail = service.get_detail(w.session, w.gestor, r.id)
    assert detail.approve.allowed is False and "DPS ainda não gerada" in (
        detail.approve.reason or ""
    )


def test_detail_suggests_a_question_only_for_awaiting_info(w: World) -> None:
    r = w.request("awaiting_info", missing=["amount"])
    detail = service.get_detail(w.session, w.gestor, r.id)
    assert detail.suggested_question and "valor da nota" in detail.suggested_question
    assert detail.can_reject is False and detail.can_cancel is True
    other = w.request("needs_human", minutes=1)
    assert service.get_detail(w.session, w.gestor, other.id).suggested_question is None


def test_detail_actions_follow_the_state_machine(w: World) -> None:
    final = w.request("cancelled")
    d = service.get_detail(w.session, w.gestor, final.id)
    assert (d.can_reject, d.can_cancel, d.approve.allowed) == (False, False, False)


def test_timeline_merges_audit_messages_llm_calls_and_actors(w: World) -> None:
    r = w.request("processing", texts=("nota de pintura",))
    from core.audit import record

    record(
        w.session,
        tenant_id=w.tenant.id,
        actor="system",
        acao="message_received",
        entidade="messages",
        entidade_id=r.message_ids[0],
        detalhes={"tipo": "text"},
    )
    call = LlmCall(tenant_id=w.tenant.id, request_id=r.id, provider="anthropic", modelo="haiku-x",
                   input_tokens=100, output_tokens=20, status="ok")  # fmt: skip
    w.session.add(call)
    w.session.flush()
    record(w.session, tenant_id=w.tenant.id, actor="llm", acao="llm_call", entidade="llm_calls",
           entidade_id=call.id, detalhes={"modelo": "haiku-x", "status": "ok",
                                          "input_tokens": 100, "output_tokens": 20})  # fmt: skip
    transition(w.session, r, "awaiting_review", actor="system", reason="IA concluiu")
    transition(w.session, r, "approved_emission", actor=str(w.gestor.id))
    unrelated = w.request("needs_human", minutes=9)
    transition(w.session, unrelated, "cancelled", actor="system")

    texts = [(t.actor, t.text) for t in service.get_detail(w.session, w.gestor, r.id).timeline]
    assert ("Sistema", "Mensagem recebida (text)") in texts
    assert ("IA", "Chamada à IA (haiku-x, ok, 120 tokens)") in texts
    assert ("Sistema", "Status: processing → awaiting_review — IA concluiu") in texts
    assert ("Gestora Ana", "Status: awaiting_review → approved_emission") in texts
    assert not any("needs_human → cancelled" in t for _, t in texts)  # other requests excluded


def test_timeline_shows_refused_transitions(w: World) -> None:
    r = w.request("needs_human")
    with pytest.raises(InvalidTransitionError):
        transition(w.session, r, "approved_emission", actor=str(w.gestor.id))
    items = service.get_detail(w.session, w.gestor, r.id).timeline
    assert items and items[-1].ok is False and "Transição recusada" in items[-1].text


# ---- approve ----


def test_approve_records_snapshot_and_moves_to_approved_emission(w: World) -> None:
    r = w.request("awaiting_review")
    d = w.draft(r)
    approval = service.approve(w.session, w.gestor, r.id)
    w.session.refresh(r)
    assert r.status == "approved_emission"
    assert (approval.acao, approval.user_id, approval.usado) == (
        "approve_emission",
        w.gestor.id,
        False,
    )
    snap = approval.payload_snapshot
    assert snap["valor"] == "1500.00" and snap["profile_id"] == str(w.profile.id)
    assert snap["tomador"] == d.tomador and len(snap["dps_sha256"]) == 64
    steps = [
        x.detalhes
        for x in w.session.scalars(
            select(AuditLog).where(
                AuditLog.acao == "state_transition", AuditLog.entidade_id == str(r.id)
            )
        )
    ]
    assert steps == [
        {"from": "awaiting_review", "to": "approved_emission", "motivo": "Emissão aprovada"}
    ]
    assert w.session.scalars(select(AuditLog).where(AuditLog.acao == "approval_recorded")).one()


@pytest.mark.parametrize(
    ("status", "draft_kwargs", "fragment"),
    [
        (
            "awaiting_review",
            {"dps": None, "errors": ["DPS ainda não gerada"]},
            "DPS ainda não gerada",
        ),
        ("awaiting_review", {"errors": ["erro"]}, "erro"),
        ("awaiting_review", None, "rascunho"),
        ("needs_human", {}, "aguardando revisão"),
    ],
)
def test_approve_is_blocked_without_a_valid_dps(
    w: World, status: str, draft_kwargs: dict[str, object] | None, fragment: str
) -> None:
    r = w.request(status)
    if draft_kwargs is not None:
        w.draft(r, **draft_kwargs)  # type: ignore[arg-type]
    with pytest.raises(ApprovalBlockedError) as exc:
        service.approve(w.session, w.gestor, r.id)
    assert fragment in str(exc.value)
    w.session.refresh(r)
    assert r.status == status
    assert w.session.scalars(select(Approval)).all() == []


def test_approval_loses_validity_when_the_draft_changes(w: World) -> None:
    r = w.request("awaiting_review")
    d = w.draft(r)
    approval = service.approve(w.session, w.gestor, r.id)
    assert approval_still_valid(approval, d) is True
    d.valor = d.valor + 1
    assert approval_still_valid(approval, d) is False
    d.valor = d.valor - 1
    d.dps_xml = "<DPS>alterada</DPS>"
    assert approval_still_valid(approval, d) is False
    d.dps_xml = "<DPS>ok</DPS>"
    assert approval_still_valid(approval, d) is True
    assert approval_still_valid(approval, None) is False


# ---- reject / cancel ----


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_reject_requires_a_reason(w: World, reason: str | None) -> None:
    r = w.request("awaiting_review")
    with pytest.raises(ReasonRequiredError):
        service.reject(w.session, w.gestor, r.id, reason)
    w.session.refresh(r)
    assert r.status == "awaiting_review"


def test_reject_with_reason(w: World) -> None:
    r = w.request("awaiting_review")
    approval = service.reject(w.session, w.gestor, r.id, "  Valor diferente do combinado ")
    w.session.refresh(r)
    assert (r.status, r.review_notes) == ("rejected", "Valor diferente do combinado")
    assert approval.acao == "reject" and approval.payload_snapshot == {
        "motivo": "Valor diferente do combinado"
    }


def test_reject_is_only_possible_from_review(w: World) -> None:
    r = w.request("needs_human")
    with pytest.raises(InvalidTransitionError):
        service.reject(w.session, w.gestor, r.id, "motivo")


def test_cancel_a_needs_human_request_with_a_reason(w: World) -> None:
    r = w.request("needs_human", notes="Serviço sem perfil cadastrado")
    service.cancel(w.session, w.gestor, r.id, "tratado manualmente")
    w.session.refresh(r)
    assert (
        r.status == "cancelled"
        and r.review_notes == "Serviço sem perfil cadastrado\nCancelada: tratado manualmente"
    )
    assert ids(service.list_queue(w.session, w.gestor)) == []  # leaves the default queue
    log = w.session.scalars(select(AuditLog).where(AuditLog.acao == "state_transition")).one()
    assert log.actor == str(w.gestor.id) and (log.detalhes or {})["motivo"] == "tratado manualmente"


def test_cancel_without_reason_and_on_a_final_state(w: World) -> None:
    r = w.request("awaiting_info")
    service.cancel(w.session, w.gestor, r.id)
    with pytest.raises(InvalidTransitionError):
        service.cancel(w.session, w.gestor, r.id)


def test_actions_are_isolated_by_office(w: World) -> None:
    other = World(w.session, cnpj="11444777000161")
    r = w.request("needs_human")
    for call in (lambda: service.cancel(w.session, other.gestor, r.id),
                 lambda: service.reject(w.session, other.gestor, r.id, "x"),
                 lambda: service.approve(w.session, other.gestor, r.id)):  # fmt: skip
        with pytest.raises(RequestNotFoundError):
            call()


def test_pending_count_counts_what_needs_attention(w: World) -> None:
    for status in (
        "needs_human",
        "awaiting_info",
        "awaiting_review",
        "approved_emission",
        "cancelled",
    ):
        w.request(status)
    assert service.pending_count(w.session, w.gestor) == 3
    _ = datetime.now(UTC)


# ---- DANFSe situation (derived from documents and audit) ----


def _danfse_event(w: World, r: ServiceRequest, acao: str, minute: int, **detalhes: object) -> None:
    w.session.add(
        AuditLog(
            tenant_id=r.tenant_id, actor="system", acao=acao, entidade="service_requests",
            entidade_id=str(r.id), detalhes=detalhes,
            resultado="ok",
            created_at=datetime(2026, 11, 24, 12, minute, tzinfo=UTC),
        )
    )  # fmt: skip
    w.session.flush()


def test_danfse_status_only_for_issued_and_ready_to_send(w: World) -> None:
    assert service.get_detail(w.session, w.gestor, w.request("awaiting_review").id).danfse is None
    issued = service.get_detail(w.session, w.gestor, w.request("issued").id)
    assert issued.danfse is not None and issued.danfse.situacao == "pendente"
    assert issued.can_retry_danfse is True
    ready = service.get_detail(w.session, w.gestor, w.request("ready_to_send").id)
    assert ready.can_retry_danfse is False


def test_danfse_status_follows_the_last_outcome(w: World) -> None:
    r = w.request("issued")
    _danfse_event(w, r, "danfse_unavailable", 1, motivo="fora do ar")
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "pendente" and "fora do ar" in (d.motivo or "")
    _danfse_event(w, r, "danfse_started", 2)
    _danfse_event(w, r, "danfse_failed", 2, motivo="infNFSe Id is empty")
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "erro" and d.motivo == "infNFSe Id is empty"
    _danfse_event(w, r, "danfse_retry_requested", 3)
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "pendente" and d.motivo is None
    _danfse_event(w, r, "danfse_enqueue_failed", 4)
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "erro" and "Fila" in (d.motivo or "")


def test_refused_retry_does_not_hide_the_error(w: World) -> None:
    r = w.request("issued")
    _danfse_event(w, r, "danfse_failed", 1, motivo="recusado")
    w.session.add(
        AuditLog(
            tenant_id=r.tenant_id, actor="system", acao="danfse_retry_requested",
            entidade="service_requests", entidade_id=str(r.id), detalhes={},
            resultado="refused", created_at=datetime(2026, 11, 24, 12, 5, tzinfo=UTC),
        )
    )  # fmt: skip
    w.session.flush()
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "erro"


def test_danfse_status_is_generated_with_the_pdf(w: World, tmp_path: Path) -> None:
    r = w.request("ready_to_send")
    doc = save_document(w.session, FileDocumentStorage(tmp_path), r, "danfse_pdf", b"%PDF-1.4")
    d = service.get_detail(w.session, w.gestor, r.id).danfse
    assert d is not None and d.situacao == "gerado" and d.document is not None
    assert d.document.id == doc.id


def test_retry_danfse_refuses_other_states_and_audits(w: World) -> None:
    r = w.request("ready_to_send")
    with pytest.raises(service.RetryNotAllowedError):
        service.retry_danfse(w.session, w.gestor, r.id)
    [entry] = w.session.scalars(
        select(AuditLog).where(AuditLog.acao == "danfse_retry_requested")
    ).all()
    assert entry.resultado == "refused" and entry.actor == str(w.gestor.id)


# ---- CBS/IBS preview in the detail (step 6b) ----


def _calc(w: World, r: ServiceRequest, versao: int, status: str = "ok", minute: int = 0) -> None:
    item = {"nObj": 1, "estadoItem": "CALCULADO", "tribCalc": {"vCBSSN": "35.85"}}
    w.session.add(
        TaxCalculation(
            tenant_id=r.tenant_id, request_id=r.id, draft_versao=versao, status=status,
            response_payload={"objetos": [item], "total": {"vCBSSNtot": "35.85"}},
            alertas=[], created_at=datetime(2026, 11, 24, 12, minute, tzinfo=UTC),
        )
    )  # fmt: skip
    w.session.flush()


def test_rtc_preview_of_the_current_version(w: World) -> None:
    r = w.request("awaiting_review")
    w.draft(r, dps="<DPS/>")
    assert service.get_detail(w.session, w.gestor, r.id).rtc is not None
    assert service.get_detail(w.session, w.gestor, r.id).rtc.calculation is None  # type: ignore[union-attr]
    _calc(w, r, 1)
    rtc = service.get_detail(w.session, w.gestor, r.id).rtc
    assert rtc is not None and rtc.calculation is not None and not rtc.outdated
    assert rtc.item is not None and rtc.item["tribCalc"]["vCBSSN"] == "35.85"
    assert rtc.total == {"vCBSSNtot": "35.85"} and not rtc.not_applicable


def test_rtc_preview_of_an_older_version_is_outdated(w: World) -> None:
    r = w.request("awaiting_review")
    w.draft(r, dps="<DPS/>")
    _calc(w, r, 1)
    newer = w.draft(r, dps="<DPS/>")
    newer.versao = 2
    w.session.flush()
    rtc = service.get_detail(w.session, w.gestor, r.id).rtc
    assert rtc is not None and rtc.outdated and rtc.calculation is not None


def test_rtc_preview_not_applicable_and_without_dps(w: World) -> None:
    r = w.request("awaiting_review")
    assert service.get_detail(w.session, w.gestor, r.id).rtc is None  # no draft
    w.draft(r, dps="<DPS/>")
    w.client.regime_tributario = "lucro_presumido"
    w.session.flush()
    rtc = service.get_detail(w.session, w.gestor, r.id).rtc
    assert rtc is not None and rtc.not_applicable


def test_valid_draft_versao_and_manual_request(w: World) -> None:
    r = w.request("awaiting_review")
    assert service.valid_draft_versao(w.session, r) is None
    w.draft(r, dps="<DPS/>", errors=["erro"])
    assert service.valid_draft_versao(w.session, r) is None
    assert service.get_detail(w.session, w.gestor, r.id).can_request_rtc is False
    with pytest.raises(service.PreviewNotAllowedError):
        service.request_rtc_preview(w.session, w.operador, r.id)
    refused = w.session.scalars(
        select(AuditLog).where(AuditLog.acao == "rtc_preview_requested")
    ).one()
    assert refused.resultado == "refused"
    ok = w.request("awaiting_review", minutes=1)
    w.draft(ok, dps="<DPS/>")
    assert service.request_rtc_preview(w.session, w.operador, ok.id) == 1
    assert service.get_detail(w.session, w.gestor, ok.id).can_request_rtc is True
