"""Control the AI canary of the (single) office. Raising the weight is always explicit.

    uv run python -m scripts.canary status
    uv run python -m scripts.canary start --prompt v2 [--model claude-sonnet-5-5] [--peso 500]
    uv run python -m scripts.canary peso 1000        # basis points: 500 = 5%, 0 = off

Candidate prompts must be registered in ``core/ai/prompts.PROMPTS`` (shipped with the code).
"""

import argparse
import sys
from decimal import Decimal

from sqlalchemy import select

from core.ai.pricing import load_pricing
from core.config import get_settings
from core.tenancy import get_office
from database.models import TenantSettings
from database.session import make_engine, make_session_factory
from modules.ai_settings.costs import version_report
from modules.ai_settings.rollback import check_canary
from modules.ai_settings.rollout import (
    RolloutError,
    candidate_version,
    get_rollout,
    set_weight,
    stable_version,
    start_canary,
)

ACTOR = "system"  # a script run by whoever has access to the server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("verificar", help="reverte a candidata se a taxa de erro passou do limite")
    start = sub.add_parser("start")
    start.add_argument("--prompt", help="versão de prompt candidata")
    start.add_argument("--model", help="modelo candidato")
    start.add_argument("--peso", type=int, default=500, help="pontos-base (500 = 5%%)")
    start.add_argument("--limite-erro", type=Decimal, default=Decimal("0.05"))
    start.add_argument("--amostra-minima", type=int, default=20)
    weight = sub.add_parser("peso")
    weight.add_argument("pontos_base", type=int)
    args = parser.parse_args(argv)

    settings = get_settings()
    factory = make_session_factory(make_engine(settings.database_url.get_secret_value()))
    with factory() as session:
        office = get_office(session)
        ts = session.scalar(select(TenantSettings).where(TenantSettings.tenant_id == office.id))
        default_model = (ts.llm_model_primary if ts else None) or settings.llm_model_primary_default
        try:
            if args.cmd == "start":
                start_canary(
                    session, office.id, actor=ACTOR, candidate_prompt_version=args.prompt,
                    candidate_model=args.model, weight_bp=args.peso,
                    max_error_rate=args.limite_erro, min_sample=args.amostra_minima,
                    default_model=default_model,
                )  # fmt: skip
            elif args.cmd == "verificar":
                check = check_canary(session, office.id)
                print(f"Verificação: {check.outcome} ({check.errors}/{check.calls} erros)")
            elif args.cmd == "peso":
                set_weight(session, office.id, actor=ACTOR, weight_bp=args.pontos_base)
            session.commit()
        except RolloutError as exc:
            session.rollback()
            print(f"Recusado: {exc}")
            return 1

        row = get_rollout(session, office.id)
        stable = stable_version(row, default_model)
        print(f"Estável: {stable.key}")
        cand = candidate_version(row, stable) if row else None
        if row is None or cand is None:
            print("Sem canary configurado.")
        else:
            print(
                f"Candidata: {cand.key} | peso {row.weight_bp / 100:.2f}% | estado {row.estado} | "
                f"limite de erro {row.max_error_rate} (amostra mínima {row.min_sample})"
            )
            if row.motivo_reversao:
                print(f"Revertido em {row.revertido_em}: {row.motivo_reversao}")
        for v in version_report(session, office.id, load_pricing()):
            cost = "?" if v.cost_per_call_usd is None else f"{v.cost_per_call_usd} USD/chamada"
            print(f"  {v.arm:9} {v.prompt_version:14} chamadas {v.calls:>5} "
                  f"erro {v.error_rate:.2%} custo {cost}")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
