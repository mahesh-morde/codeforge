"""
Dataset-level benchmark quality evaluation engine for CodeForge.
Combines task quality scores, mutation metrics, duplicate detection, and diversity
into an aggregate DatasetQualityReport with benchmark readiness status.
"""

from collections import Counter
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import statistics
from typing import Any

from codeforge.dataset.models import DatasetManifest
from codeforge.quality.diversity import DatasetDiversityAnalyzer
from codeforge.quality.duplicates import DuplicateDetector
from codeforge.quality.models import (
    BenchmarkReadinessStatus,
    DatasetQualityReport,
    QualityAssessment,
    TaskSelectionRecord,
)
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.selection import recommend_task_selection
from codeforge.quality.task_assessment import TaskQualityAssessor

logger = logging.getLogger(__name__)


class DatasetQualityEvaluator:
    """
    Evaluates benchmark quality at the dataset level.
    """

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()
        self.task_assessor = TaskQualityAssessor(self.policy)
        self.duplicate_detector = DuplicateDetector(self.policy)
        self.diversity_analyzer = DatasetDiversityAnalyzer(self.policy)

    def evaluate(self, dataset_path: str | Path) -> DatasetQualityReport:
        """
        Conducts holistic dataset quality, diversity, duplicate, and readiness evaluation.
        """
        dset_dir = Path(dataset_path).resolve()
        now = datetime.now(timezone.utc).isoformat()

        manifest_file = dset_dir / "manifest.json"
        if not manifest_file.exists():
            raise FileNotFoundError(f"Dataset manifest not found at: {manifest_file}")

        manifest = DatasetManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))

        tasks_dir = dset_dir / "tasks"
        task_packages: list[Path] = []
        if tasks_dir.exists():
            for t_rec in manifest.tasks:
                tp = dset_dir / t_rec.relative_path
                if tp.exists() and tp.is_dir():
                    task_packages.append(tp)

        # 1. Duplicate Detection
        dup_report = self.duplicate_detector.analyze_packages(task_packages)
        duplicate_task_ids: set[str] = set()
        duplicate_map: dict[str, str] = {}
        for f in dup_report.findings:
            if f.classification.value in ("exact_duplicate", "near_duplicate"):
                duplicate_task_ids.add(f.task_id_2)
                duplicate_map[f.task_id_2] = f.task_id_1

        # 2. Diversity Analysis
        div_report = self.diversity_analyzer.analyze(dset_dir)
        diversity_summary = {
            dim_name: {
                "unique_categories": dim.unique_categories,
                "dominant_category": dim.dominant_category,
                "dominant_share": dim.dominant_share,
                "entropy": dim.normalized_entropy,
            }
            for dim_name, dim in div_report.dimensions.items()
        }

        # 3. Individual Task Assessments
        assessments: dict[str, QualityAssessment] = {}
        scores: list[float] = []
        bands: Counter[str] = Counter()
        mutation_scores: list[float] = []
        mut_tested_count = 0

        for tp in task_packages:
            try:
                ass = self.task_assessor.assess(tp)
                assessments[ass.task_id] = ass
                scores.append(ass.overall_score)
                bands[ass.quality_band] += 1
                if ass.mutation_summary and ass.mutation_summary.mutation_score is not None:
                    mutation_scores.append(ass.mutation_summary.mutation_score)
                    mut_tested_count += 1
            except Exception as exc:
                logger.warning("Failed to assess task package '%s': %s", tp.name, exc)

        mean_score = round(statistics.mean(scores), 2) if scores else 0.0
        median_score = round(statistics.median(scores), 2) if scores else 0.0
        mean_mutation = round(statistics.mean(mutation_scores), 4) if mutation_scores else None

        # 4. Task Selection Recommendations
        recommendations: list[TaskSelectionRecord] = []
        for t_rec in manifest.tasks:
            ass = assessments.get(t_rec.task_id)
            is_dup = t_rec.task_id in duplicate_task_ids
            dup_of = duplicate_map.get(t_rec.task_id)
            rec = recommend_task_selection(
                task_id=t_rec.task_id,
                qualification_status=t_rec.qualification_status,
                assessment=ass,
                is_duplicate=is_dup,
                duplicate_of=dup_of,
                policy=self.policy,
            )
            recommendations.append(rec)

        # 5. Strengths, Weaknesses & Blockers
        strengths: list[str] = []
        weaknesses: list[str] = []
        blockers: list[str] = []

        # Qualification evidence
        qualified_cnt = sum(1 for t in manifest.tasks if t.qualification_status == "qualified")
        provisional_cnt = sum(1 for t in manifest.tasks if t.qualification_status == "provisional")
        rejected_cnt = sum(1 for t in manifest.tasks if t.qualification_status == "rejected")

        if qualified_cnt == len(manifest.tasks) and qualified_cnt > 0:
            strengths.append(f"100% of tasks ({qualified_cnt}/{len(manifest.tasks)}) have verified execution qualification evidence.")
        elif provisional_cnt > 0:
            weaknesses.append(f"{provisional_cnt} tasks are provisional (mock validated) and require real execution re-verification.")

        if mean_score >= self.policy.strong_threshold:
            strengths.append(f"High overall benchmark quality: mean task score {mean_score}/100.")
        elif mean_score < self.policy.acceptable_threshold:
            weaknesses.append(f"Low overall dataset quality: mean task score {mean_score}/100.")

        if dup_report.exact_duplicates_count == 0 and dup_report.near_duplicates_count == 0:
            strengths.append("Zero duplicate tasks detected; all benchmark candidates are distinct.")
        else:
            weaknesses.append(f"Detected {dup_report.near_duplicates_count} near-duplicates and {dup_report.exact_duplicates_count} exact duplicates.")

        if rejected_cnt > 0:
            blockers.append(f"Dataset contains {rejected_cnt} rejected tasks that failed mandatory qualification gates.")

        # Overall readiness status
        has_blockers = len(blockers) > 0
        has_warnings = len(weaknesses) > 0 or provisional_cnt > 0
        readiness_status = self.policy.get_readiness_status(
            overall_score=mean_score,
            has_blockers=has_blockers,
            has_warnings=has_warnings,
        )

        return DatasetQualityReport(
            schema_version="1.0.0",
            policy_version=self.policy.policy_version,
            dataset_id=manifest.dataset_id,
            dataset_path=str(dset_dir),
            evaluated_at=now,
            total_tasks=len(manifest.tasks),
            qualified_count=qualified_cnt,
            provisional_count=provisional_cnt,
            quality_score_mean=mean_score,
            quality_score_median=median_score,
            quality_band_distribution=dict(bands),
            mutation_score_mean=mean_mutation,
            mutation_tested_count=mut_tested_count,
            duplicate_count=len(duplicate_task_ids),
            diversity_summary=diversity_summary,
            benchmark_readiness_status=readiness_status,
            strengths=strengths,
            weaknesses=weaknesses,
            blockers=blockers,
            recommendations=recommendations,
        )
