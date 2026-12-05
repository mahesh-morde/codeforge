"""
Phase 7 Final Security & Integrity Audit Tests for CodeForge.

Verifies:
1. GenericCommandAgent environment scrubbing, timeout, and host boundary constraints.
2. Hidden test and reference patch strict non-leakage.
3. Pass@k mathematical correctness with unequal attempt counts and infrastructure failure handling.
4. Evaluation artifact integrity: unexpected files, modified files, deleted files, path traversal in manifests.
5. Workspace isolation, symlink containment, and -p1/-p0 patch application safety.
"""

import hashlib
import json
from pathlib import Path
import pytest

from codeforge.evaluation.adapters.command_agent import GenericCommandAgent
from codeforge.evaluation.adapters.mock_agent import MockAgent
from codeforge.evaluation.metrics import MetricsEngine, compute_pass_at_k
from codeforge.evaluation.models import (
    AgentInvocationConfig,
    AttemptRecord,
    CandidateTaskPackage,
    EvaluationManifest,
    EvaluationMetrics,
    EvaluationRunConfig,
    EvaluationStatus,
    TaskEvaluationSummary,
)
from codeforge.evaluation.patch_collector import PatchCollector
from codeforge.evaluation.policy import EvaluationPolicy
from codeforge.evaluation.reproducibility import (
    EvaluationArtifactManager,
    EvaluationVerifier,
)
from codeforge.evaluation.task_presenter import TaskPresenter
from codeforge.evaluation.workspace import CandidateWorkspaceManager


# ==============================================================================
# 1. GenericCommandAgent Execution Boundary Tests
# ==============================================================================

def test_command_agent_environment_sanitization():
    """Confirms policy sanitization drops sensitive environment tokens."""
    policy = EvaluationPolicy()
    dirty_env = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/Users/test",
        "AWS_SECRET_ACCESS_KEY": "super-secret-key-12345",
        "OPENAI_API_KEY": "sk-secret-token-abcdef",
        "AUTH_HEADER": "Bearer secret",
        "CUSTOM_VAR": "harmless_value",
    }
    clean = policy.sanitize_environment(base_env=dirty_env, extra_env={"EXTRA_TOKEN": "bad", "ALLOWED_PARAM": "good"})

    assert "PATH" in clean
    assert "HOME" in clean
    # Secret tokens in base_env must not be in allowed_env_vars
    assert "AWS_SECRET_ACCESS_KEY" not in clean
    assert "OPENAI_API_KEY" not in clean
    assert "AUTH_HEADER" not in clean
    # Forbidden substrings in extra_env must be dropped
    assert "EXTRA_TOKEN" not in clean
    assert clean["ALLOWED_PARAM"] == "good"


def test_command_agent_timeout_enforcement(tmp_path: Path):
    """Verifies that an external command exceeding timeout is cleanly aborted."""
    agent = GenericCommandAgent(
        agent_id="test-timeout-cmd",
        executable_path="python3",
        default_args=["-c", "import time; time.sleep(10)"],
    )
    policy = EvaluationPolicy(min_timeout_seconds=1, default_timeout_seconds=1)
    task = CandidateTaskPackage(
        task_id="timeout-task-001",
        problem_statement="Test timeout",
        repo_commit_sha="HEAD",
    )
    config = AgentInvocationConfig(
        agent_id="test-timeout-cmd",
        timeout_seconds=1,
    )

    res = agent.execute(task, tmp_path, config, policy)
    assert res.timed_out is True
    assert res.exit_code == 124
    assert "exceeded execution timeout" in (res.error_message or "")


# ==============================================================================
# 2. Hidden Test & Reference Solution Non-Leakage
# ==============================================================================

def test_hidden_artifacts_never_leak_into_candidate_package(tmp_path: Path):
    """
    Verifies that TaskPresenter completely quarantines reference patches
    and hidden test suites from CandidateTaskPackage.
    """
    task_dir = tmp_path / "task-leak-audit-001"
    task_dir.mkdir()
    (task_dir / "task.json").write_text(
        json.dumps({
            "task_id": "task-leak-audit-001",
            "problem_statement": "Implement reverse_string function.",
            "requirements": ["Return reversed string"],
            "acceptance_criteria": ["reverse_string('abc') == 'cba'"],
            "constraints": ["No external libraries"],
            "base_commit_sha": "abc1234567890",
        })
    )
    (task_dir / "reference.patch").write_text("--- a/foo.py\n+++ b/foo.py\n@@ -1 +1 @@\n-secret\n+fixed\n")
    tests_dir = task_dir / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_hidden_secret.py").write_text("def test_top_secret(): assert True")

    presenter = TaskPresenter()
    candidate_pkg, hidden = presenter.prepare(task_dir)

    # 1. Candidate package must not have reference patch
    assert not hasattr(candidate_pkg, "reference_patch")
    # 2. Candidate prompt must not mention hidden test file name
    assert "test_hidden_secret.py" not in candidate_pkg.problem_statement
    assert "test_hidden_secret.py" not in " ".join(candidate_pkg.requirements)
    # 3. Hidden artifacts hold the actual secret tests
    assert "test_hidden_secret.py" in hidden.test_files
    assert hidden.reference_patch.strip() != ""


