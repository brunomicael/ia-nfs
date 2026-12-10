"""The golden set and its release gate (offline: reference/degraded providers, no network)."""

import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from core.ai.pricing import PriceTable, parse_pricing
from core.ai.provider import ProviderCall
from core.ai.schemas import Extraction
from modules.requests.profiles import ProfileRef
from scripts.avaliar_golden import (
    FIXTURES,
    GATE,
    GOLDEN,
    ReferenceProvider,
    evaluate,
    load_data,
    main,
)

FIXTURE_DATA, GOLDEN_DATA, GATE_DATA = load_data()
NO_PRICES = parse_pricing({"models": {"claude-haiku-5-5": [{"effective_from": "2026-01-01"}]}})
PRICES = parse_pricing(
    {
        "models": {
            "claude-haiku-5-5": [
                {"effective_from": "2026-01-01", "input_usd_per_mtok": 1, "output_usd_per_mtok": 5}
            ],
            "claude-sonnet-5-5": [
                {"effective_from": "2026-01-01", "input_usd_per_mtok": 3, "output_usd_per_mtok": 15}
            ],
        }
    }
)


def reference(corrupt: Callable[[Extraction], Extraction] | None = None) -> ReferenceProvider:
    by_name = {
        p["nome"]: ProfileRef(uuid.uuid4(), p["nome"], tuple(p["palavras_chave"]))
        for p in FIXTURE_DATA["profiles"]
    }
    return ReferenceProvider(FIXTURE_DATA["cases"], GOLDEN_DATA, by_name, corrupt=corrupt)


def run(provider: Any = None, gate: dict[str, Any] | None = None, prices: PriceTable = NO_PRICES):  # type: ignore[no-untyped-def]
    return evaluate(provider or reference(), FIXTURE_DATA, GOLDEN_DATA, gate or GATE_DATA, prices)


# -- the data ------------------------------------------------------------------------------
def test_golden_is_derived_from_the_message_fixtures() -> None:
    cases = {c["id"]: c for c in FIXTURE_DATA["cases"]}
    assert set(GOLDEN_DATA) == set(cases) and len(cases) >= 30
    for cid, exp in GOLDEN_DATA.items():
        c = cases[cid]
        assert exp["intent"] == c["expected_intent"] and exp["status"] == c["expected_status"]
        assert exp["amount"] == c["expected_amount"] and exp["profile"] == c["expected_profile"]
        assert (exp["missing_fields"] == ["amount"]) == (c["expected_status"] == "awaiting_info")


def test_gate_file_has_the_expected_shape() -> None:
    assert set(GATE_DATA["min_accuracy"]) == {
        "intent", "status", "amount", "profile", "missing_fields"
    }  # fmt: skip
    assert all(0 < v <= 1 for v in GATE_DATA["min_accuracy"].values())
    assert GATE_DATA["min_accuracy"]["intent"] >= 0.90  # F3 target in CLAUDE.md
    json.loads(FIXTURES.read_text())
    json.loads(GOLDEN.read_text())
    json.loads(GATE.read_text())


# -- the gate -------------------------------------------------------------------------------
def test_reference_answers_pass_the_gate() -> None:
    report = run()
    assert report.failures == []
    assert all(v == 1.0 for v in report.accuracy.values())
    assert report.escalation_pct == 0.0


def test_a_deliberately_bad_provider_is_blocked_with_the_cause() -> None:
    def break_intent(ex: Extraction) -> Extraction:
        return ex.model_copy(update={"intent": "fora_de_contexto"})

    report = run(reference(break_intent))
    assert report.failures
    assert any("intent" in f and "abaixo do mínimo" in f for f in report.failures)
    assert report.accuracy["intent"] < 0.5


def test_a_wrong_amount_alone_is_caught() -> None:
    def break_amount(ex: Extraction) -> Extraction:
        return ex.model_copy(update={"amount": "1.00"} if ex.amount else {})

    report = run(reference(break_amount))
    assert any(f.startswith("acurácia de amount") for f in report.failures)


def test_a_failing_provider_counts_as_needs_human_and_fails_the_gate() -> None:
    class Down:
        def extract(self, **kw: Any) -> ProviderCall:
            return ProviderCall("rate_limited", kw["model"], error="429")

    report = run(Down())
    # cases that already expect needs_human still match on status; the intent is lost
    assert report.accuracy["intent"] == 0.0
    assert any("intent" in f for f in report.failures)


def test_cost_per_note_from_the_price_table() -> None:
    report = run(prices=PRICES)
    # 300 in + 50 out on haiku: (300*1 + 50*5)/1e6 = 0.00055 per note
    assert report.cost_per_note_usd == Decimal("0.000550")


def test_cost_limit_blocks_and_unknown_cost_with_a_limit_blocks() -> None:
    assert run(gate={**GATE_DATA, "max_cost_per_note_usd": 0.0001}, prices=PRICES).failures
    assert not run(gate={**GATE_DATA, "max_cost_per_note_usd": 0.01}, prices=PRICES).failures
    unknown = run(gate={**GATE_DATA, "max_cost_per_note_usd": 0.01}, prices=NO_PRICES)
    assert any("desconhecido" in f for f in unknown.failures)
    # without a limit an unknown cost is only reported
    assert run(prices=NO_PRICES).cost_per_note_usd is None


def test_escalation_rate_is_measured_and_gated() -> None:
    class LowThenOk(ReferenceProvider):
        def extract(self, *, model: str, **kw: Any) -> ProviderCall:
            call = super().extract(model=model, **kw)
            if model == "claude-haiku-5-5" and call.extraction is not None:  # primary unsure
                return replace(
                    call, extraction=call.extraction.model_copy(update={"confidence": 0.5})
                )
            return call

    base = reference()
    provider = LowThenOk(base._cases, base._golden, base._profiles)  # noqa: SLF001
    report = run(provider, gate={**GATE_DATA, "max_escalation_pct": 20})
    assert report.escalation_pct == 100.0
    assert any("escalonamento" in f for f in report.failures)
    assert report.accuracy["intent"] == 1.0  # the fallback recovered every case


# -- the command ---------------------------------------------------------------------------
def test_cli_passes_with_the_reference_provider(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "GATE APROVADO" in capsys.readouterr().out


def test_cli_real_model_needs_explicit_flag_and_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RUN_LLM_EVAL", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY_DEV", raising=False)
    assert main(["--provider", "anthropic"]) == 2  # never runs (or costs) by accident
    assert "RUN_LLM_EVAL=1" in capsys.readouterr().out
