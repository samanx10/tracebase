"""Cost of one model call from its usage and the versioned price table (prices.toml)."""

import tomllib
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from app.runtime.model import Usage

PRICES_PATH = Path(__file__).with_name("prices.toml")
PER_TOKEN = Decimal(1_000_000)
CENT_FRACTIONS = Decimal("0.000001")


@lru_cache
def load_prices(path: Path = PRICES_PATH) -> dict[str, dict[str, Decimal]]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    return {
        model: {k: Decimal(str(v)) for k, v in rates.items()}
        for model, rates in raw.get("models", {}).items()
    }


def cost_usd(
    model: str, usage: Usage, prices: dict[str, dict[str, Decimal]] | None = None
) -> Decimal | None:
    """None means unknown (model not in the table), which is different from free."""
    rates = (prices if prices is not None else load_prices()).get(model)
    if rates is None:
        return None
    total = (
        usage.input_tokens * rates["input"]
        + usage.cached_input_tokens * rates.get("cached_input", rates["input"])
        + usage.output_tokens * rates["output"]
    ) / PER_TOKEN
    return total.quantize(CENT_FRACTIONS)
