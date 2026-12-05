import subprocess
from pathlib import Path
import pytest

from codeforge.staging import (
    safe_resolve_relative_path,
    stage_tests_into_worktree,
    check_patch_applicability,
    apply_patch_to_worktree,
    PathTraversalError,
    MissingArtifactError,
)

def test_safe_resolve_rejects_path_traversal(tmp_path: Path):
    package_dir = tmp_path / "package"
    package_dir.mkdir()
    package_file = package_dir / "task.json"
    package_file.write_text("{}", encoding="utf-8")

    # Target outside package directory
    with pytest.raises(PathTraversalError):
        safe_resolve_relative_path(package_file, "../outside.patch", must_exist=False)


def test_safe_resolve_missing_file_raises_error(tmp_path: Path):
    package_dir = tmp_path / "package"
    package_dir.mkdir()
    package_file = package_dir / "task.json"
    package_file.write_text("{}", encoding="utf-8")

    with pytest.raises(MissingArtifactError):
        safe_resolve_relative_path(package_file, "nonexistent.patch", must_exist=True)


def test_safe_resolve_success(tmp_path: Path):
    package_dir = tmp_path / "package"
    package_dir.mkdir()
    package_file = package_dir / "task.json"
    package_file.write_text("{}", encoding="utf-8")

    patch_file = package_dir / "solution.patch"
    patch_file.write_text("patch content", encoding="utf-8")

    resolved = safe_resolve_relative_path(package_file, "solution.patch", must_exist=True)
    assert resolved == patch_file.resolve()


def test_stage_tests_into_worktree(tmp_path: Path):
    source_tests = tmp_path / "src_tests"
    source_tests.mkdir()
    (source_tests / "test_a.py").write_text("assert True", encoding="utf-8")

    worktree = tmp_path / "worktree"
    worktree.mkdir()

    dest = stage_tests_into_worktree(source_tests, worktree, destination_subpath="tests/generated")
    assert dest.exists()
    assert (dest / "test_a.py").exists()
    assert (dest / "test_a.py").read_text(encoding="utf-8") == "assert True"


def test_patch_application_in_git_worktree(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, check=True)

    target_file = repo / "feature.py"
    target_file.write_text("def fn(): return 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "feature.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)

    # Valid patch
    patch_file = tmp_path / "feature.patch"
    patch_file.write_text(
        "--- a/feature.py\n+++ b/feature.py\n@@ -1 +1 @@\n-def fn(): return 1\n+def fn(): return 2\n",
        encoding="utf-8",
    )

    applicable, msg = check_patch_applicability(repo, patch_file)
    assert applicable is True

    applied, msg = apply_patch_to_worktree(repo, patch_file)
    assert applied is True
    assert target_file.read_text(encoding="utf-8") == "def fn(): return 2\n"


def test_patch_application_failure_on_mismatch(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, check=True)

    target_file = repo / "feature.py"
    target_file.write_text("completely different content\n", encoding="utf-8")
    subprocess.run(["git", "add", "feature.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)

    patch_file = tmp_path / "bad.patch"
    patch_file.write_text(
        "--- a/feature.py\n+++ b/feature.py\n@@ -1 +1 @@\n-def fn(): return 1\n+def fn(): return 2\n",
        encoding="utf-8",
    )

    applicable, msg = check_patch_applicability(repo, patch_file)
    assert applicable is False

    applied, msg = apply_patch_to_worktree(repo, patch_file)
    assert applied is False
    assert "Patch cannot be applied cleanly" in msg
