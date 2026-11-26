"""Cost of an API call, from a local copy of the LiteLLM price table.

The table is data, not code: `scripts/refresh_pricing.py` downloads it and
keeps only chat models with a per-token price. An unknown model gets a cost
of None, never a guessed price.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

PRICING_FILE = Path(__file__).parent / "data" / "pricing.json"

# callm provider name -> prefix used by the LiteLLM table, when they differ.
_LITELLM_PREFIX = {"google": "gemini"}


@cache
def _table() -> dict[str, list[float]]:
    try:
        return json.loads(PRICING_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def price_per_token(provider: str, model: str) -> tuple[float, float] | None:
    table = _table()
    prefix = _LITELLM_PREFIX.get(provider, provider)
    for key in (f"{prefix}/{model}", model):
        if key in table:
            input_price, output_price = table[key]
            return input_price, output_price
    return None


def compute_cost(
    provider: str, model: str, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    prices = price_per_token(provider, model)
    if prices is None or input_tokens is None or output_tokens is None:
        return None
    return round(input_tokens * prices[0] + output_tokens * prices[1], 8)
