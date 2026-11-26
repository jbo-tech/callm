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

## Development

```bash
uv sync --all-extras
uv run pytest                       # unit tests, no network
uv run pytest -m integration        # real calls (keys and opencode needed)
uv run python scripts/refresh_pricing.py
```
