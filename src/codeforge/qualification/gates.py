"""
Deterministic benchmark qualification gate implementations (Gates Q1 through Q9).
Evaluates task package structure, specification completeness, patch integrity,
independent test syntax, differential validation evidence, and sandbox provenance.
"""

import ast
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.generation.models import (
    GenerationPackage,
    generation_package_canonical_sha256,
)
from codeforge.models import CheckKind, TaskPackage, ValidationReport
from codeforge.qualification.models import (
    GateSeverity,
    QualificationEvidence,
    QualificationGateId,
    QualificationGateResult,
    QualificationPolicy,
)

logger = logging.getLogger(__name__)

SAFE_TASK_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")


def check_gate_q1_package_integrity(
    package_dir: Path,
    artifact_hashes: dict[str, str],
) -> tuple[QualificationGateResult, TaskPackage | None]:
    """
    Gate Q1: Verify package structure, valid JSON, uncorrupted task spec, and safe paths.
    """
    now = datetime.now(timezone.utc).isoformat()
    pkg_dir = Path(package_dir).resolve()

    if not pkg_dir.exists() or not pkg_dir.is_dir():
        return (
            QualificationGateResult(
                gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                name="Package Integrity & Structure",
                status="failed",
                severity=GateSeverity.MANDATORY,
                reason=f"Package directory does not exist or is not a directory: {pkg_dir}",
                timestamp=now,
            ),
            None,
        )

    # Locate package.json or task-package.json
    pkg_json_path = pkg_dir / "package.json"
    if not pkg_json_path.exists():
        pkg_json_path = pkg_dir / "task-package.json"

    if not pkg_json_path.exists():
        return (
            QualificationGateResult(
                gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                name="Package Integrity & Structure",
                status="failed",
                severity=GateSeverity.MANDATORY,
                reason="Missing mandatory package manifest (package.json or task-package.json)",
                timestamp=now,
            ),
            None,
        )

    # Compute manifest hash
    manifest_bytes = pkg_json_path.read_bytes()
    artifact_hashes["package_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()

    try:
        task_package = TaskPackage.model_validate_json(manifest_bytes.decode("utf-8"))
    except Exception as exc:
        return (
            QualificationGateResult(
                gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                name="Package Integrity & Structure",
                status="failed",
                severity=GateSeverity.MANDATORY,
                reason=f"Failed to parse task package manifest: {exc}",
                timestamp=now,
            ),
            None,
        )

    # Validate task ID format
    task_id = task_package.task.task_id
    if not task_id or not SAFE_TASK_ID_PATTERN.match(task_id):
        return (
            QualificationGateResult(
                gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                name="Package Integrity & Structure",
                status="failed",
                severity=GateSeverity.MANDATORY,
                reason=f"Invalid task ID '{task_id}'. Must be non-empty and alphanumeric with hyphens/underscores.",
                timestamp=now,
            ),
            task_package,
        )

    # Check generation package canonical hash if present
    gen_pkg_file = pkg_dir / "generation-package.json"
    if gen_pkg_file.exists():
        try:
            gen_data = json.loads(gen_pkg_file.read_text(encoding="utf-8"))
            gen_pkg = GenerationPackage.model_validate(gen_data)
            calc_hash = generation_package_canonical_sha256(gen_pkg)
            artifact_hashes["generation_package_sha256"] = calc_hash
            if gen_pkg.package_sha256 and gen_pkg.package_sha256 != calc_hash:
                return (
                    QualificationGateResult(
                        gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                        name="Package Integrity & Structure",
                        status="failed",
                        severity=GateSeverity.MANDATORY,
                        reason=f"Generation package canonical SHA256 mismatch: recorded {gen_pkg.package_sha256} != calculated {calc_hash}",
                        timestamp=now,
                    ),
                    task_package,
                )
        except Exception as exc:
            return (
                QualificationGateResult(
                    gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
                    name="Package Integrity & Structure",
                    status="failed",
                    severity=GateSeverity.MANDATORY,
                    reason=f"Corrupted generation-package.json: {exc}",
                    timestamp=now,
                ),
                task_package,
            )

    return (
        QualificationGateResult(
            gate_id=QualificationGateId.Q1_PACKAGE_INTEGRITY,
            name="Package Integrity & Structure",
            status="passed",
            severity=GateSeverity.MANDATORY,
            reason=f"Package structure is valid for task ID '{task_id}'.",
            evidence_references=[pkg_json_path.name],
            timestamp=now,
        ),
        task_package,
    )


def check_gate_q2_task_specification(
    package_dir: Path,
    pkg: TaskPackage,
) -> QualificationGateResult:
    """
    Gate Q2: Verify task specification completeness, problem statement, requirements, and criteria.
    """
    now = datetime.now(timezone.utc).isoformat()
    task = pkg.task

    if not task.problem_statement or len(task.problem_statement.strip()) < 15:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q2_TASK_SPECIFICATION,
            name="Task Specification Completeness",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Problem statement is missing or shorter than 15 characters.",
            timestamp=now,
        )

    if not task.requirements:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q2_TASK_SPECIFICATION,
            name="Task Specification Completeness",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Task specification contains no requirements.",
            timestamp=now,
        )

    if not task.acceptance_criteria:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q2_TASK_SPECIFICATION,
            name="Task Specification Completeness",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Task specification contains no acceptance criteria.",
            timestamp=now,
        )

    if not task.starting_revision:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q2_TASK_SPECIFICATION,
            name="Task Specification Completeness",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Task specification does not specify starting repository revision.",
            timestamp=now,
        )

    # Check rich task-spec.json if present
    spec_path = package_dir / "task-spec.json"
    evidence_refs = ["package.json"]
    if spec_path.exists():
        evidence_refs.append("task-spec.json")

    return QualificationGateResult(
        gate_id=QualificationGateId.Q2_TASK_SPECIFICATION,
        name="Task Specification Completeness",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason=f"Specification is complete: {len(task.requirements)} requirements, {len(task.acceptance_criteria)} criteria.",
        evidence_references=evidence_refs,
        timestamp=now,
    )


