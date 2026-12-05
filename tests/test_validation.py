import json
import subprocess
import sys
from pathlib import Path
import pytest

from codeforge.models import (
    CheckKind,
    CommandSpec,
    TaskPackage,
    TaskSpec,
)
from codeforge.validation import validate_package


# SCENARIO 1: Valid baseline and valid reference patch (Overall PASS)
def test_scenario_1_valid_baseline_and_reference_patch(discount_fixture):
    f = discount_fixture
    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)

    assert report.overall_passed is True
    assert report.patch_result is not None
    assert report.patch_result.applied is True
    assert len(report.failure_reasons) == 0

    # Ensure pre-patch feature test was marked as FAIL actual, but gate_passed is True
    pre_feature = next(r for r in report.results if r.kind == CheckKind.FEATURE and r.phase.value == "pre_patch")
    assert pre_feature.actual_outcome == "fail"
    assert pre_feature.gate_passed is True

    # Post-patch feature test was marked as PASS actual, and gate_passed is True
    post_feature = next(r for r in report.results if r.kind == CheckKind.FEATURE and r.phase.value == "post_patch")
    assert post_feature.actual_outcome == "pass"
    assert post_feature.gate_passed is True


# SCENARIO 2: Feature tests pass before patch (Overall FAIL - feature already present)
def test_scenario_2_feature_test_passes_before_patch(discount_fixture):
    f = discount_fixture
    # Make feature test check for something that already passes on the unpatched repo
    (f["tests_dir"] / "test_feature.py").write_text(
        "from discount import calculate_discount\n"
        "def test_discount_applied():\n"
        "    assert calculate_discount(100.0, 0.0) == 100.0\n",  # returns 100 on unpatched!
        encoding="utf-8",
    )

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("passed unexpectedly before patch application" in reason for reason in report.failure_reasons)


# SCENARIO 3: Baseline tests fail (Overall FAIL - broken baseline)
def test_scenario_3_baseline_tests_fail(discount_fixture):
    f = discount_fixture
    # Make base implementation fail baseline test
    (f["repo"] / "discount.py").write_text("raise RuntimeError('broken base')\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-am", "break baseline"], cwd=f["repo"], check=True)

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("Baseline check 'baseline_suite' failed on base repository" in reason for reason in report.failure_reasons)


# SCENARIO 4: Patch cannot be applied (Overall FAIL - patch mismatch)
def test_scenario_4_patch_cannot_be_applied(discount_fixture):
    f = discount_fixture
    # Corrupt patch
    f["patch_file"].write_text(
        "--- a/discount.py\n+++ b/discount.py\n@@ -1,2 +1,2 @@\n-def non_existent_fn():\n+def fn(): return 1\n",
        encoding="utf-8",
    )

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert report.patch_result is not None
    assert report.patch_result.applied is False
    assert any("Reference patch failed to apply" in reason for reason in report.failure_reasons)


# SCENARIO 5: Reference patch does not implement the feature (Overall FAIL)
def test_scenario_5_patch_does_not_implement_feature(discount_fixture):
    f = discount_fixture
    # Patch only adds a comment, does not fix the function
    f["patch_file"].write_text(
        "--- a/discount.py\n"
        "+++ b/discount.py\n"
        "@@ -1,2 +1,3 @@\n"
        "+# added comment\n"
        " def calculate_discount(amount: float, percentage: float) -> float:\n"
        "     return amount\n",
        encoding="utf-8",
    )

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("Feature check 'feature_suite' failed after applying reference patch" in reason for reason in report.failure_reasons)


# SCENARIO 6: Regression tests fail (Overall FAIL)
def test_scenario_6_regression_tests_fail(discount_fixture):
    f = discount_fixture
    # Patch breaks zero-discount behavior
    f["patch_file"].write_text(
        "--- a/discount.py\n"
        "+++ b/discount.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def calculate_discount(amount: float, percentage: float) -> float:\n"
        "-    return amount\n"
        "+    return 0.0 if percentage == 0.0 else amount * (1.0 - percentage / 100.0)\n",
        encoding="utf-8",
    )

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("Regression check 'regression_suite' failed after applying reference patch" in reason for reason in report.failure_reasons)


