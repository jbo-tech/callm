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


def test_journal_command_prints_the_project_journal_then_the_global_one(
    isolated, tmp_path, capsys
):
    from callm.cli import main

    write_yaml(tmp_path / "proj" / "callm.yaml", "journal: logs/runs.jsonl\n")
    assert main(["journal", "--project", str(tmp_path / "proj")]) == 0
    project_journal = str((tmp_path / "proj" / "logs" / "runs.jsonl").resolve())
    assert capsys.readouterr().out.splitlines() == [project_journal]

    assert main(["journal", "--project", str(tmp_path / "proj"), "--all"]) == 0
    global_journal = str(isolated / "state" / "runs.jsonl")
    assert capsys.readouterr().out.splitlines() == [project_journal, global_journal]


def test_journal_command_without_project_journal_prints_the_global_one_once(
    isolated, tmp_path, capsys
):
    from callm.cli import main

    assert main(["journal", "--project", str(tmp_path), "--all"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(isolated / "state" / "runs.jsonl")]
