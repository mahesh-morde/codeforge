import logging
import time
from pathlib import Path
from typing import Any, Literal

from codeforge.execution import (
    ExecutionBackend,
    LocalExecutionBackend,
    SecurityError,
)
from codeforge.models import (
    CheckKind,
    CommandResult,
    CommandSpec,
    PatchResult,
    TaskPackage,
    ValidationPhase,
    ValidationReport,
)
from codeforge.repository import git_revision, stable_json_sha256
from codeforge.staging import (
    MissingArtifactError,
    PathTraversalError,
    StagingError,
    apply_patch_to_worktree,
    safe_resolve_relative_path,
    stage_tests_into_worktree,
)
from codeforge.worktree import GitWorktreeManager, WorktreeError

logger = logging.getLogger(__name__)

REQUIRED_GATES = {CheckKind.BASELINE, CheckKind.FEATURE, CheckKind.REGRESSION}


def package_sha256(package: TaskPackage) -> str:
    """Computes deterministic SHA256 hash of a TaskPackage using stable_json_sha256."""
    payload = package.model_dump(mode="json", exclude_none=True)
    return stable_json_sha256(payload)


def run_command(
    repo: Path,
    command: CommandSpec,
    backend: ExecutionBackend | None = None,
    phase: ValidationPhase = ValidationPhase.PRE_PATCH,
    expected_outcome: Literal["pass", "fail"] = "pass",
) -> CommandResult:
    """Executes a single command using the provided execution backend (defaults to LocalExecutionBackend)."""
    exec_backend = backend or LocalExecutionBackend(allow_local_exec=True)
    return exec_backend.execute(
        command=command,
        cwd=repo,
        phase=phase,
        expected_outcome=expected_outcome,
    )