# ==============================================================================
# 3. Pass@k, Unequal Attempt Counts & Infrastructure Failures
# ==============================================================================

def test_pass_at_k_mathematical_precision():
    """Verifies edge cases in compute_pass_at_k according to Chen et al."""
    # When c == 0, Pass@k must be 0.0
    assert compute_pass_at_k(n=10, c=0, k=1) == 0.0
    assert compute_pass_at_k(n=10, c=0, k=5) == 0.0

    # When all pass (c == n), Pass@k must be 1.0
    assert compute_pass_at_k(n=10, c=10, k=1) == 1.0
    assert compute_pass_at_k(n=10, c=10, k=5) == 1.0

    # When k == 1, Pass@1 == c / n
    assert compute_pass_at_k(n=10, c=4, k=1) == 0.4

    # When n - c < k, all failure draws are impossible -> 1.0
    assert compute_pass_at_k(n=5, c=4, k=2) == 1.0  # 5-4 = 1 < 2


def test_metrics_handles_unequal_attempts_and_infra_failures():
    """
    Verifies that:
    1. Tasks with unequal attempt counts are handled gracefully.
    2. SANDBOX_ERROR and BLOCKED are classified as infrastructure failures,
       NOT as candidate agent coding failures.
    """
    engine = MetricsEngine()

    att_p1 = AttemptRecord(
        attempt_id="att-1", task_id="task-A", attempt_number=1,
        status=EvaluationStatus.PASSED, agent_id="agent-1", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        evaluated_at="2026-11-29T00:00:00Z",
    )
    att_p2 = AttemptRecord(
        attempt_id="att-2", task_id="task-A", attempt_number=2,
        status=EvaluationStatus.PASSED, agent_id="agent-1", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        evaluated_at="2026-11-29T00:00:00Z",
    )
    att_f1 = AttemptRecord(
        attempt_id="att-3", task_id="task-B", attempt_number=1,
        status=EvaluationStatus.FAILED_TESTS, agent_id="agent-1", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        evaluated_at="2026-11-29T00:00:00Z",
    )
    att_sandbox_err = AttemptRecord(
        attempt_id="att-4", task_id="task-C", attempt_number=1,
        status=EvaluationStatus.SANDBOX_ERROR, agent_id="agent-1", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        evaluated_at="2026-11-29T00:00:00Z",
    )

    summary_a = TaskEvaluationSummary(
        task_id="task-A", attempts_count=2, passed_count=2, is_passed=True,
        status=EvaluationStatus.PASSED, attempts=[att_p1, att_p2],
    )
    summary_b = TaskEvaluationSummary(
        task_id="task-B", attempts_count=1, passed_count=0, is_passed=False,
        status=EvaluationStatus.FAILED_TESTS, attempts=[att_f1],
    )
    summary_c = TaskEvaluationSummary(
        task_id="task-C", attempts_count=1, passed_count=0, is_passed=False,
        status=EvaluationStatus.SANDBOX_ERROR, attempts=[att_sandbox_err],
    )

    metrics = engine.compute_metrics([summary_a, summary_b, summary_c], k_values=[1, 2])

    assert metrics.total_tasks == 3
    # Task C is SANDBOX_ERROR (infrastructure failure) -> excluded from evaluated_tasks
    assert metrics.evaluated_tasks == 2
    assert metrics.passed_tasks == 1
    assert metrics.task_success_rate == 0.5  # 1 out of 2 valid evaluated tasks
    assert metrics.infrastructure_failure_rate == round(1 / 3, 4)

    # Pass@2: task-B has only 1 attempt, so only task-A is eligible for k=2
    assert "pass@2" in metrics.pass_at_k
    assert metrics.pass_at_k["pass@2"] == 1.0


# ==============================================================================
# 4. Evaluation Artifact Integrity & Tampering
# ==============================================================================

