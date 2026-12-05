"""
Tests for Reproducibility Auditing and Dataset Quality Evaluation:
Hash consistency, deterministic task ordering, anti-tampering verification,
task selection recommendations, and benchmark readiness synthesis.
"""

import json
from pathlib import Path
import pytest

from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.models import DatasetBuildConfig
from codeforge.quality.dataset_quality import DatasetQualityEvaluator
from codeforge.quality.models import (
    BenchmarkReadinessStatus,
    MutationSummary,
    QualityAssessment,
    ReproducibilityStatus,
    SelectionRecommendation,
)
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.reproducibility import ReproducibilityAuditor
from codeforge.quality.selection import recommend_task_selection
from codeforge.quality.task_assessment import TaskQualityAssessor
from conftest import create_synthetic_task_package


def _build_test_dataset(tmp_path: Path) -> Path:
    pkgs_root = tmp_path / "pkgs"
    pkgs_root.mkdir()
    create_synthetic_task_package(pkgs_root, task_id="t1", is_docker_verified=True)
    create_synthetic_task_package(pkgs_root, task_id="t2", is_docker_verified=True)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="repro-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
    )
    builder = DatasetBuilder(config)
    builder.build()
    return out_root / "repro-bench" / "1.0.0"


def test_reproducibility_auditor_valid_dataset(tmp_path: Path):
    """ReproducibilityAuditor verifies an authentic freshly assembled dataset."""
    dataset_dir = _build_test_dataset(tmp_path)
    auditor = ReproducibilityAuditor()
    report = auditor.audit_dataset(dataset_dir)

    assert report.status == ReproducibilityStatus.REPRODUCIBLE
    assert len(report.errors) == 0
    assert any(c["name"] == "deterministic_task_ordering" and c["passed"] for c in report.checks)
    assert any(c["name"] == "manifest_sha256_integrity" and c["passed"] for c in report.checks)
    assert any(c["name"] == "dataset_content_hash_integrity" and c["passed"] for c in report.checks)


def test_reproducibility_auditor_tamper_detection(tmp_path: Path):
    """Tampering with task artifact triggers NON_REPRODUCIBLE status."""
    dataset_dir = _build_test_dataset(tmp_path)
    # Modify reference patch
    patch_file = dataset_dir / "tasks" / "t1" / "reference.patch"
    patch_file.write_text("tampered patch content\n", encoding="utf-8")

    auditor = ReproducibilityAuditor()
    report = auditor.audit_dataset(dataset_dir)

    assert report.status == ReproducibilityStatus.NON_REPRODUCIBLE
    assert any("Dataset content hash mismatch" in err for err in report.errors)


def test_recommend_task_selection_logic():
    """Verifies deterministic selection rules for qualified, provisional, duplicate, and low-quality tasks."""
    policy = QualityPolicy()

    # 1. Rejected task -> NOT_RECOMMENDED
    rec_rej = recommend_task_selection("rej-01", "rejected", None, policy=policy)
    assert rec_rej.recommendation == SelectionRecommendation.NOT_RECOMMENDED

    # 2. Blocked task -> INSUFFICIENT_EVIDENCE
    rec_blk = recommend_task_selection("blk-01", "blocked", None, policy=policy)
    assert rec_blk.recommendation == SelectionRecommendation.INSUFFICIENT_EVIDENCE

    # 3. Duplicate task -> DUPLICATE_CANDIDATE
    rec_dup = recommend_task_selection("dup-01", "qualified", None, is_duplicate=True, duplicate_of="orig-01", policy=policy)
    assert rec_dup.recommendation == SelectionRecommendation.DUPLICATE_CANDIDATE

    # 4. Qualified task with high score -> RECOMMENDED
    rec_qual = recommend_task_selection("qual-01", "qualified", None, policy=policy)
    # default None assessment uses 75.0 (RECOMMENDED_WITH_REVIEW)
    assert rec_qual.recommendation == SelectionRecommendation.RECOMMENDED_WITH_REVIEW

    # 5. Qualified task with high score and mutation score -> RECOMMENDED
    high_score_assessment = QualityAssessment(
        task_id="qual-high",
        package_path="/tmp/pkg",
        evaluated_at="2026-11-29T00:00:00Z",
        overall_score=85.0,
        quality_band="Strong",
        readiness_status=BenchmarkReadinessStatus.READY,
        dimensions={},
        findings=[],
        warnings=[],
        recommendations=[],
        mutation_summary=MutationSummary(
            total_generated=5,
            valid_mutants=5,
            killed_mutants=4,
            survived_mutants=1,
            not_run_mutants=0,
            mutation_score=0.8,
            runtime_supported=True,
            execution_provenance="local",
            records=[],
        ),
    )
    rec_high = recommend_task_selection("qual-high", "qualified", high_score_assessment, policy=policy)
    assert rec_high.recommendation == SelectionRecommendation.RECOMMENDED
    assert any("Mutation test kill score" in r for r in rec_high.reasons)

    # 6. Low quality score -> LOW_QUALITY
    low_score_assessment = QualityAssessment(
        task_id="qual-low",
        package_path="/tmp/pkg",
        evaluated_at="2026-11-29T00:00:00Z",
        overall_score=40.0,
        quality_band="Weak",
        readiness_status=BenchmarkReadinessStatus.NOT_RECOMMENDED,
        dimensions={},
        findings=[],
        warnings=["Low clarity"],
        recommendations=[],
    )
    rec_low = recommend_task_selection("qual-low", "qualified", low_score_assessment, policy=policy)
    assert rec_low.recommendation == SelectionRecommendation.LOW_QUALITY

    # 7. Provisional qualification status
    rec_prov = recommend_task_selection("prov-01", "provisional", None, policy=policy)
    assert rec_prov.recommendation == SelectionRecommendation.RECOMMENDED_WITH_REVIEW
    assert "PROVISIONAL" in rec_prov.warnings[0]



def test_dataset_quality_evaluator_end_to_end(tmp_path: Path):
    """DatasetQualityEvaluator produces a comprehensive benchmark quality report."""
    dataset_dir = _build_test_dataset(tmp_path)
    evaluator = DatasetQualityEvaluator()
    report = evaluator.evaluate(dataset_dir)

    assert report.dataset_id == "ds-repro-bench-1.0.0"
    assert report.total_tasks == 2
    assert report.qualified_count == 2
    assert report.quality_score_mean >= 70.0
    assert len(report.recommendations) == 2
    assert report.benchmark_readiness_status in (
        BenchmarkReadinessStatus.READY,
        BenchmarkReadinessStatus.READY_WITH_WARNINGS,
        BenchmarkReadinessStatus.NEEDS_REVIEW,
    )
    assert len(report.strengths) > 0
