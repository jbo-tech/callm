"""API keys: the environment first, then the shared providers.env file.

The shared file is the one the provider-keys convention installs
(~/.config/llm-provider-keys/providers.env). A variable already set in the
environment always wins.
"""

from __future__ import annotations

import os
from pathlib import Path

SHARED_KEYS_FILE = Path.home() / ".config" / "llm-provider-keys" / "providers.env"


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            values[key.strip().removeprefix("export ").strip()] = value
    return values


def get_key(env_var: str) -> str | None:
    if value := os.environ.get(env_var):
        return value
    path = Path(os.environ.get("CALLM_KEYS_FILE") or SHARED_KEYS_FILE)
    return _read_env_file(path).get(env_var)
