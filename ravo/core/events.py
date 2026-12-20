"""Typed internal lifecycle event schema for Ravo."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class AppEvent(BaseModel):
    """Structured event payload for assistant state, tool, and reminder notifications."""

    kind: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
