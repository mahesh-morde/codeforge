import logging
import os
import re
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Literal

from codeforge.models import (
    CheckKind,
    CommandResult,
    CommandSpec,
    ExecutionStatus,
    ValidationPhase,
)

logger = logging.getLogger(__name__)

# Patterns matching sensitive environment variables that must never leak to executed commands
SENSITIVE_ENV_PATTERNS = re.compile(
    r"(KEY|TOKEN|SECRET|AUTH|PASSWORD|CREDENTIAL|PRIVATE|API_KEY|"
    r"AWS_|AZURE_|GOOGLE_|GITHUB_|GITLAB_|NPM_|PYPI_|OPENAI_|ANTHROPIC_|GEMINI_)",
    re.IGNORECASE,
)

# Safe environment variables allowed in the execution environment
SAFE_ENV_WHITELIST = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SHELL",
    "TERM",
    "VIRTUAL_ENV",
}

MAX_OUTPUT_CHARS = 24000


class ExecutionError(Exception):
    """Base exception for execution failures."""
    pass


class SecurityError(ExecutionError):
    """Raised when execution violates security boundaries or lacks authorization."""
    pass


class ExecutionBackend(ABC):
    """Abstract execution backend interface for running validation commands."""

    @abstractmethod
    def execute(
        self,
        command: CommandSpec,
        cwd: Path,
        phase: ValidationPhase = ValidationPhase.PRE_PATCH,
        expected_outcome: Literal["pass", "fail"] = "pass",
    ) -> CommandResult:
        """Executes a command within the specified working directory."""
        pass


