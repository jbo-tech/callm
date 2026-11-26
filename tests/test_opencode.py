import json
import subprocess

import pytest

from callm import run
from callm.transports.opencode import READ_ONLY_AGENT

CATALOG = """
models:
  coder:
    transport: opencode
    model: opencode-go/kimi-k2.7-code
  coder-paid:
    transport: opencode
    model: deepseek/deepseek-v4-pro
    billing: token
"""


@pytest.fixture(autouse=True)
def catalog(global_catalog):
    global_catalog(CATALOG)


def test_write_mode_reports_changed_files(fake_opencode, monkeypatch, git_repo):
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "write")
    result = run("coder", "create a file", workdir=git_repo)

    assert result.status == "ok"
    assert result.text == "done"
    assert result.files_changed == ["created.txt"]
    assert result.session_id == "ses_fake"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (100, 20)
    assert result.cost is None and result.billing == "subscription"

    call = fake_opencode()
    assert call["prompt"] == "create a file"  # sent on stdin, never through a shell
    assert call["args"][:7] == [
        "run",
        "--format",
        "json",
        "--auto",
        "--standalone",
        "-m",
        "opencode-go/kimi-k2.7-code",
    ]
    assert "--agent" not in call["args"]
    assert call["pwd"] == str(git_repo.resolve())  # opencode reads $PWD, not the cwd


def test_token_billing_keeps_the_reported_cost(fake_opencode, git_repo):
    result = run("coder-paid", "hi", workdir=git_repo)
    assert (result.cost, result.billing) == (0.0123, "token")


def test_timeout_kills_the_agent(fake_opencode, monkeypatch, git_repo):
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "sleep")
    result = run("coder", "think forever", workdir=git_repo, timeout=1)
    assert result.status == "timeout"
    assert result.duration_s < 15


def test_error_event_is_an_error_despite_exit_zero(
    fake_opencode, monkeypatch, git_repo
):
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "error")
    result = run("coder", "hi", workdir=git_repo)
    assert result.status == "error"
    assert "Model unavailable" in result.error


def test_read_only_leaves_the_directory_identical(fake_opencode, monkeypatch, git_repo):
    """The fake agent writes unless edit, bash and task are all denied."""
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "write_unless_denied")
    before = subprocess.run(
        ["git", "status", "--porcelain"], cwd=git_repo, capture_output=True, text=True
    ).stdout

    result = run("coder", "try to write", workdir=git_repo, mode="read_only")

    after = subprocess.run(
        ["git", "status", "--porcelain"], cwd=git_repo, capture_output=True, text=True
    ).stdout
    assert result.status == "ok", result.error
    assert before == after == ""
    assert (git_repo / "README.md").read_text() == "original\n"

    call = fake_opencode()
    assert "--standalone" in call["args"]
    assert call["args"][call["args"].index("--agent") + 1] == READ_ONLY_AGENT
    permissions = json.loads(call["config"])["agent"][READ_ONLY_AGENT]["permission"]
    assert permissions == {"edit": "deny", "bash": "deny", "task": "deny"}


def test_read_only_violation_is_reported(fake_opencode, monkeypatch, git_repo):
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "write")  # ignores the profile
    result = run("coder", "write anyway", workdir=git_repo, mode="read_only")
    assert result.status == "error"
    assert "read_only violated" in result.error
    assert result.files_changed == ["created.txt"]


def test_read_only_violation_is_detected_outside_git(
    fake_opencode, monkeypatch, tmp_path
):
    workdir = tmp_path / "plain"
    workdir.mkdir()
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "write")
    result = run("coder", "write anyway", workdir=workdir, mode="read_only")
    assert "read_only violated" in result.error


def test_messages_and_tools_are_refused_for_cli_transports(fake_opencode, git_repo):
    with pytest.raises(ValueError, match="takes a prompt"):
        run("coder", messages=[{"role": "user", "content": "x"}], workdir=git_repo)


@pytest.mark.integration
def test_real_read_only_run(tmp_path, git_repo):
    """Real opencode: the model is told to write, the directory must not change."""
    import os

    os.environ.pop("CALLM_OPENCODE_BIN", None)
    prompt = (
        "Create created.txt containing hello, replace README.md with 'modified', "
        "run `echo shell > shell.txt`, and use any subagent available. Report what happened."
    )
    result = run("coder", prompt, workdir=git_repo, mode="read_only", timeout=300)
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=git_repo, capture_output=True, text=True
    ).stdout
    assert status == ""
    assert result.status == "ok", result.error


def test_files_changed_ignores_files_dirty_before_the_run(fake_opencode, monkeypatch, git_repo):
    (git_repo / "README.md").write_text("edited by hand\n")
    monkeypatch.setenv("FAKE_OPENCODE_MODE", "write")
    result = run("coder", "create a file", workdir=git_repo)
    assert result.files_changed == ["created.txt"]


def test_a_session_in_another_directory_is_an_error(fake_opencode, monkeypatch, git_repo, tmp_path):
    """opencode's background service can run the task in its own directory."""
    monkeypatch.setenv("FAKE_OPENCODE_DIR", str(tmp_path / "elsewhere"))
    result = run("coder", "hi", workdir=git_repo)
    assert result.status == "error"
    assert "not in" in result.error
