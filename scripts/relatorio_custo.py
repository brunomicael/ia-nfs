"""Relatório de custo de IA por tarefa para o escritório (somente leitura).

Uso: uv run python -m scripts.relatorio_custo [--mes AAAA-MM] [--precos caminho.yaml]
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from core.ai.pricing import load_pricing
from core.config import get_settings
from core.tenancy import get_office
from database.session import make_engine, make_session_factory
from modules.ai_settings.costs import cost_report
from modules.ai_settings.usage import month_bounds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mes", help="AAAA-MM (padrão: mês atual, UTC)")
    parser.add_argument(
        "--precos", type=Path, help="arquivo de preços (padrão: config/pricing.yaml)"
    )
    args = parser.parse_args(argv)

    now = datetime.now(UTC)
    if args.mes:
        year, month = (int(x) for x in args.mes.split("-"))
        now = datetime(year, month, 1, tzinfo=UTC)
    start, end = month_bounds(now)
    table = load_pricing(args.precos)

    factory = make_session_factory(make_engine(get_settings().database_url.get_secret_value()))
    with factory() as session:
        office = get_office(session)
        report = cost_report(session, office.id, table, start=start, end=end)

    print(f"Custo de IA {start:%Y-%m} (USD; preços de {args.precos or 'config/pricing.yaml'})")
    head = ("tarefa", "sol.", "chamadas", "custo", "médio/nota", "p95 ms", "escal.%")
    print(f"{head[0]:32} " + " ".join(f"{h:>12}" for h in head[1:]))
    for t in report.tasks:
        avg = "desconhecido" if t.avg_cost_usd is None else f"{t.avg_cost_usd:.6f}"
        print(
            f"{t.task:32} {t.requests:>5} {t.calls:>8} {t.cost_usd:>12.6f} {avg:>12} "
            f"{t.p95_latency_ms if t.p95_latency_ms is not None else '-':>7} {t.escalation_pct:>8}"
        )
    print(f"Total: {report.total_usd:.6f} USD", end="")
    print(f" = {report.total_brl:.2f} BRL" if report.total_brl is not None else "")
    if report.unknown_calls:
        print(
            f"ATENÇÃO: {report.unknown_calls} chamada(s) sem preço no arquivo; o total está "
            "incompleto. Confira os preços na página oficial e preencha config/pricing.yaml."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
