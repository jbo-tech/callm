"""The result envelope every transport returns."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["ok", "tool_use", "truncated", "timeout", "error"]
Billing = Literal["token", "subscription"]


class ToolCall(BaseModel):
    """A tool the model asked for. callm never executes it: the caller does."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    arguments: dict[str, Any]


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None


class Result(BaseModel):
    """What a call produced, whatever the transport.

    `tool_calls` is only filled by API transports, `files_changed` only by
    agent CLI transports. `cost` is None when it is unknown or when the model
    runs on a subscription (`billing="subscription"`): a zero would read as
    "free" and skew comparisons.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    transport: str
    model: str
    status: Status
    text: str = ""
    error: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # Raw assistant message, so a caller running a tool loop can append it
    # to its message history as-is.
    message: dict[str, Any] | None = None
    files_changed: list[str] | None = None
    usage: Usage = Field(default_factory=Usage)
    cost: float | None = None
    billing: Billing = "token"
    duration_s: float = 0.0
    session_id: str | None = None
