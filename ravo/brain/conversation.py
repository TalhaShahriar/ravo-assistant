"""Bounded multi-turn conversation history for Ravo."""

from __future__ import annotations

from collections import deque

from ravo.core.interfaces import ChatMessage


class ConversationHistory:
    """Maintains a system prompt and a bounded sliding window of chat messages."""

    def __init__(
        self,
        system_prompt: str,
        *,
        max_turns: int = 10,
        max_chars: int = 12000,
    ) -> None:
        if max_turns < 1:
            raise ValueError("max_turns must be at least 1")
        if max_chars < 200:
            raise ValueError("max_chars must be at least 200")
        self.system_prompt = system_prompt
        self.max_turns = max_turns
        self.max_chars = max_chars
        self._messages: deque[ChatMessage] = deque()

    def add_user(self, content: str) -> None:
        """Append a user message and enforce context bounds."""
        self._messages.append(ChatMessage(role="user", content=content))
        self._trim()

    def add_assistant(self, content: str) -> None:
        """Append an assistant message and enforce context bounds."""
        self._messages.append(ChatMessage(role="assistant", content=content))
        self._trim()

    def clear(self) -> None:
        """Clear all conversation turns while preserving the system prompt."""
        self._messages.clear()

    @property
    def message_count(self) -> int:
        """Number of non-system messages currently retained."""
        return len(self._messages)

    def to_messages(self) -> list[ChatMessage]:
        """Return the full bounded message list starting with the system prompt."""
        return [ChatMessage(role="system", content=self.system_prompt), *self._messages]

    def _trim(self) -> None:
        max_messages = self.max_turns * 2
        while len(self._messages) > max_messages:
            self._messages.popleft()

        while len(self._messages) > 1 and self._total_chars() > self.max_chars:
            self._messages.popleft()

    def _total_chars(self) -> int:
        return len(self.system_prompt) + sum(len(m.content) for m in self._messages)
