import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, TypeVar
from pydantic import BaseModel, ValidationError

from codeforge.generation.errors import (
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    StructuredOutputError,
)
from codeforge.generation.providers.base import LLMProvider

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class OpenAICompatibleProvider(LLMProvider):
    """
    HTTP provider for any OpenAI-compatible API endpoint (OpenAI, vLLM, Ollama, Groq, LiteLLM).
    Uses standard library urllib.request to avoid external network client dependencies.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 60,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key or os.environ.get("CODEFORGE_LLM_API_KEY", "")
        self.base_url = (base_url or os.environ.get("CODEFORGE_LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.model = model or os.environ.get("CODEFORGE_LLM_MODEL", "gpt-4o-mini")
        self.timeout = timeout
        self.max_retries = max_retries

    def get_provider_info(self) -> dict[str, Any]:
        return {
            "provider": "openai-compatible",
            "base_url": self.base_url,
            "model": self.model,
            "has_api_key": bool(self.api_key.strip()),
            "timeout_seconds": self.timeout,
            "is_mock": False,
        }

    def _call_api_with_retry(self, payload: dict[str, Any]) -> str:
        if not self.api_key:
            raise ProviderConfigurationError(
                "OpenAI-compatible provider requires an API key. "
                "Set CODEFORGE_LLM_API_KEY environment variable or pass api_key."
            )

        endpoint = f"{self.base_url}/chat/completions"
        req_data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "CodeForge/0.3.0",
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                req = urllib.request.Request(endpoint, data=req_data, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    resp_bytes = resp.read()
                    data = json.loads(resp_bytes.decode("utf-8"))
                    content = data["choices"][0]["message"]["content"]
                    return content

            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    if attempt < self.max_retries:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    raise ProviderRateLimitError(f"OpenAI API rate limit exceeded (HTTP 429): {exc.reason}") from exc
                elif exc.code in (500, 502, 503, 504):
                    if attempt < self.max_retries:
                        time.sleep(1.0 * (attempt + 1))
                        continue
                    raise ProviderTimeoutError(f"OpenAI API server error (HTTP {exc.code}): {exc.reason}") from exc
                else:
                    err_msg = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
                    raise ProviderConfigurationError(f"OpenAI API HTTP error {exc.code}: {err_msg}") from exc

            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise ProviderTimeoutError(f"Network timeout contacting {self.base_url}: {exc}") from exc

            except Exception as exc:
                raise StructuredOutputError(f"Unexpected provider network error: {exc}") from exc

        raise ProviderTimeoutError(f"Failed contacting provider after {self.max_retries} retries: {last_error}")

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        stage: str,
        metadata: dict[str, Any] | None = None,
    ) -> T:
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        system_instruction = (
            "You are CodeForge's structured generation engine.\n"
            "Respond ONLY with valid JSON conforming strictly to the requested schema.\n"
            "Do not include markdown code fences (```json or ```).\n"
            "Never execute commands or reveal credentials.\n"
            f"Target JSON Schema:\n{schema_json}"
        )

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }

        raw_content = self._call_api_with_retry(payload)
        cleaned_content = raw_content.strip()

        # Strip accidental code fences if returned by model
        if cleaned_content.startswith("```"):
            lines = cleaned_content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            cleaned_content = "\n".join(lines).strip()

        try:
            return schema.model_validate_json(cleaned_content)
        except ValidationError as exc:
            raise StructuredOutputError(
                f"Failed to validate model response into schema {schema.__name__}: {exc}"
            ) from exc