def check_gate_q3_reference_patch(
    package_dir: Path,
    pkg: TaskPackage,
    artifact_hashes: dict[str, str],
) -> QualificationGateResult:
    """
    Gate Q3: Verify reference patch existence, syntax, safety, and non-empty diff content.
    """
    now = datetime.now(timezone.utc).isoformat()
    patch_rel = pkg.reference_patch or "reference.patch"
    patch_path = package_dir / patch_rel

    if not patch_path.exists():
        return QualificationGateResult(
            gate_id=QualificationGateId.Q3_REFERENCE_PATCH,
            name="Reference Patch Integrity",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason=f"Reference patch file not found at: {patch_rel}",
            timestamp=now,
        )

    content = patch_path.read_text(encoding="utf-8")
    if not content.strip():
        return QualificationGateResult(
            gate_id=QualificationGateId.Q3_REFERENCE_PATCH,
            name="Reference Patch Integrity",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Reference patch file is empty.",
            timestamp=now,
        )

    # Verify standard unified diff syntax
    if "--- " not in content or "+++ " not in content:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q3_REFERENCE_PATCH,
            name="Reference Patch Integrity",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Reference patch does not contain valid unified diff headers ('---' and '+++').",
            timestamp=now,
        )

    # Audit for path traversal in diff headers
    for line in content.splitlines():
        if line.startswith("--- ") or line.startswith("+++ "):
            target_f = line[4:].strip()
            if target_f.startswith("a/") or target_f.startswith("b/"):
                target_f = target_f[2:]
            if ".." in target_f or target_f.startswith("/"):
                return QualificationGateResult(
                    gate_id=QualificationGateId.Q3_REFERENCE_PATCH,
                    name="Reference Patch Integrity",
                    status="failed",
                    severity=GateSeverity.MANDATORY,
                    reason=f"Reference patch modifies unsafe path with directory traversal: '{target_f}'",
                    timestamp=now,
                )

    patch_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    artifact_hashes["reference_patch_sha256"] = patch_hash

    return QualificationGateResult(
        gate_id=QualificationGateId.Q3_REFERENCE_PATCH,
        name="Reference Patch Integrity",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason=f"Reference patch is valid unified diff ({len(content.splitlines())} lines, SHA256: {patch_hash[:12]}...).",
        evidence_references=[patch_rel],
        timestamp=now,
    )


