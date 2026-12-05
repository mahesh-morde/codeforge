"""
Cohere OpenAI-Compatible LLM Provider for CodeForge.
Uses Cohere's OpenAI compatibility endpoint with zero external dependencies.
Reads credentials from COHERE_API_KEY or CODEFORGE_LLM_API_KEY environment variables.
"""

import os
from typing import Any

from codeforge.generation.errors import ProviderConfigurationError
from codeforge.generation.providers.openai_compatible import OpenAICompatibleProvider

COHERE_COMPAT_BASE_URL = "https://api.cohere.com/compatibility/v1"
DEFAULT_COHERE_MODEL = "command-a-03-2025"


class CohereProvider(OpenAICompatibleProvider):
    """
    Native Cohere provider backed by Cohere's OpenAI-compatible Chat Completions API.
    Supports structured JSON output via response_format={"type": "json_object"}.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 90,
        max_retries: int = 2,
    ) -> None:
        resolved_key = (
            api_key
            or os.environ.get("COHERE_API_KEY", "")
            or os.environ.get("CODEFORGE_LLM_API_KEY", "")
        )
        resolved_base = (
            base_url
            or os.environ.get("COHERE_BASE_URL")
            or COHERE_COMPAT_BASE_URL
        )
        resolved_model = (
            model
            or os.environ.get("COHERE_MODEL")
            or os.environ.get("CODEFORGE_LLM_MODEL")
            or DEFAULT_COHERE_MODEL
        )
        super().__init__(
            api_key=resolved_key,
            base_url=resolved_base,
            model=resolved_model,
            timeout=timeout,
            max_retries=max_retries,
        )

    def get_provider_info(self) -> dict[str, Any]:
        return {
            "provider": "cohere",
            "base_url": self.base_url,
            "model": self.model,
            "has_api_key": bool(self.api_key.strip()),
            "timeout_seconds": self.timeout,
            "is_mock": False,
        }

    def _call_api_with_retry(self, payload: dict[str, Any]) -> str:
        if not self.api_key:
            raise ProviderConfigurationError(
                "Cohere provider requires an API key. "
                "Set COHERE_API_KEY or CODEFORGE_LLM_API_KEY environment variable."
            )
        return super()._call_api_with_retry(payload)