class LocalExecutionBackend(ExecutionBackend):
    """
    Local process execution backend.
    
    SECURITY NOTE:
    Local execution is NOT a security sandbox. It executes commands on the host system.
    Therefore, local execution requires explicit opt-in (allow_local_exec=True)
    and scrubs sensitive environment variables (API keys, tokens, cloud credentials).
    """

    def __init__(
        self,
        allow_local_exec: bool = False,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.allow_local_exec = allow_local_exec
        self.extra_env = extra_env or {}

    def _build_clean_environment(self) -> dict[str, str]:
        """Constructs a scrubbed environment stripped of host secrets and credentials."""
        clean_env: dict[str, str] = {}

        # Whitelist safe standard environment variables
        for key, value in os.environ.items():
            if key in SAFE_ENV_WHITELIST and not SENSITIVE_ENV_PATTERNS.search(key):
                clean_env[key] = value

        # Always enforce Python bytecode / buffering isolation
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        clean_env["PYTHONUNBUFFERED"] = "1"

        # Apply any explicit extra environment variables (if safe)
        for key, value in self.extra_env.items():
            if not SENSITIVE_ENV_PATTERNS.search(key):
                clean_env[key] = value
            else:
                logger.warning(f"Blocked attempt to set sensitive environment variable: {key}")

        return clean_env

    def execute(
        self,
        command: CommandSpec,
        cwd: Path,
        phase: ValidationPhase = ValidationPhase.PRE_PATCH,
        expected_outcome: Literal["pass", "fail"] = "pass",
    ) -> CommandResult:
        if not self.allow_local_exec:
            raise SecurityError(
                "Local command execution is disabled by default for safety. "
                "Git worktrees are not security sandboxes. "
                "Provide --allow-local-exec to explicitly authorize running commands "
                "from this trusted repository on your host machine."
            )

        clean_env = self._build_clean_environment()
        # Prioritize target worktree sources ahead of host site-packages
        src_dir = cwd / "src"
        py_entries = [str(src_dir), str(cwd)] if src_dir.is_dir() else [str(cwd)]
        existing_pp = clean_env.get("PYTHONPATH")
        if existing_pp:
            py_entries.append(existing_pp)
        clean_env["PYTHONPATH"] = os.pathsep.join(py_entries)
        started = time.monotonic()

        try:
            proc = subprocess.run(
                command.argv,
                cwd=str(cwd),
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=command.timeout_seconds,
                check=False,
                shell=False,
            )
            elapsed = time.monotonic() - started
            stdout_captured = proc.stdout[-MAX_OUTPUT_CHARS:] if proc.stdout else ""
            stderr_captured = proc.stderr[-MAX_OUTPUT_CHARS:] if proc.stderr else ""

            actual_outcome: Literal["pass", "fail"] = (
                "pass" if proc.returncode == command.expected_exit_code else "fail"
            )
            gate_passed = (actual_outcome == expected_outcome)
            status = ExecutionStatus.PASSED if proc.returncode == command.expected_exit_code else ExecutionStatus.FAILED

            return CommandResult(
                name=command.name,
                kind=command.kind,
                phase=phase,
                argv=command.argv,
                exit_code=proc.returncode,
                expected_exit_code=command.expected_exit_code,
                expected_outcome=expected_outcome,
                actual_outcome=actual_outcome,
                status=status,
                passed=(proc.returncode == command.expected_exit_code),
                gate_passed=gate_passed,
                duration_seconds=round(elapsed, 3),
                stdout=stdout_captured,
                stderr=stderr_captured,
                timed_out=False,
                error_message=None if gate_passed else f"Expected {expected_outcome}, got exit code {proc.returncode}",
            )

        except subprocess.TimeoutExpired as exc:
            elapsed = time.monotonic() - started
            stdout_captured = str(exc.stdout or "")[-MAX_OUTPUT_CHARS:]
            stderr_captured = str(exc.stderr or "")[-MAX_OUTPUT_CHARS:]
            return CommandResult(
                name=command.name,
                kind=command.kind,
                phase=phase,
                argv=command.argv,
                exit_code=None,
                expected_exit_code=command.expected_exit_code,
                expected_outcome=expected_outcome,
                actual_outcome="timed_out",
                status=ExecutionStatus.TIMED_OUT,
                passed=False,
                gate_passed=False,
                duration_seconds=round(elapsed, 3),
                stdout=stdout_captured,
                stderr=stderr_captured,
                timed_out=True,
                error_message=f"Command timed out after {command.timeout_seconds}s",
            )

        except FileNotFoundError as exc:
            elapsed = time.monotonic() - started
            return CommandResult(
                name=command.name,
                kind=command.kind,
                phase=phase,
                argv=command.argv,
                exit_code=None,
                expected_exit_code=command.expected_exit_code,
                expected_outcome=expected_outcome,
                actual_outcome="error",
                status=ExecutionStatus.ERROR,
                passed=False,
                gate_passed=False,
                duration_seconds=round(elapsed, 3),
                stdout="",
                stderr=f"Executable not found: '{command.argv[0]}'. Verify PATH or binary availability.",
                timed_out=False,
                error_message=f"Executable not found: '{command.argv[0]}'",
            )

        except PermissionError as exc:
            elapsed = time.monotonic() - started
            return CommandResult(
                name=command.name,
                kind=command.kind,
                phase=phase,
                argv=command.argv,
                exit_code=None,
                expected_exit_code=command.expected_exit_code,
                expected_outcome=expected_outcome,
                actual_outcome="error",
                status=ExecutionStatus.ERROR,
                passed=False,
                gate_passed=False,
                duration_seconds=round(elapsed, 3),
                stdout="",
                stderr=f"Permission denied executing '{command.argv[0]}'.",
                timed_out=False,
                error_message=f"Permission denied: '{command.argv[0]}'",
            )

        except Exception as exc:
            elapsed = time.monotonic() - started
            return CommandResult(
                name=command.name,
                kind=command.kind,
                phase=phase,
                argv=command.argv,
                exit_code=None,
                expected_exit_code=command.expected_exit_code,
                expected_outcome=expected_outcome,
                actual_outcome="error",
                status=ExecutionStatus.ERROR,
                passed=False,
                gate_passed=False,
                duration_seconds=round(elapsed, 3),
                stdout="",
                stderr=str(exc),
                timed_out=False,
                error_message=f"Execution error: {exc}",
            )
