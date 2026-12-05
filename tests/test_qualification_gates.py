"""
Tests for Qualification Gates Q1 through Q9.
Verifies package integrity, specification, patch syntax, test syntax, differential validation,
and strict sandbox provenance rules.
"""

from pathlib import Path
import pytest

from codeforge.models import CheckKind, CommandResult, PatchResult, TaskPackage, ValidationReport
from codeforge.qualification.gates import (
    check_gate_q1_package_integrity,
    check_gate_q2_task_specification,
    check_gate_q3_reference_patch,
    check_gate_q4_independent_feature_tests,
    check_gate_q5_baseline_validation,
    check_gate_q6_reference_validation,
    check_gate_q7_sandbox_provenance,
    check_gate_q8_artifact_completeness,
    check_gate_q9_provenance,
)
from codeforge.qualification.models import (
    QualificationEvidence,
    QualificationGateId,
    QualificationPolicy,
)


def test_gate_q1_valid_package(discount_fixture):
    """Gate Q1 passes on a well-formed package directory."""
    f = discount_fixture
    hashes: dict[str, str] = {}
    res, pkg = check_gate_q1_package_integrity(f["pkg_dir"], hashes)

    assert res.gate_id == QualificationGateId.Q1_PACKAGE_INTEGRITY
    assert res.status == "passed"
    assert pkg is not None
    assert pkg.task.task_id == "discount-001"
    assert "package_manifest_sha256" in hashes


def test_gate_q1_missing_manifest(tmp_path: Path):
    """Gate Q1 fails if package manifest is missing."""
    empty_dir = tmp_path / "empty_pkg"
    empty_dir.mkdir()
    hashes: dict[str, str] = {}
    res, pkg = check_gate_q1_package_integrity(empty_dir, hashes)

    assert res.status == "failed"
    assert "Missing mandatory package manifest" in res.reason
    assert pkg is None


def test_gate_q1_invalid_task_id(discount_fixture):
    """Gate Q1 fails if task ID contains invalid characters or traversal."""
    f = discount_fixture
    # Modify package manifest to have invalid task ID
    data = dict(f["package_data"])
    data["task"]["task_id"] = "bad/task/id"
    (f["pkg_dir"] / "package.json").write_text(f["pkg_file"].read_text(encoding="utf-8").replace("discount-001", "bad/task/id"))

    hashes: dict[str, str] = {}
    res, pkg = check_gate_q1_package_integrity(f["pkg_dir"], hashes)
    assert res.status == "failed"
    assert "Invalid task ID" in res.reason


def test_gate_q2_task_specification(discount_fixture):
    """Gate Q2 passes when specification has complete statement, requirements, and criteria."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    res = check_gate_q2_task_specification(f["pkg_dir"], pkg)

    assert res.gate_id == QualificationGateId.Q2_TASK_SPECIFICATION
    assert res.status == "passed"


def test_gate_q2_too_short_problem_statement(discount_fixture):
    """Gate Q2 fails if problem statement is less than 15 chars."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    pkg.task.problem_statement = "Too short"
    res = check_gate_q2_task_specification(f["pkg_dir"], pkg)

    assert res.status == "failed"
    assert "shorter than 15 characters" in res.reason


def test_gate_q3_reference_patch(discount_fixture):
    """Gate Q3 verifies reference patch existence, syntax, and computes SHA256."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    hashes: dict[str, str] = {}
    res = check_gate_q3_reference_patch(f["pkg_dir"], pkg, hashes)

    assert res.gate_id == QualificationGateId.Q3_REFERENCE_PATCH
    assert res.status == "passed"
    assert "reference_patch_sha256" in hashes


def test_gate_q3_empty_or_invalid_patch(discount_fixture):
    """Gate Q3 fails if patch is empty or lacks diff headers."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    f["patch_file"].write_text("invalid content without diff headers", encoding="utf-8")

    hashes: dict[str, str] = {}
    res = check_gate_q3_reference_patch(f["pkg_dir"], pkg, hashes)
    assert res.status == "failed"
    assert "valid unified diff" in res.reason


