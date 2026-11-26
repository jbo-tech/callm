"""Append one JSON line per call.

The project file decides where (`journal:` in callm.yaml). Without it, lines
go to a global fallback, each carrying the project directory so it can be
filtered later.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from callm.result import Result


def fallback_journal_path() -> Path:
    if env := os.environ.get("CALLM_STATE_DIR"):
        return Path(env).expanduser() / "runs.jsonl"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "callm" / "runs.jsonl"


def append(
    path: Path,
    result: Result,
    *,
    project_dir: Path,
    workdir: Path | None,
    mode: str | None,
    fields: dict[str, Any] | None,
) -> None:
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": str(project_dir),
        "workdir": str(workdir) if workdir else None,
        "mode": mode,
        **result.model_dump(exclude={"text", "message", "tool_calls"}),
        "tool_calls": [call.name for call in result.tool_calls],
    }
    # A caller field may not overwrite what callm measured.
    clashes = sorted(set(fields or {}) & set(record))
    if clashes:
        raise ValueError(
            f"Journal fields clash with callm fields: {', '.join(clashes)}"
        )
    record.update(fields or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
