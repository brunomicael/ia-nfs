import uuid
from decimal import Decimal
from typing import Any, cast

import pytest
from pydantic import ValidationError

from core.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from core.ai.schemas import INTENTS, Extraction
from core.ai.tools import TOOL_NAMES, ToolRouter, UnknownToolError
from modules.requests.amounts import parse_brl_amounts
from modules.requests.decision import Decision, decide
from modules.requests.documents import (
    extract_documents,
    is_valid_cpf,
    redact_documents,
)
from modules.requests.profiles import ProfileMatch, ProfileRef, match_profile, normalize

VALID_CPF = "529.982.247-25"
VALID_CNPJ = "11.222.333/0001-81"


def extraction(**kw: Any) -> Extraction:
    base: dict[str, Any] = dict(
        intent="emitir_nota_fiscal", service_profile_id=None, service_profile_hint="pintura",
        amount="1500.00", description_extra=None, tomador={"nome": None}, competence=None,
        missing_fields=[], confidence=0.93, summary_for_manager="Pedido de NFS-e",
    )  # fmt: skip
    return Extraction.model_validate({**base, **kw})


# ---- schema ----


def test_valid_extraction_and_decimal_amount() -> None:
    e = extraction()
    assert e.amount_decimal == Decimal("1500.00") and e.intent in INTENTS


@pytest.mark.parametrize(
    "bad",
    [
        {"intent": "emitir_boleto"},
        {"confidence": 1.5},
        {"confidence": -0.1},
        {"amount": "mil e quinhentos"},
        {"amount": "-10"},
        {"amount": "0"},
        {"competence": "11/2026"},
        {"competence": "2026-13"},
    ],
)
def test_invalid_extractions_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        extraction(**bad)


def test_extra_and_missing_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        extraction(inventado="x")
    with pytest.raises(ValidationError):
        Extraction.model_validate({"intent": "emitir_nota_fiscal"})


def test_null_amount_and_valid_competence() -> None:
    e = extraction(amount=None, competence="2026-11")
    assert e.amount_decimal is None and e.competence == "2026-11"


# ---- prompt ----


def test_prompt_has_only_allowed_data() -> None:
    pid = uuid.uuid4()
    prompt = build_user_prompt(
        "Pinturas Silva Ltda", [ProfileRef(pid, "Serviço de pintura", ("pintura", "tinta"))],
        ["mensagem antiga"], ["quero uma nota de R$ 100"],
    )  # fmt: skip
    assert str(pid) in prompt and "Pinturas Silva Ltda" in prompt and "pintura" in prompt
    assert "mensagem antiga" in prompt and "R$ 100" in prompt
    assert "id" in SYSTEM_PROMPT and "null" in SYSTEM_PROMPT  # id or nothing; never invented


def test_prompt_without_profiles() -> None:
    assert "nenhum perfil" in build_user_prompt("X", [], [], ["oi"])


# ---- amounts ----


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("preciso de nota de R$ 1.500,00", {"1500.00"}),
        ("valor: 1500,00 reais", {"1500.00"}),
        ("R$1500", {"1500.00"}),
        ("1.500 reais", {"1500.00"}),
        ("R$ 1500.50", {"1500.50"}),
        ("R$ 2.350,75 e R$ 100", {"2350.75", "100.00"}),
        ("r$ 99,9", {"99.90"}),
        ("1 real", {"1.00"}),
        ("nota para 10/11/2026 telefone 31 99999-9999", set()),
        ("CPF 529.982.247-25", set()),
        ("sem valor nenhum", set()),
        ("R$ 0,00", set()),
    ],
)
def test_parse_brl_amounts(text: str, expected: set[str]) -> None:
    assert parse_brl_amounts(text) == {Decimal(v) for v in expected}


# ---- documents ----


def test_cpf_validation() -> None:
    assert is_valid_cpf(VALID_CPF) and is_valid_cpf("52998224725")
    assert not is_valid_cpf("529.982.247-24") and not is_valid_cpf("111.111.111-11")
    assert not is_valid_cpf("123")


def test_redaction_masks_documents_and_keeps_the_rest() -> None:
    text = f"tomador João, CPF {VALID_CPF}, empresa {VALID_CNPJ}, valor R$ 1.500,00"
    out = redact_documents(text)
    assert "[CPF]" in out and "[CNPJ]" in out
    assert "529" not in out and "11.222" not in out and "R$ 1.500,00" in out


def test_redaction_masks_plain_valid_cpf_but_not_a_phone() -> None:
    assert redact_documents("cpf 52998224725") == "cpf [CPF]"
    assert redact_documents("ligue 31999999999") == "ligue 31999999999"


def test_redaction_masks_punctuated_numbers_even_if_invalid() -> None:
    assert redact_documents("cpf 123.456.789-00") == "cpf [CPF]"


def test_extract_documents_only_valid_and_unique() -> None:
    text = f"{VALID_CPF} repetido {VALID_CPF}, {VALID_CNPJ}, inválido 123.456.789-00"
    docs = extract_documents(text)
    assert [(d.tipo, d.numero) for d in docs] == [
        ("cpf", "52998224725"), ("cnpj", "11222333000181"),
    ]  # fmt: skip
    assert extract_documents("sem documentos") == []


# ---- profile matching ----

PINTURA = ProfileRef(uuid.uuid4(), "Serviço de pintura", ("pintura", "pintar", "tinta"))
DESIGN = ProfileRef(uuid.uuid4(), "Design gráfico", ("design", "logotipo"))
PROFILES = [PINTURA, DESIGN]


