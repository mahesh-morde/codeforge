import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from codeforge.analysis.models import CandidateOpportunity
from codeforge.generation.context_builder import BoundedContext
from codeforge.generation.errors import (
    CandidateNotFoundError,
    CandidateStaleError,
    CandidateUnsuitableError,
    TaskQualityError,
)
from codeforge.generation.models import (
    CandidateSuitability,
    GenerationMetadata,
    TaskQualityReview,
    TaskSpec,
)
from codeforge.generation.prompt_templates import (
    PROMPT_VERSION,
    SYSTEM_SAFETY_PREAMBLE,
    TASK_SYNTHESIS_PROMPT,
)
from codeforge.generation.providers.base import LLMProvider

logger = logging.getLogger(__name__)


def evaluate_candidate_suitability(
    candidate: CandidateOpportunity,
    repo_root: Path,
    expected_commit: str,
    current_commit: str,
) -> CandidateSuitability:
    """Evaluates whether a Phase 2 candidate opportunity is suitable for benchmark generation."""
    reasons: list[str] = []
    risks: list[str] = []
    score = candidate.score

    # 1. Revision consistency check
    if expected_commit != "unavailable" and current_commit != "unavailable" and expected_commit != current_commit:
        raise CandidateStaleError(
            f"Repository commit changed from {expected_commit} to {current_commit}. Candidate is stale."
        )

    # 2. Target files existence
    missing_files = [f for f in candidate.target_files if not (repo_root / f).exists()]
    if missing_files:
        raise CandidateNotFoundError(f"Target file(s) missing on disk: {missing_files}")

    reasons.append(f"Target files verified on disk: {candidate.target_files}")

    # 3. Assess category suitability
    if candidate.category.value == "untested_module":
        reasons.append("Untested module provides high-yield benchmark opportunity for test generation")
        score = max(score, 75)
    elif candidate.category.value == "complexity_hotspot":
        reasons.append("Complexity hotspot indicates rich decision logic suitable for boundary verification")
        score = max(score, 70)
    elif candidate.category.value == "todo_fixme":
        risks.append("TODO comment may describe an unfeasible or incomplete architectural overhaul")
        score = min(score, 65)

    band = "high" if score >= 70 else ("medium" if score >= 40 else "low")
    needs_review = band == "low" or len(risks) > 0

    return CandidateSuitability(
        candidate_id=candidate.candidate_id,
        suitability_score=score,
        suitability_band=band,
        reasons=reasons,
        risks=risks,
        required_human_review=needs_review,
    )


def evaluate_task_quality(task_spec: TaskSpec, repo_root: Path) -> TaskQualityReview:
    """
    Performs deterministic, explainable quality review on a synthesized task specification.
    Returns quality score (0-100), quality band, warnings, and blocking issues.
    """
    blocking_issues: list[str] = []
    warnings: list[str] = []
    review_reasons: list[str] = []
    score = 100

    # 1. Title verification
    if len(task_spec.task_title.strip()) < 8:
        blocking_issues.append("Task title is too short or vague")
        score -= 20
    else:
        review_reasons.append("Task title is descriptive")

    # 2. Problem statement quality
    if len(task_spec.problem_statement.strip()) < 30:
        blocking_issues.append("Problem statement is too brief (< 30 characters)")
        score -= 30
    else:
        review_reasons.append("Problem statement provides clear context")

    # 3. Acceptance criteria testability
    if not task_spec.acceptance_criteria:
        blocking_issues.append("No acceptance criteria defined")
        score -= 40
    else:
        untestable = [ac.id for ac in task_spec.acceptance_criteria if not ac.testable]
        if untestable:
            blocking_issues.append(f"Acceptance criteria not testable: {untestable}")
            score -= 25
        else:
            review_reasons.append(f"Defined {len(task_spec.acceptance_criteria)} testable acceptance criteria")

    # 4. Target files on disk
    for tf in task_spec.target_files:
        if not (repo_root / tf).exists():
            blocking_issues.append(f"Target file `{tf}` does not exist on disk")
            score -= 35

    # 5. Requirements count
    if len(task_spec.requirements) < 1:
        blocking_issues.append("No requirements specified")
        score -= 20

    # 6. Out of scope / constraints clarity
    if not task_spec.constraints:
        warnings.append("No task constraints defined; consider specifying API compatibility constraints")
        score -= 5

    clamped_score = max(0, min(100, score))
    band = "high" if clamped_score >= 80 else ("medium" if clamped_score >= 60 else "low")
    passed = len(blocking_issues) == 0 and clamped_score >= 60

    return TaskQualityReview(
        task_id=task_spec.task_id,
        quality_score=clamped_score,
        quality_band=band,
        warnings=warnings,
        blocking_issues=blocking_issues,
        review_reasons=review_reasons,
        passed=passed,
    )


def synthesize_task(
    provider: LLMProvider,
    context: BoundedContext,
    candidate: CandidateOpportunity,
    repo_root: Path,
    task_id: str | None = None,
) -> tuple[TaskSpec, TaskQualityReview]:
    """Synthesizes a TaskSpec using LLMProvider and reviews it against deterministic quality gates."""
    chosen_task_id = task_id or f"task-{candidate.candidate_id.lower().replace('_', '-')}"

    # Format context files
    formatted_context_files = "\n\n".join(
        f"--- File: {cf.path} (Role: {cf.role}) ---\n{cf.content}" for cf in context.files
    )

    prompt = TASK_SYNTHESIS_PROMPT.format(
        system_preamble=SYSTEM_SAFETY_PREAMBLE,
        repository_name=context.repository_name,
        commit_sha=context.commit_sha,
        task_id=chosen_task_id,
        candidate_id=candidate.candidate_id,
        category=candidate.category.value,
        title=candidate.title,
        target_files=", ".join(candidate.target_files),
        target_symbols=", ".join(candidate.target_symbols) or "None",
        evidence="; ".join(candidate.evidence),
        context_files=formatted_context_files,
    )

    provider_info = provider.get_provider_info()
    metadata_ctx = {
        "task_id": chosen_task_id,
        "candidate_id": candidate.candidate_id,
        "target_file": candidate.target_files[0] if candidate.target_files else "src/main.py",
        "target_symbol": candidate.target_symbols[0] if candidate.target_symbols else "main",
        "repository_name": context.repository_name,
        "repository_revision": context.commit_sha,
    }

    task_spec = provider.generate_structured(
        prompt=prompt,
        schema=TaskSpec,
        stage="task_synthesis",
        metadata=metadata_ctx,
    )

    # For live LLMs, filter out hypothetical uncreated test file paths from target_files
    if not provider_info.get("is_mock", False):
        existing_targets = [tf for tf in task_spec.target_files if (repo_root / tf).exists()]
        if not existing_targets and candidate.target_files:
            existing_targets = [tf for tf in candidate.target_files if (repo_root / tf).exists()]
        if existing_targets:
            task_spec.target_files = existing_targets

    # Attach provenance metadata
    task_spec.generation_metadata = GenerationMetadata(
        provider=provider_info["provider"],
        model=provider_info["model"],
        prompt_version=PROMPT_VERSION,
        generation_timestamp=datetime.now(timezone.utc).isoformat(),
        source_candidate_id=candidate.candidate_id,
        source_manifest_hash=context.manifest_hash,
        source_revision=context.commit_sha,
        generation_stage="task_synthesis",
    )

    # Perform deterministic quality review
    quality_review = evaluate_task_quality(task_spec, repo_root)

    return task_spec, quality_review
