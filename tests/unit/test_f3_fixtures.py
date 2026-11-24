"""The F3 message suite: format checks and the deterministic layers over every case.

The model's own accuracy (>= 90% intent) is measured manually: tests/manual/eval_intents.py.
"""

import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from core.ai.schemas import INTENTS, Extraction
from modules.requests.amounts import parse_brl_amounts
from modules.requests.decision import decide
from modules.requests.documents import extract_documents
from modules.requests.profiles import ProfileRef, match_profile

DATA = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/messages/cases.json").read_text()
)
CASES: list[dict[str, Any]] = DATA["cases"]
PROFILES = [
    ProfileRef(uuid.uuid4(), p["nome"], tuple(p["palavras_chave"])) for p in DATA["profiles"]
]
BY_NAME = {p.nome: p for p in PROFILES}
EMIT = "emitir_nota_fiscal"
STATUSES = {"awaiting_review", "awaiting_info", "needs_human"}


def test_suite_size_ids_and_coverage() -> None:
    assert len(CASES) >= 30
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    assert {c["expected_intent"] for c in CASES} == set(INTENTS)  # every intent is covered


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case_format(case: dict[str, Any]) -> None:
    assert case["text"].strip() and case["expected_intent"] in INTENTS
    assert case["expected_status"] in STATUSES
    if case["expected_amount"] is not None:
        assert Decimal(case["expected_amount"]) > 0
    if case["expected_profile"] is not None:
        assert case["expected_profile"] in BY_NAME
    if case["expected_intent"] != EMIT:  # out of scope: never executed
        assert case["expected_status"] == "needs_human" and case["expected_amount"] is None


@pytest.mark.parametrize("case", [c for c in CASES if c["expected_intent"] == EMIT],
                         ids=lambda c: c["id"])  # fmt: skip
def test_amount_parser_agrees_with_the_expected_amount(case: dict[str, Any]) -> None:
    found = parse_brl_amounts(case["text"])
    if case["expected_amount"] is not None:
        assert Decimal(case["expected_amount"]) in found
    elif case["expected_status"] == "awaiting_info":
        assert found == set()  # nothing to cross-check: the amount is really missing


@pytest.mark.parametrize("case", [c for c in CASES if c["expected_intent"] == EMIT],
                         ids=lambda c: c["id"])  # fmt: skip
def test_keyword_profile_matching_agrees_with_the_expected_profile(case: dict[str, Any]) -> None:
    match = match_profile(PROFILES, case["text"], llm_id=None, hint=None)
    expected = case["expected_profile"]
    assert (match.profile.nome if match.profile else None) == expected


@pytest.mark.parametrize("case", [c for c in CASES if "expected_tomador_documento" in c],
                         ids=lambda c: c["id"])  # fmt: skip
def test_tomador_document_is_extracted_by_code(case: dict[str, Any]) -> None:
    docs = extract_documents(case["text"])
    assert docs and docs[0].numero == case["expected_tomador_documento"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_decision_layer_reproduces_the_expected_status(case: dict[str, Any]) -> None:
    """With a model that gets intent/amount/profile right, the code must reach the status."""
    profile = BY_NAME.get(case["expected_profile"] or "")
    extraction = Extraction.model_validate(
        {
            "intent": case["expected_intent"],
            "service_profile_id": str(profile.id) if profile else None,
            "service_profile_hint": None,
            "amount": case["expected_amount"],
            "description_extra": None,
            "tomador": {"nome": None},
            "competence": None,
            "missing_fields": [],
            "confidence": 0.95,
            "summary_for_manager": "ok",
        }
    )
    decision = decide(
        extraction,
        parsed_amounts=parse_brl_amounts(case["text"]),
        profile_match=match_profile(
            PROFILES, case["text"], llm_id=extraction.service_profile_id, hint=None
        ),
        threshold=0.8,
    )
    assert decision.status == case["expected_status"], decision