def test_evaluation_verifier_detects_unexpected_files(tmp_path: Path):
    """Verifies that EvaluationVerifier flags untracked / injected files in attempts or patches."""
    manager = EvaluationArtifactManager(base_output_dir=tmp_path)
    verifier = EvaluationVerifier()

    att = AttemptRecord(
        attempt_id="att-valid-01", task_id="task-1", attempt_number=1,
        status=EvaluationStatus.PASSED, agent_id="mock", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        candidate_patch_diff="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
        candidate_patch_sha256="abc",
        evaluated_at="2026-11-29T00:00:00Z",
    )
    summary = TaskEvaluationSummary(
        task_id="task-1", attempts_count=1, passed_count=1, is_passed=True,
        status=EvaluationStatus.PASSED, attempts=[att],
    )
    manifest = EvaluationManifest(
        run_id="run-tamper-test",
        evaluated_at="2026-11-29T00:00:00Z",
        dataset_id="ds-1",
        dataset_version="1.0.0",
        dataset_manifest_hash="hash1",
        dataset_content_hash="hash2",
        agent_id="mock",
        agent_version="1.0.0",
        agent_config_hash="confighash",
        sandbox_image="python:3.11-slim",
        config=EvaluationRunConfig(
            run_id="run-tamper-test", dataset_path="ds", dataset_id="ds-1",
            dataset_version="1.0.0", agent_id="mock",
        ),
        metrics=EvaluationMetrics(
            total_tasks=1, evaluated_tasks=1, passed_tasks=1, task_success_rate=1.0,
            pass_at_1=1.0, agent_error_rate=0.0, timeout_rate=0.0, invalid_patch_rate=0.0,
            mean_agent_duration_seconds=0.5, mean_validation_duration_seconds=0.5,
            mean_total_duration_seconds=1.0,
        ),
        task_summaries=[summary],
    )

    run_dir = manager.save_run(manifest)

    # Clean verification first
    clean_res = verifier.verify(run_dir)
    assert clean_res.is_valid is True
    assert len(clean_res.corrupted_files) == 0
    assert len(clean_res.unexpected_files) == 0

    # Injected rogue file in attempts/
    rogue_file = run_dir / "attempts" / "injected_backdoor.json"
    rogue_file.write_text('{"hacked": true}', encoding="utf-8")

    tampered_res = verifier.verify(run_dir)
    assert tampered_res.is_valid is False
    assert "attempts/injected_backdoor.json" in tampered_res.unexpected_files
    assert any("Unexpected untracked artifact" in err for err in tampered_res.errors)


def test_evaluation_verifier_detects_path_traversal_in_manifest(tmp_path: Path):
    """Verifies that EvaluationVerifier flags invalid path traversal entries in manifest."""
    manager = EvaluationArtifactManager(base_output_dir=tmp_path)
    verifier = EvaluationVerifier()

    manifest = EvaluationManifest(
        run_id="run-path-traversal-test",
        evaluated_at="2026-11-29T00:00:00Z",
        dataset_id="ds-1",
        dataset_version="1.0.0",
        dataset_manifest_hash="hash1",
        dataset_content_hash="hash2",
        agent_id="mock",
        agent_version="1.0.0",
        agent_config_hash="confighash",
        sandbox_image="python:3.11-slim",
        config=EvaluationRunConfig(
            run_id="run-path-traversal-test", dataset_path="ds", dataset_id="ds-1",
            dataset_version="1.0.0", agent_id="mock",
        ),
        metrics=EvaluationMetrics(
            total_tasks=1, evaluated_tasks=1, passed_tasks=1, task_success_rate=1.0,
            pass_at_1=1.0, agent_error_rate=0.0, timeout_rate=0.0, invalid_patch_rate=0.0,
            mean_agent_duration_seconds=0.5, mean_validation_duration_seconds=0.5,
            mean_total_duration_seconds=1.0,
        ),
        artifact_hashes={
            "../../etc/passwd": "dummyhash",
        },
    )

    run_dir = tmp_path / "run-path-traversal-test"
    run_dir.mkdir()
    eval_json = manifest.model_dump_json(indent=2)
    (run_dir / "evaluation.json").write_text(eval_json, encoding="utf-8")
    eval_sha = hashlib.sha256(eval_json.encode("utf-8")).hexdigest()
    (run_dir / "evaluation.sha256").write_text(f"{eval_sha}  evaluation.json\n", encoding="utf-8")

    res = verifier.verify(run_dir)
    assert res.is_valid is False
    assert any("Invalid path traversal in manifest" in err for err in res.errors)