def test_gate_q4_independent_feature_tests(discount_fixture):
    """Gate Q4 verifies feature tests existence, Python syntax, and computes SHA256."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    hashes: dict[str, str] = {}
    res = check_gate_q4_independent_feature_tests(f["pkg_dir"], pkg, hashes)

    assert res.gate_id == QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS
    assert res.status == "passed"
    assert "feature_tests_sha256" in hashes


def test_gate_q4_syntax_error_in_tests(discount_fixture):
    """Gate Q4 fails if test file has syntax errors."""
    f = discount_fixture
    pkg = TaskPackage.model_validate_json(f["pkg_file"].read_text(encoding="utf-8"))
    (f["tests_dir"] / "test_broken.py").write_text("def def def invalid syntax!!!", encoding="utf-8")

    hashes: dict[str, str] = {}
    res = check_gate_q4_independent_feature_tests(f["pkg_dir"], pkg, hashes)
    assert res.status == "failed"
    assert "Syntax error in test file" in res.reason


def test_gate_q5_q6_baseline_and_reference_validation():
    """Gates Q5 and Q6 pass when validation report proves pre-patch fail and post-patch pass."""
    evidence = QualificationEvidence()
    # Mock a successful differential validation report
    report = ValidationReport(
        task_id="task-01",
        repository_revision="abc1234",
        package_sha256="hash123",
        overall_passed=True,
        backend="docker",
        patch_result=PatchResult(applied=True, patch_path="reference.patch"),
        results=[
            CommandResult(
                name="baseline",
                kind=CheckKind.BASELINE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
            CommandResult(
                name="feature",
                kind=CheckKind.FEATURE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="fail",
                gate_passed=True,
            ),
            CommandResult(
                name="feature",
                kind=CheckKind.FEATURE,
                phase="post_patch",
                argv=["pytest"],
                actual_outcome="pass",
                gate_passed=True,
            ),
        ],
    )

    q5_res = check_gate_q5_baseline_validation(report, evidence)
    assert q5_res.status == "passed"
    assert evidence.baseline_passed is True
    assert evidence.feature_failed_on_baseline is True

    q6_res = check_gate_q6_reference_validation(report, evidence)
    assert q6_res.status == "passed"
    assert evidence.reference_patch_applied is True
    assert evidence.feature_passed_after_patch is True


def test_gate_q5_fails_if_feature_passes_on_baseline():
    """Gate Q5 fails if feature test passed before patch (not a genuine problem)."""
    evidence = QualificationEvidence()
    report = ValidationReport(
        task_id="task-01",
        repository_revision="abc1234",
        package_sha256="hash123",
        overall_passed=False,
        results=[
            CommandResult(
                name="feature",
                kind=CheckKind.FEATURE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="pass",  # Passed unexpectedly!
                gate_passed=False,
            ),
        ],
    )
    q5_res = check_gate_q5_baseline_validation(report, evidence)
    assert q5_res.status == "failed"
    assert "passed unexpectedly on unmodified baseline" in q5_res.reason


def test_gate_q7_mock_vs_local_execution():
    """Gate Q7 marks mock execution as PROVISIONAL, and verified local Git worktree execution as PASSED."""
    policy = QualificationPolicy()

    # 1. Mock execution -> PROVISIONAL
    evidence_mock = QualificationEvidence()
    report_mock = ValidationReport(
        task_id="task-01",
        repository_revision="abc1234",
        package_sha256="hash123",
        overall_passed=True,
        backend="local",
        sandbox_metadata={"is_mock": True},
    )
    res_mock = check_gate_q7_sandbox_provenance(report_mock, evidence_mock, policy)
    assert res_mock.status == "provisional"
    assert "mock execution" in res_mock.reason
    assert evidence_mock.is_mock_execution is True

    # 2. Local Git worktree execution -> PASSED
    evidence_local = QualificationEvidence()
    report_local = ValidationReport(
        task_id="task-01",
        repository_revision="abc1234",
        package_sha256="hash123",
        overall_passed=True,
        backend="local",
        sandbox_metadata={"is_mock": False, "allow_local_exec": True},
    )
    res_local = check_gate_q7_sandbox_provenance(report_local, evidence_local, policy)
    assert res_local.status == "passed"
    assert "isolated Git worktrees" in res_local.reason


def test_gate_q1_generation_package_hash(tmp_path: Path):
    """Gate Q1 verifies generation-package.json canonical hash if file is present."""
    import json
    from codeforge.qualification.gates import check_gate_q1_package_integrity

    pkg_dir = tmp_path / "pkg_gen"
    pkg_dir.mkdir()
    manifest_data = {
        "schema_version": "1.0",
        "task": {
            "task_id": "gen-001",
            "title": "Title",
            "difficulty": "easy",
            "starting_revision": "rev1",
            "problem_statement": "Valid problem statement description.",
            "requirements": ["req1"],
            "acceptance_criteria": ["ac1"],
        },
        "reference_patch": "ref.patch",
        "tests_path": "tests",
        "commands": [],
    }
    (pkg_dir / "package.json").write_text(json.dumps(manifest_data), encoding="utf-8")
    (pkg_dir / "generation-package.json").write_text("{\"corrupted\": 1}", encoding="utf-8")

    hashes: dict[str, str] = {}
    res, _ = check_gate_q1_package_integrity(pkg_dir, hashes)
    assert res.status == "failed"
    assert "Corrupted generation-package.json" in res.reason


def test_gate_q4_empty_tests_dir(tmp_path: Path):
    """Gate Q4 fails if tests directory exists but has 0 test files."""
    from codeforge.qualification.gates import check_gate_q4_independent_feature_tests
    from codeforge.models import TaskPackage

    pkg_dir = tmp_path / "pkg_empty_tests"
    pkg_dir.mkdir()
    tests_dir = pkg_dir / "tests"
    tests_dir.mkdir()

    manifest_data = {
        "schema_version": "1.0",
        "task": {
            "task_id": "test-001",
            "title": "Title",
            "difficulty": "easy",
            "starting_revision": "rev1",
            "problem_statement": "Valid problem statement description.",
            "requirements": ["req1"],
            "acceptance_criteria": ["ac1"],
        },
        "reference_patch": "ref.patch",
        "tests_path": "tests",
        "commands": [],
    }
    pkg = TaskPackage.model_validate(manifest_data)
    hashes: dict[str, str] = {}
    res = check_gate_q4_independent_feature_tests(pkg_dir, pkg, hashes)
    assert res.status == "failed"
    assert "zero test files" in res.reason


def test_gate_q8_missing_tests_dir(tmp_path: Path):
    """Gate Q8 fails when tests directory is completely missing."""
    import json
    from codeforge.qualification.gates import check_gate_q8_artifact_completeness
    from codeforge.models import TaskPackage

    pkg_dir = tmp_path / "pkg_no_tests"
    pkg_dir.mkdir()
    manifest_data = {
        "schema_version": "1.0",
        "task": {
            "task_id": "test-no-tests",
            "title": "Title",
            "difficulty": "easy",
            "starting_revision": "rev1",
            "problem_statement": "Valid problem statement description.",
            "requirements": ["req1"],
            "acceptance_criteria": ["ac1"],
        },
        "reference_patch": "ref.patch",
        "tests_path": "tests",
        "commands": [],
    }
    pkg = TaskPackage.model_validate(manifest_data)
    (pkg_dir / "package.json").write_text(json.dumps(manifest_data), encoding="utf-8")
    (pkg_dir / "ref.patch").write_text("patch", encoding="utf-8")

    evidence = QualificationEvidence()
    res = check_gate_q8_artifact_completeness(pkg_dir, evidence, pkg)
    assert res.status == "failed"
    assert "tests" in res.reason.lower()

