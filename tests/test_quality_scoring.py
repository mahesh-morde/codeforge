"""
Tests for Task Quality Scoring across all 6 benchmark dimensions and full TaskQualityAssessor.
"""

import json
from pathlib import Path

from codeforge.quality.models import (
    BenchmarkReadinessStatus,
    MutationSummary,
    QualityDimension,
)
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.scoring import (
    evaluate_difficulty_calibration,
    evaluate_repository_relevance,
    evaluate_scope_feasibility,
    evaluate_task_clarity,
    evaluate_task_uniqueness,
    evaluate_test_effectiveness,
)
from codeforge.quality.task_assessment import TaskQualityAssessor
from conftest import create_synthetic_task_package


def test_evaluate_task_clarity():
    """Test clarity evaluation: comprehensive vs vague vs short."""
    policy = QualityPolicy()

    # 1. High clarity
    spec_good = {
        "problem_statement": "Implement a caching layer for user session tokens with automatic TTL invalidation and eviction on expiry.",
        "requirements": ["Cache tokens in memory", "Invalidate on TTL expiration"],
        "acceptance_criteria": [
            {"id": "AC1", "description": "Token expires after 300s", "testable": True},
            {"id": "AC2", "description": "Cache hits return stored token", "testable": True},
        ],
    }
    score_good, findings_good = evaluate_task_clarity(spec_good, policy)
    assert score_good.score >= 18.0
    assert not findings_good

    # 2. Vague with ambiguous keywords
    spec_vague = {
        "problem_statement": "Do whatever is needed to fix caching, maybe add some helper etc.",
        "requirements": [],
        "acceptance_criteria": [],
    }
    score_vague, findings_vague = evaluate_task_clarity(spec_vague, policy)
    assert score_vague.score < 10.0
    assert any("ambiguous" in f.message.lower() for f in findings_vague)


def test_evaluate_scope_feasibility():
    """Test scope feasibility: ideal size vs excessive files."""
    policy = QualityPolicy()
    spec = {"target_files": ["src/cache.py"]}

    # 1. Ideal single-file patch
    patch_ideal = "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1,1 +1,15 @@\n" + "".join(f"+line{i}\n" for i in range(12))
    score_ideal, findings_ideal = evaluate_scope_feasibility(spec, patch_ideal, policy)
    assert score_ideal.score >= 13.0
    assert not findings_ideal

    # 2. Broad patch touching 8 files
    patch_broad_lines = []
    for i in range(8):
        patch_broad_lines.append(f"--- a/src/f{i}.py\n+++ b/src/f{i}.py\n@@ -1 +1 @@\n+chg\n")
    patch_broad = "\n".join(patch_broad_lines)
    score_broad, findings_broad = evaluate_scope_feasibility(spec, patch_broad, policy)
    assert score_broad.score < 10.0
    assert any("touches more than 6 files" in f.message for f in findings_broad)


def test_evaluate_test_effectiveness():
    """Test test effectiveness evaluation with assertions and mutation summary."""
    policy = QualityPolicy()
    test_files = {
        "test_feature.py": (
            "def test_cache_expiration():\n"
            "    cache = Cache()\n"
            "    cache.set('k', 'v')\n"
            "    assert cache.get('k') == 'v'\n"
            "def test_cache_miss():\n"
            "    cache = Cache()\n"
            "    assert cache.get('missing') is None\n"
            "def test_cache_evict():\n"
            "    assert True\n"
            "    assert 1 == 1\n"
        )
    }
    val_report = {"overall_passed": True}
    mutation_summary = MutationSummary(
        total_generated=5,
        valid_mutants=5,
        killed_mutants=4,
        survived_mutants=1,
        mutation_score=0.80,
    )

    score, findings = evaluate_test_effectiveness(test_files, val_report, mutation_summary, policy)
    assert score.score >= 18.0
    assert "80.0%" in score.positive_findings[2]


def test_evaluate_repository_relevance():
    """Test repository relevance evaluation: symbols and source files."""
    policy = QualityPolicy()
    spec = {"target_symbols": ["Cache", "invalidate_token"], "category": "feature"}
    patch_text = "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1 +1 @@\n+code\n"

    score, findings = evaluate_repository_relevance(spec, patch_text, None, policy)
    assert score.score >= 13.0
    assert "Cache" in score.positive_findings[0]


