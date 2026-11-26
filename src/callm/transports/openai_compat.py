"""Transport for OpenAI-compatible chat completion APIs (needs the `api` extra)."""

from __future__ import annotations

import json
import re
from typing import Any

try:
    import httpx
except ImportError as exc:  # pragma: no cover - depends on installed extras
    raise ImportError(
        "The openai_compat transport needs the 'api' extra: pip install 'callm[api]'"
    ) from exc

from callm.catalog import OpenAICompatEntry, Provider
from callm.keys import get_key
from callm.pricing import compute_cost
from callm.result import Result, ToolCall, Usage

# OpenAI reasoning families reject `max_tokens` and require `max_completion_tokens`.
_REASONING_PREFIXES = ("gpt-5", "o1", "o3", "o4")
# Some models put their reasoning inline as <think>...</think> before the answer.
_THINK_BLOCK = re.compile(r"^\s*<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
_THINK_OPEN = re.compile(r"^\s*<think>", re.IGNORECASE)


def call(
    name: str,
    entry: OpenAICompatEntry,
    provider: Provider,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    client: httpx.Client | None = None,
) -> Result:
    def failed(error: str, status: str = "error", **extra) -> Result:
        return Result(
            name=name,
            transport="openai_compat",
            model=entry.model,
            status=status,
            error=error,
            billing=entry.billing,
            **extra,
        )

    headers = {"Content-Type": "application/json"}
    if provider.api_key_env:
        key = get_key(provider.api_key_env)
        if not key:
            return failed(
                f"{provider.api_key_env} is not set (environment or providers.env)"
            )
        headers["Authorization"] = f"Bearer {key}"

    token_param = "max_tokens"
    if entry.provider == "openai" and entry.model.startswith(_REASONING_PREFIXES):
        token_param = "max_completion_tokens"
    body: dict[str, Any] = {
        "model": entry.model,
        "messages": messages,
        token_param: entry.max_tokens,
    }
    if entry.temperature is not None:
        body["temperature"] = entry.temperature
    if tools:
        body["tools"] = tools

    own_client = client is None
    client = client or httpx.Client(timeout=entry.timeout)
    try:
        response = client.post(
            f"{provider.base_url}/chat/completions", headers=headers, json=body
        )
        response.raise_for_status()
        data = response.json()
    except httpx.TimeoutException:
        return failed(f"timeout after {entry.timeout}s", status="timeout")
    except httpx.HTTPStatusError as exc:
        # The body is not echoed: it may contain account details.
        return failed(f"HTTP {exc.response.status_code} from {entry.provider}")
    except (httpx.HTTPError, ValueError) as exc:
        return failed(f"{type(exc).__name__}: {exc}")
    finally:
        if own_client:
            client.close()

    return _parse(name, entry, data)


def _parse(name: str, entry: OpenAICompatEntry, data: dict[str, Any]) -> Result:
    raw_usage = data.get("usage") or {}
    usage = Usage(
        input_tokens=raw_usage.get("prompt_tokens"),
        output_tokens=raw_usage.get("completion_tokens"),
        cache_read_tokens=(raw_usage.get("prompt_tokens_details") or {}).get(
            "cached_tokens"
        ),
    )
    cost = None
    if entry.billing == "token":
        cost = compute_cost(
            entry.provider, entry.model, usage.input_tokens, usage.output_tokens
        )
    common = dict(
        name=name,
        transport="openai_compat",
        model=data.get("model") or entry.model,
        usage=usage,
        cost=cost,
        billing=entry.billing,
    )

    choices = data.get("choices") or []
    if not choices:
        return Result(status="error", error="no choices in response", **common)
    message = choices[0].get("message") or {}
    finish = choices[0].get("finish_reason")

    tool_calls = [_tool_call(raw) for raw in message.get("tool_calls") or []]
    if tool_calls:
        return Result(
            status="tool_use",
            text=message.get("content") or "",
            tool_calls=tool_calls,
            message=message,
            **common,
        )

    text = message.get("content") or ""
    thinking = _THINK_BLOCK.match(text)
    if thinking:
        text = text[thinking.end() :]
    elif _THINK_OPEN.match(text):
        return Result(
            status="truncated",
            error="output cut inside a <think> block, raise max_tokens",
            **common,
        )

    if finish == "length":
        return Result(
            status="truncated",
            text=text,
            error="max_tokens reached",
            message=message,
            **common,
        )
    if finish == "content_filter":
        return Result(
            status="error",
            text=text,
            error="blocked by the provider's content filter",
            **common,
        )
    if not text.strip():
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        detail = "reasoning only, no final answer" if reasoning else "empty response"
        return Result(status="error", error=f"{detail} (finish={finish})", **common)
    return Result(status="ok", text=text, message=message, **common)


def _tool_call(raw: dict[str, Any]) -> ToolCall:
    function = raw.get("function") or {}
    arguments = function.get("arguments") or "{}"
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = {"_raw": arguments}
    return ToolCall(
        id=raw.get("id", ""), name=function.get("name", ""), arguments=arguments
    )
