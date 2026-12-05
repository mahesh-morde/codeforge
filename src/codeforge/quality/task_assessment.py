"""
Task Quality Assessment engine for CodeForge Phase 6.
Evaluates single task packages across the 6 quality dimensions without mutating package files.
Produces comprehensive QualityAssessment reports.
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from codeforge.quality.models import (
    DimensionScore,
    MutationSummary,
    QualityAssessment,
    QualityDimension,
    QualityFinding,
)
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.scoring import (
    evaluate_difficulty_calibration,
    evaluate_repository_relevance,
    evaluate_scope_feasibility,
    evaluate_task_clarity,
    evaluate_task_uniqueness,
    evaluate_test_effectiveness,
)

logger = logging.getLogger(__name__)


class TaskQualityAssessor:
    """
    Evaluates individual benchmark task packages against quality standards.
    Strictly read-only; never mutates original package artifacts on disk.
    """

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()

    def assess(
        self,
        package_path: str | Path,
        validation_report_path: str | Path | None = None,
        mutation_summary: MutationSummary | None = None,
        uniqueness_evidence: dict[str, Any] | None = None,
    ) -> QualityAssessment:
        """
        Conducts comprehensive quality assessment on a task package.
        """
        pkg_dir = Path(package_path).resolve()
        now = datetime.now(timezone.utc).isoformat()

        # 1. Load Package Manifest / Spec
        manifest_file = pkg_dir / "package.json"
        if not manifest_file.exists():
            manifest_file = pkg_dir / "task-package.json"
        if not manifest_file.exists():
            manifest_file = pkg_dir / "generation-package.json"
        if not manifest_file.exists():
            manifest_file = pkg_dir / "task.json"

        if not manifest_file.exists():
            raise FileNotFoundError(f"No valid package manifest found in: {pkg_dir}")

        manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))

        # Extract task spec
        if "task_spec" in manifest_data:
            task_spec = manifest_data["task_spec"]
            task_id = manifest_data.get("task_id", pkg_dir.name)
        elif "task" in manifest_data:
            task_spec = manifest_data["task"]
            task_id = task_spec.get("task_id", pkg_dir.name)
        else:
            task_spec = manifest_data
            task_id = manifest_data.get("task_id", pkg_dir.name)

        # 2. Load Reference Patch
        patch_file = pkg_dir / "reference.patch"
        if not patch_file.exists() and "reference_patch" in manifest_data:
            ref_patch_val = manifest_data["reference_patch"]
            if isinstance(ref_patch_val, str) and (pkg_dir / ref_patch_val).exists():
                patch_file = pkg_dir / ref_patch_val
            elif isinstance(ref_patch_val, dict) and "diff" in ref_patch_val:
                patch_text = ref_patch_val["diff"]
                patch_file = None
            else:
                patch_file = None

        if patch_file and patch_file.exists():
            patch_text = patch_file.read_text(encoding="utf-8", errors="replace")
        elif "patch_text" not in locals():
            patch_text = ""

        # 3. Load Test Files
        test_files_content: dict[str, str] = {}
        tests_dir = pkg_dir / (manifest_data.get("tests_path") or "tests")
        if not tests_dir.exists():
            tests_dir = pkg_dir / "tests"
        if not tests_dir.exists():
            tests_dir = pkg_dir / "generated_tests"

        if tests_dir.exists() and tests_dir.is_dir():
            for tf in tests_dir.rglob("*"):
                if tf.is_file() and not tf.name.startswith("."):
                    test_files_content[tf.name] = tf.read_text(encoding="utf-8", errors="replace")

        # 4. Load Validation Report
        val_report_data: dict[str, Any] | None = None
        if validation_report_path and Path(validation_report_path).exists():
            val_report_data = json.loads(Path(validation_report_path).read_text(encoding="utf-8"))
        elif (pkg_dir / "validation.json").exists():
            val_report_data = json.loads((pkg_dir / "validation.json").read_text(encoding="utf-8"))

        # 5. Load Optional Metadata
        repo_manifest_data: dict[str, Any] | None = None
        if (pkg_dir / "context" / "context-manifest.json").exists():
            repo_manifest_data = json.loads((pkg_dir / "context" / "context-manifest.json").read_text(encoding="utf-8"))

        # 6. Evaluate all 6 dimensions
        all_findings: list[QualityFinding] = []
        dimensions: dict[str, DimensionScore] = {}

        # Dim 1: Clarity
        d1, f1 = evaluate_task_clarity(task_spec, self.policy)
        dimensions[QualityDimension.TASK_CLARITY.value] = d1
        all_findings.extend(f1)

        # Dim 2: Scope
        d2, f2 = evaluate_scope_feasibility(task_spec, patch_text, self.policy)
        dimensions[QualityDimension.SCOPE_FEASIBILITY.value] = d2
        all_findings.extend(f2)

        # Dim 3: Test Effectiveness
        d3, f3 = evaluate_test_effectiveness(test_files_content, val_report_data, mutation_summary, self.policy)
        dimensions[QualityDimension.TEST_EFFECTIVENESS.value] = d3
        all_findings.extend(f3)

        # Dim 4: Repository Relevance
        d4, f4 = evaluate_repository_relevance(task_spec, patch_text, repo_manifest_data, self.policy)
        dimensions[QualityDimension.REPOSITORY_RELEVANCE.value] = d4
        all_findings.extend(f4)

        # Dim 5: Difficulty Calibration
        d5, f5 = evaluate_difficulty_calibration(task_spec, patch_text, self.policy)
        dimensions[QualityDimension.DIFFICULTY_CALIBRATION.value] = d5
        all_findings.extend(f5)

        # Dim 6: Uniqueness
        d6, f6 = evaluate_task_uniqueness(task_id, uniqueness_evidence, self.policy)
        dimensions[QualityDimension.TASK_UNIQUENESS.value] = d6
        all_findings.extend(f6)

        # 7. Aggregate overall score
        overall_score = round(sum(d.score for d in dimensions.values()), 2)
        overall_score = max(0.0, min(100.0, overall_score))
        quality_band = self.policy.get_quality_band(overall_score)

        # 8. Synthesize warnings & recommendations
        warnings: list[str] = []
        recommendations: list[str] = []

        has_blockers = False
        has_warnings = False

        for f in all_findings:
            if f.severity in ("negative", "blocker"):
                has_blockers = True
                warnings.append(f"[{f.dimension.value.upper()}] {f.message}")
            elif f.severity == "warning":
                has_warnings = True
                warnings.append(f"[{f.dimension.value.upper()}] {f.message}")

        if d1.score < self.policy.task_clarity_weight * 0.6:
            recommendations.append("Enhance problem statement and formulate clear testable acceptance criteria.")
        if d2.score < self.policy.scope_feasibility_weight * 0.6:
            recommendations.append("Refactor reference patch to constrain file and line modification footprint.")
        if d3.score < self.policy.test_effectiveness_weight * 0.6:
            recommendations.append("Strengthen test assertions and test suite coverage against potential regressions.")
        if d5.score < self.policy.difficulty_calibration_weight * 0.6:
            recommendations.append("Re-calibrate task difficulty tag to match actual implementation and test complexity.")

        readiness_status = self.policy.get_readiness_status(
            overall_score=overall_score,
            has_blockers=has_blockers,
            has_warnings=has_warnings,
        )

        return QualityAssessment(
            schema_version="1.0.0",
            policy_version=self.policy.policy_version,
            task_id=task_id,
            package_path=str(pkg_dir),
            evaluated_at=now,
            overall_score=overall_score,
            quality_band=quality_band,
            readiness_status=readiness_status,
            dimensions=dimensions,
            findings=all_findings,
            warnings=warnings,
            recommendations=recommendations,
            mutation_summary=mutation_summary,
            uniqueness_summary=uniqueness_evidence,
            execution_provenance={
                "has_validation_evidence": val_report_data is not None,
                "mutation_tested": mutation_summary is not None and mutation_summary.valid_mutants > 0,
            },
        )
