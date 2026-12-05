"""
Versioned Quality Policy configuration for CodeForge Phase 6.
Configures dimension weights, thresholds, mutation budgets, and evaluation parameters.
"""

import json
from pathlib import Path
from pydantic import BaseModel, Field, model_validator

from codeforge.quality.models import BenchmarkReadinessStatus, QualityDimension


class QualityPolicy(BaseModel):
    """
    Configurable, versioned evaluation policy for benchmark quality intelligence.
    Enforces safe bounds and deterministic scoring.
    """

    policy_version: str = "1.0.0"

    # Dimension Weights (Must sum to 100.0)
    task_clarity_weight: float = Field(default=20.0, ge=0.0, le=100.0)
    scope_feasibility_weight: float = Field(default=15.0, ge=0.0, le=100.0)
    test_effectiveness_weight: float = Field(default=20.0, ge=0.0, le=100.0)
    repository_relevance_weight: float = Field(default=15.0, ge=0.0, le=100.0)
    difficulty_calibration_weight: float = Field(default=15.0, ge=0.0, le=100.0)
    task_uniqueness_weight: float = Field(default=15.0, ge=0.0, le=100.0)

    # Score Thresholds
    excellent_threshold: float = Field(default=90.0, ge=0.0, le=100.0)
    strong_threshold: float = Field(default=80.0, ge=0.0, le=100.0)
    acceptable_threshold: float = Field(default=70.0, ge=0.0, le=100.0)
    weak_threshold: float = Field(default=60.0, ge=0.0, le=100.0)

    # Mutation Budget & Parameters
    max_mutants_per_task: int = Field(default=20, ge=1, le=100)
    max_files_mutated: int = Field(default=3, ge=1, le=10)
    timeout_per_mutant_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    total_mutation_runtime_budget_seconds: float = Field(default=300.0, ge=10.0, le=1200.0)
    supported_mutation_runtimes: list[str] = Field(
        default_factory=lambda: ["python", "python:3.11-slim", "python-3.11", "python:3.11"]
    )

    # Duplicate & Similarity Thresholds
    exact_duplicate_threshold: float = Field(default=1.0, ge=0.0, le=1.0)
    near_duplicate_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    related_task_threshold: float = Field(default=0.65, ge=0.0, le=1.0)

    # Diversity Thresholds
    max_dominant_category_share: float = Field(default=0.70, ge=0.1, le=1.0)
    min_normalized_entropy_warning: float = Field(default=0.30, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_weights(self) -> "QualityPolicy":
        total = (
            self.task_clarity_weight
            + self.scope_feasibility_weight
            + self.test_effectiveness_weight
            + self.repository_relevance_weight
            + self.difficulty_calibration_weight
            + self.task_uniqueness_weight
        )
        if abs(total - 100.0) > 0.01:
            raise ValueError(f"Quality dimension weights must sum to exactly 100.0, got {total}")
        return self

    def get_dimension_weight(self, dim: QualityDimension) -> float:
        if dim == QualityDimension.TASK_CLARITY:
            return self.task_clarity_weight
        elif dim == QualityDimension.SCOPE_FEASIBILITY:
            return self.scope_feasibility_weight
        elif dim == QualityDimension.TEST_EFFECTIVENESS:
            return self.test_effectiveness_weight
        elif dim == QualityDimension.REPOSITORY_RELEVANCE:
            return self.repository_relevance_weight
        elif dim == QualityDimension.DIFFICULTY_CALIBRATION:
            return self.difficulty_calibration_weight
        elif dim == QualityDimension.TASK_UNIQUENESS:
            return self.task_uniqueness_weight
        return 0.0

    def get_quality_band(self, score: float) -> str:
        if score >= self.excellent_threshold:
            return "Excellent"
        elif score >= self.strong_threshold:
            return "Strong"
        elif score >= self.acceptable_threshold:
            return "Acceptable"
        elif score >= self.weak_threshold:
            return "Weak"
        return "Poor"

    def get_readiness_status(
        self,
        overall_score: float,
        has_blockers: bool = False,
        has_warnings: bool = False,
    ) -> BenchmarkReadinessStatus:
        if has_blockers:
            return BenchmarkReadinessStatus.BLOCKED
        if overall_score >= self.strong_threshold:
            return BenchmarkReadinessStatus.READY_WITH_WARNINGS if has_warnings else BenchmarkReadinessStatus.READY
        elif overall_score >= self.acceptable_threshold:
            return BenchmarkReadinessStatus.NEEDS_REVIEW
        return BenchmarkReadinessStatus.NOT_RECOMMENDED

    @classmethod
    def from_file(cls, path: Path | str) -> "QualityPolicy":
        p = Path(path).resolve()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls.model_validate(data)
