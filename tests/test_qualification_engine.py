"""
Tests for QualificationEngine: end-to-end qualification evaluation, status synthesis,
evidence recording, and persistence.
"""

import json
from pathlib import Path

from codeforge.models import CheckKind, CommandResult, PatchResult, ValidationReport
from codeforge.qualification.engine import QualificationEngine
from codeforge.qualification.models import QualificationStatus


def _create_mock_validation_report(pkg_dir: Path, is_mock: bool = True, overall_passed: bool = True) -> Path:
    val_file = pkg_dir / "validation.json"
    report = ValidationReport(
        task_id="discount-001",
        repository_revision="da8738a",
        package_sha256="abc1234",
        overall_passed=overall_passed,
        backend="local",
        patch_result=PatchResult(applied=True, patch_path="reference.patch"),
        results=[
            CommandResult(
                name="baseline_suite",
                kind=CheckKind.BASELINE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
            CommandResult(
                name="feature_suite",
                kind=CheckKind.FEATURE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="fail",
                gate_passed=True,
            ),
            CommandResult(
                name="baseline_suite",
                kind=CheckKind.BASELINE,
                phase="post_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
            CommandResult(
                name="feature_suite",
                kind=CheckKind.FEATURE,
                phase="post_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
            CommandResult(
                name="regression_suite",
                kind=CheckKind.REGRESSION,
                phase="post_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
        ],
        sandbox_metadata={
            "backend": "local",
            "is_mock": is_mock,
            "allow_local_exec": True,
            "sandbox_status": "mock" if is_mock else "success",
        },
    )
    val_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return val_file


def test_qualification_engine_provisional_on_mock_execution(discount_fixture):
    """Task with mock execution evidence evaluates to PROVISIONAL."""
    f = discount_fixture
    _create_mock_validation_report(f["pkg_dir"], is_mock=True)

    engine = QualificationEngine()
    decision = engine.qualify(f["pkg_dir"], save_report=True)

    assert decision.task_id == "discount-001"
    assert decision.status == QualificationStatus.PROVISIONAL
    assert any("mock execution" in r for r in decision.provisional_reasons)
    assert len(decision.failure_reasons) == 0

    # Verify saved qualification.json
    saved_file = f["pkg_dir"] / "qualification.json"
    assert saved_file.exists()
    saved_data = json.loads(saved_file.read_text(encoding="utf-8"))
    assert saved_data["status"] == "provisional"


def test_qualification_engine_qualified_on_local_worktree(discount_fixture):
    """Task with real local Git worktree execution evidence evaluates to QUALIFIED."""
    f = discount_fixture
    _create_mock_validation_report(f["pkg_dir"], is_mock=False)

    engine = QualificationEngine()
    decision = engine.qualify(f["pkg_dir"])

    assert decision.task_id == "discount-001"
    assert decision.status == QualificationStatus.QUALIFIED
    assert len(decision.failure_reasons) == 0
    assert len(decision.provisional_reasons) == 0
    assert decision.evidence.validation_passed is True


def test_qualification_engine_blocked_when_validation_missing(discount_fixture):
    """Task without validation evidence evaluates to BLOCKED."""
    f = discount_fixture
    # Ensure no validation report exists
    val_file = f["pkg_dir"] / "validation.json"
    if val_file.exists():
        val_file.unlink()

    engine = QualificationEngine()
    decision = engine.qualify(f["pkg_dir"])

    assert decision.status == QualificationStatus.BLOCKED
    assert any("No validation report" in a for a in decision.advisories)


def test_qualification_engine_rejected_on_corrupt_patch(discount_fixture):
    """Task with invalid patch diff evaluates to REJECTED."""
    f = discount_fixture
    _create_mock_validation_report(f["pkg_dir"], is_mock=False)
    # Corrupt patch
    f["patch_file"].write_text("corrupted non-diff text", encoding="utf-8")

    engine = QualificationEngine()
    decision = engine.qualify(f["pkg_dir"])

    assert decision.status == QualificationStatus.REJECTED
    assert any("Reference Patch" in r for r in decision.failure_reasons)
