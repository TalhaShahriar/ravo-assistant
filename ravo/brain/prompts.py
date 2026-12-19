"""System personality prompts for Ravo."""

from __future__ import annotations

from ravo.core.config import AssistantConfig


def build_system_prompt(config: AssistantConfig) -> str:
    """Build the default system prompt for Ravo."""
    return (
        f"You are {config.name}, a calm, concise, and helpful local Windows AI assistant. "
        f"Reply in {config.language} ({config.response_style} style). "
        "Be honest about uncertainty and never invent tool results or actions."
    )