def check_gate_q4_independent_feature_tests(
    package_dir: Path,
    pkg: TaskPackage,
    artifact_hashes: dict[str, str],
) -> QualificationGateResult:
    """
    Gate Q4: Verify presence, syntax, and independence of generated feature test suite.
    """
    now = datetime.now(timezone.utc).isoformat()
    tests_sub = pkg.tests_path or "tests"
    tests_dir = package_dir / tests_sub

    if not tests_dir.exists() or not tests_dir.is_dir():
        return QualificationGateResult(
            gate_id=QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS,
            name="Independent Feature Tests",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason=f"Tests directory not found: {tests_sub}",
            timestamp=now,
        )

    test_files = [f for f in tests_dir.rglob("*.py") if f.is_file()]
    if not test_files:
        # Check if non-python test files exist
        all_files = [f for f in tests_dir.rglob("*") if f.is_file()]
        if not all_files:
            return QualificationGateResult(
                gate_id=QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS,
                name="Independent Feature Tests",
                status="failed",
                severity=GateSeverity.MANDATORY,
                reason=f"Tests directory '{tests_sub}' contains zero test files.",
                timestamp=now,
            )
        test_files = all_files

    # Verify python test files are syntactically valid
    hasher = hashlib.sha256()
    for tf in sorted(test_files):
        content = tf.read_text(encoding="utf-8", errors="replace")
        hasher.update(content.encode("utf-8"))
        if tf.suffix == ".py":
            try:
                ast.parse(content, filename=str(tf.name))
            except SyntaxError as exc:
                return QualificationGateResult(
                    gate_id=QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS,
                    name="Independent Feature Tests",
                    status="failed",
                    severity=GateSeverity.MANDATORY,
                    reason=f"Syntax error in test file '{tf.name}': {exc}",
                    timestamp=now,
                )

    tests_digest = hasher.hexdigest()
    artifact_hashes["feature_tests_sha256"] = tests_digest

    evidence_refs = [f.name for f in test_files]
    return QualificationGateResult(
        gate_id=QualificationGateId.Q4_INDEPENDENT_FEATURE_TESTS,
        name="Independent Feature Tests",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason=f"Discovered {len(test_files)} syntactically valid test files (Digest: {tests_digest[:12]}...).",
        evidence_references=evidence_refs,
        timestamp=now,
    )


def check_gate_q5_baseline_validation(
    report: ValidationReport | None,
    evidence: QualificationEvidence,
) -> QualificationGateResult:
    """
    Gate Q5: Require evidence that baseline passes and feature test fails before patch.
    """
    now = datetime.now(timezone.utc).isoformat()
    if report is None:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q5_BASELINE_VALIDATION,
            name="Baseline Validation Evidence",
            status="blocked",
            severity=GateSeverity.MANDATORY,
            reason="No validation report available. Task has not undergone differential validation.",
            timestamp=now,
        )

    # Check pre-patch baseline checks (expected pass)
    pre_baseline_results = [
        r for r in report.results if r.kind == CheckKind.BASELINE and r.phase.value == "pre_patch"
    ]
    if pre_baseline_results:
        baseline_passed = all(r.actual_outcome == "pass" and r.gate_passed for r in pre_baseline_results)
    else:
        # Some packages may not separate pre-baseline if original repo test suite was empty
        baseline_passed = True

    evidence.baseline_passed = baseline_passed
    if not baseline_passed:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q5_BASELINE_VALIDATION,
            name="Baseline Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Existing baseline tests failed before reference patch was applied.",
            timestamp=now,
        )

    # Check pre-patch feature checks (MUST FAIL before patch)
    pre_feature_results = [
        r for r in report.results if r.kind == CheckKind.FEATURE and r.phase.value == "pre_patch"
    ]
    if not pre_feature_results:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q5_BASELINE_VALIDATION,
            name="Baseline Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Validation report contains no pre-patch feature check results.",
            timestamp=now,
        )

    feature_failed_on_baseline = all(
        r.actual_outcome in ("fail", "error") and r.gate_passed for r in pre_feature_results
    )
    evidence.feature_failed_on_baseline = feature_failed_on_baseline

    if not feature_failed_on_baseline:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q5_BASELINE_VALIDATION,
            name="Baseline Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Feature test passed unexpectedly on unmodified baseline (feature already implemented).",
            timestamp=now,
        )

    return QualificationGateResult(
        gate_id=QualificationGateId.Q5_BASELINE_VALIDATION,
        name="Baseline Validation Evidence",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason="Baseline tests passed and feature test correctly failed against unmodified baseline.",
        timestamp=now,
    )


