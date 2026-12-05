"""
Exceptions for CodeForge Evaluation Engine.
Provides clean, typed exception hierarchy distinguishing agent failures,
infrastructure failures, task ineligibility, and tampering.
"""


class EvaluationError(Exception):
    """Base exception for all evaluation-related errors."""


class AgentRegistrationError(EvaluationError):
    """Raised when an agent adapter is missing, misconfigured, or unregistered."""


class AgentExecutionError(EvaluationError):
    """Raised when an external or mock agent fails during execution."""


class AgentTimeoutError(EvaluationError):
    """Raised when an agent exceeds its allotted execution timeout."""


class InvalidPatchError(EvaluationError):
    """Raised when a candidate patch is syntactically invalid, unsafe, or empty."""


class WorkspaceIsolationError(EvaluationError):
    """Raised when workspace preparation, git checkout, or symlink audit fails."""


class SandboxExecutionError(EvaluationError):
    """Raised when Docker container sandbox execution fails or is blocked."""


class TaskIneligibleError(EvaluationError):
    """Raised when a task fails qualification, quality check, or evidence check."""


class EvaluationTamperError(EvaluationError):
    """Raised when evaluation manifest, checksum, or result artifacts fail verification."""
