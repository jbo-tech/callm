import pytest

from callm import CatalogError, load_catalog
from conftest import write_yaml

GLOBAL = """
models:
  reviewer:
    transport: openai_compat
    provider: deepseek
    model: deepseek-v4-pro
  coder:
    transport: opencode
    model: opencode-go/kimi-k2.7-code
"""


def test_unknown_top_level_key_in_global_is_rejected(global_catalog, tmp_path):
    global_catalog(GLOBAL + "modles: {}\n")
    with pytest.raises(CatalogError, match="modles"):
        load_catalog(tmp_path)


def test_unknown_entry_key_in_global_is_rejected(global_catalog, tmp_path):
    global_catalog(
        GLOBAL.replace(
            "model: deepseek-v4-pro", "model: deepseek-v4-pro\n    max_token: 10"
        )
    )
    with pytest.raises(CatalogError, match="max_token"):
        load_catalog(tmp_path)


def test_unknown_key_in_project_is_rejected(global_catalog, tmp_path):
    global_catalog(GLOBAL)
    write_yaml(tmp_path / "proj" / "callm.yaml", "journl: runs.jsonl\n")
    with pytest.raises(CatalogError, match="journl"):
        load_catalog(tmp_path / "proj")


def test_journal_is_a_project_setting_only(global_catalog, tmp_path):
    global_catalog(GLOBAL + "journal: runs.jsonl\n")
    with pytest.raises(CatalogError, match="journal"):
        load_catalog(tmp_path)


def test_project_entry_replaces_global_entry_and_keeps_others(global_catalog, tmp_path):
    global_catalog(GLOBAL)
    write_yaml(
        tmp_path / "proj" / "callm.yaml",
        """
        models:
          reviewer:
            transport: openai_compat
            provider: openai
            model: gpt-5.4-mini
        """,
    )
    catalog = load_catalog(tmp_path / "proj" / "sub")  # found from a subdirectory
    reviewer = catalog.resolve("reviewer")
    assert (reviewer.provider, reviewer.model) == ("openai", "gpt-5.4-mini")
    assert reviewer.max_tokens == 4000  # replaced as a whole, not merged
    assert catalog.resolve("coder").model == "opencode-go/kimi-k2.7-code"
    assert catalog.project_dir == (tmp_path / "proj").resolve()


def test_unknown_provider_is_rejected_after_merge(global_catalog, tmp_path):
    global_catalog(GLOBAL.replace("provider: deepseek", "provider: nowhere"))
    with pytest.raises(CatalogError, match="nowhere"):
        load_catalog(tmp_path)


def test_plain_http_is_refused_outside_localhost(global_catalog, tmp_path):
    global_catalog("providers:\n  gw:\n    base_url: http://example.com/v1\n")
    with pytest.raises(CatalogError, match="https"):
        load_catalog(tmp_path)


def test_unknown_name_lists_known_names(global_catalog, tmp_path):
    global_catalog(GLOBAL)
    with pytest.raises(CatalogError, match="coder, reviewer"):
        load_catalog(tmp_path).resolve("nope")


def test_duplicate_keys_are_rejected(global_catalog, tmp_path):
    global_catalog(GLOBAL + "  reviewer:\n    transport: opencode\n    model: other\n")
    with pytest.raises(CatalogError, match="duplicate key 'reviewer'"):
        load_catalog(tmp_path)