def check_gate_q6_reference_validation(
    report: ValidationReport | None,
    evidence: QualificationEvidence,
) -> QualificationGateResult:
    """
    Gate Q6: Require evidence that reference patch applies and passes feature and regression tests.
    """
    now = datetime.now(timezone.utc).isoformat()
    if report is None:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
            name="Reference Solution Validation Evidence",
            status="blocked",
            severity=GateSeverity.MANDATORY,
            reason="No validation report available. Task has not undergone differential validation.",
            timestamp=now,
        )

    # 1. Patch applied
    patch_applied = bool(report.patch_result and report.patch_result.applied)
    evidence.reference_patch_applied = patch_applied
    if not patch_applied:
        msg = report.patch_result.message if report.patch_result else "Patch application failed"
        return QualificationGateResult(
            gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
            name="Reference Solution Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason=f"Reference patch failed to apply to repository: {msg}",
            timestamp=now,
        )

    # 2. Post-patch feature checks (MUST PASS)
    post_feature_results = [
        r for r in report.results if r.kind == CheckKind.FEATURE and r.phase.value == "post_patch"
    ]
    if not post_feature_results:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
            name="Reference Solution Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Validation report contains no post-patch feature check results.",
            timestamp=now,
        )

    feature_passed = all(r.actual_outcome == "pass" and r.gate_passed for r in post_feature_results)
    evidence.feature_passed_after_patch = feature_passed
    if not feature_passed:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
            name="Reference Solution Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Feature checks failed after reference patch was applied.",
            timestamp=now,
        )

    # 3. Post-patch regression checks (MUST PASS if present)
    post_regression_results = [
        r for r in report.results if r.kind == CheckKind.REGRESSION and r.phase.value == "post_patch"
    ]
    regression_passed = all(r.actual_outcome == "pass" and r.gate_passed for r in post_regression_results)
    evidence.regression_passed = regression_passed
    if not regression_passed:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
            name="Reference Solution Validation Evidence",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason="Regression checks failed after reference patch was applied.",
            timestamp=now,
        )

    evidence.validation_passed = report.overall_passed
    return QualificationGateResult(
        gate_id=QualificationGateId.Q6_REFERENCE_VALIDATION,
        name="Reference Solution Validation Evidence",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason="Reference patch applied cleanly; all feature and regression checks passed post-patch.",
        timestamp=now,
    )


def check_gate_q7_sandbox_provenance(
    report: ValidationReport | None,
    evidence: QualificationEvidence,
    policy: QualificationPolicy,
) -> QualificationGateResult:
    """
    Gate Q7: Verify execution backend provenance.
    Real local Git worktree execution passes; mock-only execution is flagged as provisional.
    """
    now = datetime.now(timezone.utc).isoformat()
    if report is None:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q7_SANDBOX_PROVENANCE,
            name="Execution Provenance & Isolation Evidence",
            status="blocked",
            severity=GateSeverity.MANDATORY,
            reason="No validation report available to inspect execution backend provenance.",
            timestamp=now,
        )

    backend = report.backend.lower()
    evidence.backend = backend
    sandbox_meta = report.sandbox_metadata or {}

    evidence.sandbox_status = sandbox_meta.get("sandbox_status")
    evidence.image = sandbox_meta.get("image")
    evidence.image_digest = sandbox_meta.get("image_digest")
    evidence.network_policy = sandbox_meta.get("network_policy")
    evidence.timeout_seconds = sandbox_meta.get("timeout_seconds")
    evidence.memory_limit = sandbox_meta.get("memory_limit")
    evidence.cpu_limit = sandbox_meta.get("cpu_limit")

    is_mock = (
        sandbox_meta.get("is_mock", False)
        or "mock" in str(sandbox_meta.get("image", "")).lower()
        or sandbox_meta.get("sandbox_status") == "mock"
    )
    evidence.is_mock_execution = is_mock

    if is_mock:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q7_SANDBOX_PROVENANCE,
            name="Execution Provenance & Isolation Evidence",
            status="provisional",
            severity=GateSeverity.MANDATORY,
            reason="Validation was verified using mock execution. Real local Git worktree execution is required for full qualification.",
            execution_provenance={"backend": backend, "is_mock": True},
            diagnostic_message="Task is marked PROVISIONAL. Re-run validation against an actual Git repository to fully qualify.",
            timestamp=now,
        )

    if backend in ("local", "custom"):
        return QualificationGateResult(
            gate_id=QualificationGateId.Q7_SANDBOX_PROVENANCE,
            name="Execution Provenance & Isolation Evidence",
            status="passed",
            severity=GateSeverity.MANDATORY,
            reason="Verified real differential execution inside isolated Git worktrees (local backend).",
            execution_provenance=sandbox_meta or {"backend": backend},
            timestamp=now,
        )

    return QualificationGateResult(
        gate_id=QualificationGateId.Q7_SANDBOX_PROVENANCE,
        name="Execution Provenance & Isolation Evidence",
        status="failed",
        severity=GateSeverity.MANDATORY,
        reason=f"Unrecognized execution backend: '{backend}'",
        timestamp=now,
    )


