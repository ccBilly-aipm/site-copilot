"""Abstract AgentBridge contract (Layer 3)."""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass
from typing import Any, AsyncIterator

from ..models import AgentEvent, ModelSettings, PageContext, Principal, RouteDecision
from ..security import BridgePausedError
from ..tool_bridge import ToolBridge


@dataclass
class BridgeTurnRequest:
    conversation_id: str
    turn_id: str
    principal: Principal
    message: str
    history: list[dict[str, Any]]
    page: PageContext | None
    decision: RouteDecision
    system_prompt: str
    settings: ModelSettings
    tool_bridge: ToolBridge
    stop_event: asyncio.Event
    loopback_base_url: str = ""


class AgentBridge(ABC):
    """Pluggable agent execution backend (Mock, OpenAI-compatible, Pi RPC, etc.)."""

    name: str = "bridge"

    def __init__(self) -> None:
        self._paused = False

    @property
    def is_paused(self) -> bool:
        return self._paused

    def pause(self, paused: bool = True) -> None:
        self._paused = bool(paused)

    def ensure_active(self) -> None:
        if self._paused:
            raise BridgePausedError("Bridge is paused")

    @abstractmethod
    async def catalog(self) -> dict[str, Any]:
        """Return available public models and default settings (never includes credentials)."""
        ...

    @abstractmethod
    def stream(self, req: BridgeTurnRequest) -> AsyncIterator[AgentEvent]:
        """Stream unified AgentEvent items for a single user turn."""
        ...

    @abstractmethod
    async def abort(self, conversation_id: str, turn_id: str) -> None:
        """Signal an in-flight turn to stop as soon as possible."""
        ...

    @abstractmethod
    async def predict(
        self,
        *,
        history: list[dict[str, Any]],
        page: PageContext | None,
        draft: str,
        settings: ModelSettings,
    ) -> list[str]:
        """Return up to 3 suggested follow-up prompts."""
        ...
