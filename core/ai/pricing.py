"""AI price table (``config/pricing.yaml``) and exact cost in ``Decimal``.

No price is ever guessed: a model without a price on the call date costs ``None`` (unknown).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "pricing.yaml"
_MILLION = Decimal(1_000_000)
_QUANT = Decimal("0.000001")


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class Price:
    effective_from: date
    input_usd_per_mtok: Decimal | None
    output_usd_per_mtok: Decimal | None


@dataclass(frozen=True)
class PriceTable:
    models: dict[str, tuple[Price, ...]]  # each tuple sorted by effective_from
    usd_brl: Decimal | None = None

    def price_for(self, model: str, on: date) -> Price | None:
        """Latest entry with ``effective_from <= on``; ``None`` when the model/date has none."""
        valid = [p for p in self.models.get(model, ()) if p.effective_from <= on]
        return valid[-1] if valid else None

    def cost_usd(
        self, model: str, input_tokens: int, output_tokens: int, on: date
    ) -> Decimal | None:
        price = self.price_for(model, on)
        if price is None or price.input_usd_per_mtok is None or price.output_usd_per_mtok is None:
            return None
        total = (
            Decimal(input_tokens) * price.input_usd_per_mtok
            + Decimal(output_tokens) * price.output_usd_per_mtok
        ) / _MILLION
        return total.quantize(_QUANT)

    def to_brl(self, usd: Decimal | None) -> Decimal | None:
        if usd is None or self.usd_brl is None:
            return None
        return (usd * self.usd_brl).quantize(_QUANT)


def _decimal(value: Any, where: str) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except Exception as exc:
        raise PricingError(f"{where}: valor inválido {value!r}") from exc
    if number < 0:
        raise PricingError(f"{where}: preço negativo")
    return number


def parse_pricing(data: Any) -> PriceTable:
    if not isinstance(data, dict) or not isinstance(data.get("models"), dict):
        raise PricingError("pricing.yaml: falta a seção 'models'")
    models: dict[str, tuple[Price, ...]] = {}
    for name, entries in data["models"].items():
        if not isinstance(entries, list) or not entries:
            raise PricingError(f"{name}: lista de vigências vazia")
        prices = []
        for entry in entries:
            try:
                effective = date.fromisoformat(str(entry["effective_from"]))
            except (KeyError, ValueError) as exc:
                raise PricingError(f"{name}: effective_from ausente ou inválido") from exc
            prices.append(
                Price(
                    effective,
                    _decimal(entry.get("input_usd_per_mtok"), f"{name}.input"),
                    _decimal(entry.get("output_usd_per_mtok"), f"{name}.output"),
                )
            )
        models[name] = tuple(sorted(prices, key=lambda p: p.effective_from))
    return PriceTable(models, _decimal(data.get("usd_brl"), "usd_brl"))


def load_pricing(path: Path | None = None) -> PriceTable:
    try:
        raw = yaml.safe_load((path or DEFAULT_PATH).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PricingError(f"não foi possível ler {path or DEFAULT_PATH}: {exc}") from exc
    return parse_pricing(raw)
