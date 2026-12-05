"""
Evaluation Runner for CodeForge Evaluation Subsystem.
Orchestrates the complete candidate evaluation lifecycle:
1. Task eligibility verification
2. Public task specification presentation (sanitized)
3. Candidate coding agent execution
4. Candidate patch syntax, scope, and security validation
5. Hidden test execution in isolated sandbox (Docker fail-closed / local opt-in)
6. Result classification and attempt recording
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import shlex
import time
import uuid

from codeforge.evaluation.agent_registry import AgentRegistry, default_registry
from codeforge.evaluation.exceptions import (
    AgentExecutionError,
    AgentRegistrationError,
    EvaluationError,
    InvalidPatchError,
    SandboxExecutionError,
    TaskIneligibleError,
    WorkspaceIsolationError,
)
from codeforge.evaluation.models import (
    AgentExecutionResult,
    AgentInvocationConfig,
    AttemptRecord,
    CandidateTaskPackage,
    EvaluationRunConfig,
    EvaluationStatus,
    TaskEvaluationSummary,
)
from codeforge.evaluation.patch_collector import PatchCollector
from codeforge.evaluation.policy import EvaluationPolicy
from codeforge.evaluation.task_presenter import TaskPresenter, HiddenEvaluationArtifacts
from codeforge.evaluation.workspace import CandidateWorkspaceManager
from codeforge.execution import LocalExecutionBackend
from codeforge.models import CheckKind, CommandSpec, ValidationPhase

logger = logging.getLogger(__name__)


class EvaluationRunner:
    """
    Coordinates agent invocation, candidate workspace isolation,
    patch collection, and sandbox test execution.
    """

    def __init__(
        self,
        agent_registry: AgentRegistry | None = None,
        policy: EvaluationPolicy | None = None,
        workspace_base: Path | None = None,
    ):
        self.agent_registry = agent_registry or default_registry
        self.policy = policy or EvaluationPolicy()
        self.task_presenter = TaskPresenter()
        self.patch_collector = PatchCollector(self.policy)
        self.workspace_mgr = CandidateWorkspaceManager(workspace_base)

    def evaluate_attempt(
        self,
        task_dir: Path,
        base_repo_path: Path | None = None,
        agent_id: str = "mock",
        attempt_number: int = 1,
        config: AgentInvocationConfig | None = None,
        allow_local_exec: bool = False,
    ) -> AttemptRecord:
        """
        Executes a single evaluation attempt for a task package.
        """
        attempt_id = f"att-{uuid.uuid4().hex[:10]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        total_start = time.monotonic()

        # 1. Step 1 & 2: Task eligibility and public/hidden preparation
        try:
            candidate_pkg, hidden_artifacts = self.task_presenter.prepare(
                task_dir=task_dir,
                repo_dir=base_repo_path,
            )
        except Exception as exc:
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=task_dir.name,
                attempt_number=attempt_number,
                status=EvaluationStatus.TASK_INVALID,
                agent_id=agent_id,
                agent_version="unknown",
                duration_seconds=0.0,
                agent_duration_seconds=0.0,
                validation_duration_seconds=0.0,
                diagnostics=f"Task presentation failed: {exc}",
                evaluated_at=now_iso,
            )

        # 2. Get registered agent adapter
        try:
            adapter = self.agent_registry.get(agent_id)
        except AgentRegistrationError as exc:
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.AGENT_ERROR,
                agent_id=agent_id,
                agent_version="unknown",
                duration_seconds=0.0,
                agent_duration_seconds=0.0,
                validation_duration_seconds=0.0,
                diagnostics=f"Agent registration error: {exc}",
                evaluated_at=now_iso,
            )

        effective_config = config or AgentInvocationConfig(
            agent_id=agent_id,
            agent_version=adapter.version,
            timeout_seconds=self.policy.default_timeout_seconds,
            is_mock=adapter.is_mock,
        )

        # 3. Step 3: Agent execution against a disposable candidate workspace
        agent_start = time.monotonic()
        try:
            with self.workspace_mgr.session(
                base_repo_path=base_repo_path,
                commit_sha=candidate_pkg.repo_commit_sha,
                task_id=f"agent-{candidate_pkg.task_id}",
            ) as agent_ws:
                agent_res: AgentExecutionResult = adapter.execute(
                    task=candidate_pkg,
                    workspace_dir=agent_ws,
                    config=effective_config,
                    policy=self.policy,
                )
        except Exception as exc:
            agent_duration = time.monotonic() - agent_start
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.AGENT_ERROR,
                agent_id=agent_id,
                agent_version=adapter.version,
                duration_seconds=round(time.monotonic() - total_start, 3),
                agent_duration_seconds=round(agent_duration, 3),
                validation_duration_seconds=0.0,
                diagnostics=f"Agent execution crashed: {exc}",
                is_mock=adapter.is_mock,
                evaluated_at=now_iso,
            )

        agent_duration = agent_res.duration_seconds

        # 4. Handle agent timeout, crash, or missing patch
        if agent_res.timed_out:
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.AGENT_TIMEOUT,
                agent_id=agent_id,
                agent_version=adapter.version,
                duration_seconds=round(time.monotonic() - total_start, 3),
                agent_duration_seconds=round(agent_duration, 3),
                validation_duration_seconds=0.0,
                exit_code=agent_res.exit_code,
                diagnostics=agent_res.error_message or "Agent exceeded timeout.",
                is_mock=adapter.is_mock,
                evaluated_at=now_iso,
            )

        if agent_res.exit_code != 0:
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.AGENT_ERROR,
                agent_id=agent_id,
                agent_version=adapter.version,
                duration_seconds=round(time.monotonic() - total_start, 3),
                agent_duration_seconds=round(agent_duration, 3),
                validation_duration_seconds=0.0,
                exit_code=agent_res.exit_code,
                diagnostics=agent_res.error_message or agent_res.stderr or f"Exit code {agent_res.exit_code}",
                is_mock=adapter.is_mock,
                evaluated_at=now_iso,
            )

        # 5. Step 4: Validate candidate patch syntax & scope
        try:
            patch_info = self.patch_collector.validate_and_parse(agent_res.patch_diff)
        except InvalidPatchError as exc:
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.INVALID_PATCH,
                agent_id=agent_id,
                agent_version=adapter.version,
                duration_seconds=round(time.monotonic() - total_start, 3),
                agent_duration_seconds=round(agent_duration, 3),
                validation_duration_seconds=0.0,
                diagnostics=str(exc),
                is_mock=adapter.is_mock,
                evaluated_at=now_iso,
            )

        # 6. Step 5: Execute candidate solution with hidden tests in isolation
        val_start = time.monotonic()
        test_summary: dict[str, Any] = {}
        provenance = "local_worktree"

        try:
            with self.workspace_mgr.session(
                base_repo_path=base_repo_path,
                commit_sha=candidate_pkg.repo_commit_sha,
                task_id=f"val-{candidate_pkg.task_id}",
            ) as val_ws:
                # Apply candidate patch
                self.workspace_mgr.apply_candidate_patch(val_ws, patch_info.patch_diff)

                # Inject hidden test files into candidate workspace
                for rel_path, content in hidden_artifacts.test_files.items():
                    target_file = val_ws / rel_path
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    target_file.write_text(content, encoding="utf-8")

                # Parse test command
                test_cmd_str = hidden_artifacts.test_command or "pytest"
                cmd_argv = shlex.split(test_cmd_str)
                cmd_spec = CommandSpec(
                    name="candidate_feature_tests",
                    kind=CheckKind.FEATURE,
                    argv=cmd_argv,
                    timeout_seconds=self.policy.validate_timeout(effective_config.timeout_seconds),
                )

                if allow_local_exec:
                    local_backend = LocalExecutionBackend(allow_local_exec=True)
                    cmd_res = local_backend.execute(
                        command=cmd_spec,
                        cwd=val_ws,
                        phase=ValidationPhase.POST_PATCH,
                        expected_outcome="pass",
                    )
                    provenance = "local_worktree"
                else:
                    # FAIL-CLOSED: host execution not authorized
                    val_duration = time.monotonic() - val_start
                    return AttemptRecord(
                        attempt_id=attempt_id,
                        task_id=candidate_pkg.task_id,
                        attempt_number=attempt_number,
                        status=EvaluationStatus.BLOCKED,
                        agent_id=agent_id,
                        agent_version=adapter.version,
                        duration_seconds=round(time.monotonic() - total_start, 3),
                        agent_duration_seconds=round(agent_duration, 3),
                        validation_duration_seconds=round(val_duration, 3),
                        candidate_patch_diff=patch_info.patch_diff,
                        candidate_patch_sha256=patch_info.sha256,
                        changed_files=patch_info.changed_files,
                        diagnostics="Blocked: local execution requires --allow-local-exec.",
                        sandbox_provenance="blocked",
                        is_mock=adapter.is_mock,
                        evaluated_at=now_iso,
                    )

                val_duration = time.monotonic() - val_start
                test_summary = {
                    "exit_code": cmd_res.exit_code,
                    "status": cmd_res.status.value,
                    "stdout_chars": len(cmd_res.stdout),
                    "stderr_chars": len(cmd_res.stderr),
                }

                # Step 6: Result Classification
                if cmd_res.exit_code == 0:
                    status = EvaluationStatus.PASSED
                else:
                    status = EvaluationStatus.FAILED_TESTS

                return AttemptRecord(
                    attempt_id=attempt_id,
                    task_id=candidate_pkg.task_id,
                    attempt_number=attempt_number,
                    status=status,
                    agent_id=agent_id,
                    agent_version=adapter.version,
                    duration_seconds=round(time.monotonic() - total_start, 3),
                    agent_duration_seconds=round(agent_duration, 3),
                    validation_duration_seconds=round(val_duration, 3),
                    candidate_patch_diff=patch_info.patch_diff,
                    candidate_patch_sha256=patch_info.sha256,
                    changed_files=patch_info.changed_files,
                    test_summary=test_summary,
                    exit_code=cmd_res.exit_code,
                    diagnostics=cmd_res.stderr if cmd_res.exit_code != 0 else None,
                    sandbox_provenance=provenance,
                    is_mock=adapter.is_mock,
                    evaluated_at=now_iso,
                )

        except Exception as exc:
            val_duration = time.monotonic() - val_start
            return AttemptRecord(
                attempt_id=attempt_id,
                task_id=candidate_pkg.task_id,
                attempt_number=attempt_number,
                status=EvaluationStatus.SANDBOX_ERROR,
                agent_id=agent_id,
                agent_version=adapter.version,
                duration_seconds=round(time.monotonic() - total_start, 3),
                agent_duration_seconds=round(agent_duration, 3),
                validation_duration_seconds=round(val_duration, 3),
                candidate_patch_diff=patch_info.patch_diff,
                candidate_patch_sha256=patch_info.sha256,
                changed_files=patch_info.changed_files,
                diagnostics=f"Validation execution failed: {exc}",
                sandbox_provenance=provenance,
                is_mock=adapter.is_mock,
                evaluated_at=now_iso,
            )

    def evaluate_task(
        self,
        task_dir: Path,
        base_repo_path: Path | None = None,
        agent_id: str = "mock",
        attempts_count: int = 1,
        config: AgentInvocationConfig | None = None,
        allow_local_exec: bool = False,
    ) -> TaskEvaluationSummary:
        """
        Evaluates a task package across multiple independent attempts.
        """
        task_path = Path(task_dir).resolve()
        task_id = task_path.name
        attempts: list[AttemptRecord] = []
        passed_count = 0

        for attempt_idx in range(1, attempts_count + 1):
            att_rec = self.evaluate_attempt(
                task_dir=task_path,
                base_repo_path=base_repo_path,
                agent_id=agent_id,
                attempt_number=attempt_idx,
                config=config,
                allow_local_exec=allow_local_exec,
            )
            attempts.append(att_rec)
            if att_rec.status in (EvaluationStatus.PASSED, EvaluationStatus.UNSAFE_LOCAL):
                passed_count += 1

        is_passed = passed_count > 0

        # Determine dominant status
        if is_passed:
            final_status = EvaluationStatus.PASSED if any(a.status == EvaluationStatus.PASSED for a in attempts) else EvaluationStatus.UNSAFE_LOCAL
        else:
            final_status = attempts[-1].status if attempts else EvaluationStatus.TASK_INVALID

        return TaskEvaluationSummary(
            task_id=task_id,
            attempts_count=len(attempts),
            passed_count=passed_count,
            is_passed=is_passed,
            status=final_status,
            attempts=attempts,
        )
