"""
Security and Leak-Prevention Tests for Task Presentation.
MANDATORY REQUIREMENT: Proves that reference patches, hidden feature tests,
and regression test suites CANNOT leak into candidate-facing packages or agent prompts.
"""

import json
from pathlib import Path
import pytest

from codeforge.evaluation.task_presenter import TaskPresenter, HiddenEvaluationArtifacts
from codeforge.evaluation.models import CandidateTaskPackage
from conftest import create_synthetic_task_package


def test_task_presenter_strict_isolation(tmp_path: Path):
    """
    Guarantees that public CandidateTaskPackage strictly excludes:
    - Reference patch content
    - Hidden test code and test assertions
    - Internal validation reports or answer keys
    """
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="sec-leak-test-001",
        problem_statement="Implement a cache eviction strategy using least recently used ordering.",
        is_docker_verified=True,
    )

    presenter = TaskPresenter()
    candidate_pkg, hidden_artifacts = presenter.prepare(pkg_dir)

    # 1. Public package checks
    assert isinstance(candidate_pkg, CandidateTaskPackage)
    assert "sec-leak-test-001" in candidate_pkg.task_id
    assert "cache eviction" in candidate_pkg.problem_statement
    assert candidate_pkg.difficulty in ("easy", "medium", "hard")
    assert candidate_pkg.runtime == "python:3.11-slim"

    # Dump the public candidate package to dict and JSON string
    public_dict = candidate_pkg.model_dump()
    public_json = json.dumps(public_dict)

    # 2. Strict Leak Prevention Asserts
    # Reference patch must NOT be anywhere in public fields
    assert "reference_patch" not in public_dict
    assert "diff" not in public_dict
    assert "+# Simulated patch implementation" not in public_json
    assert "def test_feature_" not in public_json
    assert "def test_regression_" not in public_json
    assert "validation.json" not in public_json

    # 3. Private artifacts checks
    assert isinstance(hidden_artifacts, HiddenEvaluationArtifacts)
    assert "sec-leak-test-001" in hidden_artifacts.task_id
    assert len(hidden_artifacts.reference_patch) > 0
    assert len(hidden_artifacts.test_files) > 0
    # Confirm private artifacts actually contain the test content
    assert any("test_" in name for name in hidden_artifacts.test_files)


def test_task_presenter_missing_manifest_raises(tmp_path: Path):
    """Attempting to prepare a task from an empty directory raises TaskIneligibleError."""
    from codeforge.evaluation.exceptions import TaskIneligibleError

    empty_dir = tmp_path / "empty_task"
    empty_dir.mkdir()
    presenter = TaskPresenter()

    with pytest.raises(TaskIneligibleError):
        presenter.prepare(empty_dir)


def test_task_presenter_alternate_manifest_structures(tmp_path: Path):
    """TaskPresenter handles raw package formats with target_files and dict reference_patch."""
    task_dir = tmp_path / "custom_task"
    task_dir.mkdir()

    manifest_data = {
        "task_id": "alt-task-001",
        "task_spec": {
            "problem_statement": "Alternative task specification format.",
            "target_files": ["lib/solver.py"],
            "difficulty": "hard",
        },
        "reference_patch": {
            "diff": "--- a/lib/solver.py\n+++ b/lib/solver.py\n@@ -1 +1 @@\n-1\n+2\n",
        },
        "tests_path": "tests",
    }
    (task_dir / "task.json").write_text(json.dumps(manifest_data), encoding="utf-8")
    tests_dir = task_dir / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_alt.py").write_text("def test_alt(): pass\n", encoding="utf-8")

    presenter = TaskPresenter()
    cand, hidden = presenter.prepare(task_dir)

    assert cand.task_id == "alt-task-001"
    assert cand.files_available == ["lib/solver.py"]
    assert "--- a/lib/solver.py" in hidden.reference_patch
    assert "test_alt.py" in hidden.test_files