def test_normalize() -> None:
    assert normalize("  Serviço   de PINTURA!! ") == "servico de pintura"


def test_valid_llm_id_wins() -> None:
    m = match_profile(PROFILES, "qualquer coisa", llm_id=str(DESIGN.id), hint=None)
    assert m.profile == DESIGN and m.reason == "llm_id"


def test_id_from_another_client_is_discarded_then_keywords_decide() -> None:
    m = match_profile(PROFILES, "preciso de nota de pintura", llm_id=str(uuid.uuid4()), hint=None)
    assert m.profile == PINTURA and m.reason == "keywords"
    assert match_profile(PROFILES, "pintura", llm_id="não-é-uuid", hint=None).profile == PINTURA


def test_keyword_match_uses_hint_and_ignores_accents() -> None:
    assert (
        match_profile(PROFILES, "preciso de nota", llm_id=None, hint="Pintura").profile == PINTURA
    )
    assert match_profile(PROFILES, "LOGOTIPO novo", llm_id=None, hint=None).profile == DESIGN


def test_no_match_and_ambiguous() -> None:
    assert match_profile(PROFILES, "consultoria jurídica", llm_id=None, hint=None) == ProfileMatch(
        None, "none"
    )
    amb = match_profile(PROFILES, "pintura e design", llm_id=None, hint=None)
    assert amb.profile is None and amb.reason == "ambiguous"


def test_word_boundaries_avoid_false_positives() -> None:
    assert match_profile(PROFILES, "pinturaria", llm_id=None, hint=None).profile is None
    assert match_profile([], "pintura", llm_id=None, hint=None).profile is None


# ---- decision ----

OK_MATCH = ProfileMatch(PINTURA, "llm_id")
AMOUNTS = {Decimal("1500.00")}


def run(
    e: Extraction,
    parsed: set[Decimal] = AMOUNTS,
    match: ProfileMatch = OK_MATCH,
    th: float = 0.8,
) -> Decision:
    return decide(e, parsed_amounts=parsed, profile_match=match, threshold=th)


def test_complete_request_goes_to_review() -> None:
    d = run(extraction())
    assert (d.status, d.amount, d.profile) == ("awaiting_review", Decimal("1500.00"), PINTURA)


@pytest.mark.parametrize(
    ("intent", "note"),
    [("declaracao_faturamento", "Fora do escopo"), ("atendimento_humano", "atendimento humano"),
     ("fora_de_contexto", "fora de contexto"), ("recalcular_guia", "Fora do escopo")],
)  # fmt: skip
def test_other_intents_need_a_human_and_keep_the_intent(intent: str, note: str) -> None:
    d = run(extraction(intent=intent))
    assert d.status == "needs_human" and d.intent == intent
    assert d.review_notes and note in d.review_notes and d.profile is None


def test_low_confidence() -> None:
    d = run(extraction(confidence=0.6))
    assert d.status == "needs_human" and d.review_notes and "Confiança baixa" in d.review_notes


def test_amount_divergence_alerts() -> None:
    d = run(extraction(amount="1500.00"), parsed={Decimal("150.00")})
    assert d.status == "needs_human" and d.alerts and "Divergência de valor" in d.alerts[0]
    d2 = run(extraction(amount="1500.00"), parsed=set())
    assert d2.status == "needs_human"
    d3 = run(extraction(amount=None), parsed={Decimal("1500.00")})
    assert d3.status == "needs_human"


def test_missing_amount_asks_for_info() -> None:
    d = run(extraction(amount=None), parsed=set())
    assert d.status == "awaiting_info" and d.missing_fields == ["amount"]


def test_no_profile_needs_a_human_even_without_amount() -> None:
    d = run(extraction(amount=None), parsed=set(), match=ProfileMatch(None, "none"))
    assert d.status == "needs_human" and d.review_notes == "Serviço sem perfil cadastrado"


def test_decision_threshold_is_configurable() -> None:
    assert run(extraction(confidence=0.7), th=0.6).status == "awaiting_review"


# ---- tool router ----


def test_tool_router_exposes_exactly_the_five_allowed_tools() -> None:
    assert ToolRouter.names() == (
        "get_client_profile", "get_invoice_profiles", "prepare_nfse_draft",
        "get_request_status", "flag_for_manager",
    )  # fmt: skip
    assert set(TOOL_NAMES) == set(ToolRouter.names())
    forbidden = ("emit", "send", "certificate", "certificado", "tax", "tribut", "approve")
    assert not [n for n in TOOL_NAMES if any(f in n for f in forbidden)]


@pytest.mark.parametrize("name", ["emit_nfse", "send_to_client", "read_certificate", "calc_tax"])
def test_router_refuses_unknown_tools(name: str) -> None:
    router = ToolRouter(cast(Any, None), uuid.uuid4())
    with pytest.raises(UnknownToolError):
        router.call(name)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.500,00", "1500.00"),
        ("R$ 1.500,00", "1500.00"),
        ("1500,5", "1500.5"),
        ("1500", "1500"),
        ("1500.00", "1500.00"),
        (" 2.350,75 ", "2350.75"),
        ("", ""),
    ],
)
def test_parse_money_input_normalizes_brazilian_notation(raw: str, expected: str) -> None:
    from modules.requests.amounts import parse_money_input

    assert parse_money_input(raw) == expected
