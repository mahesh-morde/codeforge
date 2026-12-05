"""Agent adapters for CodeForge Evaluation Engine."""

from codeforge.evaluation.adapters.mock_agent import MockAgent
from codeforge.evaluation.adapters.command_agent import GenericCommandAgent

__all__ = ["MockAgent", "GenericCommandAgent"]
