from typing import Any
from codeforge.generation.errors import ProviderConfigurationError
from codeforge.generation.providers.base import LLMProvider
from codeforge.generation.providers.cohere import CohereProvider
from codeforge.generation.providers.mock import MockProvider
from codeforge.generation.providers.openai_compatible import OpenAICompatibleProvider

__all__ = [
    "LLMProvider",
    "MockProvider",
    "OpenAICompatibleProvider",
    "CohereProvider",
    "get_provider",
]


def get_provider(provider_name: str = "mock", **kwargs: Any) -> LLMProvider:
    """Factory creating an LLM provider by name ('mock', 'cohere', or 'openai-compatible')."""
    normalized = provider_name.strip().lower()
    # Filter out None values so default keyword arguments in classes apply
    filtered_kwargs = {k: v for k, v in kwargs.items() if v is not None}

    if normalized in ("mock", "test", "deterministic"):
        return MockProvider(**filtered_kwargs)
    elif normalized == "cohere":
        return CohereProvider(**filtered_kwargs)
    elif normalized in ("openai", "openai-compatible", "vllm", "ollama"):
        return OpenAICompatibleProvider(**filtered_kwargs)
    else:
        raise ProviderConfigurationError(
            f"Unknown provider '{provider_name}'. Supported providers: 'mock', 'cohere', 'openai-compatible'."
        )
