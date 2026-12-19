"""Explicit assistant lifecycle state machine for Ravo."""

from __future__ import annotations

from collections.abc import Callable
from threading import Lock

from ravo.core.interfaces import AssistantState

_ALLOWED_TRANSITIONS: dict[AssistantState, set[AssistantState]] = {
    AssistantState.IDLE: {
        AssistantState.LISTENING,
        AssistantState.THINKING,
        AssistantState.ERROR,
    },
    AssistantState.LISTENING: {
        AssistantState.TRANSCRIBING,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.TRANSCRIBING: {
        AssistantState.THINKING,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.THINKING: {
        AssistantState.EXECUTING,
        AssistantState.SPEAKING,
        AssistantState.FOLLOW_UP,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.EXECUTING: {
        AssistantState.THINKING,
        AssistantState.SPEAKING,
        AssistantState.FOLLOW_UP,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.SPEAKING: {
        AssistantState.FOLLOW_UP,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.FOLLOW_UP: {
        AssistantState.LISTENING,
        AssistantState.IDLE,
        AssistantState.ERROR,
    },
    AssistantState.ERROR: {
        AssistantState.IDLE,
    },
}


class InvalidStateTransitionError(RuntimeError):
    """Raised when an invalid assistant state transition is attempted."""


class StateMachine:
    """Thread-safe explicit state machine for Ravo's voice & text pipeline."""

    def __init__(
        self,
        initial: AssistantState = AssistantState.IDLE,
        *,
        on_change: Callable[[AssistantState, AssistantState], None] | None = None,
    ) -> None:
        self._state = initial
        self._lock = Lock()
        self._on_change = on_change

    @property
    def state(self) -> AssistantState:
        """Current assistant state."""
        with self._lock:
            return self._state

    def transition(self, target: AssistantState) -> AssistantState:
        """Transition to `target` if allowed, otherwise raise InvalidStateTransitionError."""
        with self._lock:
            if target == self._state:
                return self._state
            allowed = _ALLOWED_TRANSITIONS.get(self._state, set())
            if target not in allowed:
                raise InvalidStateTransitionError(
                    f"Cannot transition from {self._state.value} to {target.value}"
                )
            prev = self._state
            self._state = target

        if self._on_change is not None:
            self._on_change(prev, target)
        return target
