# callm

Call a model by a logical name, through an HTTP API or an agent CLI, and get
the same result envelope back.

```bash
callm run reviewer --prompt "Is this migration reversible? ..."
callm run delegate-coding --workdir . --prompt-file task.md      # an agent edits the repo
callm run oc-glm --mode read_only --workdir . --prompt "Critique src/"
```

callm is a small core with transports you opt into:

| Transport | Extra | Reaches |
|---|---|---|
| `openai_compat` | `api` | OpenAI, OpenRouter, Mistral, DeepSeek, Groq, Together, xAI, Moonshot, z.ai, Google and Anthropic (OpenAI-compatible endpoints), local Ollama |
| `opencode` | `cli` | any model opencode reaches, as an agent working in a directory |

It does not run tools, retry, cap budgets or keep state between calls. Those
belong to the caller.

## Install

```bash
uv tool install "callm[api,cli] @ git+https://github.com/jbo-tech/callm"   # the command
uv add "callm[api] @ git+https://github.com/jbo-tech/callm"                # as a library
```

API keys are read from the environment, then from
`~/.config/llm-provider-keys/providers.env`.

## Command line

```bash
echo "Is this migration reversible? ..." | callm run reviewer     # prompt on stdin
callm run reviewer --prompt-file question.md --json                # full envelope as JSON
callm run delegate-coding --workdir ~/src/app --timeout 1800 --prompt-file task.md
callm run oc-glm --mode read_only --workdir . --field caller=review --prompt "Critique src/"
```

| Option | Effect |
|---|---|
| `--prompt`, `--prompt-file` | the prompt; without either, it is read from stdin |
| `--workdir` | opencode only: the directory the agent works in (default: current directory) |
| `--mode read_only` | opencode only: the agent may read but not change anything (see below) |
| `--timeout` | seconds, overrides the catalog entry |
| `--project` | where to look for `callm.yaml` (default: the workdir) |
| `--field KEY=VALUE` | adds a field to the journal line, repeatable |
| `--json` | print the result envelope instead of the answer text |

Without `--json`, the answer goes to stdout and a one-line summary to stderr:

```
[callm] reviewer · deepseek-v4-pro · ok · 4.2s · in=812 out=354 · $0.0011
```

## Catalog

A global catalog at `~/.config/callm/catalog.yaml` (or `$CALLM_CONFIG`), and
an optional `callm.yaml` in a project, found from the working directory
upwards. A project entry replaces the global entry of the same name. Both
files reject unknown keys.

```yaml
# ~/.config/callm/catalog.yaml
providers:              # optional: add or override an OpenAI-compatible endpoint
  my-gateway:
    base_url: https://gateway.example.com/v1
    api_key_env: MY_GATEWAY_KEY

models:
  reviewer:
    transport: openai_compat
    provider: deepseek
    model: deepseek-v4-pro
    max_tokens: 4000      # default 4000
    temperature: 0.2      # optional
    timeout: 120          # seconds, default 120
    tags: [sparring]
  delegate-coding:
    transport: opencode
    model: opencode-go/kimi-k2.7-code
    timeout: 1200         # seconds, default 1200
    billing: subscription # default for opencode: cost is reported as null
    tags: [delegate]
```

```yaml
# ./callm.yaml (project)
journal: .callm/runs.jsonl   # relative to this file
models:
  reviewer:                  # replaces the global "reviewer" for this project
    transport: openai_compat
    provider: openai
    model: gpt-5.4-mini
```

### Names and tags

An entry has a **name** and **tags**, and they do different jobs:

- The **name** is the key under `models:`. It is the only thing callm uses
  to choose a model: `callm run delegate-marketing` runs the entry named
  `delegate-marketing`, and nothing else.
- The **tags** never pick a model. They only filter the listing of
  `callm models --tag T`, so several entries can share a tag.

```yaml
models:
  delegate-marketing:        # name: what `callm run delegate-marketing` calls
    transport: opencode
    model: opencode-go/deepseek-v4.1-flash
    tags: [delegate]         # tag: `callm models --tag delegate` lists it with the other routes
```

callm gives tags no meaning of its own. The caller decides what a tag or a
naming scheme stands for, and the catalog is where that convention is written
down.