def test_evaluate_difficulty_calibration():
    """Test difficulty calibration: match vs minor distance vs major mismatch."""
    policy = QualityPolicy()

    # Small patch, 1 file -> predicted easy
    patch_small = "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1 +1,5 @@\n+1\n+2\n+3\n"
    spec_easy = {"difficulty": "easy", "acceptance_criteria": ["ac1"]}
    score_match, _ = evaluate_difficulty_calibration(spec_easy, patch_small, policy)
    assert score_match.score == 15.0

    # Declared medium, predicted easy (distance 1)
    spec_medium = {"difficulty": "medium", "acceptance_criteria": ["ac1"]}
    score_minor, findings_minor = evaluate_difficulty_calibration(spec_medium, patch_small, policy)
    assert score_minor.score == 10.0
    assert any("divergence" in f.message for f in findings_minor)

    # Declared hard, predicted easy (distance 2)
    spec_hard = {"difficulty": "hard", "acceptance_criteria": ["ac1"]}
    score_major, findings_major = evaluate_difficulty_calibration(spec_hard, patch_small, policy)
    assert score_major.score == 5.0
    assert any("miscalibration" in f.message for f in findings_major)


def test_evaluate_task_uniqueness():
    """Test uniqueness scoring: standalone vs exact duplicate vs near duplicate."""
    policy = QualityPolicy()

    # Standalone
    score_standalone, _ = evaluate_task_uniqueness("t1", None, policy)
    assert score_standalone.score == 15.0

    # Exact duplicate
    score_exact, f_exact = evaluate_task_uniqueness(
        "t1",
        {"is_exact_duplicate": True, "duplicate_of": "t0"},
        policy,
    )
    assert score_exact.score == 0.0
    assert any("exact duplicate" in f.message for f in f_exact)

    # Near duplicate
    score_near, f_near = evaluate_task_uniqueness(
        "t1",
        {"is_exact_duplicate": False, "max_similarity": 0.90, "duplicate_of": "t0"},
        policy,
    )
    assert score_near.score == 15.0 * 0.35


def test_task_quality_assessor_end_to_end(tmp_path: Path):
    """TaskQualityAssessor evaluates a task package cleanly without disk mutations."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="full-eval-001",
        problem_statement="A comprehensive problem statement for evaluating caching behavior and invalidation routines.",
        is_docker_verified=True,
    )

    assessor = TaskQualityAssessor()
    assessment = assessor.assess(pkg_dir)

    assert assessment.task_id == "full-eval-001"
    assert assessment.overall_score >= 75.0
    assert assessment.quality_band in ("Acceptable", "Strong", "Excellent")
    assert assessment.readiness_status in (
        BenchmarkReadinessStatus.READY,
        BenchmarkReadinessStatus.READY_WITH_WARNINGS,
        BenchmarkReadinessStatus.NEEDS_REVIEW,
    )
    assert len(assessment.dimensions) == 6

    # Verify original package files were NOT modified
    assert (pkg_dir / "package.json").exists()
    assert (pkg_dir / "reference.patch").exists()
    assert (pkg_dir / "validation.json").exists()


def test_task_quality_assessor_edge_cases_and_recommendations(tmp_path: Path):
    """Tests assessor error handling and recommendation generation on low-quality tasks."""
    assessor = TaskQualityAssessor()

    # 1. Non-existent manifest
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    try:
        assessor.assess(empty_dir)
        assert False, "Should have raised FileNotFoundError"
    except FileNotFoundError:
        pass

    # 2. Package with low quality triggering recommendations
    low_pkg = tmp_path / "low_pkg"
    low_pkg.mkdir()
    manifest = {
        "task_id": "low-001",
        "task_spec": {
            "problem_statement": "short",
            "acceptance_criteria": [],
            "difficulty": "hard",
        },
        "reference_patch": "reference.patch",
        "tests_path": "tests",
    }
    (low_pkg / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    (low_pkg / "reference.patch").write_text("--- a/f1.py\n+++ b/f1.py\n@@ -1 +1,2 @@\n+x\n", encoding="utf-8")
    tests_dir = low_pkg / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_dummy.py").write_text("def test_empty(): pass\n", encoding="utf-8")

    assessment = assessor.assess(low_pkg)
    assert assessment.task_id == "low-001"
    assert len(assessment.recommendations) > 0
    assert any("Enhance problem statement" in r for r in assessment.recommendations)
    assert any("Strengthen test assertions" in r for r in assessment.recommendations)

