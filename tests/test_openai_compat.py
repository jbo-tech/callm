import json

import httpx
import pytest

from callm import run
from callm.cli import main
from callm.transports import openai_compat

CATALOG = """
models:
  reviewer:
    transport: openai_compat
    provider: deepseek
    model: deepseek-chat
"""


def completion(message: dict, finish: str = "stop") -> dict:
    return {
        "model": "deepseek-chat",
        "choices": [{"message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
    }


@pytest.fixture
def api(monkeypatch, global_catalog):
    """Route the transport's HTTP client to a handler; record the requests."""
    global_catalog(CATALOG)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    state = {
        "requests": [],
        "response": completion({"role": "assistant", "content": "pong"}),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if "error_status" in state:
            return httpx.Response(state["error_status"], text=state["error_body"])
        return httpx.Response(200, json=state["response"])

    real_client = httpx.Client
    monkeypatch.setattr(
        openai_compat.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    return state


def test_cli_run_json_returns_the_envelope(api, tmp_path, capsys):
    code = main(
        ["run", "reviewer", "--prompt", "ping", "--json", "--project", str(tmp_path)]
    )
    envelope = json.loads(capsys.readouterr().out)
    assert code == 0
    assert envelope["text"] == "pong"
    assert envelope["status"] == "ok"
    assert envelope["usage"]["input_tokens"] == 1000
    assert envelope["usage"]["output_tokens"] == 200
    assert envelope["cost"] is not None and envelope["cost"] > 0
    assert envelope["billing"] == "token"
    assert envelope["duration_s"] >= 0
    assert envelope["model"] == "deepseek-chat"
    assert envelope["transport"] == "openai_compat"

    request = api["requests"][0]
    assert request.url == "https://api.deepseek.com/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-test"
    assert json.loads(request.content)["messages"] == [
        {"role": "user", "content": "ping"}
    ]


def test_tool_calls_are_returned_not_executed(api, tmp_path):
    api["response"] = completion(
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "search",
                        "arguments": '{"query": "ACME CEO"}',
                    },
                }
            ],
        },
        finish="tool_calls",
    )
    tool = {
        "type": "function",
        "function": {"name": "search", "parameters": {"type": "object"}},
    }
    result = run("reviewer", "Who runs ACME?", tools=[tool], project_dir=tmp_path)

    assert result.status == "tool_use"
    assert [(c.id, c.name, c.arguments) for c in result.tool_calls] == [
        ("call_1", "search", {"query": "ACME CEO"})
    ]
    assert result.message["tool_calls"][0]["id"] == "call_1"
    assert json.loads(api["requests"][0].content)["tools"] == [tool]
    assert len(api["requests"]) == 1  # callm did not loop


def test_inline_thinking_is_stripped(api, tmp_path):
    api["response"] = completion(
        {"role": "assistant", "content": "<think>hmm</think>answer"}
    )
    assert run("reviewer", "q", project_dir=tmp_path).text == "answer"


def test_length_finish_is_reported_as_truncated(api, tmp_path):
    api["response"] = completion(
        {"role": "assistant", "content": "partial"}, finish="length"
    )
    result = run("reviewer", "q", project_dir=tmp_path)
    assert (result.status, result.text) == ("truncated", "partial")


def test_missing_key_is_an_error_without_request(api, monkeypatch, tmp_path):
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    result = run("reviewer", "q", project_dir=tmp_path)
    assert result.status == "error"
    assert "DEEPSEEK_API_KEY" in result.error
    assert api["requests"] == []


def test_key_is_read_from_the_shared_keys_file(api, monkeypatch, isolated, tmp_path):
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    (isolated / "providers.env").write_text("# keys\nDEEPSEEK_API_KEY=sk-file\n")
    run("reviewer", "q", project_dir=tmp_path)
    assert api["requests"][0].headers["Authorization"] == "Bearer sk-file"


def test_http_error_does_not_echo_the_body(api, tmp_path):
    api["error_status"], api["error_body"] = 401, "account 42 secret"
    result = run("reviewer", "q", project_dir=tmp_path)
    assert result.status == "error"
    assert result.error == "HTTP 401 from deepseek"


def test_openai_reasoning_models_use_max_completion_tokens(
    api, global_catalog, monkeypatch, tmp_path
):
    global_catalog(
        "models:\n  r:\n    transport: openai_compat\n    provider: openai\n    model: gpt-5.4-mini\n"
    )
    monkeypatch.setenv("OPENAI_API_KEY", "sk-o")
    run("r", "q", project_dir=tmp_path)
    body = json.loads(api["requests"][0].content)
    assert "max_completion_tokens" in body and "max_tokens" not in body


@pytest.mark.integration
def test_real_call(tmp_path):
    """Needs a real catalog entry named by CALLM_IT_NAME (default: deepseek-flash)."""
    import os

    os.environ.pop("CALLM_CONFIG", None)
    result = run(
        os.environ.get("CALLM_IT_NAME", "deepseek-flash"),
        "Reply with the single word: pong",
    )
    assert result.status == "ok", result.error
    assert "pong" in result.text.lower()
