"""
Dataset quality selection recommender for CodeForge benchmark tasks.
Synthesizes Phase 5 qualification, Phase 6 quality scores, mutation effectiveness,
and duplicate detection into actionable dataset inclusion recommendations.
"""

from typing import Any

from codeforge.quality.models import (
    QualityAssessment,
    SelectionRecommendation,
    TaskSelectionRecord,
)
from codeforge.quality.policy import QualityPolicy


def recommend_task_selection(
    task_id: str,
    qualification_status: str,
    assessment: QualityAssessment | None,
    is_duplicate: bool = False,
    duplicate_of: str | None = None,
    policy: QualityPolicy | None = None,
) -> TaskSelectionRecord:
    """
    Produces deterministic selection recommendation for a benchmark task.
    """
    pol = policy or QualityPolicy()
    reasons: list[str] = []
    warnings: list[str] = []

    qual_status_norm = (qualification_status or "not_run").lower()

    # 1. Gate on Qualification Status first
    if qual_status_norm == "rejected":
        return TaskSelectionRecord(
            task_id=task_id,
            recommendation=SelectionRecommendation.NOT_RECOMMENDED,
            qualification_status=qualification_status,
            reasons=["Task failed Phase 5 mandatory qualification gates."],
            warnings=["Task failed differential validation or structural integrity checks."],
        )

    if qual_status_norm == "blocked":
        return TaskSelectionRecord(
            task_id=task_id,
            recommendation=SelectionRecommendation.INSUFFICIENT_EVIDENCE,
            qualification_status=qualification_status,
            reasons=["Task blocked due to missing validation reports or unverified backend."],
            warnings=["Requires differential validation re-run."],
        )

    # 2. Gate on Duplicate Detection
    if is_duplicate:
        return TaskSelectionRecord(
            task_id=task_id,
            recommendation=SelectionRecommendation.DUPLICATE_CANDIDATE,
            qualification_status=qualification_status,
            quality_score=assessment.overall_score if assessment else None,
            quality_band=assessment.quality_band if assessment else None,
            is_duplicate=True,
            reasons=[f"Task is a duplicate or near-duplicate of '{duplicate_of}'."],
            warnings=["Recommended to retain only the highest-scoring candidate from duplicate cluster."],
        )

    # 3. Assess Quality Score & Test Effectiveness
    score = assessment.overall_score if assessment else 75.0
    band = assessment.quality_band if assessment else "Acceptable"
    mutation_score = assessment.mutation_summary.mutation_score if (assessment and assessment.mutation_summary) else None

    if score < pol.weak_threshold:
        return TaskSelectionRecord(
            task_id=task_id,
            recommendation=SelectionRecommendation.LOW_QUALITY,
            qualification_status=qualification_status,
            quality_score=score,
            quality_band=band,
            mutation_score=mutation_score,
            reasons=[f"Quality score ({score:.1f}/100) falls below weak threshold ({pol.weak_threshold})."],
            warnings=assessment.warnings if assessment else [],
        )

    # 4. Qualified vs Provisional handling
    if qual_status_norm == "qualified":
        if score >= pol.strong_threshold:
            reasons.append(f"Strong benchmark task ({score:.1f}/100) with verified execution.")
            if mutation_score is not None:
                reasons.append(f"Mutation test kill score: {mutation_score*100:.1f}%.")
            return TaskSelectionRecord(
                task_id=task_id,
                recommendation=SelectionRecommendation.RECOMMENDED,
                qualification_status=qualification_status,
                quality_score=score,
                quality_band=band,
                mutation_score=mutation_score,
                reasons=reasons,
                warnings=assessment.warnings if assessment else [],
            )
        else:
            reasons.append(f"Qualified task with acceptable quality ({score:.1f}/100). Review recommended.")
            return TaskSelectionRecord(
                task_id=task_id,
                recommendation=SelectionRecommendation.RECOMMENDED_WITH_REVIEW,
                qualification_status=qualification_status,
                quality_score=score,
                quality_band=band,
                mutation_score=mutation_score,
                reasons=reasons,
                warnings=assessment.warnings if assessment else [],
            )
    elif qual_status_norm == "provisional":
        reasons.append("Task validated via mock execution. Requires real execution re-verification.")
        return TaskSelectionRecord(
            task_id=task_id,
            recommendation=SelectionRecommendation.RECOMMENDED_WITH_REVIEW,
            qualification_status=qualification_status,
            quality_score=score,
            quality_band=band,
            mutation_score=mutation_score,
            reasons=reasons,
            warnings=["PROVISIONAL: Needs real validation execution prior to production benchmarking."],
        )

    return TaskSelectionRecord(
        task_id=task_id,
        recommendation=SelectionRecommendation.RECOMMENDED_WITH_REVIEW,
        qualification_status=qualification_status,
        quality_score=score,
        quality_band=band,
        reasons=["Task requires manual quality review."],
    )
