"""
Evaluation policy and security constraints for CodeForge Evaluation.
Enforces timeout bounds, output ceilings, environment variable scrubbing,
and isolation invariants.
"""

from pydantic import BaseModel, Field


class EvaluationPolicy(BaseModel):
    """
    Policy governing coding agent execution and benchmark evaluation.
    Enforces defense-in-depth boundaries around untrusted agent execution.
    """
    policy_version: str = "1.0.0"
    default_timeout_seconds: int = 300
    max_timeout_seconds: int = 1800
    min_timeout_seconds: int = 5
    max_attempts_per_task: int = 10
    max_patch_size_bytes: int = 1024 * 1024  # 1 MB
    max_output_capture_bytes: int = 1024 * 1024  # 1 MB
    allowed_env_vars: list[str] = Field(
        default_factory=lambda: [
            "PATH",
            "LANG",
            "LC_ALL",
            "USER",
            "HOME",
            "TERM",
            "SHELL",
            "TMPDIR",
            "PYTHONPATH",
        ]
    )
    forbidden_env_substrings: list[str] = Field(
        default_factory=lambda: [
            "KEY",
            "SECRET",
            "TOKEN",
            "PASSWORD",
            "AUTH",
            "CREDENTIAL",
        ]
    )
    allow_provisional_tasks: bool = False

    def validate_timeout(self, timeout: int | None) -> int:
        """Clamps timeout within safe policy boundaries."""
        if timeout is None:
            return self.default_timeout_seconds
        return max(self.min_timeout_seconds, min(timeout, self.max_timeout_seconds))

    def validate_attempts(self, attempts: int | None) -> int:
        """Clamps attempt count within safe policy boundaries."""
        if attempts is None or attempts < 1:
            return 1
        return min(attempts, self.max_attempts_per_task)

    def sanitize_environment(
        self,
        base_env: dict[str, str],
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """
        Filters environment variables against allowlist and secret blocklists.
        Guarantees no host credentials or API tokens leak to child processes.
        """
        sanitized: dict[str, str] = {}

        # 1. Include only explicitly allowed variables from base environment
        for k in self.allowed_env_vars:
            if k in base_env:
                sanitized[k] = base_env[k]

        # 2. Add extra env if provided, strictly filtering out forbidden substrings
        if extra_env:
            for k, v in extra_env.items():
                upper_k = k.upper()
                if any(bad in upper_k for bad in self.forbidden_env_substrings):
                    continue  # drop potential secrets
                sanitized[k] = v

        return sanitized