# SCENARIO 7: Missing test directory (Overall FAIL)
def test_scenario_7_missing_test_directory(discount_fixture):
    f = discount_fixture
    # Point package to nonexistent test path
    f["package_data"]["tests_path"] = "nonexistent_tests_folder"
    f["pkg_file"].write_text(json.dumps(f["package_data"]), encoding="utf-8")

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("Failed resolving tests path" in reason for reason in report.failure_reasons)


# SCENARIO 8: Missing executable (Overall FAIL with clean error capture)
def test_scenario_8_missing_executable(discount_fixture):
    f = discount_fixture
    f["package_data"]["commands"][0]["argv"] = ["nonexistent_binary_tool_xyz"]
    f["pkg_file"].write_text(json.dumps(f["package_data"]), encoding="utf-8")

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    err_result = next(r for r in report.results if r.name == "baseline_suite")
    assert err_result.actual_outcome == "error"
    assert "Executable not found" in err_result.stderr


# SCENARIO 9: Command timeout (Overall FAIL with clean timeout status)
def test_scenario_9_command_timeout(discount_fixture):
    f = discount_fixture
    f["package_data"]["commands"][0]["argv"] = [sys.executable, "-c", "import time; time.sleep(5)"]
    f["package_data"]["commands"][0]["timeout_seconds"] = 1
    f["pkg_file"].write_text(json.dumps(f["package_data"]), encoding="utf-8")

    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    timeout_result = next(r for r in report.results if r.name == "baseline_suite")
    assert timeout_result.timed_out is True
    assert timeout_result.actual_outcome == "timed_out"


# SCENARIO 10: Invalid Git repository (Overall FAIL)
def test_scenario_10_invalid_git_repository(tmp_path: Path, discount_fixture):
    not_a_repo = tmp_path / "not_git"
    not_a_repo.mkdir()

    report = validate_package(not_a_repo, discount_fixture["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is False
    assert any("Not a valid Git repository" in reason or "not inside a git" in reason for reason in report.failure_reasons)


# SCENARIO 11: Worktree cleanup after execution failure
def test_scenario_11_worktree_cleanup_after_failure(discount_fixture, tmp_path: Path):
    f = discount_fixture
    custom_ws = tmp_path / "test_worktrees"
    custom_ws.mkdir()

    # Corrupt patch to cause a failure midway
    f["patch_file"].write_text("invalid patch data", encoding="utf-8")

    report = validate_package(
        f["repo"],
        f["pkg_file"],
        allow_local_exec=True,
        workspace_base=custom_ws,
    )
    assert report.overall_passed is False

    # Verify no active worktree directories remain inside custom_ws
    active_entries = list(custom_ws.iterdir())
    assert len(active_entries) == 0


# SCENARIO 12: Original repository remains completely unchanged
def test_scenario_12_original_repo_remains_unchanged(discount_fixture):
    f = discount_fixture
    # Add an uncommitted dirty file to original repo
    dirty_file = f["repo"] / "uncommitted_user_work.txt"
    dirty_file.write_text("user notes", encoding="utf-8")

    # Capture initial commit SHA and status
    before_rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=f["repo"], check=True, capture_output=True, text=True).stdout.strip()
    original_code = (f["repo"] / "discount.py").read_text(encoding="utf-8")

    # Run full differential validation
    report = validate_package(f["repo"], f["pkg_file"], allow_local_exec=True)
    assert report.overall_passed is True

    # Assert original repo is completely identical
    after_rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=f["repo"], check=True, capture_output=True, text=True).stdout.strip()
    assert before_rev == after_rev

    after_code = (f["repo"] / "discount.py").read_text(encoding="utf-8")
    assert original_code == after_code

    assert dirty_file.exists()
    assert dirty_file.read_text(encoding="utf-8") == "user notes"
