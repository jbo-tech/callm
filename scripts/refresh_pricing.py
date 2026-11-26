"""Refresh src/callm/data/pricing.json from the LiteLLM price table.

Keeps chat models that have both an input and an output per-token price,
stored as {"<key>": [input_per_token, output_per_token]}.

Usage:
    uv run python scripts/refresh_pricing.py            # download
    uv run python scripts/refresh_pricing.py FILE.json  # from a local copy
"""

import json
import sys
import urllib.request
from pathlib import Path

SOURCE_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
TARGET = (
    Path(__file__).resolve().parent.parent / "src" / "callm" / "data" / "pricing.json"
)


def main() -> int:
    if len(sys.argv) > 1:
        raw = json.loads(Path(sys.argv[1]).read_text())
    else:
        with urllib.request.urlopen(SOURCE_URL, timeout=30) as response:
            raw = json.loads(response.read())

    table = {}
    for key, spec in raw.items():
        if not isinstance(spec, dict) or spec.get("mode") != "chat":
            continue
        input_price = spec.get("input_cost_per_token")
        output_price = spec.get("output_cost_per_token")
        if isinstance(input_price, (int, float)) and isinstance(
            output_price, (int, float)
        ):
            table[key] = [input_price, output_price]

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(table, sort_keys=True, separators=(",", ":")) + "\n")
    print(f"{len(table)} chat models written to {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
