"""Golden-set evaluation and release gate for the AI extraction (prompt/model).

    uv run python -m scripts.avaliar_golden                      # reference provider (CI)
    RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=... \\
        uv run python -m scripts.avaliar_golden --provider anthropic   # real model, costs money

Runs every case through the same layers as the worker (extraction → amount parser → profile
matching → decision table) with no database, compares field by field with ``tests/golden/``
and exits 1 when the gate in ``tests/golden/gate.json`` fails. The default provider replays the
expected answers, so in CI it guards the *code* (decision table, parsers, escalation); the model
itself is only measured with ``--provider anthropic`` (never in CI).
"""

import argparse
import json
import os
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from core.ai.calls import AiConfig, run_extraction
from core.ai.pricing import PriceTable, load_pricing
from core.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from core.ai.provider import (
    OK,
    AnthropicProvider,
    LLMProvider,
    ProviderCall,
)
from core.ai.schemas import Extraction
from modules.requests.amounts import parse_brl_amounts
from modules.requests.decision import decide
from modules.requests.documents import redact_documents
from modules.requests.profiles import ProfileRef, match_profile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "messages" / "cases.json"
GOLDEN = ROOT / "tests" / "golden" / "golden.json"
GATE = ROOT / "tests" / "golden" / "gate.json"
FIELDS = ("intent", "status", "amount", "profile", "missing_fields")
EMIT = "emitir_nota_fiscal"
EMIT_ONLY = {"amount", "profile", "missing_fields"}  # judged only where a note is expected
DEFAULT_PRIMARY, DEFAULT_FALLBACK = "claude-haiku-5-5", "claude-sonnet-5-5"


@dataclass
class CaseResult:
    case_id: str
    got: dict[str, Any]
    expected: dict[str, Any]
    wrong: list[str] = field(default_factory=list)
    calls: tuple[ProviderCall, ...] = ()


@dataclass
class Report:
    results: list[CaseResult]
    accuracy: dict[str, float]
    cost_per_note_usd: Decimal | None  # None: some call has no price
    escalation_pct: float
    failures: list[str] = field(default_factory=list)  # gate failures (empty = passed)


class ReferenceProvider:
    """Replays the expected answer of each case (found by its text inside the prompt)."""

    def __init__(
        self,
        cases: list[dict[str, Any]],
        golden: dict[str, dict[str, Any]],
        profiles: dict[str, ProfileRef],
        *,
        corrupt: Callable[[Extraction], Extraction] | None = None,
    ) -> None:
        self._cases = cases
        self._golden = golden
        self._profiles = profiles
        self._corrupt = corrupt

    def extract(
        self, *, model: str, system: str, user: str, effort: str, max_tokens: int
    ) -> ProviderCall:
        case = next(c for c in self._cases if redact_documents(c["text"]) in user)
        exp = self._golden[case["id"]]
        profile = self._profiles.get(exp["profile"] or "")
        extraction = Extraction.model_validate(
            {
                "intent": exp["intent"],
                "service_profile_id": str(profile.id) if profile else None,
                "service_profile_hint": None,
                "amount": exp["amount"],
                "description_extra": None,
                "tomador": {"nome": None},
                "competence": None,
                "missing_fields": list(exp["missing_fields"]),
                "confidence": 0.95,
                "summary_for_manager": "referência",
            }
        )
        if self._corrupt is not None:
            extraction = self._corrupt(extraction)
        return ProviderCall(OK, model, extraction, 300, 50, 5, model_id=model)

    def check_key(self, model: str) -> Any:
        raise NotImplementedError


def load_data() -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, Any]]:
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    golden = {
        c["id"]: c["expected"] for c in json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"]
    }
    gate = json.loads(GATE.read_text(encoding="utf-8"))
    return fixtures, golden, gate


