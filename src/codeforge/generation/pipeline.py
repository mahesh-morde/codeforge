import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.analysis import analyze_repository
from codeforge.analysis.models import (
    OpportunityReport,
    RepositoryManifest,
    manifest_canonical_sha256,
)
from codeforge.generation.artifact_writer import write_generation_package
from codeforge.generation.context_builder import ContextBuilder
from codeforge.generation.errors import (
    CandidateNotFoundError,
    CandidateStaleError,
    CandidateUnsuitableError,
    PatchScopeError,
    TaskQualityError,
)
from codeforge.generation.models import (
    GenerationMetadata,
    GenerationPackage,
    generation_package_canonical_sha256,
)
from codeforge.generation.patch_generator import (
    generate_reference_patch,
    review_patch_structure,
)
from codeforge.generation.prompt_templates import PROMPT_VERSION
from codeforge.generation.providers import get_provider
from codeforge.generation.providers.base import LLMProvider
from codeforge.generation.task_synthesizer import (
    evaluate_candidate_suitability,
    synthesize_task,
)
from codeforge.generation.test_generator import (
    generate_feature_tests,
    generate_regression_tests,
)
from codeforge.repository import git_revision

logger = logging.getLogger(__name__)


def run_generation_pipeline(
    repo_path: str | Path,
    candidate_id: str,
    output_dir: str | Path | None = None,
    provider_name: str = "mock",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    task_id: str | None = None,
    dry_run: bool = False,
    force_reanalyze: bool = False,
    verbose: bool = False,
    provider: LLMProvider | None = None,
) -> tuple[GenerationPackage | dict[str, Any], Path | None]:
    """
    Executes the 10-stage benchmark generation pipeline.
    
    Stages:
      1. Candidate Selection & Suitability Evaluation
      2. Context Construction (Ranked, Budgeted, Redacted)
      3. Task Specification Generation
      4. Task Quality Review (0-100 score, blocking issues)
      5. Reference Patch Generation (Unified diff)
      6. Patch Structural & Scope Review
      7. Independent Feature Test Generation (No reference patch in prompt)
      8. Independent Regression Test Generation
      9. Artifact Package Assembly (package.json, patch, tests, README)
     10. Validation Ready Status (Ready for Phase 1 differential validation)
    """
    repo_root = Path(repo_path).resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise ValueError(f"Repository path does not exist or is not a directory: {repo_root}")

    # =========================================================================
    # STAGE 1: Candidate Selection & Suitability
    # =========================================================================
    codeforge_dir = repo_root / ".codeforge"
    manifest_file = (
        (codeforge_dir / "repository_manifest.json")
        if (codeforge_dir / "repository_manifest.json").exists()
        else (codeforge_dir / "repository-manifest.json")
    )
    opportunities_file = codeforge_dir / "opportunities.json"

    manifest: RepositoryManifest
    opp_report: OpportunityReport

    if not force_reanalyze and manifest_file.exists() and opportunities_file.exists():
        logger.info(f"Loading existing repository analysis from {codeforge_dir}")
        manifest = RepositoryManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))
        opp_report = OpportunityReport.model_validate_json(opportunities_file.read_text(encoding="utf-8"))
    else:
        logger.info(f"Analyzing repository {repo_root} to discover candidate opportunities...")
        manifest, opp_report = analyze_repository(repo_root)

    # Locate candidate
    candidate = next((c for c in opp_report.opportunities if c.candidate_id == candidate_id), None)
    if candidate is None:
        raise CandidateNotFoundError(
            f"Candidate opportunity '{candidate_id}' not found in repository analysis. "
            f"Discovered candidates: {[c.candidate_id for c in opp_report.opportunities[:5]]}..."
        )

    # Validate revision consistency
    current_commit = git_revision(repo_root)
    if (
        manifest.commit_sha != "unavailable"
        and current_commit != "unavailable"
        and manifest.commit_sha != current_commit
    ):
        raise CandidateStaleError(
            f"Repository commit changed from {manifest.commit_sha} to {current_commit}. "
            f"Candidate '{candidate_id}' is stale. Re-run 'codeforge analyze' first."
        )

    # Evaluate suitability
    suitability = evaluate_candidate_suitability(
        candidate=candidate,
        repo_root=repo_root,
        expected_commit=manifest.commit_sha,
        current_commit=current_commit,
    )

    # =========================================================================
    # STAGE 2: Context Construction
    # =========================================================================
    context_builder = ContextBuilder(repo_root=repo_root)
    context = context_builder.build_context(candidate)

    if dry_run:
        logger.info(f"Dry run completed for candidate {candidate_id}")
        dry_run_summary: dict[str, Any] = {
            "dry_run": True,
            "candidate_id": candidate.candidate_id,
            "title": candidate.title,
            "category": candidate.category.value,
            "suitability_score": suitability.suitability_score,
            "suitability_band": suitability.suitability_band,
            "suitability_reasons": suitability.reasons,
            "suitability_risks": suitability.risks,
            "context_files_count": len(context.files),
            "context_files": [f.path for f in context.files],
            "context_char_count": context.total_characters,
            "estimated_tokens": context.total_characters // 4,
            "redacted_secrets": context.redacted_secrets_count,
            "neutralized_injections": context.neutralized_injections_count,
            "target_files": candidate.target_files,
            "target_symbols": candidate.target_symbols,
            "status": "ready_for_generation",
        }
        return dry_run_summary, None

    # Resolve LLM Provider
    resolved_provider: LLMProvider
    if provider is not None:
        resolved_provider = provider
    else:
        resolved_provider = get_provider(
            provider_name=provider_name,
            model=model,
            api_key=api_key,
            base_url=base_url,
        )

    # =========================================================================
    # STAGE 3: Task Specification Generation
    # =========================================================================
    task_spec, quality_review = synthesize_task(
        provider=resolved_provider,
        context=context,
        candidate=candidate,
        repo_root=repo_root,
        task_id=task_id,
    )

    # =========================================================================
    # STAGE 4: Task Quality Review
    # =========================================================================
    if not quality_review.passed:
        issues = "; ".join(quality_review.blocking_issues)
        raise TaskQualityError(
            f"Generated TaskSpec failed quality review with score {quality_review.quality_score}/100: {issues}"
        )

    # =========================================================================
    # STAGE 5: Reference Patch Generation
    # =========================================================================
    reference_patch, patch_review = generate_reference_patch(
        provider=resolved_provider,
        context=context,
        task_spec=task_spec,
        base_revision=current_commit,
    )

    # =========================================================================
    # STAGE 6: Patch Structural & Scope Review
    # =========================================================================
    if patch_review.review_status == "failed":
        issues = "; ".join(patch_review.unrelated_changes)
        raise PatchScopeError(f"Patch modifies files outside permitted target scope: {issues}")

    # =========================================================================
    # STAGE 7: Independent Feature Test Generation (NO reference patch)
    # =========================================================================
    feature_tests = generate_feature_tests(
        provider=resolved_provider,
        context=context,
        task_spec=task_spec,
    )

    # =========================================================================
    # STAGE 8: Independent Regression Test Generation
    # =========================================================================
    regression_tests = generate_regression_tests(
        provider=resolved_provider,
        context=context,
        task_spec=task_spec,
    )

    # =========================================================================
    # STAGE 9: Artifact Package Assembly
    # =========================================================================
    provider_info = resolved_provider.get_provider_info()
    pkg_metadata = GenerationMetadata(
        provider=provider_info.get("provider", "unknown"),
        model=provider_info.get("model", "unknown"),
        prompt_version=PROMPT_VERSION,
        generation_timestamp=datetime.now(timezone.utc).isoformat(),
        source_candidate_id=candidate.candidate_id,
        source_manifest_hash=manifest_canonical_sha256(manifest),
        source_revision=current_commit,
        generation_stage="package_assembly",
    )

    gen_package = GenerationPackage(
        package_schema_version="1.0",
        task_id=task_spec.task_id,
        candidate_id=candidate.candidate_id,
        repository_name=context.repository_name,
        repository_revision=current_commit,
        repository_manifest_hash=manifest_canonical_sha256(manifest),
        task_spec=task_spec,
        reference_patch=reference_patch,
        feature_tests=feature_tests,
        regression_tests=regression_tests,
        task_quality_review=quality_review,
        patch_review=patch_review,
        candidate_suitability=suitability,
        package_metadata=pkg_metadata,
        generation_status="completed",
        validation_status="not_run",
    )

    # Derive baseline test command if test suite exists
    baseline_cmd: list[str] | None = None
    if manifest.test_files and manifest.detected_test_frameworks:
        dtf = manifest.detected_test_frameworks[0]
        if dtf.framework == "pytest":
            baseline_cmd = [sys.executable, "-m", "pytest", "-q"] + manifest.test_files
        elif dtf.commands and dtf.commands[0].argv:
            baseline_cmd = dtf.commands[0].argv + manifest.test_files

    # Determine destination directory
    dest_dir = Path(output_dir) if output_dir else (repo_root / "codeforge-output" / f"task-{task_spec.task_id}")

    context_manifest_data = {
        "candidate_id": candidate.candidate_id,
        "repository_name": context.repository_name,
        "commit_sha": context.commit_sha,
        "files_selected": [f.path for f in context.files],
        "total_characters": context.total_characters,
        "redacted_secrets": context.redacted_secrets_count,
        "neutralized_injections": context.neutralized_injections_count,
    }

    written_path = write_generation_package(
        pkg=gen_package,
        output_dir=dest_dir,
        context_manifest=context_manifest_data,
        baseline_command=baseline_cmd,
    )

    # =========================================================================
    # STAGE 10: Validation Ready
    # =========================================================================
    logger.info(f"GenerationPackage {gen_package.task_id} successfully created and ready for validation.")
    return gen_package, written_path
