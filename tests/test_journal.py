import json

import pytest

from callm import run
from conftest import write_yaml

CATALOG = """
models:
  coder:
    transport: opencode
    model: opencode-go/kimi-k2.7-code
"""


@pytest.fixture(autouse=True)
def catalog(global_catalog, fake_opencode):
    global_catalog(CATALOG)


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_journal_goes_to_the_project_path_with_caller_fields(git_repo):
    write_yaml(git_repo / "callm.yaml", "journal: logs/runs.jsonl\n")
    run("coder", "hi", workdir=git_repo, log_fields={"job": "nightly", "score": 7})

    [line] = read_lines(git_repo / "logs" / "runs.jsonl")
    assert line["job"] == "nightly" and line["score"] == 7
    assert line["name"] == "coder" and line["status"] == "ok"
    assert line["project"] == str(git_repo.resolve())
    assert "text" not in line  # answers stay out of the journal


def test_without_journal_setting_lines_go_to_the_global_fallback(isolated, git_repo):
    run("coder", "hi", workdir=git_repo)
    [line] = read_lines(isolated / "state" / "runs.jsonl")
    assert line["project"] == str(git_repo.resolve())
    assert line["workdir"] == str(git_repo.resolve())


def test_a_caller_field_cannot_overwrite_a_measured_one(git_repo):
    with pytest.raises(ValueError, match="cost"):
        run("coder", "hi", workdir=git_repo, log_fields={"cost": 0})
