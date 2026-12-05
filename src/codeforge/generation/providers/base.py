from abc import ABC, abstractmethod
from typing import Any, TypeVar
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    """Abstract interface for provider-independent structured LLM generation."""

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        stage: str,
        metadata: dict[str, Any] | None = None,
    ) -> T:
        """
        Generates a validated Pydantic model from a structured prompt.
        
        Args:
            prompt: Text prompt with explicit schema instructions.
            schema: Target Pydantic model class.
            stage: Pipeline stage identifier (e.g., 'task_synthesis', 'patch_generation').
            metadata: Optional contextual metadata for tracking or logging.
            
        Returns:
            An instance of T validated against schema.
        """
        pass

    @abstractmethod
    def get_provider_info(self) -> dict[str, Any]:
        """Returns safe provider identity and configuration (never secrets or keys)."""
        pass
