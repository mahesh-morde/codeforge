from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

class CheckKind(str, Enum):
    BASELINE = "baseline"
    FEATURE = "feature"
    REGRESSION = "regression"

class ExecutionStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    ERROR = "error"

class ValidationPhase(str, Enum):
    PRE_PATCH = "pre_patch"
    POST_PATCH = "post_patch"

class CommandSpec(BaseModel):
    name: str
    kind: CheckKind
    argv: list[str] = Field(min_length=1)
    timeout_seconds: int = Field(default=180, ge=1, le=1800)
    expected_exit_code: int = 0

class TaskSpec(BaseModel):
    task_id: str
    title: str
    difficulty: Literal["easy", "medium", "hard", "expert"]
    starting_revision: str
    problem_statement: str
    requirements: list[str] = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    variation_dimensions: dict[str, str] = Field(default_factory=dict)

class TaskPackage(BaseModel):
    schema_version: Literal["1.0", "1.1"] = "1.0"
    task: TaskSpec
    reference_patch: str | None = None
    tests_path: str | None = None
    commands: list[CommandSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_feature_check(self):
        if self.commands and CheckKind.FEATURE not in {c.kind for c in self.commands}:
            raise ValueError("A package with commands must include a feature check")
        return self

class CommandResult(BaseModel):
    name: str
    kind: CheckKind
    phase: ValidationPhase = ValidationPhase.PRE_PATCH
    argv: list[str]
    exit_code: int | None = None
    expected_exit_code: int = 0
    expected_outcome: Literal["pass", "fail"] = "pass"
    actual_outcome: Literal["pass", "fail", "error", "timed_out"] = "pass"
    status: ExecutionStatus = ExecutionStatus.PASSED
    passed: bool = True  # Backward compatibility: exit_code == expected_exit_code
    gate_passed: bool = True  # Whether actual_outcome matches expected_outcome
    duration_seconds: float = 0.0
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    error_message: str | None = None

class PatchResult(BaseModel):
    applied: bool
    patch_path: str | None = None
    message: str = ""
    duration_seconds: float = 0.0

class ValidationReport(BaseModel):
    schema_version: Literal["1.0", "1.1"] = "1.0"
    task_id: str
    repository_revision: str
    package_sha256: str
    overall_passed: bool
    backend: str = "local"
    patch_result: PatchResult | None = None
    baseline_worktree: str | None = None
    reference_worktree: str | None = None
    results: list[CommandResult] = Field(default_factory=list)
    gate_summary: dict[str, bool] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    failure_reasons: list[str] = Field(default_factory=list)
    sandbox_metadata: dict[str, Any] = Field(default_factory=dict)
