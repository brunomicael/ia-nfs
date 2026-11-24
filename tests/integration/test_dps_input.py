from decimal import Decimal

from sqlalchemy.orm import Session

from modules.nfse.checks import check_input
from modules.nfse.dps_input import collect_input
from tests.integration.review_world import World


def test_input_comes_from_client_profile_and_draft_only(session: Session) -> None:
    w = World(session)
    w.client.inscricao_municipal = " 98765 "
    w.profile.nbs = "1.0101.20.00"
    w.profile.cod_tributacao_municipal = "123"
    w.profile.retencao_iss = True
    r = w.request("awaiting_review")
    d = w.draft(r)
    d.tomador = {"nome": " João ", "documento": "529.982.247-25", "tipo": "cpf"}
    session.flush()

    data = collect_input(session, r, d)
    assert (data.cnpj, data.razao_social, data.inscricao_municipal) == (
        "11444777000161", "Pinturas Silva Ltda", "98765",
    )  # fmt: skip
    assert (data.municipio_ibge, data.regime) == ("3106200", "simples_nacional")
    assert (data.cod_servico_nacional, data.nbs, data.cod_tributacao_municipal) == (
        "07.02.01", "1.0101.20.00", "123",
    )  # fmt: skip
    assert data.aliquota_iss == Decimal("2.50") and data.retencao_iss is True
    assert data.valor == Decimal("1500.00") and data.descricao == "Serviço de pintura predial"
    assert (data.tomador_nome, data.tomador_documento) == ("João", "52998224725")
    assert data.client_found and data.profile_found
    assert check_input(data) == []


def test_profile_of_another_client_is_ignored(session: Session) -> None:
    w = World(session)
    r = w.request("awaiting_review", client=w.other_client)  # the profile belongs to w.client
    d = w.draft(r)
    data = collect_input(session, r, d)
    assert data.profile_found is False and data.cod_servico_nacional == ""
    assert any("Perfil de nota" in p for p in check_input(data))


def test_missing_client_and_profile_are_reported(session: Session) -> None:
    w = World(session)
    r = w.request("needs_human")
    r.client_id = None
    d = w.draft(r)
    d.profile_id = None
    session.flush()
    data = collect_input(session, r, d)
    problems = check_input(data)
    assert not data.client_found and not data.profile_found
    assert any("Cliente não identificado" in p for p in problems)
    assert any("Perfil de nota" in p for p in problems)
