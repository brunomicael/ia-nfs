import json
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, InvoiceProfile, NfseDraft
from modules.nfse.drafts import (
    DraftEditError,
    DraftNotEditableError,
    edit_draft,
)
from modules.nfse.xsd_validator import validate_dps
from modules.review import service as review
from modules.review.service import RequestNotFoundError
from tests.integration.review_world import World

CPF = "529.982.247-25"


@pytest.fixture
def w(session: Session) -> World:
    return World(session)


def versions(session: Session, request_id: object) -> list[NfseDraft]:
    return list(
        session.scalars(
            select(NfseDraft).where(NfseDraft.request_id == request_id).order_by(NfseDraft.versao)
        )
    )


def review_request(w: World, **kw: object):  # type: ignore[no-untyped-def]
    r = w.request("awaiting_review", **kw)  # type: ignore[arg-type]
    w.draft(r, dps="<legacy/>", errors=["DPS ainda não gerada"])
    return r


# ---- versions ----


def test_editing_the_amount_creates_a_new_version_with_a_fresh_valid_dps(w: World) -> None:
    r = review_request(w)
    result = edit_draft(w.session, w.operador, r.id, {"valor": "1600.00"})
    assert result.valid and result.status == "awaiting_review"
    old, new = versions(w.session, r.id)
    assert (old.versao, old.valor) == (1, Decimal("1500.00"))  # previous version preserved
    assert (new.versao, new.valor) == (2, Decimal("1600.00"))
    assert new.dps_xml and "<vServ>1600.00</vServ>" in new.dps_xml
    assert validate_dps(new.dps_xml) == [] and new.validation_errors == []


def test_two_edits_make_three_versions_and_the_approval_uses_the_latest(w: World) -> None:
    r = review_request(w)
    edit_draft(w.session, w.gestor, r.id, {"valor": "1600.00"})
    edit_draft(w.session, w.gestor, r.id, {"descricao": "Pintura da fachada"})
    assert [d.versao for d in versions(w.session, r.id)] == [1, 2, 3]
    assert review.latest_draft(w.session, r).versao == 3  # type: ignore[union-attr]
    approval = review.approve(w.session, w.gestor, r.id)
    assert approval.payload_snapshot["draft_versao"] == 3
    assert approval.payload_snapshot["valor"] == "1600.00"


def test_dps_number_is_stable_across_edits_and_unique_across_requests(w: World) -> None:
    first = review_request(w)
    edit_draft(w.session, w.gestor, first.id, {"valor": "10.00"})
    edit_draft(w.session, w.gestor, first.id, {"valor": "11.00"})
    second = review_request(w, minutes=5)
    edit_draft(w.session, w.gestor, second.id, {"valor": "12.00"})
    numbers = {(d.request_id, d.dps_numero) for d in versions(w.session, first.id)[1:]}
    assert {n for _, n in numbers} == {1}  # same number in every version of the first request
    assert {d.dps_numero for d in versions(w.session, second.id)[1:]} == {2}


# ---- creating a draft from awaiting_info ----


def test_providing_the_missing_amount_returns_the_request_to_review(w: World) -> None:
    r = w.request("awaiting_info", missing=["amount"], extracted={"profile_id": str(w.profile.id)})
    result = edit_draft(w.session, w.operador, r.id, {"valor": "1500.00"})
    assert result.valid and result.status == "awaiting_review"
    (draft,) = versions(w.session, r.id)
    assert (draft.versao, draft.profile_id) == (1, w.profile.id)
    assert draft.descricao == "Serviço de pintura predial"  # default from the profile
    w.session.refresh(r)
    assert r.status == "awaiting_review"
    log = w.session.scalars(select(AuditLog).where(AuditLog.acao == "state_transition")).one()
    assert log.actor == str(w.operador.id) and (log.detalhes or {})["to"] == "awaiting_review"
    assert review.can_approve(r.status, draft) == (True, None)


def test_creating_a_draft_requires_amount_and_profile(w: World) -> None:
    r = w.request("awaiting_info", missing=["amount"])
    with pytest.raises(DraftEditError) as exc:
        edit_draft(w.session, w.gestor, r.id, {"valor": "100.00"})  # no profile anywhere
    assert "valor e o perfil" in str(exc.value)
    with pytest.raises(DraftEditError):
        edit_draft(w.session, w.gestor, r.id, {"profile_id": str(w.profile.id)})  # no amount
    assert versions(w.session, r.id) == []


def test_invalid_dps_keeps_the_state_and_lists_the_errors(w: World) -> None:
    r = w.request("awaiting_info", missing=["amount"], extracted={"profile_id": str(w.profile.id)})
    result = edit_draft(w.session, w.gestor, r.id, {"valor": "100.00", "tomador_documento": CPF})
    assert not result.valid and result.status == "awaiting_info"
    assert any("nome do tomador" in e for e in result.errors)
    assert result.draft.dps_xml is None
    fixed = edit_draft(w.session, w.gestor, r.id, {"tomador_nome": "João"})
    assert fixed.valid and fixed.status == "awaiting_review"


def test_emission_error_returns_to_review_when_the_dps_becomes_valid(w: World) -> None:
    r = w.request("emission_error")
    w.draft(r, dps="<x/>", errors=["rejeitada pela API"])
    result = edit_draft(w.session, w.gestor, r.id, {"valor": "1500.00"})
    assert result.valid and result.status == "awaiting_review"