def test_evaluation_verifier_detects_modified_and_deleted_artifacts(tmp_path: Path):
    """Verifies that tampering with artifact content or deleting files is detected."""
    manager = EvaluationArtifactManager(base_output_dir=tmp_path)
    verifier = EvaluationVerifier()

    att = AttemptRecord(
        attempt_id="att-mod-01", task_id="task-1", attempt_number=1,
        status=EvaluationStatus.PASSED, agent_id="mock", agent_version="1.0",
        duration_seconds=1.0, agent_duration_seconds=0.5, validation_duration_seconds=0.5,
        candidate_patch_diff="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
        candidate_patch_sha256="abc",
        evaluated_at="2026-11-29T00:00:00Z",
    )
    summary = TaskEvaluationSummary(
        task_id="task-1", attempts_count=1, passed_count=1, is_passed=True,
        status=EvaluationStatus.PASSED, attempts=[att],
    )
    manifest = EvaluationManifest(
        run_id="run-mod-del-test",
        evaluated_at="2026-11-29T00:00:00Z",
        dataset_id="ds-1",
        dataset_version="1.0.0",
        dataset_manifest_hash="hash1",
        dataset_content_hash="hash2",
        agent_id="mock",
        agent_version="1.0.0",
        agent_config_hash="confighash",
        sandbox_image="python:3.11-slim",
        config=EvaluationRunConfig(
            run_id="run-mod-del-test", dataset_path="ds", dataset_id="ds-1",
            dataset_version="1.0.0", agent_id="mock",
        ),
        metrics=EvaluationMetrics(
            total_tasks=1, evaluated_tasks=1, passed_tasks=1, task_success_rate=1.0,
            pass_at_1=1.0, agent_error_rate=0.0, timeout_rate=0.0, invalid_patch_rate=0.0,
            mean_agent_duration_seconds=0.5, mean_validation_duration_seconds=0.5,
            mean_total_duration_seconds=1.0,
        ),
        task_summaries=[summary],
    )

    run_dir = manager.save_run(manifest)

    # 1. Test modified artifact
    att_file = run_dir / "attempts" / "att-mod-01.json"
    att_file.write_text('{"tampered": true}', encoding="utf-8")
    mod_res = verifier.verify(run_dir)
    assert mod_res.is_valid is False
    assert "attempts/att-mod-01.json" in mod_res.corrupted_files

    # 2. Test deleted artifact
    att_file.unlink()
    del_res = verifier.verify(run_dir)
    assert del_res.is_valid is False
    assert "attempts/att-mod-01.json" in del_res.missing_files

    # 3. Test modified evaluation.json
    eval_file = run_dir / "evaluation.json"
    eval_file.write_text('{"tampered_manifest": true}', encoding="utf-8")
    eval_tamper_res = verifier.verify(run_dir)
    assert eval_tamper_res.is_valid is False
    assert eval_tamper_res.manifest_sha256_match is False


# ==============================================================================
# 5. Candidate Patch & Workspace Security Tests
# ==============================================================================

def test_patch_collector_rejects_dangerous_paths_prior_to_fallback():
    """
    Verifies that PatchCollector rejects path traversals (..) and .git/ writes
    regardless of -p1 or -p0 diff header prefixes.
    """
    collector = PatchCollector()

    # Traversal in -p1 diff
    p1_diff = "--- a/../etc/passwd\n+++ b/../etc/passwd\n@@ -1 +1 @@\n-root\n+hacked\n"
    with pytest.raises(Exception) as exc1:
        collector.validate_and_parse(p1_diff)
    assert "path traversal" in str(exc1.value)

    # Traversal in -p0 diff
    p0_diff = "--- ../etc/passwd\n+++ ../etc/passwd\n@@ -1 +1 @@\n-root\n+hacked\n"
    with pytest.raises(Exception) as exc2:
        collector.validate_and_parse(p0_diff)
    assert "path traversal" in str(exc2.value)

    # .git internal modification
    git_diff = "--- a/.git/config\n+++ b/.git/config\n@@ -1 +1 @@\n-safe\n+exploit\n"
    with pytest.raises(Exception) as exc3:
        collector.validate_and_parse(git_diff)
    assert ".git internal directory" in str(exc3.value)


def test_workspace_symlink_containment_audit(tmp_path: Path):
    """Verifies that CandidateWorkspaceManager detects and rejects escaping symlinks."""
    ws_mgr = CandidateWorkspaceManager(workspace_base=tmp_path)
    safe_ws = tmp_path / "safe-ws"
    safe_ws.mkdir()
    (safe_ws / "internal.py").write_text("x = 1")

    # Internal symlink is safe
    (safe_ws / "link_internal.py").symlink_to(safe_ws / "internal.py")
    ws_mgr._audit_symlinks(safe_ws)  # Should not raise

    # Escaping symlink targets outside workspace
    outside_file = tmp_path / "outside.txt"
    outside_file.write_text("external")
    (safe_ws / "link_external.txt").symlink_to(outside_file)

    with pytest.raises(Exception) as exc:
        ws_mgr._audit_symlinks(safe_ws)
    assert "Path traversal detected" in str(exc.value)

