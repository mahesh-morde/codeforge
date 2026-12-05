"""
Unit tests for Quality Models and QualityPolicy.
Verifies model schemas, weight validations, policy thresholds, and readiness mappings.
"""

import json
from pathlib import Path
import pytest

from codeforge.quality.models import (
    BenchmarkReadinessStatus,
    DimensionScore,
    MutationOperatorType,
    MutationOutcome,
    MutationRecord,
    MutationSummary,
    QualityAssessment,
    QualityDimension,
    QualityFinding,
    SelectionRecommendation,
)
from codeforge.quality.policy import QualityPolicy


def test_default_quality_policy_weights_sum_to_100():
    """Default policy weights sum to 100.0."""
    policy = QualityPolicy()
    total = (
        policy.task_clarity_weight
        + policy.scope_feasibility_weight
        + policy.test_effectiveness_weight
        + policy.repository_relevance_weight
        + policy.difficulty_calibration_weight
        + policy.task_uniqueness_weight
    )
    assert abs(total - 100.0) < 1e-4
    assert policy.get_dimension_weight(QualityDimension.TASK_CLARITY) == 20.0
    assert policy.get_dimension_weight(QualityDimension.SCOPE_FEASIBILITY) == 15.0


def test_quality_policy_invalid_weights_raises_value_error():
    """Custom policy with weights not summing to 100.0 raises validation error."""
    with pytest.raises(ValueError, match="must sum to exactly 100.0"):
        QualityPolicy(task_clarity_weight=50.0)  # total will be 130


def test_quality_policy_band_mappings():
    """Policy maps numeric scores to appropriate quality bands."""
    policy = QualityPolicy()
    assert policy.get_quality_band(95.0) == "Excellent"
    assert policy.get_quality_band(90.0) == "Excellent"
    assert policy.get_quality_band(85.0) == "Strong"
    assert policy.get_quality_band(75.0) == "Acceptable"
    assert policy.get_quality_band(65.0) == "Weak"
    assert policy.get_quality_band(45.0) == "Poor"


def test_quality_policy_readiness_status_mappings():
    """Policy maps score and blockers to BenchmarkReadinessStatus."""
    policy = QualityPolicy()
    assert policy.get_readiness_status(92.0, has_blockers=False) == BenchmarkReadinessStatus.READY
    assert policy.get_readiness_status(85.0, has_blockers=False, has_warnings=True) == BenchmarkReadinessStatus.READY_WITH_WARNINGS
    assert policy.get_readiness_status(75.0, has_blockers=False) == BenchmarkReadinessStatus.NEEDS_REVIEW
    assert policy.get_readiness_status(50.0, has_blockers=False) == BenchmarkReadinessStatus.NOT_RECOMMENDED
    assert policy.get_readiness_status(95.0, has_blockers=True) == BenchmarkReadinessStatus.BLOCKED


def test_quality_policy_from_file(tmp_path: Path):
    """QualityPolicy can be serialized and loaded from JSON file."""
    policy_file = tmp_path / "custom_policy.json"
    custom = QualityPolicy(
        task_clarity_weight=25.0,
        scope_feasibility_weight=15.0,
        test_effectiveness_weight=20.0,
        repository_relevance_weight=15.0,
        difficulty_calibration_weight=15.0,
        task_uniqueness_weight=10.0,
        max_mutants_per_task=15,
    )
    policy_file.write_text(custom.model_dump_json(indent=2), encoding="utf-8")

    loaded = QualityPolicy.from_file(policy_file)
    assert loaded.task_clarity_weight == 25.0
    assert loaded.task_uniqueness_weight == 10.0
    assert loaded.max_mutants_per_task == 15


def test_dimension_score_and_finding_schemas():
    """DimensionScore and QualityFinding validate inputs and bounds."""
    dim = DimensionScore(
        dimension=QualityDimension.TASK_CLARITY,
        score=18.0,
        max_score=20.0,
        normalized_score=0.9,
        positive_findings=["Clear problem statement"],
        explanation="High clarity",
    )
    assert dim.normalized_score == 0.9

    finding = QualityFinding(
        dimension=QualityDimension.SCOPE_FEASIBILITY,
        severity="warning",
        message="Too many files modified",
        evidence={"files": 8},
    )
    assert finding.evidence["files"] == 8


def test_mutation_models_schema():
    """MutationRecord and MutationSummary serialize cleanly."""
    rec = MutationRecord(
        mutant_id="MUT-001-abc12345",
        operator=MutationOperatorType.COMPARISON,
        target_file="app.py",
        line_number=42,
        original_snippet="if a == b:",
        mutated_snippet="if a != b:",
        diff="--- a/app.py\n+++ b/app.py\n",
        mutant_hash="hash123",
        outcome=MutationOutcome.KILLED,
        test_output="AssertionError",
    )
    summary = MutationSummary(
        total_generated=1,
        valid_mutants=1,
        killed_mutants=1,
        survived_mutants=0,
        mutation_score=1.0,
        records=[rec],
    )
    assert summary.mutation_score == 1.0
    data = json.loads(summary.model_dump_json())
    assert data["killed_mutants"] == 1
