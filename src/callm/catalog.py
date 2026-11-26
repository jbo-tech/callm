"""Model catalog: a global file, overridden entry by entry by a project file.

Global:  $CALLM_CONFIG, else $XDG_CONFIG_HOME/callm/catalog.yaml
Project: the nearest `callm.yaml` from the project directory upwards.

Both files reject unknown keys, so a typo fails loudly instead of being
silently ignored. A project entry replaces the global entry of the same name
as a whole; entries are never merged field by field.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PROJECT_FILENAME = "callm.yaml"


class CatalogError(ValueError):
    """The catalog cannot be loaded or a name cannot be resolved."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_base_url(url: str) -> str:
    parsed = urlparse(url)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme == "https" or (parsed.scheme == "http" and local):
        return url.rstrip("/")
    raise ValueError(f"base_url must be https (or http on localhost): {url!r}")


class Provider(_Strict):
    base_url: str
    # None means the endpoint needs no key (local Ollama).
    api_key_env: str | None = None

    @field_validator("base_url")
    @classmethod
    def _url(cls, value: str) -> str:
        return _check_base_url(value)


BUILTIN_PROVIDERS: dict[str, Provider] = {
    "openai": Provider(
        base_url="https://api.openai.com/v1", api_key_env="OPENAI_API_KEY"
    ),
    "openrouter": Provider(
        base_url="https://openrouter.ai/api/v1", api_key_env="OPENROUTER_API_KEY"
    ),
    "mistral": Provider(
        base_url="https://api.mistral.ai/v1", api_key_env="MISTRAL_API_KEY"
    ),
    "deepseek": Provider(
        base_url="https://api.deepseek.com/v1", api_key_env="DEEPSEEK_API_KEY"
    ),
    "groq": Provider(
        base_url="https://api.groq.com/openai/v1", api_key_env="GROQ_API_KEY"
    ),
    "together": Provider(
        base_url="https://api.together.xyz/v1", api_key_env="TOGETHER_API_KEY"
    ),
    "xai": Provider(base_url="https://api.x.ai/v1", api_key_env="XAI_API_KEY"),
    "anthropic": Provider(
        base_url="https://api.anthropic.com/v1", api_key_env="ANTHROPIC_API_KEY"
    ),
    "google": Provider(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key_env="GOOGLE_API_KEY",
    ),
    "moonshot": Provider(
        base_url="https://api.moonshot.ai/v1", api_key_env="MOONSHOT_API_KEY"
    ),
    "zai": Provider(
        base_url="https://api.z.ai/api/coding/paas/v4", api_key_env="ZAI_API_KEY"
    ),
    "ollama": Provider(base_url="http://localhost:11434/v1", api_key_env=None),
}


class OpenAICompatEntry(_Strict):
    transport: Literal["openai_compat"]
    provider: str
    model: str
    max_tokens: int = 4000
    temperature: float | None = None
    timeout: int = 120
    billing: Literal["token", "subscription"] = "token"
    tags: list[str] = Field(default_factory=list)
    description: str = ""


class OpencodeEntry(_Strict):
    transport: Literal["opencode"]
    model: str
    timeout: int = 1200
    # opencode-go is a flat subscription: its reported cost is not a price.
    billing: Literal["token", "subscription"] = "subscription"
    tags: list[str] = Field(default_factory=list)
    description: str = ""


Entry = Annotated[OpenAICompatEntry | OpencodeEntry, Field(discriminator="transport")]


class _GlobalFile(_Strict):
    providers: dict[str, Provider] = Field(default_factory=dict)
    models: dict[str, Entry] = Field(default_factory=dict)


class _ProjectFile(_GlobalFile):
    # Relative paths are resolved against the project file's directory.
    journal: Path | None = None


class Catalog(_Strict):
    providers: dict[str, Provider]
    models: dict[str, Entry]
    journal: Path | None = None
    project_dir: Path

    def resolve(self, name: str) -> OpenAICompatEntry | OpencodeEntry:
        try:
            return self.models[name]
        except KeyError:
            known = ", ".join(sorted(self.models)) or "(none)"
            raise CatalogError(f"Unknown model name {name!r}. Known: {known}") from None

    def provider(self, name: str) -> Provider:
        try:
            return self.providers[name]
        except KeyError:
            raise CatalogError(f"Unknown provider {name!r}") from None


def global_config_path() -> Path:
    if env := os.environ.get("CALLM_CONFIG"):
        return Path(env).expanduser()
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "callm" / "catalog.yaml"


def find_project_file(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        candidate = directory / PROJECT_FILENAME
        if candidate.is_file():
            return candidate
    return None


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys instead of keeping the last one."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _read(path: Path, schema: type[_GlobalFile]) -> _GlobalFile:
    try:
        raw = yaml.load(path.read_text(), Loader=_StrictLoader) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise CatalogError(f"Cannot read {path}: {exc}") from exc
    try:
        return schema.model_validate(raw)
    except ValidationError as exc:
        raise CatalogError(f"Invalid {path}:\n{exc}") from exc


def load_catalog(project_dir: str | Path | None = None) -> Catalog:
    """Load the global catalog and apply the nearest project file over it."""
    start = Path(project_dir or Path.cwd()).resolve()
    providers = dict(BUILTIN_PROVIDERS)
    models: dict = {}
    journal = None

    global_path = global_config_path()
    if global_path.is_file():
        data = _read(global_path, _GlobalFile)
        providers.update(data.providers)
        models.update(data.models)

    project_path = find_project_file(start)
    if project_path is not None:
        data = _read(project_path, _ProjectFile)
        providers.update(data.providers)
        models.update(data.models)
        if data.journal is not None:
            journal = (project_path.parent / data.journal.expanduser()).resolve()

    # Cross-checks only possible once both files are merged.
    for name, entry in models.items():
        if isinstance(entry, OpenAICompatEntry) and entry.provider not in providers:
            raise CatalogError(
                f"Model {name!r} uses unknown provider {entry.provider!r}"
            )

    return Catalog(
        providers=providers,
        models=models,
        journal=journal,
        project_dir=project_path.parent if project_path else start,
    )
