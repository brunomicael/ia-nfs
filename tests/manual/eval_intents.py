"""Manual evaluation of the model on the F3 suite (costs a few cents; needs a real key).

    RUN_LLM_EVAL=1 ANTHROPIC_API_KEY_DEV=sk-ant-... uv run python -m tests.manual.eval_intents

Reports intent accuracy (target >= 90%), amount and profile accuracy, and exits with code 1
when the intent target is missed. It never runs in CI and never touches the database.
"""

import json
import os
import sys
import uuid
from pathlib import Path

from core.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from core.ai.provider import OK, AnthropicProvider
from modules.requests.documents import redact_documents
from modules.requests.profiles import ProfileRef

TARGET = 0.90
DATA = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/messages/cases.json").read_text()
)


def main() -> int:
    if os.environ.get("RUN_LLM_EVAL") != "1":
        print("Defina RUN_LLM_EVAL=1 para rodar (a avaliação chama a API e gera custo).")
        return 2
    api_key = os.environ.get("ANTHROPIC_API_KEY_DEV", "")
    if not api_key:
        print("Defina ANTHROPIC_API_KEY_DEV com uma chave de desenvolvimento.")
        return 2
    model = os.environ.get("LLM_MODEL_PRIMARY_DEFAULT", "claude-haiku-5-5")

    profiles = [
        ProfileRef(uuid.uuid4(), p["nome"], tuple(p["palavras_chave"])) for p in DATA["profiles"]
    ]
    by_name = {p.nome: p for p in profiles}
    provider = AnthropicProvider(api_key)

    intent_ok = amount_ok = profile_ok = emit = failures = 0
    tokens = 0
    wrong: list[str] = []
    for case in DATA["cases"]:
        prompt = build_user_prompt(DATA["client"], profiles, [], [redact_documents(case["text"])])
        result = provider.extract(
            model=model, system=SYSTEM_PROMPT, user=prompt, effort="low", max_tokens=4096
        )
        tokens += result.input_tokens + result.output_tokens
        if result.status != OK or result.extraction is None:
            failures += 1
            wrong.append(f"{case['id']}: chamada falhou ({result.status}: {result.error})")
            continue
        got = result.extraction
        if got.intent == case["expected_intent"]:
            intent_ok += 1
        else:
            wrong.append(
                f"{case['id']}: intenção {got.intent} (esperado {case['expected_intent']})"
            )
        if case["expected_intent"] == "emitir_nota_fiscal":
            emit += 1
            if (got.amount_decimal and str(got.amount_decimal)) == case["expected_amount"]:
                amount_ok += 1
            expected_profile = by_name.get(case["expected_profile"] or "")
            if (expected_profile and got.service_profile_id == str(expected_profile.id)) or (
                expected_profile is None and got.service_profile_id is None
            ):
                profile_ok += 1

    total = len(DATA["cases"])
    accuracy = intent_ok / total
    print(f"Modelo: {model} | casos: {total} | tokens: {tokens}")
    print(f"Acerto de intenção: {intent_ok}/{total} = {accuracy:.0%} (meta {TARGET:.0%})")
    print(f"Valor (pedidos de nota): {amount_ok}/{emit} | Perfil: {profile_ok}/{emit}")
    print(f"Chamadas com falha: {failures}")
    for line in wrong:
        print(" -", line)
    return 0 if accuracy >= TARGET else 1


if __name__ == "__main__":
    sys.exit(main())
