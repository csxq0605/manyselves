"""Communication protocol between GUI and backend."""

from abc import ABC, abstractmethod
from typing import Awaitable, Callable

from .types import Message


class BackendAPI(ABC):
    """Abstract backend API for GUI to call."""

    @abstractmethod
    async def send_user_message(
        self,
        content: str,
        agent_type: str,
        message_id: str | None = None,
        source: str = "user",
    ) -> None:
        """Send a user message to an agent.

        Args:
            content: Message content.
            agent_type: Target agent type.
            message_id: Optional message ID for tracking.
            source: "user" for direct input, "main_agent" for coordination.
        """

    @abstractmethod
    async def send_file_context(
        self,
        file_context: dict,
        agent_type: str,
    ) -> None:
        """Send file context to an agent (added as system message, not visible to user).

        Args:
            file_context: Dict with keys: type ("selection" or "file"), file, start_line, end_line, content.
            agent_type: Target agent type.
        """

    @abstractmethod
    async def interrupt_current_message(self, agent_type: str) -> None:
        """Interrupt the currently processing message for an agent."""

    @abstractmethod
    async def restart_agents(self, reason: str) -> None:
        """Restart the agent system."""

    @abstractmethod
    async def switch_provider(self, provider: str) -> None:
        """Switch to a different provider."""

    @abstractmethod
    async def switch_model(self, model: str) -> None:
        """Switch to a different model."""

    @abstractmethod
    async def rollback_to_checkpoint(self, agent_type: str, checkpoint_id: str) -> dict:
        """Rollback an agent to a specific checkpoint.

        Returns:
            Dictionary with restored_files count and conversation_history.
        """

    @abstractmethod
    def set_agent_debug_mode(self, agent_type: str, enabled: bool) -> None:
        """Enable or disable debug mode for an agent."""

    @abstractmethod
    def subscribe_to_messages(
        self,
        callback: Callable[[Message], Awaitable[None]]
    ) -> None:
        """Subscribe to all backend messages."""


