"""
Pydantic contracts and data models for CodeForge Phase 6 Quality Intelligence.
Defines typed models for task quality scoring, AST mutation testing, duplicate detection,
dataset diversity metrics, reproducibility audits, and benchmark readiness.
"""

from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


# =============================================================================
# ENUMS
# =============================================================================

class QualityDimension(str, Enum):
    TASK_CLARITY = "task_clarity"
    SCOPE_FEASIBILITY = "scope_feasibility"
    TEST_EFFECTIVENESS = "test_effectiveness"
    REPOSITORY_RELEVANCE = "repository_relevance"
    DIFFICULTY_CALIBRATION = "difficulty_calibration"
    TASK_UNIQUENESS = "task_uniqueness"


class BenchmarkReadinessStatus(str, Enum):
    READY = "ready"
    READY_WITH_WARNINGS = "ready_with_warnings"
    NEEDS_REVIEW = "needs_review"
    NOT_RECOMMENDED = "not_recommended"
    BLOCKED = "blocked"


class MutationOperatorType(str, Enum):
    COMPARISON = "comparison"
    BOOLEAN_OPERATOR = "boolean_operator"
    CONSTANT = "constant"
    RETURN_VALUE = "return_value"
    BOUNDARY = "boundary"


class MutationOutcome(str, Enum):
    KILLED = "killed"
    SURVIVED = "survived"
    INVALID = "invalid"
    TIMEOUT = "timeout"
    RESOURCE_LIMIT = "resource_limit"
    ERROR = "error"
    NOT_RUN = "not_run"


class DuplicateClassification(str, Enum):
    EXACT_DUPLICATE = "exact_duplicate"
    NEAR_DUPLICATE = "near_duplicate"
    RELATED_TASK = "related_task"
    SHARED_REPOSITORY = "shared_repository"
    SHARED_PATCH_PATTERN = "shared_patch_pattern"
    SHARED_TEST_PATTERN = "shared_test_pattern"


class ReproducibilityStatus(str, Enum):
    REPRODUCIBLE = "reproducible"
    REPRODUCIBLE_WITH_WARNINGS = "reproducible_with_warnings"
    NON_REPRODUCIBLE = "non_reproducible"
    INCOMPLETE = "incomplete"
    NOT_RUN = "not_run"


class SelectionRecommendation(str, Enum):
    RECOMMENDED = "recommended"
    RECOMMENDED_WITH_REVIEW = "recommended_with_review"
    DUPLICATE_CANDIDATE = "duplicate_candidate"
    LOW_QUALITY = "low_quality"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NOT_RECOMMENDED = "not_recommended"


# =============================================================================
# TASK QUALITY SCORING MODELS
# =============================================================================

class QualityFinding(BaseModel):
    dimension: QualityDimension
    severity: str = Field(description="'positive', 'warning', 'negative', or 'info'")
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class DimensionScore(BaseModel):
    dimension: QualityDimension
    score: float
    max_score: float
    normalized_score: float = Field(ge=0.0, le=1.0)
    positive_findings: list[str] = Field(default_factory=list)
    negative_findings: list[str] = Field(default_factory=list)
    explanation: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    missing_evidence: list[str] = Field(default_factory=list)


# =============================================================================
# MUTATION TESTING MODELS
# =============================================================================

class MutationRecord(BaseModel):
    mutant_id: str
    operator: MutationOperatorType
    target_file: str
    line_number: int
    original_snippet: str
    mutated_snippet: str
    diff: str
    mutant_hash: str
    outcome: MutationOutcome = MutationOutcome.NOT_RUN
    test_output: str = ""
    execution_time_seconds: float = 0.0
    diagnostic: str | None = None


class MutationSummary(BaseModel):
    total_generated: int = 0
    valid_mutants: int = 0
    killed_mutants: int = 0
    survived_mutants: int = 0
    invalid_mutants: int = 0
    timeout_mutants: int = 0
    resource_limit_mutants: int = 0
    error_mutants: int = 0
    not_run_mutants: int = 0
    mutation_score: float | None = None
    effective_mutation_score: float | None = None
    runtime: str = "python"
    runtime_supported: bool = True
    operator_breakdown: dict[str, dict[str, int]] = Field(default_factory=dict)
    records: list[MutationRecord] = Field(default_factory=list)


