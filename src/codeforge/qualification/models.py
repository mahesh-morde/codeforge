"""
Typed data models for benchmark task qualification, evaluation gates, and evidence tracking.
"""

from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class QualificationStatus(str, Enum):
    """
    Explicit qualification statuses.
    Tasks are never treated as qualified merely because generation succeeded.
    """
    QUALIFIED = "qualified"        # All mandatory gates passed with live sandbox evidence.
    PROVISIONAL = "provisional"    # Passed available checks, but required verification evidence is mock or host-only.
    REJECTED = "rejected"          # Failed one or more mandatory qualification gates.
    BLOCKED = "blocked"            # Evaluation blocked by missing package artifacts or unreachable backend.
    NOT_RUN = "not_run"            # Qualification has not been attempted.


class QualificationGateId(str, Enum):
    """Identifier for qualification gates Q1 through Q9."""
    Q1_PACKAGE_INTEGRITY = "Q1_PACKAGE_INTEGRITY"
    Q2_TASK_SPECIFICATION = "Q2_TASK_SPECIFICATION"
    Q3_REFERENCE_PATCH = "Q3_REFERENCE_PATCH"
    Q4_INDEPENDENT_FEATURE_TESTS = "Q4_INDEPENDENT_FEATURE_TESTS"
    Q5_BASELINE_VALIDATION = "Q5_BASELINE_VALIDATION"
    Q6_REFERENCE_VALIDATION = "Q6_REFERENCE_VALIDATION"
    Q7_SANDBOX_PROVENANCE = "Q7_SANDBOX_PROVENANCE"
    Q8_ARTIFACT_COMPLETENESS = "Q8_ARTIFACT_COMPLETENESS"
    Q9_PROVENANCE = "Q9_PROVENANCE"


class GateSeverity(str, Enum):
    MANDATORY = "mandatory"
    ADVISORY = "advisory"


class QualificationGateResult(BaseModel):
    """Outcome and evidence for an individual qualification gate."""
    gate_id: QualificationGateId
    name: str
    status: Literal["passed", "failed", "provisional", "blocked", "skipped"]
    severity: GateSeverity = GateSeverity.MANDATORY
    reason: str
    evidence_references: list[str] = Field(default_factory=list)
    execution_provenance: dict[str, Any] = Field(default_factory=dict)
    diagnostic_message: str | None = None
    timestamp: str | None = None


class QualificationEvidence(BaseModel):
    """Structured evidence extracted from task artifacts and validation records."""
    validation_report_present: bool = False
    validation_passed: bool = False
    backend: str | None = None
    sandbox_status: str | None = None
    is_mock_execution: bool = False
    image: str | None = None
    image_digest: str | None = None
    workspace_digest: str | None = None
    network_policy: str | None = None
    timeout_seconds: int | None = None
    memory_limit: str | None = None
    cpu_limit: float | None = None
    baseline_passed: bool = False
    feature_failed_on_baseline: bool = False
    reference_patch_applied: bool = False
    feature_passed_after_patch: bool = False
    regression_passed: bool = False


class QualificationPolicy(BaseModel):
    """Versioned qualification policy defining gate requirements and strictness."""
    policy_version: str = "1.0.0"
    required_gates: list[QualificationGateId] = Field(
        default_factory=lambda: [
            QualificationGateId.Q1_PACKAGE_INTEGRITY,
            QualificationGateId.Q2_TASK_SPECIFICATION,
            QualificationGateId.Q3_REFERENCE_PATCH,
            QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS,
            QualificationGateId.Q5_BASELINE_VALIDATION,
            QualificationGateId.Q6_REFERENCE_VALIDATION,
            QualificationGateId.Q7_SANDBOX_PROVENANCE,
            QualificationGateId.Q8_ARTIFACT_COMPLETENESS,
            QualificationGateId.Q9_PROVENANCE,
        ]
    )
    require_live_sandbox: bool = True
    allow_provisional_datasets: bool = False
    allow_development_override: bool = False


class BenchmarkQualification(BaseModel):
    """Complete qualification decision record for a single benchmark task package."""
    task_id: str
    package_path: str
    status: QualificationStatus
    qualification_policy_version: str = "1.0.0"
    evaluated_at: str
    gates: list[QualificationGateResult] = Field(default_factory=list)
    gate_summary: dict[str, str] = Field(default_factory=dict)
    evidence: QualificationEvidence = Field(default_factory=QualificationEvidence)
    failure_reasons: list[str] = Field(default_factory=list)
    advisories: list[str] = Field(default_factory=list)
    provisional_reasons: list[str] = Field(default_factory=list)
    artifact_hashes: dict[str, str] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)


class BatchQualificationReport(BaseModel):
    """Aggregated report for batch qualification processing across multiple packages."""
    batch_id: str
    input_directory: str
    evaluated_at: str
    policy_version: str
    total_discovered: int
    qualified_count: int
    provisional_count: int
    rejected_count: int
    blocked_count: int
    not_run_count: int
    processing_failures: int
    duration_seconds: float
    task_summaries: list[dict[str, Any]] = Field(default_factory=list)
    failure_details: list[dict[str, str]] = Field(default_factory=list)
