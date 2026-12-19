"""Typed tool definitions and registry for Ravo."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RiskLevel(StrEnum):
    """Risk classification for tool execution."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class StrictToolArgs(BaseModel):
    """Base schema for tool arguments that forbids unexpected fields."""

    model_config = ConfigDict(extra="forbid")


class EmptyToolArgs(StrictToolArgs):
    """Schema for tools that take no arguments."""


class ToolDefinition:
    """Declarative metadata and handler for a single registered tool."""

    def __init__(
        self,
        *,
        name: str,
        description: str,
        args_schema: type[BaseModel],
        handler: Callable[[BaseModel], dict[str, Any]],
        timeout_seconds: float = 5.0,
        risk_level: RiskLevel = RiskLevel.LOW,
        requires_confirmation: bool = False,
    ) -> None:
        if not name or not name.isidentifier():
            raise ValueError(f"Tool name must be a valid identifier; got {name!r}")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.name = name
        self.description = description
        self.args_schema = args_schema
        self.handler = handler
        self.timeout_seconds = timeout_seconds
        self.risk_level = risk_level
        self.requires_confirmation = requires_confirmation

    def to_ollama_tool(self) -> dict[str, Any]:
        """Convert this tool definition to Ollama's JSON-schema tool format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_schema.model_json_schema(),
            },
        }


class ToolResult(BaseModel):
    """Structured result returned by `ToolExecutor`."""

    tool_name: str
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    duration_s: float = 0.0
    cancelled: bool = False


class ToolRegistry:
    """Central registry of allowlisted, typed tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        """Register a tool definition, rejecting duplicate names."""
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        """Return a registered tool by name, or None if unknown."""
        return self._tools.get(name)

    def list_definitions(self) -> list[ToolDefinition]:
        """Return all registered tool definitions in registration order."""
        return list(self._tools.values())

    def to_ollama_tools(self) -> list[dict[str, Any]]:
        """Export all registered tools in Ollama's native tool-calling format."""
        return [tool.to_ollama_tool() for tool in self._tools.values()]
