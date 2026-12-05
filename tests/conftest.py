import json
import subprocess
import sys
from pathlib import Path
import pytest


@pytest.fixture
def discount_fixture(tmp_path: Path):
    """
    Sets up a real Git repository with the `calculate_discount` starter problem,
    plus a valid task package, feature tests, and reference patch.
    """
    repo = tmp_path / "discount_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)

    # 1. Base implementation (deliberately missing feature: returns amount undiscounted)
    (repo / "discount.py").write_text(
        "def calculate_discount(amount: float, percentage: float) -> float:\n"
        "    return amount\n",
        encoding="utf-8",
    )
    # Baseline test (passes on base implementation)
    (repo / "test_baseline.py").write_text(
        "from discount import calculate_discount\n"
        "def test_baseline():\n"
        "    assert isinstance(calculate_discount(100.0, 10.0), (int, float))\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "Initial discount repo"], cwd=repo, check=True)

    # 2. Package directory outside repo
    pkg_dir = tmp_path / "package"
    pkg_dir.mkdir()

    # Feature tests directory
    tests_dir = pkg_dir / "generated_tests"
    tests_dir.mkdir()
    (tests_dir / "test_feature.py").write_text(
        "from discount import calculate_discount\n"
        "def test_discount_applied():\n"
        "    assert calculate_discount(100.0, 10.0) == 90.0\n",
        encoding="utf-8",
    )
    (tests_dir / "test_regression.py").write_text(
        "from discount import calculate_discount\n"
        "def test_zero_discount():\n"
        "    assert calculate_discount(100.0, 0.0) == 100.0\n",
        encoding="utf-8",
    )

    # Reference patch
    patch_file = pkg_dir / "reference.patch"
    patch_file.write_text(
        "--- a/discount.py\n"
        "+++ b/discount.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def calculate_discount(amount: float, percentage: float) -> float:\n"
        "-    return amount\n"
        "+    return amount * (1.0 - percentage / 100.0)\n",
        encoding="utf-8",
    )

    # Task package definition
    package_data = {
        "schema_version": "1.0",
        "task": {
            "task_id": "discount-001",
            "title": "Calculate Percentage Discount",
            "difficulty": "easy",
            "starting_revision": "HEAD",
            "problem_statement": "Apply discount percentage correctly.",
            "requirements": ["amount * (1 - p/100)"],
            "acceptance_criteria": ["100 with 10% returns 90"],
        },
        "reference_patch": "reference.patch",
        "tests_path": "generated_tests",
        "commands": [
            {
                "name": "baseline_suite",
                "kind": "baseline",
                "argv": [sys.executable, "-m", "pytest", "-q", "test_baseline.py"],
                "timeout_seconds": 30,
            },
            {
                "name": "feature_suite",
                "kind": "feature",
                "argv": [sys.executable, "-m", "pytest", "-q", "generated_tests/test_feature.py"],
                "timeout_seconds": 30,
            },
            {
                "name": "regression_suite",
                "kind": "regression",
                "argv": [sys.executable, "-m", "pytest", "-q", "generated_tests/test_regression.py"],
                "timeout_seconds": 30,
            },
        ],
    }
    pkg_file = pkg_dir / "task-package.json"
    pkg_file.write_text(json.dumps(package_data, indent=2), encoding="utf-8")

    return {
        "repo": repo,
        "pkg_file": pkg_file,
        "pkg_dir": pkg_dir,
        "package_data": package_data,
        "patch_file": patch_file,
        "tests_dir": tests_dir,
    }


def create_synthetic_task_package(
    base_dir: Path,
    task_id: str,
    is_mock: bool = False,
    is_valid: bool = True,
    problem_statement: str | None = None,
    is_docker_verified: bool | None = None,
) -> Path:
    from codeforge.models import CheckKind, CommandResult, PatchResult, ValidationReport

    if is_docker_verified is not None:
        is_mock = not is_docker_verified

    pkg_dir = base_dir / f"pkg-{task_id}"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    stmt = problem_statement if problem_statement is not None else f"Detailed problem statement for {task_id}."

    manifest_data = {
        "schema_version": "1.0",
        "task": {
            "task_id": task_id,
            "title": f"Test Task {task_id}",
            "difficulty": "medium",
            "starting_revision": "rev123456",
            "problem_statement": stmt,
            "requirements": ["Requirement 1 description"],
            "acceptance_criteria": ["Acceptance Criterion 1"],
        },
        "reference_patch": "reference.patch",
        "tests_path": "tests",
        "commands": [
            {
                "name": "feat",
                "kind": "feature",
                "argv": ["pytest"],
                "expected_exit_code": 0,
            }
        ],
    }
    (pkg_dir / "package.json").write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    patch_text = "--- a/src/app.py\n+++ b/src/app.py\n@@ -1,1 +1,1 @@\n-old\n+new\n" if is_valid else "corrupted"
    (pkg_dir / "reference.patch").write_text(patch_text, encoding="utf-8")

    tests_dir = pkg_dir / "tests"
    tests_dir.mkdir(exist_ok=True)
    (tests_dir / "test_feat.py").write_text("def test_one(): assert True\n", encoding="utf-8")

    val_report = ValidationReport(
        task_id=task_id,
        repository_revision="rev123456",
        package_sha256="hash123",
        overall_passed=is_valid,
        backend="local",
        patch_result=PatchResult(applied=is_valid, patch_path="reference.patch"),
        results=[
            CommandResult(
                name="feat",
                kind=CheckKind.FEATURE,
                phase="pre_patch",
                argv=["pytest"],
                actual_outcome="fail",
                gate_passed=True,
            ),
            CommandResult(
                name="feat",
                kind=CheckKind.FEATURE,
                phase="post_patch",
                argv=["pytest"],
                actual_outcome="pass" if is_valid else "fail",
                gate_passed=is_valid,
            ),
        ],
        sandbox_metadata={
            "backend": "local",
            "is_mock": is_mock,
            "allow_local_exec": True,
            "sandbox_status": "mock" if is_mock else "success",
        },
    )
    (pkg_dir / "validation.json").write_text(val_report.model_dump_json(indent=2), encoding="utf-8")

    return pkg_dir
