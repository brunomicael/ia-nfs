"""CLAUDE.md section 17: the demonstration script end to end, with fakes for outside parties."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from core.workflow.machine import transition
from database.models import Approval, Document, NfseDraft, ServiceRequest
from modules.delivery.service import ApprovalInvalidError, send_to_client
from modules.nfse.client import FakeNfseClient, authorized
from modules.nfse.response_handler import NfseError, Rejected
from tests.integration.demo_world import BODY_MARK, CHAVE, Demo, extraction


@pytest.fixture
def demo(
    engine: Engine,
    app_client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Demo:
    return Demo(engine, app_client, tmp_path, monkeypatch)


def test_happy_path_sends_nothing_until_the_manager_clicks(demo: Demo) -> None:
    rid = demo.inbound(f"Bom dia, preciso de uma nota de R$ 1.500,00 de pintura {BODY_MARK}")
    assert demo.wa.calls == []  # step 2: no automatic reply
    assert demo.analyze(rid, extraction()) == "awaiting_review"
    assert demo.status(rid) == "awaiting_review"
    assert demo.wa.calls == []  # step 3: the request is only in the queue
    page = demo.detail(rid)
    assert "Serviço de pintura" in page and "1.500,00" in page
    with Session(demo.engine) as s:
        draft = s.scalars(select(NfseDraft).where(NfseDraft.request_id == rid)).one()
        assert draft.validation_errors == [] and draft.dps_xml  # a valid DPS

    assert demo.approve(rid).status_code == 200  # step 4
    assert demo.status(rid) == "approved_emission" and demo.queue.emissions == [rid]
    assert demo.wa.calls == []

    api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe>ok</NFSe>")])
    assert demo.emit(rid, api) == "authorized"  # step 5
    assert demo.status(rid) == "issued" and len(api.sent) == 1
    assert demo.danfse(rid) == "generated"
    assert demo.status(rid) == "ready_to_send"
    with Session(demo.engine) as s:
        kinds = {d.tipo for d in s.scalars(select(Document).where(Document.request_id == rid))}
    assert kinds == {"dps_xml", "nfse_xml", "danfse_pdf"}
    assert demo.wa.calls == []  # ready to send is not sent

    resp = demo.send(rid, "Segue sua nota")  # step 6: the manager's click
    assert resp.status_code == 200 and resp.json()["outcome"] == "sent"
    assert [c[0] for c in demo.wa.calls] == ["upload", "document"]
    assert demo.status(rid) == "sent"

    [out] = demo.outbound()  # step 7: the Meta reports delivery and reading
    demo.delivery_event(out.wa_message_id, "delivered")
    demo.delivery_event(out.wa_message_id, "read")
    page = demo.detail(rid)
    assert "lida" in page

    for step in ("Mensagem recebida", "Decisão da IA", "Registro de approve_emission",
                 "NFS-e autorizada", "DANFSe gerado", "enviado(a) ao cliente"):  # fmt: skip
        assert step in page, step  # step 8: every step in the timeline
    assert "Gestora Ana" in page  # with its author


def test_out_of_scope_request_is_flagged_and_nothing_runs(demo: Demo) -> None:
    rid = demo.inbound("Preciso da declaração de faturamento deste mês")
    demo.analyze(rid, extraction(intent="declaracao_faturamento", amount=None,
                                 service_profile_hint=None, tomador={"nome": None}))  # fmt: skip
    assert demo.status(rid) == "needs_human"
    with Session(demo.engine) as s:
        request = s.get(ServiceRequest, rid)
        assert request is not None and request.intent == "declaracao_faturamento"
        assert s.scalars(select(NfseDraft)).all() == []
    assert demo.queue.emissions == [] and demo.wa.calls == []


def test_unknown_number_lands_in_the_queue_without_any_reply(demo: Demo) -> None:
    rid = demo.inbound("Oi, quero uma nota", phone="+5531977776666")
    assert demo.status(rid) == "needs_human"
    with Session(demo.engine) as s:
        request = s.get(ServiceRequest, rid)
        assert request is not None and request.intent == "unknown_sender"
    assert demo.wa.calls == []


def test_request_without_amount_suggests_a_question_that_only_the_click_sends(
    demo: Demo,
) -> None:
    rid = demo.inbound("Preciso de uma nota de pintura")
    demo.analyze(rid, extraction(amount=None, missing_fields=["amount"]))
    assert demo.status(rid) == "awaiting_info"
    page = demo.detail(rid)
    assert "amount" in page and "Enviar pergunta ao cliente" in page
    assert demo.wa.calls == []  # the suggestion is not sent
    resp = demo.send(rid, "Qual é o valor da nota?")
    assert resp.status_code == 200 and resp.json()["outcome"] == "question_sent"
    assert demo.wa.calls[0][0] == "text"
    assert demo.status(rid) == "awaiting_info"


def test_rejected_dps_is_corrected_and_reapproved_with_a_new_approval(demo: Demo) -> None:
    rid = demo.inbound("Nota de R$ 1.500,00 de pintura")
    assert demo.analyze(rid, extraction()) == "awaiting_review"
    assert demo.approve(rid).status_code == 200
    rejected = Rejected([NfseError("E0123", "CNPJ inválido", "prest")], 400)
    assert demo.emit(rid, FakeNfseClient(submit_results=[rejected])) == "rejected"
    assert demo.status(rid) == "emission_error"
    assert "E0123" in demo.detail(rid)  # a readable error in the queue

    assert demo.edit(rid, {"valor": "1600.00"}).status_code == 200
    assert demo.status(rid) == "awaiting_review"
    assert demo.approve(rid).status_code == 200  # a brand-new approval
    api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe/>")])
    assert demo.emit(rid, api) == "authorized" and demo.status(rid) == "issued"
    with Session(demo.engine) as s:
        approvals = s.scalars(select(Approval).where(Approval.acao == "approve_emission")).all()
        assert len(approvals) == 2 and all(a.usado for a in approvals)
    assert demo.wa.calls == []


def test_emission_without_a_valid_approval_transmits_nothing(demo: Demo) -> None:
    rid = demo.inbound("Nota de R$ 1.500,00 de pintura")
    assert demo.analyze(rid, extraction()) == "awaiting_review"
    api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe/>")])
    assert demo.emit(rid, api) == "ignored"  # not approved: not even looked at
    assert demo.status(rid) == "awaiting_review"

    with Session(demo.engine) as s:  # forced into approved_emission without an approval row
        request = s.get(ServiceRequest, rid)
        assert request is not None
        transition(s, request, "approved_emission", actor="system", reason="forçado no teste")
        s.commit()
    assert demo.emit(rid, api) == "error"
    assert demo.status(rid) == "emission_error"
    assert api.sent == [] and "submit" not in api.calls


def test_send_without_a_valid_approval_sends_nothing(demo: Demo) -> None:
    rid = demo.inbound("Nota de R$ 1.500,00 de pintura")
    demo.analyze(rid, extraction())
    demo.approve(rid)
    demo.emit(rid, FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe/>")]))
    demo.danfse(rid)
    assert demo.status(rid) == "ready_to_send"
    with Session(demo.engine) as s:
        request = s.get(ServiceRequest, rid)
        assert request is not None
        with pytest.raises(ApprovalInvalidError):
            send_to_client(s, request, approval_id=None, kind="document", text="oi",
                           wa=demo.wa, storage=demo.storage)  # fmt: skip
        s.commit()
    assert demo.wa.calls == [] and demo.status(rid) == "ready_to_send"


def test_menu_flow_prepares_the_work_and_only_the_manager_sends_the_note(demo: Demo) -> None:
    """The automatic menu: the client talks to the system, the manager only reviews the work."""
    demo.enable_auto_replies()
    assert demo.auto_say("Oi") is None  # the menu, no request
    assert demo.auto_say("1") is None and demo.auto_say("R$ 1.500,00") is None
    assert demo.auto_say("1") is None  # the client's own service list
    assert demo.auto_say("pular") is None
    rid = demo.auto_say("pular")  # competence: the current month
    assert rid is not None and demo.status(rid) == "awaiting_review"
    texts = [str(d["body"]) for k, d in demo.wa.calls if k == "text"]
    assert texts[0].startswith("Olá!") and "1 - Emitir nota fiscal" in texts[0]
    assert texts[-1].startswith("Recebi os dados da nota")
    assert {k for k, _ in demo.wa.calls} == {"text"}  # automatic = plain text only
    assert not any(
        "1500" in t or "1.500" in t for t in texts[1:] if not t.startswith("Qual o valor")
    )
    calls_before = len(demo.wa.calls)

    page = demo.detail(rid)  # the manager reviews the prepared work, not the conversation
    assert "Serviço de pintura" in page and "1.500,00" in page and "Pedido guiado pelo menu" in page
    assert "Menu de opções enviado(a) automaticamente" in page
    assert demo.approve(rid).status_code == 200
    api = FakeNfseClient(submit_results=[authorized(CHAVE, "<NFSe>ok</NFSe>")])
    assert demo.emit(rid, api) == "authorized" and demo.danfse(rid) == "generated"
    assert (
        demo.status(rid) == "ready_to_send" and len(demo.wa.calls) == calls_before
    )  # still nothing

    assert demo.send(rid, "Segue sua nota").status_code == 200  # the manager's click
    assert [c[0] for c in demo.wa.calls[calls_before:]] == ["upload", "document"]
    assert demo.status(rid) == "sent"
