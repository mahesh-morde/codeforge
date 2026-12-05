"""
Benchmark Qualification Engine.
Coordinates evaluation of Gates Q1 through Q9 and synthesizes an authoritative
BenchmarkQualification decision record.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.models import ValidationReport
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
    BenchmarkQualification,
    QualificationEvidence,
    QualificationGateResult,
    QualificationPolicy,
    QualificationStatus,
)

logger = logging.getLogger(__name__)


class QualificationEngine:
    """
    Evaluates benchmark candidates against rigorous qualification gates.
    Produces deterministic, evidence-backed qualification decisions.
    """

    def __init__(self, policy: QualificationPolicy | None = None) -> None:
        self.policy = policy or QualificationPolicy()

    def qualify(
        self,
        package_path: str | Path,
        validation_report_path: str | Path | None = None,
        save_report: bool = False,
    ) -> BenchmarkQualification:
        """
        Executes qualification on a task package.
        """
        pkg_dir = Path(package_path).resolve()
        if pkg_dir.is_file():
            # If pointing directly to package.json or task-package.json, use parent dir
            pkg_dir = pkg_dir.parent

        evaluated_at = datetime.now(timezone.utc).isoformat()
        artifact_hashes: dict[str, str] = {}
        provenance: dict[str, Any] = {}
        evidence = QualificationEvidence()
        gates: list[QualificationGateResult] = []
        failure_reasons: list[str] = []
        provisional_reasons: list[str] = []
        advisories: list[str] = []

        # 0. Locate Validation Report Evidence
        validation_report: ValidationReport | None = None
        report_file: Path | None = None

        if validation_report_path:
            p = Path(validation_report_path).resolve()
            if p.exists() and p.is_file():
                report_file = p
        else:
            candidates = [
                pkg_dir / "validation.json",
                pkg_dir / "validation-report.json",
                pkg_dir / "metadata" / "validation.json",
            ]
            for c in candidates:
                if c.exists() and c.is_file():
                    report_file = c
                    break

        if report_file:
            try:
                validation_report = ValidationReport.model_validate_json(
                    report_file.read_text(encoding="utf-8")
                )
                evidence.validation_report_present = True
                artifact_hashes["validation_report_sha256"] = hashlib_sha256(report_file.read_bytes())
            except Exception as exc:
                logger.warning(f"Failed to parse validation report {report_file}: {exc}")
                advisories.append(f"Corrupted validation report at {report_file.name}: {exc}")

        # 1. Gate Q1: Package Integrity
        q1_res, task_package = check_gate_q1_package_integrity(pkg_dir, artifact_hashes)
        gates.append(q1_res)
        task_id = task_package.task.task_id if task_package else pkg_dir.name

        if q1_res.status == "failed":
            failure_reasons.append(f"Gate Q1 (Package Integrity) failed: {q1_res.reason}")
            return self._build_result(
                task_id=task_id,
                pkg_dir=pkg_dir,
                status=QualificationStatus.REJECTED,
                evaluated_at=evaluated_at,
                gates=gates,
                evidence=evidence,
                failure_reasons=failure_reasons,
                artifact_hashes=artifact_hashes,
                provenance=provenance,
                save_report=save_report,
            )

        assert task_package is not None

        # 2. Gate Q2: Task Specification
        q2_res = check_gate_q2_task_specification(pkg_dir, task_package)
        gates.append(q2_res)
        if q2_res.status == "failed":
            failure_reasons.append(f"Gate Q2 (Specification) failed: {q2_res.reason}")

        # 3. Gate Q3: Reference Patch
        q3_res = check_gate_q3_reference_patch(pkg_dir, task_package, artifact_hashes)
        gates.append(q3_res)
        if q3_res.status == "failed":
            failure_reasons.append(f"Gate Q3 (Reference Patch) failed: {q3_res.reason}")

        # 4. Gate Q4: Independent Feature Tests
        q4_res = check_gate_q4_independent_feature_tests(pkg_dir, task_package, artifact_hashes)
        gates.append(q4_res)
        if q4_res.status == "failed":
            failure_reasons.append(f"Gate Q4 (Feature Tests) failed: {q4_res.reason}")

        # 5. Gate Q5: Baseline Validation
        q5_res = check_gate_q5_baseline_validation(validation_report, evidence)
        gates.append(q5_res)
        if q5_res.status == "failed":
            failure_reasons.append(f"Gate Q5 (Baseline Validation) failed: {q5_res.reason}")
        elif q5_res.status == "blocked":
            advisories.append(f"Gate Q5 blocked: {q5_res.reason}")

        # 6. Gate Q6: Reference Solution Validation
        q6_res = check_gate_q6_reference_validation(validation_report, evidence)
        gates.append(q6_res)
        if q6_res.status == "failed":
            failure_reasons.append(f"Gate Q6 (Reference Validation) failed: {q6_res.reason}")
        elif q6_res.status == "blocked":
            advisories.append(f"Gate Q6 blocked: {q6_res.reason}")

        # 7. Gate Q7: Sandbox Provenance
        q7_res = check_gate_q7_sandbox_provenance(validation_report, evidence, self.policy)
        gates.append(q7_res)
        if q7_res.status == "failed":
            failure_reasons.append(f"Gate Q7 (Sandbox Provenance) failed: {q7_res.reason}")
        elif q7_res.status == "provisional":
            provisional_reasons.append(q7_res.reason)
        elif q7_res.status == "blocked":
            advisories.append(f"Gate Q7 blocked: {q7_res.reason}")

        # 8. Gate Q8: Artifact Completeness
        q8_res = check_gate_q8_artifact_completeness(pkg_dir, validation_report, task_package)
        gates.append(q8_res)
        if q8_res.status == "failed":
            failure_reasons.append(f"Gate Q8 (Artifact Completeness) failed: {q8_res.reason}")
        elif q8_res.status == "provisional":
            provisional_reasons.append(q8_res.reason)

        # 9. Gate Q9: Provenance
        q9_res = check_gate_q9_provenance(pkg_dir, task_package, validation_report, provenance)
        gates.append(q9_res)
        if q9_res.status == "failed":
            failure_reasons.append(f"Gate Q9 (Provenance) failed: {q9_res.reason}")

        # Synthesize Overall Status
        statuses = [g.status for g in gates]
        if "failed" in statuses:
            overall_status = QualificationStatus.REJECTED
        elif "blocked" in statuses:
            overall_status = QualificationStatus.BLOCKED
        elif "provisional" in statuses:
            overall_status = QualificationStatus.PROVISIONAL
        else:
            overall_status = QualificationStatus.QUALIFIED

        return self._build_result(
            task_id=task_id,
            pkg_dir=pkg_dir,
            status=overall_status,
            evaluated_at=evaluated_at,
            gates=gates,
            evidence=evidence,
            failure_reasons=failure_reasons,
            provisional_reasons=provisional_reasons,
            advisories=advisories,
            artifact_hashes=artifact_hashes,
            provenance=provenance,
            save_report=save_report,
        )

    def _build_result(
        self,
        task_id: str,
        pkg_dir: Path,
        status: QualificationStatus,
        evaluated_at: str,
        gates: list[QualificationGateResult],
        evidence: QualificationEvidence,
        failure_reasons: list[str],
        artifact_hashes: dict[str, str],
        provenance: dict[str, Any],
        provisional_reasons: list[str] | None = None,
        advisories: list[str] | None = None,
        save_report: bool = False,
    ) -> BenchmarkQualification:
        gate_summary = {g.gate_id.value: g.status for g in gates}
        record = BenchmarkQualification(
            task_id=task_id,
            package_path=str(pkg_dir),
            status=status,
            qualification_policy_version=self.policy.policy_version,
            evaluated_at=evaluated_at,
            gates=gates,
            gate_summary=gate_summary,
            evidence=evidence,
            failure_reasons=failure_reasons,
            provisional_reasons=provisional_reasons or [],
            advisories=advisories or [],
            artifact_hashes=artifact_hashes,
            provenance=provenance,
        )

        if save_report:
            out_file = pkg_dir / "qualification.json"
            out_file.write_text(record.model_dump_json(indent=2), encoding="utf-8")
            logger.info(f"Saved qualification decision to {out_file}")

        return record


def hashlib_sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()
