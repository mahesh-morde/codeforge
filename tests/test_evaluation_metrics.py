"""
Unit tests for Benchmark MetricsEngine and Pass@k mathematical formulation.
"""

import pytest

from codeforge.evaluation.metrics import MetricsEngine, compute_pass_at_k
from codeforge.evaluation.models import (
    AttemptRecord,
    EvaluationStatus,
    TaskEvaluationSummary,
)


def test_pass_at_k_exact_math():
    """Verifies mathematical correctness of unbiased Pass@k formula."""
    # 1. Edge cases
    assert compute_pass_at_k(1, 1, 1) == 1.0
    assert compute_pass_at_k(1, 0, 1) == 0.0

    # 2. n=5, c=2, k=1: 1 - (3/5) = 0.4
    assert compute_pass_at_k(5, 2, 1) == 0.4

    # 3. All correct: n=5, c=5, k=3 -> 1.0
    assert compute_pass_at_k(5, 5, 3) == 1.0

    # 4. Zero correct: n=5, c=0, k=2 -> 0.0
    assert compute_pass_at_k(5, 0, 2) == 0.0

    # 5. Invalid parameters
    with pytest.raises(ValueError):
        compute_pass_at_k(2, 1, 3)  # k > n
    with pytest.raises(ValueError):
        compute_pass_at_k(0, 0, 1)  # n < 1


def test_metrics_engine_aggregation():
    """MetricsEngine computes correct success rates, error rates, and duration decompositions."""
    now = "2026-11-29T00:00:00Z"

    # Task 1: 1 attempt, passed
    att1 = AttemptRecord(
        attempt_id="att-1",
        task_id="t1",
        attempt_number=1,
        status=EvaluationStatus.PASSED,
        agent_id="mock",
        agent_version="1.0.0",
        duration_seconds=10.0,
        agent_duration_seconds=4.0,
        validation_duration_seconds=6.0,
        evaluated_at=now,
    )
    s1 = TaskEvaluationSummary(
        task_id="t1",
        attempts_count=1,
        passed_count=1,
        is_passed=True,
        status=EvaluationStatus.PASSED,
        attempts=[att1],
    )

    # Task 2: 1 attempt, failed tests
    att2 = AttemptRecord(
        attempt_id="att-2",
        task_id="t2",
        attempt_number=1,
        status=EvaluationStatus.FAILED_TESTS,
        agent_id="mock",
        agent_version="1.0.0",
        duration_seconds=8.0,
        agent_duration_seconds=3.0,
        validation_duration_seconds=5.0,
        evaluated_at=now,
    )
    s2 = TaskEvaluationSummary(
        task_id="t2",
        attempts_count=1,
        passed_count=0,
        is_passed=False,
        status=EvaluationStatus.FAILED_TESTS,
        attempts=[att2],
    )

    # Task 3: Blocked (infrastructure issue, must be excluded from evaluated_tasks denominator)
    att3 = AttemptRecord(
        attempt_id="att-3",
        task_id="t3",
        attempt_number=1,
        status=EvaluationStatus.BLOCKED,
        agent_id="mock",
        agent_version="1.0.0",
        duration_seconds=1.0,
        agent_duration_seconds=0.5,
        validation_duration_seconds=0.5,
        evaluated_at=now,
    )
    s3 = TaskEvaluationSummary(
        task_id="t3",
        attempts_count=1,
        passed_count=0,
        is_passed=False,
        status=EvaluationStatus.BLOCKED,
        attempts=[att3],
    )

    meta_map = {
        "t1": {"difficulty": "easy", "language": "python", "category": "feature"},
        "t2": {"difficulty": "medium", "language": "python", "category": "bugfix"},
        "t3": {"difficulty": "hard", "language": "python", "category": "refactor"},
    }

    engine = MetricsEngine()
    metrics = engine.compute_metrics([s1, s2, s3], k_values=[1], task_metadata_map=meta_map)

    assert metrics.total_tasks == 3
    assert metrics.evaluated_tasks == 2  # t3 blocked is excluded!
    assert metrics.passed_tasks == 1
    assert metrics.task_success_rate == 0.5  # 1 / 2
    assert metrics.pass_at_1 == 0.5
    assert metrics.agent_error_rate == 0.0
    assert metrics.timeout_rate == 0.0
    assert metrics.invalid_patch_rate == 0.0

    # Timing decomposition
    assert metrics.mean_agent_duration_seconds == round((4.0 + 3.0 + 0.5) / 3, 3)
    assert metrics.mean_validation_duration_seconds == round((6.0 + 5.0 + 0.5) / 3, 3)

    # Breakdowns
    by_diff = metrics.breakdowns["by_difficulty"]
    assert by_diff["easy"]["success_rate"] == 1.0
    assert by_diff["medium"]["success_rate"] == 0.0