As an example, the skills that ship with
[claude-setup](https://github.com/jbo-tech/claude-setup) use this convention:

| Convention | Meaning | Why it is separate |
|---|---|---|
| tag `sparring` | API models a sparring session can ask | they only answer: no files, billed per token, fast |
| tag `panel` | the subset asked by default, one per model family | asking every partner costs more and adds little |
| tag `sparring-cli` | opencode models used as sparring partners | they are agents that read the project themselves, run on a subscription, are slower, and must always be called with `--mode read_only` |
| tag `delegate` | the routes of `/delegate` | agents that edit the working directory |
| name `delegate-<task>` | one route per kind of task (`coding`, `python`, `architecture`, `marketing`, and `default`) | `/delegate --task coding` calls `delegate-coding`: the task picks the model with the best cost for that work |

The task is part of the name rather than a field, because callm resolves names
and nothing else. Adding a task means adding one entry, and its `description`
records its tier and purpose.

`callm models [--tag T] [--check]` lists the catalog. `--check` verifies that
each API key is set and that each opencode model is still listed by
`opencode models`.

## Result envelope

`callm run --json` and `callm.run()` return:

| Field | Meaning |
|---|---|
| `status` | `ok`, `tool_use`, `truncated`, `timeout` or `error` |
| `text`, `error` | the answer, or why there is none |
| `tool_calls`, `message` | API only: tools the model asked for (never executed) and the raw assistant message to append to the history |
| `files_changed` | CLI only: files created, modified or deleted during the run (git-ignored files excluded) |
| `usage` | input, output and cache tokens when the backend reports them |
| `cost`, `billing` | USD from the LiteLLM price table; `null` when unknown or on a subscription |
| `duration_s`, `model`, `transport`, `name`, `session_id` | |

Exit codes: 0 for `ok` and `tool_use`, 124 for `timeout`, 1 for other
statuses, 2 for a catalog or usage error.

## Library

```python
import callm

result = callm.run("reviewer", "Summarise this diff: ...", log_fields={"job": "nightly"})

# Tool loop: callm returns the calls, the caller runs them.
history = [{"role": "user", "content": "Find the CEO of ACME"}]
result = callm.run("researcher", messages=history, tools=[SEARCH_TOOL])
while result.status == "tool_use":
    history.append(result.message)
    for call in result.tool_calls:
        history.append({"role": "tool", "tool_call_id": call.id, "content": search(**call.arguments)})
    result = callm.run("researcher", messages=history, tools=[SEARCH_TOOL])
```

## Read-only mode (opencode)

`--mode read_only` injects an opencode agent profile that denies `edit`,
`bash` and `task` (subagents), runs a private server (`--standalone`), and
compares the directory before and after: any change turns the result into an
error. The built-in `plan` agent is not enough. On opencode 2.0.12 its shell
still writes files, and a profile that only denies `edit` and `bash` is
escaped through a subagent.

## Journal

One JSON line per call, at the project's `journal:` path, otherwise at
`~/.local/state/callm/runs.jsonl` (or `$CALLM_STATE_DIR/runs.jsonl`), with the
project directory on every line. `--field KEY=VALUE` (or `log_fields=`) adds
caller fields; a field that would overwrite a measured one is rejected.

A tool that reads the journal should not guess its path. `callm journal
[--project DIR]` prints where calls from that project are logged, and `--all`
adds the global journal when it is a different file, one path per line:

```bash
callm journal --all | while read -r f; do [ -f "$f" ] && cat "$f"; done
```

## Design choices

| Choice | Why | Cost |
|---|---|---|
| A Python library plus a command, not an MCP server | applications import it, scripts and agent skills call the command; an MCP server only serves one client | none for MCP clients, which can call the command |
| Transports as extras | an application that only calls APIs does not install subprocess code | the transport contract had to be fixed early |
| The caller runs the tool loop | the core stays small and stateless | each caller writes its own loop (a dozen lines, see above) |
| No LiteLLM dependency, only its price table as data | stay light and auditable: no third-party code runs on each call | prices must be refreshed with `scripts/refresh_pricing.py` |
| One global catalog, overridden by name per project | one place for models, with project-specific choices where needed | an override replaces the whole entry, never single fields |
| Journal declared by the project, global file as fallback | runs stay next to the project's own data, and no call goes unlogged | journals are spread across projects |
| Strict configuration (unknown and duplicate keys rejected) | a typo fails loudly instead of being silently ignored | none |

## Development

```bash
uv sync --all-extras
uv run pytest                       # unit tests, no network
uv run pytest -m integration        # real calls (keys and opencode needed)
uv run python scripts/refresh_pricing.py
```
