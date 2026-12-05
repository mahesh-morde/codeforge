"""
Unit tests for Evaluation Artifact Persistence, Cryptographic Anti-Tampering,
Verification, Markdown Reporting, and Run Comparison.
"""

from pathlib import Path
import pytest

from codeforge.evaluation.models import (
    AttemptRecord,
    EvaluationManifest,
    EvaluationMetrics,
    EvaluationRunConfig,
    EvaluationStatus,
    TaskEvaluationSummary,
)
from codeforge.evaluation.reporting import EvaluationReporter, EvaluationComparator
from codeforge.evaluation.reproducibility import (
    EvaluationArtifactManager,
    EvaluationVerifier,
)


@pytest.fixture
def sample_manifest() -> EvaluationManifest:
    now = "2026-11-29T12:00:00Z"
    att = AttemptRecord(
        attempt_id="att-test-01",
        task_id="task-01",
        attempt_number=1,
        status=EvaluationStatus.PASSED,
        agent_id="mock",
        agent_version="1.0.0",
        duration_seconds=5.0,
        agent_duration_seconds=2.0,
        validation_duration_seconds=3.0,
        candidate_patch_sha256="abcd1234"*8,
        changed_files=["app.py"],
        evaluated_at=now,
    )
    summary = TaskEvaluationSummary(
        task_id="task-01",
        attempts_count=1,
        passed_count=1,
        is_passed=True,
        status=EvaluationStatus.PASSED,
        attempts=[att],
    )
    metrics = EvaluationMetrics(
        total_tasks=1,
        evaluated_tasks=1,
        passed_tasks=1,
        task_success_rate=1.0,
        pass_at_1=1.0,
        pass_at_k={"pass@1": 1.0},
        agent_error_rate=0.0,
        timeout_rate=0.0,
        invalid_patch_rate=0.0,
        mean_agent_duration_seconds=2.0,
        mean_validation_duration_seconds=3.0,
        mean_total_duration_seconds=5.0,
    )
    config = EvaluationRunConfig(
        run_id="run-test-12345",
        dataset_path="datasets/python-bench/1.0.0",
        dataset_id="python-bench",
        dataset_version="1.0.0",
        agent_id="mock",
    )
    return EvaluationManifest(
        run_id="run-test-12345",
        evaluated_at=now,
        dataset_id="python-bench",
        dataset_version="1.0.0",
        dataset_manifest_hash="dshash12345",
        dataset_content_hash="dscontent12345",
        agent_id="mock",
        agent_version="1.0.0",
        agent_config_hash="cfg12345",
        is_mock=True,
        sandbox_image="python:3.11-slim",
        config=config,
        metrics=metrics,
        task_summaries=[summary],
    )


def test_evaluation_artifact_manager_and_verifier(tmp_path: Path, sample_manifest: EvaluationManifest):
    """ArtifactManager persists evaluation artifacts, and Verifier validates cryptographic seal."""
    mgr = EvaluationArtifactManager(base_output_dir=tmp_path)
    run_dir = mgr.save_run(sample_manifest)

    assert (run_dir / "evaluation.json").exists()
    assert (run_dir / "evaluation.sha256").exists()
    assert (run_dir / "summary.json").exists()
    assert (run_dir / "attempts" / "att-test-01.json").exists()

    verifier = EvaluationVerifier()
    res = verifier.verify(run_dir)
    assert res.is_valid is True
    assert res.manifest_sha256_match is True
    assert res.checked_files >= 2
    assert len(res.errors) == 0


def test_evaluation_verifier_detects_tampering(tmp_path: Path, sample_manifest: EvaluationManifest):
    """Verifier detects file modification and checksum tampering."""
    mgr = EvaluationArtifactManager(base_output_dir=tmp_path)
    run_dir = mgr.save_run(sample_manifest)

    # Corrupt attempt JSON file
    att_file = run_dir / "attempts" / "att-test-01.json"
    att_file.write_text('{"tampered": true}', encoding="utf-8")

    verifier = EvaluationVerifier()
    res = verifier.verify(run_dir)
    assert res.is_valid is False
    assert len(res.corrupted_files) > 0
    assert any("Checksum mismatch" in err for err in res.errors)


def test_evaluation_reporter_markdown(sample_manifest: EvaluationManifest):
    """EvaluationReporter renders comprehensive Markdown summary."""
    reporter = EvaluationReporter()
    md = reporter.generate_markdown(sample_manifest)
    assert "# CodeForge Evaluation Report: `run-test-12345`" in md
    assert "Task Success Rate" in md
    assert "Pass@1" in md
    assert "`task-01`" in md


def test_evaluation_comparator(tmp_path: Path, sample_manifest: EvaluationManifest):
    """EvaluationComparator detects improvements and regressions between two runs."""
    mgr = EvaluationArtifactManager(base_output_dir=tmp_path)

    # Run A: task-01 passes
    run_a = mgr.save_run(sample_manifest, output_dir=tmp_path / "run_a")

    # Run B: task-01 fails
    manifest_b = sample_manifest.model_copy(deep=True)
    manifest_b.run_id = "run-b-67890"
    manifest_b.task_summaries[0].is_passed = False
    manifest_b.task_summaries[0].passed_count = 0
    manifest_b.metrics.passed_tasks = 0
    manifest_b.metrics.task_success_rate = 0.0
    manifest_b.metrics.pass_at_1 = 0.0

    run_b = mgr.save_run(manifest_b, output_dir=tmp_path / "run_b")

    comparator = EvaluationComparator()
    diff = comparator.compare(run_a, run_b)

    assert diff["run_a"]["pass_at_1"] == 1.0
    assert diff["run_b"]["pass_at_1"] == 0.0
    assert diff["deltas"]["pass_at_1_delta"] == -1.0
    assert "task-01" in diff["regressed_tasks"]
