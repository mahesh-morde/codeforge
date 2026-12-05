"""
Base Agent Protocol for CodeForge Evaluation Engine.
Defines abstract interface for coding agent adapters, ensuring provider neutrality.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from codeforge.evaluation.models import (
    AgentExecutionResult,
    AgentInvocationConfig,
    AgentMetadata,
    AgentType,
    CandidateTaskPackage,
)
from codeforge.evaluation.policy import EvaluationPolicy


class BaseAgentAdapter(ABC):
    """
    Abstract base class for coding agent adapters.
    Any external tool, LLM-based agent, or mock adapter implements this protocol.
    """

    @property
    @abstractmethod
    def agent_id(self) -> str:
        """Unique identifier of the agent adapter."""
        pass

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable name of the agent."""
        pass

    @property
    @abstractmethod
    def version(self) -> str:
        """Version of the agent adapter."""
        pass

    @property
    @abstractmethod
    def agent_type(self) -> AgentType:
        """Category of the agent adapter."""
        pass

    @property
    def is_mock(self) -> bool:
        """Whether this adapter is a mock/synthetic test adapter."""
        return False

    def get_metadata(self) -> AgentMetadata:
        """Returns standard metadata for agent registration and reporting."""
        return AgentMetadata(
            agent_id=self.agent_id,
            agent_type=self.agent_type,
            name=self.name,
            description=getattr(self, "description", ""),
            version=self.version,
            is_mock=self.is_mock,
            capabilities=getattr(self, "capabilities", []),
            default_config={},
        )

    @abstractmethod
    def execute(
        self,
        task: CandidateTaskPackage,
        workspace_dir: Path,
        config: AgentInvocationConfig,
        policy: EvaluationPolicy,
    ) -> AgentExecutionResult:
        """
        Executes the agent against a sanitized candidate workspace.

        Args:
            task: Public candidate task package (no secrets, no reference artifacts).
            workspace_dir: Disposable candidate workspace directory.
            config: Specific attempt configuration.
            policy: Security and timeout constraints.

        Returns:
            AgentExecutionResult containing stdout, stderr, patch_diff, and execution status.
        """
        pass