# ---- not editable / invalid ----


@pytest.mark.parametrize(
    "status", ["approved_emission", "needs_human", "cancelled", "rejected", "issued"]
)
def test_non_editable_states_are_refused(w: World, status: str) -> None:
    r = w.request(status)
    w.draft(r)
    with pytest.raises(DraftNotEditableError):
        edit_draft(w.session, w.gestor, r.id, {"valor": "1.00"})
    assert len(versions(w.session, r.id)) == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"valor": "-1"},
        {"valor": "0"},
        {"valor": "abc"},
        {"valor": "10.123"},
        {"valor": "1" * 16},
        {"competencia": "11/2026"},
        {"competencia": "2026-13"},
        {"tomador_documento": "123.456.789-00"},
        {"tomador_documento": "12345"},
        {"cod_servico": "010101"},
        {"aliquota_iss": "9"},
        {"retencao_iss": True},  # not editable
        {},
    ],
)
def test_invalid_edits_create_no_version(w: World, bad: dict[str, object]) -> None:
    r = review_request(w)
    with pytest.raises(DraftEditError):
        edit_draft(w.session, w.gestor, r.id, bad)
    assert len(versions(w.session, r.id)) == 1


def test_profile_must_be_an_active_profile_of_the_same_client(w: World) -> None:
    r = review_request(w)
    other = InvoiceProfile(
        tenant_id=w.tenant.id,
        client_id=w.other_client.id,
        nome="Design",
        palavras_chave=["design"],
        cod_servico_nacional="13.05.01",
        descricao_padrao="Design",
        aliquota_iss=Decimal("2"),
    )
    inactive = InvoiceProfile(
        tenant_id=w.tenant.id,
        client_id=w.client.id,
        nome="Antigo",
        palavras_chave=["x"],
        cod_servico_nacional="07.02.02",
        descricao_padrao="Antigo",
        aliquota_iss=Decimal("2"),
        ativo=False,
    )
    w.session.add_all([other, inactive])
    w.session.flush()
    for profile in (other, inactive):
        with pytest.raises(DraftEditError):
            edit_draft(w.session, w.gestor, r.id, {"profile_id": str(profile.id)})
    with pytest.raises(DraftEditError):
        edit_draft(w.session, w.gestor, r.id, {"profile_id": "não-é-uuid"})
    assert len(versions(w.session, r.id)) == 1


def test_changing_the_profile_uses_its_fiscal_data_and_default_description(w: World) -> None:
    r = review_request(w)
    novo = InvoiceProfile(
        tenant_id=w.tenant.id,
        client_id=w.client.id,
        nome="Reparos",
        palavras_chave=["reparo"],
        cod_servico_nacional="07.05.01",
        descricao_padrao="Reparos em geral",
        aliquota_iss=Decimal("3"),
    )
    w.session.add(novo)
    w.session.flush()
    result = edit_draft(w.session, w.gestor, r.id, {"profile_id": str(novo.id)})
    assert result.draft.profile_id == novo.id and result.draft.descricao == "Reparos em geral"
    assert result.draft.dps_xml and "<cTribNac>070501</cTribNac>" in result.draft.dps_xml
    custom = edit_draft(w.session, w.gestor, r.id, {"profile_id": str(w.profile.id),
                                                    "descricao": "Texto do gestor"})  # fmt: skip
    assert custom.draft.descricao == "Texto do gestor"


# ---- taker, competence ----


def test_taker_and_competence_edits_flow_into_the_dps(w: World) -> None:
    r = review_request(w)
    changes = {"tomador_nome": "João Souza", "tomador_documento": CPF, "competencia": "2026-10"}
    result = edit_draft(w.session, w.gestor, r.id, changes)
    xml = result.draft.dps_xml or ""
    assert "<CPF>52998224725</CPF>" in xml and "<dCompet>2026-10-01</dCompet>" in xml
    assert result.draft.tomador == {"nome": "João Souza", "documento": "52998224725", "tipo": "cpf"}
    cleared = edit_draft(w.session, w.gestor, r.id, {"tomador_nome": "", "tomador_documento": ""})
    assert "<toma>" not in (cleared.draft.dps_xml or "") and cleared.valid


def test_edit_is_audited_without_personal_documents(w: World) -> None:
    r = review_request(w)
    edit_draft(w.session, w.gestor, r.id, {"valor": "1700.00", "tomador_nome": "João",
                                           "tomador_documento": CPF})  # fmt: skip
    log = w.session.scalars(select(AuditLog).where(AuditLog.acao == "draft_edited")).one()
    assert log.actor == str(w.gestor.id)
    assert log.detalhes == {"versao": 2, "campos": ["tomador_documento", "tomador_nome", "valor"],
                            "valida": True}  # fmt: skip
    blob = json.dumps([a.detalhes for a in w.session.scalars(select(AuditLog))], default=str)
    assert "52998224725" not in blob and "529.982" not in blob


def test_other_office_cannot_edit(w: World, session: Session) -> None:
    other = World(session, cnpj="11444777000161")
    r = review_request(w)
    with pytest.raises(RequestNotFoundError):
        edit_draft(session, other.gestor, r.id, {"valor": "1.00"})
