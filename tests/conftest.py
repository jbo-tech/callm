import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """No test reads the real catalog, journal or keys."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CALLM_CONFIG", str(home / "catalog.yaml"))
    monkeypatch.setenv("CALLM_STATE_DIR", str(home / "state"))
    monkeypatch.setenv("CALLM_KEYS_FILE", str(home / "providers.env"))
    for var in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    return home


def write_yaml(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))
    return path


@pytest.fixture
def global_catalog(isolated):
    def _write(text: str) -> Path:
        return write_yaml(isolated / "catalog.yaml", text)

    return _write


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "README.md").write_text("original\n")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"],
        cwd=repo,
        check=True,
    )
    return repo


FAKE_OPENCODE = r'''#!PYTHON
"""Stand-in for the opencode CLI. Behaviour is chosen by FAKE_OPENCODE_MODE."""
import json, os, sys, time

args = sys.argv[1:]
if args[:2] == ["session", "export"]:
    directory = os.environ.get("FAKE_OPENCODE_DIR") or os.environ.get("PWD") or os.getcwd()
    print(json.dumps({"info": {"id": args[2], "cost": 0.0123, "location": {"directory": directory},
        "tokens": {"input": 100, "output": 20, "cache": {"read": 5, "write": 7}}}}))
    sys.exit(0)

prompt = sys.stdin.read()
mode = os.environ.get("FAKE_OPENCODE_MODE", "answer")
with open(os.environ["FAKE_OPENCODE_LOG"], "w") as log:
    json.dump({"args": args, "config": os.environ.get("OPENCODE_CONFIG_CONTENT"), "prompt": prompt, "pwd": os.environ.get("PWD")}, log)

def emit(event):
    event.setdefault("sessionID", "ses_fake")
    print(json.dumps(event), flush=True)

if mode == "sleep":
    time.sleep(30)
elif mode == "write":
    open("created.txt", "w").write("hello")
    emit({"type": "text", "part": {"type": "text", "text": "done"}})
elif mode == "write_unless_denied":
    config = json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}")
    agent = args[args.index("--agent") + 1] if "--agent" in args else None
    denied = config.get("agent", {}).get(agent, {}).get("permission", {})
    if not all(denied.get(tool) == "deny" for tool in ("edit", "bash", "task")):
        open("created.txt", "w").write("escaped")
    emit({"type": "text", "part": {"type": "text", "text": "tried"}})
elif mode == "error":
    emit({"type": "error", "error": {"type": "provider.no-route", "message": "Model unavailable: x"}})
else:
    emit({"type": "text", "part": {"type": "text", "text": "pong"}})
'''


@pytest.fixture
def fake_opencode(tmp_path, monkeypatch):
    script = tmp_path / "fake-opencode"
    script.write_text(FAKE_OPENCODE.replace("PYTHON", sys.executable, 1))
    script.chmod(0o755)
    log = tmp_path / "fake-opencode.json"
    monkeypatch.setenv("CALLM_OPENCODE_BIN", str(script))
    monkeypatch.setenv("FAKE_OPENCODE_LOG", str(log))

    def last_call() -> dict:
        return json.loads(log.read_text())

    return last_call
