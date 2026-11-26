"""callm: call a model by a logical name, through an HTTP API or an agent CLI."""

from callm.catalog import Catalog, CatalogError, load_catalog
from callm.core import run
from callm.result import Result, ToolCall, Usage

__all__ = [
    "Catalog",
    "CatalogError",
    "Result",
    "ToolCall",
    "Usage",
    "load_catalog",
    "run",
]
