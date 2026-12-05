"""
Agent Registry for CodeForge Evaluation Subsystem.
Manages discoverable, registered coding agent adapters.
"""

from codeforge.evaluation.agent_protocol import BaseAgentAdapter
from codeforge.evaluation.adapters.mock_agent import MockAgent
from codeforge.evaluation.adapters.command_agent import GenericCommandAgent
from codeforge.evaluation.exceptions import AgentRegistrationError
from codeforge.evaluation.models import AgentMetadata


class AgentRegistry:
    """Registry maintaining active agent adapters."""

    def __init__(self, register_defaults: bool = True):
        self._adapters: dict[str, BaseAgentAdapter] = {}
        if register_defaults:
            self.register(MockAgent())
            self.register(GenericCommandAgent())

    def register(self, adapter: BaseAgentAdapter) -> None:
        """Registers a new or custom agent adapter."""
        if not adapter.agent_id:
            raise AgentRegistrationError("Agent adapter must have a non-empty agent_id.")
        self._adapters[adapter.agent_id] = adapter

    def get(self, agent_id: str) -> BaseAgentAdapter:
        """Retrieves an agent adapter by ID or raises AgentRegistrationError."""
        if agent_id not in self._adapters:
            registered = ", ".join(self._adapters.keys()) or "none"
            raise AgentRegistrationError(
                f"Agent adapter '{agent_id}' is not registered. Available agents: {registered}."
            )
        return self._adapters[agent_id]

    def list_agents(self) -> list[AgentMetadata]:
        """Returns metadata for all registered adapters sorted by agent_id."""
        return [
            adapter.get_metadata()
            for adapter in sorted(self._adapters.values(), key=lambda a: a.agent_id)
        ]

    def has(self, agent_id: str) -> bool:
        """Checks if an agent_id is registered."""
        return agent_id in self._adapters


# Global default registry instance
default_registry = AgentRegistry()
