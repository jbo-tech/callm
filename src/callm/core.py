"""`run()`: resolve a logical name, call its transport, write the journal."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from time import monotonic
from typing import Any

from callm import journal
from callm.catalog import Catalog, OpenAICompatEntry, load_catalog
from callm.result import Result


def run(
    name: str,
    prompt: str | None = None,
    *,
    messages: list[dict[str, Any]] | None = None,
    tools: list[dict[str, Any]] | None = None,
    workdir: str | Path | None = None,
    mode: str = "write",
    timeout: int | None = None,
    project_dir: str | Path | None = None,
    log_fields: dict[str, Any] | None = None,
    catalog: Catalog | None = None,
) -> Result:
    """Call the model behind `name` and return the result envelope.

    API transports take `prompt` or a full `messages` history, plus optional
    `tools` (OpenAI function schema); they return requested tool calls without
    running them. CLI transports take `prompt`, a `workdir` and a `mode`
    ("write" or "read_only").
    """
    if (prompt is None) == (messages is None):
        raise ValueError("Pass exactly one of prompt or messages")
    catalog = catalog or load_catalog(project_dir or workdir)
    entry = catalog.resolve(name)
    started = monotonic()

    if isinstance(entry, OpenAICompatEntry):
        transport = import_module("callm.transports.openai_compat")
        history = (
            messages if messages is not None else [{"role": "user", "content": prompt}]
        )
        result = transport.call(
            name, entry, catalog.provider(entry.provider), history, tools
        )
        workdir_path, logged_mode = None, None
    else:
        if messages is not None or tools:
            raise ValueError(
                f"{name!r} uses the {entry.transport} transport: it takes a prompt, not messages or tools"
            )
        transport = import_module(f"callm.transports.{entry.transport}")
        workdir_path = Path(workdir or Path.cwd()).resolve()
        result = transport.call(name, entry, prompt, workdir_path, mode, timeout)
        logged_mode = mode

    result.duration_s = round(monotonic() - started, 3)
    journal.append(
        catalog.journal or journal.fallback_journal_path(),
        result,
        project_dir=catalog.project_dir,
        workdir=workdir_path,
        mode=logged_mode,
        fields=log_fields,
    )
    return result
