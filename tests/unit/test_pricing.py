from datetime import date
from decimal import Decimal

import pytest

from core.ai.pricing import PricingError, load_pricing, parse_pricing

DATA = {
    "usd_brl": "5.00",
    "models": {
        "m1": [
            {"effective_from": "2026-01-01", "input_usd_per_mtok": "1", "output_usd_per_mtok": "5"},
            {
                "effective_from": "2026-06-01",
                "input_usd_per_mtok": "2",
                "output_usd_per_mtok": "10",
            },
        ],
        "sem-preco": [{"effective_from": "2026-01-01"}],
    },
}


def test_known_value_1000_in_500_out() -> None:
    table = parse_pricing(DATA)
    # (1000*1 + 500*5) / 1e6 = 0.0035
    assert table.cost_usd("m1", 1000, 500, date(2026, 3, 1)) == Decimal("0.003500")


def test_price_in_force_on_the_call_date() -> None:
    table = parse_pricing(DATA)
    assert table.cost_usd("m1", 1000, 500, date(2026, 7, 1)) == Decimal("0.007000")
    assert table.cost_usd("m1", 1000, 500, date(2025, 12, 31)) is None  # before any price


def test_unknown_model_or_null_price_is_unknown_not_zero() -> None:
    table = parse_pricing(DATA)
    assert table.cost_usd("outro", 10, 10, date(2026, 3, 1)) is None
    assert table.cost_usd("sem-preco", 10, 10, date(2026, 3, 1)) is None


def test_brl_conversion_and_no_rate() -> None:
    table = parse_pricing(DATA)
    assert table.to_brl(Decimal("0.0035")) == Decimal("0.017500")
    assert parse_pricing({"models": DATA["models"]}).to_brl(Decimal("1")) is None


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"models": {"m": []}},
        {"models": {"m": [{"input_usd_per_mtok": 1}]}},
        {"models": {"m": [{"effective_from": "x"}]}},
        {"models": {"m": [{"effective_from": "2026-01-01", "input_usd_per_mtok": -1}]}},
    ],
)
def test_invalid_file_is_rejected(bad: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(PricingError):
        parse_pricing(bad)


def test_shipped_file_loads_and_has_no_invented_prices() -> None:
    table = load_pricing()
    assert table.models  # parses
    for prices in table.models.values():
        for price in prices:  # the repo must not ship guessed prices (see the file header)
            assert price.input_usd_per_mtok is None and price.output_usd_per_mtok is None