def validate_package(
    repo_path: str | Path,
    package_path: str | Path,
    backend: ExecutionBackend | None = None,
    allow_local_exec: bool = False,
    workspace_base: str | Path | None = None,
) -> ValidationReport:
    """
    Executes genuine two-phase differential validation using isolated Git worktrees.
    
    PHASE A: BASELINE VALIDATION (Pre-patch)
    - Creates isolated baseline worktree from repository HEAD commit.
    - Stages generated feature tests.
    - Executes baseline checks -> EXPECTED: PASS
    - Executes feature checks -> EXPECTED: FAIL (proves issue is not already solved)
    
    PHASE B: REFERENCE SOLUTION VALIDATION (Post-patch)
    - Creates independent reference worktree from the same commit.
    - Stages generated feature tests.
    - Applies reference patch.
    - Executes baseline checks -> EXPECTED: PASS
    - Executes feature checks -> EXPECTED: PASS (proves patch resolves issue)
    - Executes regression checks -> EXPECTED: PASS (proves no regressions introduced)
    
    OVERALL SUCCESS:
    Every gate must match its expected outcome. Any discrepancy fails validation.
    All worktrees are strictly guaranteed to be removed upon completion or failure.
    The original repository is never modified.
    """
    repo = Path(repo_path).resolve()
    pkg_file = Path(package_path).resolve()

    if not pkg_file.exists():
        raise FileNotFoundError(f"Task package file not found: {pkg_file}")

    package = TaskPackage.model_validate_json(pkg_file.read_text(encoding="utf-8"))
    pkg_hash = package_sha256(package)
    repo_commit = git_revision(repo)

    exec_backend = backend if backend is not None else LocalExecutionBackend(allow_local_exec=allow_local_exec)
    backend_name = "local" if isinstance(exec_backend, LocalExecutionBackend) else "custom"

    # Check for presence of required gates in command definitions
    present_gates = {cmd.kind for cmd in package.commands}
    missing_gates = REQUIRED_GATES - present_gates

    limitations: list[str] = []
    if missing_gates:
        limitations.append(
            "Missing gates in task package: " + ", ".join(sorted(x.value for x in missing_gates))
        )

    baseline_cmds = [c for c in package.commands if c.kind == CheckKind.BASELINE]
    feature_cmds = [c for c in package.commands if c.kind == CheckKind.FEATURE]
    regression_cmds = [c for c in package.commands if c.kind == CheckKind.REGRESSION]

    all_results: list[CommandResult] = []
    gate_summary: dict[str, bool] = {}
    failure_reasons: list[str] = []
    patch_result: PatchResult | None = None

    baseline_wt_recorded: str | None = None
    reference_wt_recorded: str | None = None

    try:
        with GitWorktreeManager(repo, workspace_base=workspace_base) as manager:
            repo_commit = manager.verify_repository()

            # Resolve staged tests source (if provided in package)
            tests_source: Path | None = None
            if package.tests_path:
                try:
                    tests_source = safe_resolve_relative_path(
                        pkg_file, package.tests_path, must_exist=True
                    )
                except StagingError as exc:
                    failure_reasons.append(f"Failed resolving tests path: {exc}")

            # ================================================================
            # PHASE A: BASELINE VALIDATION (Pre-patch)
            # ================================================================
            baseline_wt = manager.create_worktree(commit=repo_commit, prefix="baseline-")
            baseline_wt_recorded = str(baseline_wt)

            if tests_source:
                stage_tests_into_worktree(
                    tests_source, baseline_wt, destination_subpath=package.tests_path
                )

            # 1. Baseline tests must PASS before patch
            for cmd in baseline_cmds:
                res = exec_backend.execute(
                    cmd, cwd=baseline_wt, phase=ValidationPhase.PRE_PATCH, expected_outcome="pass"
                )
                all_results.append(res)
                gate_key = f"pre_patch_baseline_{cmd.name}"
                gate_summary[gate_key] = res.gate_passed
                if not res.gate_passed:
                    failure_reasons.append(
                        f"Phase A: Baseline check '{cmd.name}' failed on base repository (got {res.actual_outcome})."
                    )

            # 2. Feature tests must FAIL before patch
            for cmd in feature_cmds:
                res = exec_backend.execute(
                    cmd, cwd=baseline_wt, phase=ValidationPhase.PRE_PATCH, expected_outcome="fail"
                )
                all_results.append(res)
                gate_key = f"pre_patch_feature_{cmd.name}"
                gate_summary[gate_key] = res.gate_passed
                if not res.gate_passed:
                    if res.actual_outcome == "pass":
                        failure_reasons.append(
                            f"Phase A: Feature check '{cmd.name}' passed unexpectedly before patch application "
                            f"(functionality may already exist)."
                        )
                    else:
                        failure_reasons.append(
                            f"Phase A: Feature check '{cmd.name}' encountered execution error '{res.actual_outcome}' "
                            f"instead of expected test failure."
                        )

            # ================================================================
            # PHASE B: REFERENCE SOLUTION VALIDATION (Post-patch)
            # ================================================================
            reference_wt = manager.create_worktree(commit=repo_commit, prefix="reference-")
            reference_wt_recorded = str(reference_wt)

            if tests_source:
                stage_tests_into_worktree(
                    tests_source, reference_wt, destination_subpath=package.tests_path
                )

            # Apply reference patch
            if package.reference_patch:
                try:
                    patch_path = safe_resolve_relative_path(
                        pkg_file, package.reference_patch, must_exist=True
                    )
                    applied, msg = apply_patch_to_worktree(reference_wt, patch_path)
                    patch_result = PatchResult(
                        applied=applied,
                        patch_path=str(patch_path),
                        message=msg,
                    )
                    if not applied:
                        failure_reasons.append(f"Phase B: Reference patch failed to apply: {msg}")
                except StagingError as exc:
                    patch_result = PatchResult(applied=False, message=str(exc))
                    failure_reasons.append(f"Phase B: Staging error for reference patch: {exc}")
            else:
                patch_result = PatchResult(applied=False, message="No reference patch specified")
                failure_reasons.append("Phase B: No reference patch specified in task package.")

            # Run post-patch gates if patch applied cleanly
            if patch_result and patch_result.applied:
                # 1. Baseline tests must PASS after patch
                for cmd in baseline_cmds:
                    res = exec_backend.execute(
                        cmd, cwd=reference_wt, phase=ValidationPhase.POST_PATCH, expected_outcome="pass"
                    )
                    all_results.append(res)
                    gate_key = f"post_patch_baseline_{cmd.name}"
                    gate_summary[gate_key] = res.gate_passed
                    if not res.gate_passed:
                        failure_reasons.append(
                            f"Phase B: Baseline check '{cmd.name}' failed after applying reference patch."
                        )

                # 2. Feature tests must PASS after patch
                for cmd in feature_cmds:
                    res = exec_backend.execute(
                        cmd, cwd=reference_wt, phase=ValidationPhase.POST_PATCH, expected_outcome="pass"
                    )
                    all_results.append(res)
                    gate_key = f"post_patch_feature_{cmd.name}"
                    gate_summary[gate_key] = res.gate_passed
                    if not res.gate_passed:
                        failure_reasons.append(
                            f"Phase B: Feature check '{cmd.name}' failed after applying reference patch."
                        )

                # 3. Regression tests must PASS after patch
                for cmd in regression_cmds:
                    res = exec_backend.execute(
                        cmd, cwd=reference_wt, phase=ValidationPhase.POST_PATCH, expected_outcome="pass"
                    )
                    all_results.append(res)
                    gate_key = f"post_patch_regression_{cmd.name}"
                    gate_summary[gate_key] = res.gate_passed
                    if not res.gate_passed:
                        failure_reasons.append(
                            f"Phase B: Regression check '{cmd.name}' failed after applying reference patch."
                        )
            else:
                gate_summary["post_patch_execution"] = False

    except (WorktreeError, SecurityError, StagingError, Exception) as exc:
        failure_reasons.append(f"Validation pipeline exception: {exc}")
        logger.exception("Validation encountered fatal error")

    # Overall validation passes only if:
    # 1. No failure reasons exist
    # 2. No required gates are missing from package definitions
    # 3. Results were collected and all individual gate checks passed
    # 4. Patch was applied cleanly
    gates_all_passed = bool(gate_summary) and all(gate_summary.values())
    patch_applied = bool(patch_result and patch_result.applied)
    overall_passed = (
        len(failure_reasons) == 0
        and not missing_gates
        and gates_all_passed
        and patch_applied
    )

    sandbox_meta: dict[str, Any] = {}
    if isinstance(exec_backend, LocalExecutionBackend):
        sandbox_meta = {
            "backend": "local",
            "allow_local_exec": exec_backend.allow_local_exec,
        }
    else:
        sandbox_meta = {"backend": backend_name}

    return ValidationReport(
        schema_version="1.0",
        task_id=package.task.task_id,
        repository_revision=repo_commit,
        package_sha256=pkg_hash,
        overall_passed=overall_passed,
        backend=backend_name,
        patch_result=patch_result,
        baseline_worktree=baseline_wt_recorded,
        reference_worktree=reference_wt_recorded,
        results=all_results,
        gate_summary=gate_summary,
        limitations=limitations,
        failure_reasons=failure_reasons,
        sandbox_metadata=sandbox_meta,
    )