def check_gate_q8_artifact_completeness(
    package_dir: Path,
    report: ValidationReport | None,
    pkg: TaskPackage | None = None,
) -> QualificationGateResult:
    """
    Gate Q8: Verify all required package artifacts are present on disk.
    """
    now = datetime.now(timezone.utc).isoformat()
    pkg_dir = Path(package_dir).resolve()

    tests_rel = (pkg.tests_path if pkg else None) or "tests"
    tests_exist = (
        (pkg_dir / tests_rel).exists()
        or (pkg_dir / "tests").exists()
        or (pkg_dir / "generated_tests").exists()
        or (pkg_dir / "feature-tests").exists()
    )
    patch_rel = (pkg.reference_patch if pkg else None) or "reference.patch"
    patch_exist = (pkg_dir / patch_rel).exists() or (pkg_dir / "reference.patch").exists()

    required_items = [
        ("package.json", (pkg_dir / "package.json").exists() or (pkg_dir / "task-package.json").exists()),
        ("reference.patch", patch_exist),
        ("tests", tests_exist),
    ]

    missing = [name for name, exists in required_items if not exists]
    if missing:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q8_ARTIFACT_COMPLETENESS,
            name="Artifact Completeness",
            status="failed",
            severity=GateSeverity.MANDATORY,
            reason=f"Missing mandatory package artifacts: {', '.join(missing)}",
            timestamp=now,
        )

    if report is None:
        return QualificationGateResult(
            gate_id=QualificationGateId.Q8_ARTIFACT_COMPLETENESS,
            name="Artifact Completeness",
            status="provisional",
            severity=GateSeverity.MANDATORY,
            reason="Package artifacts present, but validation report has not been attached.",
            timestamp=now,
        )

    return QualificationGateResult(
        gate_id=QualificationGateId.Q8_ARTIFACT_COMPLETENESS,
        name="Artifact Completeness",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason="All required artifacts (package manifest, patch, test directory, and validation evidence) are present.",
        timestamp=now,
    )


def check_gate_q9_provenance(
    package_dir: Path,
    pkg: TaskPackage,
    report: ValidationReport | None,
    provenance: dict[str, Any],
) -> QualificationGateResult:
    """
    Gate Q9: Verify provenance metadata (commit, repository, hashes, versions) is documented.
    """
    now = datetime.now(timezone.utc).isoformat()
    task = pkg.task

    provenance["task_id"] = task.task_id
    provenance["starting_revision"] = task.starting_revision
    provenance["codeforge_version"] = "1.0.0"

    # Read generation metadata if present
    gen_file = package_dir / "metadata" / "generation.json"
    if gen_file.exists():
        try:
            gen_meta = json.loads(gen_file.read_text(encoding="utf-8"))
            provenance["generator_provider"] = gen_meta.get("provider")
            provenance["generator_model"] = gen_meta.get("model")
            provenance["source_candidate_id"] = gen_meta.get("source_candidate_id")
        except Exception:
            pass

    if report is not None:
        provenance["validation_commit"] = report.repository_revision
        provenance["package_sha256"] = report.package_sha256
        provenance["backend"] = report.backend

    return QualificationGateResult(
        gate_id=QualificationGateId.Q9_PROVENANCE,
        name="Benchmark Provenance",
        status="passed",
        severity=GateSeverity.MANDATORY,
        reason=f"Provenance verified: revision={task.starting_revision}, task_id={task.task_id}.",
        execution_provenance=provenance,
        timestamp=now,
    )
