"""
Unit and Integration Tests for EvaluationRunner and PatchCollector:
Patch validation, security checks, agent execution, fail-closed Docker semantics,
and result classification.
"""

from pathlib import Path
import pytest

from codeforge.evaluation.evaluation_runner import EvaluationRunner
from codeforge.evaluation.exceptions import InvalidPatchError
from codeforge.evaluation.models import (
    AgentInvocationConfig,
    EvaluationStatus,
)
from codeforge.evaluation.patch_collector import PatchCollector
from conftest import create_synthetic_task_package


def test_patch_collector_valid_patch():
    """Valid unified diff is parsed cleanly with correct statistics and SHA256."""
    collector = PatchCollector()
    diff = (
        "--- a/src/cache.py\n"
        "+++ b/src/cache.py\n"
        "@@ -1,3 +1,4 @@\n"
        " class Cache:\n"
        "-    pass\n"
        "+    def get(self, key):\n"
        "+        return None\n"
    )
    info = collector.validate_and_parse(diff)
    assert info.changed_files == ["src/cache.py"]
    assert info.added_lines == 2
    assert info.deleted_lines == 1
    assert len(info.sha256) == 64


def test_patch_collector_security_violations():
    """Rejects empty patches, path traversals, and evaluator artifact overwrites."""
    collector = PatchCollector()

    # Empty
    with pytest.raises(InvalidPatchError):
        collector.validate_and_parse("   ")

    # Path traversal
    bad_diff_traversal = (
        "--- a/../../etc/passwd\n"
        "+++ b/../../etc/passwd\n"
        "@@ -1 +1 @@\n"
        "+root:x:0:0:::\n"
    )
    with pytest.raises(InvalidPatchError):
        collector.validate_and_parse(bad_diff_traversal)

    # Overwriting evaluator artifact
    bad_diff_eval = (
        "--- a/validation.json\n"
        "+++ b/validation.json\n"
        "@@ -1 +1 @@\n"
        "+{fake}\n"
    )
    with pytest.raises(InvalidPatchError):
        collector.validate_and_parse(bad_diff_eval)


def test_evaluation_runner_mock_agent_timeout(tmp_path: Path):
    """Mock agent timeout produces AGENT_TIMEOUT status and records duration."""
    pkg_dir = create_synthetic_task_package(tmp_path, task_id="to-eval-001")
    runner = EvaluationRunner()

    config = AgentInvocationConfig(
        agent_id="mock",
        mock_scenario="timeout",
        timeout_seconds=5,
    )
    attempt = runner.evaluate_attempt(
        task_dir=pkg_dir,
        agent_id="mock",
        config=config,
    )
    assert attempt.status == EvaluationStatus.AGENT_TIMEOUT
    assert attempt.exit_code == 124


def test_evaluation_runner_mock_agent_error(tmp_path: Path):
    """Mock agent crash produces AGENT_ERROR status."""
    pkg_dir = create_synthetic_task_package(tmp_path, task_id="err-eval-001")
    runner = EvaluationRunner()

    config = AgentInvocationConfig(agent_id="mock", mock_scenario="error")
    attempt = runner.evaluate_attempt(
        task_dir=pkg_dir,
        agent_id="mock",
        config=config,
    )
    assert attempt.status == EvaluationStatus.AGENT_ERROR
    assert attempt.exit_code == 1


def test_evaluation_runner_blocked_without_local_exec(tmp_path: Path):
    """
    Without --allow-local-exec, evaluation fails closed cleanly with status=BLOCKED.
    """
    pkg_dir = create_synthetic_task_package(tmp_path, task_id="blk-eval-001")
    runner = EvaluationRunner()

    attempt = runner.evaluate_attempt(
        task_dir=pkg_dir,
        agent_id="mock",
        allow_local_exec=False,
    )
    assert attempt.status == EvaluationStatus.BLOCKED
    assert "Blocked: local execution requires --allow-local-exec" in str(attempt.diagnostics)


def test_evaluation_runner_local_exec_and_task_summary(tmp_path: Path):
    """
    With allow_local_exec=True, evaluation executes locally inside isolated Git worktrees.
    evaluate_task aggregates multiple attempts correctly.
    """
    # Create synthetic package
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="local-eval-001",
        is_docker_verified=True,
    )

    # Predefined valid patch matching synthetic test
    # synthetic test in conftest: def test_feature_xyz(tmp_path): ...
    runner = EvaluationRunner()
    config = AgentInvocationConfig(agent_id="mock", mock_scenario="correct")

    summary = runner.evaluate_task(
        task_dir=pkg_dir,
        agent_id="mock",
        attempts_count=2,
        config=config,
        allow_local_exec=True,
    )

    assert summary.task_id == pkg_dir.name
    assert summary.attempts_count == 2
    assert len(summary.attempts) == 2
    for att in summary.attempts:
        assert att.sandbox_provenance == "local_worktree"
