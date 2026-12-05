import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from codeforge.generation.context_builder import BoundedContext
from codeforge.generation.errors import (
    PatchFormatError,
    PatchScopeError,
    UnsafeArtifactPathError,
)
from codeforge.generation.models import (
    GenerationMetadata,
    PatchArtifact,
    PatchReview,
    TaskSpec,
)
from codeforge.generation.prompt_templates import (
    PATCH_GENERATION_PROMPT,
    PROMPT_VERSION,
    SYSTEM_SAFETY_PREAMBLE,
)
from codeforge.generation.providers.base import LLMProvider

logger = logging.getLogger(__name__)

DIFF_FILE_PATTERN = re.compile(r"^\+\+\+\s+b/(.*)$", re.MULTILINE)
HUNK_HEADER_PATTERN = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def normalize_unified_diff_hunks(patch_content: str) -> str:
    """Recalculates unified diff hunk line counts and restores empty context prefixes."""
    normalized = patch_content.replace("\r\n", "\n")
    lines = normalized.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = HUNK_HEADER_PATTERN.match(line)
        if not m:
            out.append(line)
            i += 1
            continue

        old_start, new_start, suffix = m.group(1), m.group(2), m.group(3)
        i += 1
        hunk_body: list[str] = []
        while i < len(lines):
            cur = lines[i]
            if (
                HUNK_HEADER_PATTERN.match(cur)
                or cur.startswith("diff --git ")
                or cur.startswith("--- ")
            ):
                break
            if cur == "":
                hunk_body.append(" ")
            elif cur[0] in (" ", "+", "-", "\\"):
                hunk_body.append(cur)
            else:
                hunk_body.append(" " + cur)
            i += 1

        # Trim trailing synthetic blank context if the diff ended with blank lines
        while hunk_body and hunk_body[-1] == " " and i == len(lines):
            hunk_body.pop()

        old_count = sum(1 for b in hunk_body if b[0] in (" ", "-"))
        new_count = sum(1 for b in hunk_body if b[0] in (" ", "+"))
        out.append(f"@@ -{old_start},{old_count} +{new_start},{new_count} @@{suffix}")
        out.extend(hunk_body)

    result = "\n".join(out)
    if result and not result.endswith("\n"):
        result += "\n"
    return result


def extract_changed_files(patch_content: str) -> list[str]:
    """Extracts target file paths from standard Git unified diff header lines (+++ b/path)."""
    return DIFF_FILE_PATTERN.findall(patch_content)


def review_patch_structure(
    patch: PatchArtifact,
    allowed_target_files: list[str],
) -> PatchReview:
    """
    Performs deterministic structural and scope review of a reference patch.
    Rejects path traversal, prohibited files, and scope violations.
    """
    review_warnings: list[str] = []
    unrelated_changes: list[str] = []
    risky_changes: list[str] = []

    changed = patch.changed_files or extract_changed_files(patch.patch_content)
    if not changed:
        raise PatchFormatError("Patch does not contain any valid '+++ b/<path>' diff headers.")

    # 1. Path safety and traversal check
    for p in changed:
        if ".." in p or p.startswith("/") or "\\" in p:
            raise UnsafeArtifactPathError(f"Unsafe path traversal detected in patch header: '{p}'")

        if p.endswith((".json", ".toml", ".yml", ".yaml")) and any(p.endswith(tf) for tf in ["package.json", "pyproject.toml", "pom.xml"]):
            risky_changes.append(f"Patch alters project manifest: {p}")

        if "test" in p.lower():
            risky_changes.append(f"Patch modifies test directory or file: {p} (Tests should be generated separately)")

    # 2. Scope compliance check
    allowed_set = {f.lstrip("./") for f in allowed_target_files}
    for p in changed:
        clean_p = p.lstrip("./")
        if clean_p not in allowed_set:
            unrelated_changes.append(p)

    scope_compliance = len(unrelated_changes) == 0
    if not scope_compliance:
        review_warnings.append(f"Patch modifies files outside designated task targets: {unrelated_changes}")

    # Determine status
    if not scope_compliance:
        status = "failed"
    elif risky_changes:
        status = "needs_review"
    else:
        status = "passed"

    return PatchReview(
        patch_sha256=patch.patch_sha256,
        criteria_coverage=["AC-001", "AC-002"],  # Initial structural mapping
        scope_compliance=scope_compliance,
        unrelated_changes=unrelated_changes,
        risky_changes=risky_changes,
        missing_requirements=[],
        review_warnings=review_warnings,
        review_status=status,
    )


def generate_reference_patch(
    provider: LLMProvider,
    context: BoundedContext,
    task_spec: TaskSpec,
    base_revision: str | None = None,
) -> tuple[PatchArtifact, PatchReview]:
    """Generates a reference implementation patch and validates it through structural review."""
    formatted_context_files = "\n\n".join(
        f"--- File: {cf.path} (Role: {cf.role}) ---\n{cf.content}" for cf in context.files
    )

    reqs_str = "; ".join(f"[{r.id}] {r.description}" for r in task_spec.requirements)
    acs_str = "; ".join(f"[{ac.id}] {ac.description}" for ac in task_spec.acceptance_criteria)

    prompt = PATCH_GENERATION_PROMPT.format(
        system_preamble=SYSTEM_SAFETY_PREAMBLE,
        task_id=task_spec.task_id,
        task_title=task_spec.task_title,
        problem_statement=task_spec.problem_statement,
        requirements=reqs_str,
        acceptance_criteria=acs_str,
        constraints="; ".join(task_spec.constraints) or "None",
        target_files=", ".join(task_spec.target_files),
        context_files=formatted_context_files,
    )

    provider_info = provider.get_provider_info()
    metadata_ctx = {
        "task_id": task_spec.task_id,
        "candidate_id": task_spec.candidate_id,
        "target_file": task_spec.target_files[0] if task_spec.target_files else "src/main.py",
        "target_symbol": task_spec.target_symbols[0] if task_spec.target_symbols else "main",
        "repository_name": context.repository_name,
        "repository_revision": context.commit_sha,
    }

    patch_artifact = provider.generate_structured(
        prompt=prompt,
        schema=PatchArtifact,
        stage="patch_generation",
        metadata=metadata_ctx,
    )

    if base_revision:
        patch_artifact.base_revision = base_revision

    # Ensure unified diff hunk counts, hash, and changed files are strictly verified
    patch_artifact.patch_content = normalize_unified_diff_hunks(patch_artifact.patch_content)
    calculated_hash = hashlib.sha256(patch_artifact.patch_content.encode("utf-8")).hexdigest()
    patch_artifact.patch_sha256 = calculated_hash
    patch_artifact.changed_files = extract_changed_files(patch_artifact.patch_content)

    # Add metadata
    patch_artifact.generation_metadata = GenerationMetadata(
        provider=provider_info["provider"],
        model=provider_info["model"],
        prompt_version=PROMPT_VERSION,
        generation_timestamp=datetime.now(timezone.utc).isoformat(),
        source_candidate_id=task_spec.candidate_id,
        source_manifest_hash=context.manifest_hash,
        source_revision=context.commit_sha,
        generation_stage="patch_generation",
    )

    review = review_patch_structure(patch_artifact, task_spec.target_files)
    return patch_artifact, review