# =============================================================================
# QUALITY ASSESSMENT REPORT
# =============================================================================

class QualityAssessment(BaseModel):
    schema_version: str = "1.0.0"
    policy_version: str = "1.0.0"
    task_id: str
    package_path: str
    evaluated_at: str
    overall_score: float = Field(ge=0.0, le=100.0)
    quality_band: str
    readiness_status: BenchmarkReadinessStatus
    dimensions: dict[str, DimensionScore]
    findings: list[QualityFinding] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    mutation_summary: MutationSummary | None = None
    uniqueness_summary: dict[str, Any] | None = None
    execution_provenance: dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# DUPLICATE DETECTION MODELS
# =============================================================================

class DuplicateFinding(BaseModel):
    task_id_1: str
    task_id_2: str
    classification: DuplicateClassification
    overall_similarity: float = Field(ge=0.0, le=1.0)
    spec_similarity: float = Field(ge=0.0, le=1.0)
    patch_similarity: float = Field(ge=0.0, le=1.0)
    test_similarity: float = Field(ge=0.0, le=1.0)
    symbol_overlap: list[str] = Field(default_factory=list)
    detection_method: str
    threshold_applied: float
    evidence: dict[str, Any] = Field(default_factory=dict)
    recommended_action: str


class DuplicateReport(BaseModel):
    schema_version: str = "1.0.0"
    policy_version: str = "1.0.0"
    evaluated_at: str
    total_tasks_analyzed: int = 0
    exact_duplicates_count: int = 0
    near_duplicates_count: int = 0
    findings: list[DuplicateFinding] = Field(default_factory=list)
    clusters: list[list[str]] = Field(default_factory=list)


# =============================================================================
# DATASET DIVERSITY MODELS
# =============================================================================

class DiversityDimension(BaseModel):
    dimension_name: str
    total_items: int
    unique_categories: int
    counts: dict[str, int]
    percentages: dict[str, float]
    dominant_category: str | None = None
    dominant_share: float = 0.0
    concentration_hhi: float = 0.0  # Normalized 0.0 - 1.0
    normalized_entropy: float = 0.0  # Normalized 0.0 - 1.0 (Shannon entropy / log(N))
    warnings: list[str] = Field(default_factory=list)


class DiversityReport(BaseModel):
    schema_version: str = "1.0.0"
    dataset_id: str
    dataset_path: str
    evaluated_at: str
    total_tasks: int
    dimensions: dict[str, DiversityDimension]
    findings: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


# =============================================================================
# REPRODUCIBILITY AUDIT MODELS
# =============================================================================

class ReproducibilityReport(BaseModel):
    schema_version: str = "1.0.0"
    target_id: str
    target_type: str = "dataset"  # "task" or "dataset"
    status: ReproducibilityStatus
    evaluated_at: str
    checks: list[dict[str, Any]] = Field(default_factory=list)
    hash_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


# =============================================================================
# DATASET QUALITY & SELECTION MODELS
# =============================================================================

class TaskSelectionRecord(BaseModel):
    task_id: str
    recommendation: SelectionRecommendation
    qualification_status: str
    quality_score: float | None = None
    quality_band: str | None = None
    mutation_score: float | None = None
    is_duplicate: bool = False
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DatasetQualityReport(BaseModel):
    schema_version: str = "1.0.0"
    policy_version: str = "1.0.0"
    dataset_id: str
    dataset_path: str
    evaluated_at: str
    total_tasks: int
    qualified_count: int
    provisional_count: int
    quality_score_mean: float
    quality_score_median: float
    quality_band_distribution: dict[str, int]
    mutation_score_mean: float | None = None
    mutation_tested_count: int = 0
    duplicate_count: int = 0
    diversity_summary: dict[str, Any] = Field(default_factory=dict)
    benchmark_readiness_status: BenchmarkReadinessStatus
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    recommendations: list[TaskSelectionRecord] = Field(default_factory=list)
