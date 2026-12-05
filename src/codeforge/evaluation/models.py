"""
Pydantic contracts and data models for CodeForge Evaluation Subsystem.
Strictly defines evaluation statuses, public task packages, agent results,
attempt records, aggregated benchmark metrics, and evaluation manifests.
"""

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


class EvaluationStatus(str, Enum):
    """
    Status of an evaluation attempt or task.
    Distinguishes agent code failures from infrastructure / sandbox blocks.
    """
    PASSED = "passed"
    FAILED_TESTS = "failed_tests"
    INVALID_PATCH = "invalid_patch"
    AGENT_ERROR = "agent_error"
    AGENT_TIMEOUT = "agent_timeout"
    SANDBOX_ERROR = "sandbox_error"
    TASK_INVALID = "task_invalid"
    BLOCKED = "blocked"
    UNSAFE_LOCAL = "unsafe_local"


class AgentType(str, Enum):
    """Supported agent adapter types."""
    MOCK = "mock"
    COMMAND = "command"
    API = "api"
    CUSTOM = "custom"


class CandidateTaskPackage(BaseModel):
    """
    Public, sanitized task package presented to the candidate coding agent.
    STRICT SECURITY BOUNDARY: Never contains reference patches, hidden feature tests,
    hidden regression tests, internal answer keys, or private evaluator tokens.
    """
    task_id: str
    problem_statement: str
    requirements: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    difficulty: str = "medium"
    runtime: str = "python:3.11-slim"
    repo_commit_sha: str
    build_instructions: str | None = None
    files_available: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentInvocationConfig(BaseModel):
    """Configuration passed to an agent adapter for an attempt."""
    agent_id: str
    agent_version: str = "1.0.0"
    timeout_seconds: int = 300
    command: list[str] | None = None
    extra_env: dict[str, str] = Field(default_factory=dict)
    model_identifier: str | None = None
    sampling_params: dict[str, Any] = Field(default_factory=dict)
    is_mock: bool = False
    mock_scenario: str | None = None  # correct, incorrect, timeout, error, malformed_patch


class AgentExecutionResult(BaseModel):
    """Output captured from agent invocation."""
    agent_id: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float
    timed_out: bool = False
    error_message: str | None = None
    patch_diff: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AttemptRecord(BaseModel):
    """Record of a single agent attempt on a task."""
    attempt_id: str
    task_id: str
    attempt_number: int
    status: EvaluationStatus
    agent_id: str
    agent_version: str
    duration_seconds: float
    agent_duration_seconds: float
    validation_duration_seconds: float
    candidate_patch_diff: str | None = None
    candidate_patch_sha256: str | None = None
    changed_files: list[str] = Field(default_factory=list)
    test_summary: dict[str, Any] = Field(default_factory=dict)
    exit_code: int | None = None
    diagnostics: str | None = None
    sandbox_provenance: str = "local_worktree"
    is_mock: bool = False
    evaluated_at: str


class TaskEvaluationSummary(BaseModel):
    """Summary of all evaluation attempts for a specific task."""
    task_id: str
    attempts_count: int
    passed_count: int
    is_passed: bool
    status: EvaluationStatus
    attempts: list[AttemptRecord] = Field(default_factory=list)


class EvaluationMetrics(BaseModel):
    """
    Transparent, mathematically verifiable benchmark metrics.
    All metrics are directly traceable to underlying AttemptRecords.
    """
    total_tasks: int
    evaluated_tasks: int
    passed_tasks: int
    task_success_rate: float
    pass_at_1: float
    pass_at_k: dict[str, float] = Field(default_factory=dict)
    agent_error_rate: float
    timeout_rate: float
    invalid_patch_rate: float
    infrastructure_failure_rate: float = 0.0
    mean_agent_duration_seconds: float
    mean_validation_duration_seconds: float
    mean_total_duration_seconds: float
    breakdowns: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EvaluationRunConfig(BaseModel):
    """User-supplied and runtime configuration for an evaluation run."""
    run_id: str
    dataset_path: str
    dataset_id: str
    dataset_version: str
    agent_id: str
    attempts_per_task: int = 1
    timeout_seconds: int = 300
    allow_local_exec: bool = False
    include_provisional: bool = False
    random_seed: int = 42
    task_id_filter: list[str] | None = None


class EvaluationManifest(BaseModel):
    """
    Cryptographic manifest sealing an evaluation run.
    Provides complete provenance, configuration hashing, and artifact verification.
    """
    schema_version: str = "1.0.0"
    run_id: str
    evaluated_at: str
    codeforge_version: str = "0.7.0"
    dataset_id: str
    dataset_version: str
    dataset_manifest_hash: str
    dataset_content_hash: str
    agent_id: str
    agent_version: str
    agent_config_hash: str
    is_mock: bool = False
    sandbox_image: str
    sandbox_digest: str | None = None
    sandbox_provenance: str = "local_worktree"
    config: EvaluationRunConfig
    metrics: EvaluationMetrics
    task_summaries: list[TaskEvaluationSummary] = Field(default_factory=list)
    artifact_hashes: dict[str, str] = Field(default_factory=dict)


class AgentMetadata(BaseModel):
    """Metadata describing an agent registered in the evaluation system."""
    agent_id: str
    agent_type: AgentType
    name: str
    description: str
    version: str
    is_mock: bool = False
    capabilities: list[str] = Field(default_factory=list)
    default_config: dict[str, Any] = Field(default_factory=dict)