def evaluate(
    provider: LLMProvider,
    fixtures: dict[str, Any],
    golden: dict[str, dict[str, Any]],
    gate: dict[str, Any],
    prices: PriceTable,
    *,
    primary: str = DEFAULT_PRIMARY,
    fallback: str | None = DEFAULT_FALLBACK,
    threshold: float = 0.80,
    today: date | None = None,
) -> Report:
    profiles = [
        ProfileRef(uuid.uuid4(), p["nome"], tuple(p["palavras_chave"]))
        for p in fixtures["profiles"]
    ]
    config = AiConfig(primary, fallback, fallback is not None, threshold, 4096)
    today = today or date.today()

    results: list[CaseResult] = []
    total_cost: Decimal | None = Decimal(0)
    escalated = 0
    for case in fixtures["cases"]:
        text = case["text"]
        user = build_user_prompt(fixtures["client"], profiles, [], [redact_documents(text)])
        outcome = run_extraction(
            None, provider, tenant_id=uuid.uuid4(), request_id=uuid.uuid4(), config=config,
            system=SYSTEM_PROMPT, user=user,
        )  # fmt: skip
        got: dict[str, Any] = {
            "intent": None, "status": "needs_human", "amount": None,
            "profile": None, "missing_fields": [],
        }  # fmt: skip
        if outcome.extraction is not None:  # same layers as modules/requests/analysis.py
            ex = outcome.extraction
            match = match_profile(
                profiles, text, llm_id=ex.service_profile_id, hint=ex.service_profile_hint
            )
            decision = decide(
                ex, parsed_amounts=parse_brl_amounts(text), profile_match=match,
                threshold=threshold,
            )  # fmt: skip
            got = {
                "intent": decision.intent,
                "status": decision.status,
                # what was extracted/matched, even when the request ends in needs_human
                "amount": f"{ex.amount_decimal:.2f}" if ex.amount_decimal is not None else None,
                "profile": match.profile.nome if match.profile else None,
                "missing_fields": sorted(decision.missing_fields),
            }
        expected = golden[case["id"]]
        result = CaseResult(case["id"], got, expected, calls=outcome.calls)
        for name in FIELDS:
            if name in EMIT_ONLY and expected["intent"] != EMIT:
                continue
            want = sorted(expected[name]) if name == "missing_fields" else expected[name]
            if got[name] != want:
                result.wrong.append(f"{name}: obtido {got[name]!r}, esperado {want!r}")
        results.append(result)

        if len({c.model for c in outcome.calls}) > 1:
            escalated += 1
        for c in outcome.calls:
            cost = prices.cost_usd(c.model_id or c.model, c.input_tokens, c.output_tokens, today)
            total_cost = None if cost is None or total_cost is None else total_cost + cost

    accuracy: dict[str, float] = {}
    for name in FIELDS:
        judged = [r for r in results if name not in EMIT_ONLY or r.expected["intent"] == EMIT]
        wrong = sum(1 for r in judged if any(w.startswith(name + ":") for w in r.wrong))
        accuracy[name] = (len(judged) - wrong) / len(judged) if judged else 1.0

    n = len(results)
    report = Report(
        results=results,
        accuracy=accuracy,
        cost_per_note_usd=None
        if total_cost is None
        else (total_cost / n).quantize(Decimal("1e-6")),
        escalation_pct=100 * escalated / n if n else 0.0,
    )
    report.failures = check_gate(report, gate)
    return report


def check_gate(report: Report, gate: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for name, minimum in gate["min_accuracy"].items():
        if report.accuracy[name] < minimum:
            failures.append(
                f"acurácia de {name} {report.accuracy[name]:.1%} abaixo do mínimo {minimum:.0%}"
            )
    limit = gate.get("max_cost_per_note_usd")
    if limit is not None:
        if report.cost_per_note_usd is None:
            failures.append("custo por nota desconhecido (faltam preços) e há limite configurado")
        elif report.cost_per_note_usd > Decimal(str(limit)):
            failures.append(
                f"custo por nota {report.cost_per_note_usd} USD acima do limite {limit} USD"
            )
    esc = gate.get("max_escalation_pct")
    if esc is not None and report.escalation_pct > esc:
        failures.append(f"escalonamento {report.escalation_pct:.1f}% acima do limite {esc}%")
    return failures


def print_report(report: Report) -> None:
    print(f"Casos: {len(report.results)}")
    for name in FIELDS:
        print(f"  acurácia {name:15} {report.accuracy[name]:.1%}")
    cost = "desconhecido (sem preços em config/pricing.yaml)"
    if report.cost_per_note_usd is not None:
        cost = f"{report.cost_per_note_usd} USD"
    print(f"Custo por nota: {cost}")
    print(f"Escalonamento ao fallback: {report.escalation_pct:.1f}%")
    for r in report.results:
        for w in r.wrong:
            print(f" - {r.case_id}: {w}")
    if report.failures:
        print("GATE REPROVADO:")
        for f in report.failures:
            print(f" * {f}")
    else:
        print("GATE APROVADO")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=["referencia", "anthropic"], default="referencia")
    args = parser.parse_args(argv)

    fixtures, golden, gate = load_data()
    prices = load_pricing()
    provider: LLMProvider
    primary = os.environ.get("LLM_MODEL_PRIMARY_DEFAULT", DEFAULT_PRIMARY)
    fallback: str | None = os.environ.get("LLM_MODEL_FALLBACK_DEFAULT", DEFAULT_FALLBACK)
    if args.provider == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY_DEV", "")
        if os.environ.get("RUN_LLM_EVAL") != "1" or not key:
            print(
                "Defina RUN_LLM_EVAL=1 e ANTHROPIC_API_KEY_DEV (a avaliação chama a API e custa)."
            )
            return 2
        provider = AnthropicProvider(key)
    else:
        by_name = {
            p["nome"]: ProfileRef(uuid.uuid4(), p["nome"], tuple(p["palavras_chave"]))
            for p in fixtures["profiles"]
        }
        provider = ReferenceProvider(fixtures["cases"], golden, by_name)
    report = evaluate(provider, fixtures, golden, gate, prices, primary=primary, fallback=fallback)
    print_report(report)
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
