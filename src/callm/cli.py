"""Command line: `callm run` and `callm models`."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from callm.catalog import CatalogError, OpenAICompatEntry, load_catalog
from callm.core import run
from callm.keys import get_key

EXIT_CODES = {"ok": 0, "tool_use": 0, "timeout": 124}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="callm", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="call a model by its logical name")
    p_run.add_argument("name")
    source = p_run.add_mutually_exclusive_group()
    source.add_argument("--prompt", help="prompt text (default: read stdin)")
    source.add_argument("--prompt-file", type=Path)
    p_run.add_argument(
        "--workdir", type=Path, help="CLI transports: directory the agent works in"
    )
    p_run.add_argument("--mode", choices=["write", "read_only"], default="write")
    p_run.add_argument("--timeout", type=int, help="seconds, overrides the catalog")
    p_run.add_argument(
        "--project",
        type=Path,
        help="where to look for callm.yaml (default: workdir or cwd)",
    )
    p_run.add_argument(
        "--field",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="extra journal field",
    )
    p_run.add_argument(
        "--json", action="store_true", help="print the result envelope as JSON"
    )

    p_models = sub.add_parser("models", help="list the catalog")
    p_models.add_argument("--tag", help="only names carrying this tag")
    p_models.add_argument(
        "--check", action="store_true", help="verify keys and CLI models exist"
    )
    p_models.add_argument("--project", type=Path)
    p_models.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        return _models(args)
    except (CatalogError, ValueError) as exc:
        print(f"callm: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    if args.prompt is not None:
        prompt = args.prompt
    elif args.prompt_file is not None:
        prompt = args.prompt_file.read_text()
    else:
        prompt = sys.stdin.read()
    fields = {}
    for item in args.field:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"--field expects KEY=VALUE, got {item!r}")
        fields[key] = value

    result = run(
        args.name,
        prompt,
        workdir=args.workdir,
        mode=args.mode,
        timeout=args.timeout,
        project_dir=args.project,
        log_fields=fields or None,
    )
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        if result.text:
            print(result.text)
        cost = (
            "subscription" if result.billing == "subscription" else _money(result.cost)
        )
        summary = (
            f"[callm] {result.name} · {result.model} · {result.status} · {result.duration_s}s · "
            f"in={result.usage.input_tokens} out={result.usage.output_tokens} · {cost}"
        )
        if result.files_changed is not None:
            summary += f" · {len(result.files_changed)} file(s) changed"
        print(summary, file=sys.stderr)
        if result.error:
            print(f"[callm] error: {result.error}", file=sys.stderr)
    return EXIT_CODES.get(result.status, 1)


def _money(cost: float | None) -> str:
    return "cost unknown" if cost is None else f"${cost:.4f}"


def _models(args: argparse.Namespace) -> int:
    catalog = load_catalog(args.project)
    rows = []
    for name, entry in sorted(catalog.models.items()):
        if args.tag and args.tag not in entry.tags:
            continue
        rows.append(
            {
                "name": name,
                "transport": entry.transport,
                "model": entry.model,
                "provider": getattr(entry, "provider", None),
                "tags": entry.tags,
                "description": entry.description,
            }
        )

    problems: dict[str, str] = {}
    if args.check:
        opencode_models = None
        for row in rows:
            entry = catalog.models[row["name"]]
            if isinstance(entry, OpenAICompatEntry):
                env_var = catalog.provider(entry.provider).api_key_env
                if env_var and not get_key(env_var):
                    problems[row["name"]] = f"{env_var} not set"
            else:
                if opencode_models is None:
                    opencode_models = _opencode_models()
                if opencode_models is not None and entry.model not in opencode_models:
                    problems[row["name"]] = "model not listed by `opencode models`"
        for row in rows:
            row["problem"] = problems.get(row["name"])

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            tags = f" [{', '.join(row['tags'])}]" if row["tags"] else ""
            problem = f"  !! {row['problem']}" if row.get("problem") else ""
            print(
                f"{row['name']:<24} {row['transport']:<14} {row['model']}{tags}{problem}"
            )
    return 1 if problems else 0


def _opencode_models() -> set[str] | None:
    from callm.transports.opencode import binary

    try:
        proc = subprocess.run(
            [binary(), "models"], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    # opencode 2.x prints the list on stderr.
    output = proc.stdout + "\n" + proc.stderr
    return {line.strip() for line in output.splitlines() if line.strip()}


if __name__ == "__main__":
    sys.exit(main())
