"""Catalog of automatic texts and the greeting detector (pure)."""

import re

import pytest

from core.ai.schemas import INTENTS
from modules.intake_flow.catalog import (
    ALLOWED_PARAMS,
    AUTO_KINDS,
    CATALOG_VERSION,
    OPTIONS,
    CatalogError,
    all_texts,
    option_by_number,
    render,
)
from modules.intake_flow.greeting import is_greeting


def test_every_ai_intent_but_out_of_context_has_a_menu_option() -> None:
    assert {o.intencao for o in OPTIONS} == set(INTENTS) - {"fora_de_contexto"}
    assert [o.numero for o in OPTIONS] == list(range(1, len(OPTIONS) + 1))
    assert [o.tratamento for o in OPTIONS].count("guiado") == 1  # only invoices are guided
    assert option_by_number(1) is not None and option_by_number(99) is None


def test_version_is_present() -> None:
    assert re.match(r"^\d{4}-\d{2}-\d{2}\.\d+$", CATALOG_VERSION)


def test_menu_marks_the_options_handled_by_the_accountant() -> None:
    text = render("menu", "principal", {"nome": "Maria Souza"})
    assert text.startswith("Olá, Maria!")
    assert "1 - Emitir nota fiscal\n" in text + "\n"
    assert "3 - Atualizar guia (com o contador)" in text
    assert "7 - Falar com o contador" in text and "7 - Falar com o contador (com" not in text
    assert render("menu", "principal").startswith("Olá!")


def test_no_automatic_text_carries_money_documents_or_fiscal_terms() -> None:
    forbidden = re.compile(r"R\$ ?\d|\d{3}\.?\d{3}\.?\d{3}|\bCNPJ \d|chave de acesso|NFS-e n", re.I)
    for text in all_texts():
        # the examples in the questions ("R$ 1.500,00", "12/2026") are formats, not client data
        sample = text.replace("Exemplo: R$ 1.500,00", "")
        assert not forbidden.search(sample), text
        assert len(text) < 1024


def test_only_allowlisted_parameters_and_known_keys() -> None:
    assert ALLOWED_PARAMS == {"nome", "servicos"}
    with pytest.raises(CatalogError):
        render("menu", "principal", {"valor": "10"})
    with pytest.raises(CatalogError):
        render("coleta", "inventada")
    with pytest.raises(CatalogError):
        render("documento", "x")
    with pytest.raises(CatalogError):
        render("coleta", "servico")  # needs the profile list
    assert set(AUTO_KINDS) == {"menu", "coleta", "confirmacao_registro"}


def test_service_question_lists_the_clients_own_profiles_and_repeat_prefix() -> None:
    text = render("coleta", "servico", {"servicos": ["Pintura", "Reforma"]})
    assert "1 - Pintura\n2 - Reforma" in text
    again = render("coleta", "valor.repetir")
    assert again.startswith("Não consegui entender") and "Qual o valor" in again


@pytest.mark.parametrize(
    "text", ["oi", "Oi!", "OLÁ", "Bom dia", "bom dia!!", "Boa tarde.", "boa noite", "menu", "Ajuda",
             "opções", "início", "  oi  "],
)  # fmt: skip
def test_greetings(text: str) -> None:
    assert is_greeting(text)


@pytest.mark.parametrize(
    "text",
    [
        "Bom dia, preciso de uma nota de R$ 1.500,00 de pintura",
        "oi preciso de ajuda",
        "1",
        "",
        None,
        "obrigado",
        "bom dia tudo bem",
        "emitir nota",
    ],
)
def test_not_greetings(text: str | None) -> None:
    assert not is_greeting(text)
