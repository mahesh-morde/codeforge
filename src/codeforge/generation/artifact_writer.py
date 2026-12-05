import json
import logging
import sys
from pathlib import Path
from typing import Any

from codeforge.generation.errors import PackageAssemblyError
from codeforge.generation.models import (
    GenerationPackage,
    generation_package_canonical_sha256,
)
from codeforge.models import CheckKind, CommandSpec, TaskPackage
from codeforge.models import TaskSpec as LegacyTaskSpec

logger = logging.getLogger(__name__)


def write_generation_package(
    pkg: GenerationPackage,
    output_dir: Path,
    context_manifest: dict[str, Any] | None = None,
    baseline_command: list[str] | None = None,
) -> Path:
    """
    Assembles and writes a complete, reproducible generation package to disk.
    
    Produces:
      - package.json: Phase 1 validation-compatible TaskPackage contract
      - task-spec.json: Rich Phase 3 task specification
      - reference.patch: Unified git diff reference implementation
      - tests/: Feature and regression test files ready for staging
      - feature-tests/: Dedicated feature test artifacts
      - regression-tests/: Dedicated regression test artifacts
      - context/context-manifest.json: Ingestion and context metadata
      - metadata/: Generation, quality review, patch review, and suitability metadata
      - README.md: Human-readable task benchmark overview
      - generation-package.json: Full serialized GenerationPackage with canonical SHA256
    """
    try:
        output_dir = Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)

        # 1. Compute canonical SHA256 hash
        pkg.package_sha256 = generation_package_canonical_sha256(pkg)

        # 2. Setup subdirectories
        tests_dir = output_dir / "tests"
        feature_tests_dir = output_dir / "feature-tests"
        regression_tests_dir = output_dir / "regression-tests"
        context_dir = output_dir / "context"
        metadata_dir = output_dir / "metadata"

        tests_dir.mkdir(parents=True, exist_ok=True)
        feature_tests_dir.mkdir(parents=True, exist_ok=True)
        regression_tests_dir.mkdir(parents=True, exist_ok=True)
        context_dir.mkdir(parents=True, exist_ok=True)
        metadata_dir.mkdir(parents=True, exist_ok=True)

        # 3. Write reference patch
        patch_path = output_dir / "reference.patch"
        patch_path.write_text(pkg.reference_patch.patch_content, encoding="utf-8")

        # 4. Write tests
        feature_file_names: list[str] = []
        for rel_path, content in pkg.feature_tests.test_content.items():
            fname = Path(rel_path).name
            feature_file_names.append(fname)
            (tests_dir / fname).write_text(content, encoding="utf-8")
            (feature_tests_dir / fname).write_text(content, encoding="utf-8")

        regression_file_names: list[str] = []
        for rel_path, content in pkg.regression_tests.test_content.items():
            fname = Path(rel_path).name
            regression_file_names.append(fname)
            (tests_dir / fname).write_text(content, encoding="utf-8")
            (regression_tests_dir / fname).write_text(content, encoding="utf-8")

        # 5. Write task-spec.json
        (output_dir / "task-spec.json").write_text(
            pkg.task_spec.model_dump_json(indent=2), encoding="utf-8"
        )

        # 6. Write metadata
        (metadata_dir / "generation.json").write_text(
            pkg.package_metadata.model_dump_json(indent=2), encoding="utf-8"
        )
        (metadata_dir / "quality-review.json").write_text(
            pkg.task_quality_review.model_dump_json(indent=2), encoding="utf-8"
        )
        (metadata_dir / "patch-review.json").write_text(
            pkg.patch_review.model_dump_json(indent=2), encoding="utf-8"
        )
        (metadata_dir / "suitability.json").write_text(
            pkg.candidate_suitability.model_dump_json(indent=2), encoding="utf-8"
        )

        # 7. Write context
        (context_dir / "context-manifest.json").write_text(
            json.dumps(context_manifest or {}, indent=2, sort_keys=True), encoding="utf-8"
        )

        # 8. Create Phase 1 validation-compatible package.json
        legacy_task = LegacyTaskSpec(
            task_id=pkg.task_spec.task_id,
            title=pkg.task_spec.task_title,
            difficulty=pkg.task_spec.difficulty,
            starting_revision=pkg.task_spec.repository_revision,
            problem_statement=pkg.task_spec.problem_statement,
            requirements=[req.description for req in pkg.task_spec.requirements],
            acceptance_criteria=[ac.description for ac in pkg.task_spec.acceptance_criteria],
            constraints=pkg.task_spec.constraints,
            variation_dimensions=pkg.task_spec.variation_dimensions,
        )

        # Determine test command prefix
        test_framework = pkg.task_spec.expected_test_framework or "pytest"
        if test_framework == "pytest":
            cmd_prefix = [sys.executable, "-m", "pytest", "-q"]
        else:
            cmd_prefix = pkg.task_spec.expected_test_command or ["pytest", "-q"]

        # Build command specs
        commands: list[CommandSpec] = []

        # Baseline gate
        if baseline_command:
            b_cmd = baseline_command
        else:
            # Fallback to lightweight python baseline check
            b_cmd = [sys.executable, "-c", "import sys; sys.exit(0)"]

        commands.append(
            CommandSpec(
                name="baseline_suite",
                kind=CheckKind.BASELINE,
                argv=b_cmd,
                timeout_seconds=30,
            )
        )

        # Feature gate
        feature_test_args = [f"tests/{fn}" for fn in feature_file_names] or ["tests"]
        commands.append(
            CommandSpec(
                name="feature_suite",
                kind=CheckKind.FEATURE,
                argv=cmd_prefix + feature_test_args,
                timeout_seconds=30,
            )
        )

        # Regression gate
        regression_test_args = [f"tests/{fn}" for fn in regression_file_names] or ["tests"]
        commands.append(
            CommandSpec(
                name="regression_suite",
                kind=CheckKind.REGRESSION,
                argv=cmd_prefix + regression_test_args,
                timeout_seconds=30,
            )
        )

        task_package = TaskPackage(
            schema_version="1.0",
            task=legacy_task,
            reference_patch="reference.patch",
            tests_path="tests",
            commands=commands,
        )

        (output_dir / "package.json").write_text(
            task_package.model_dump_json(indent=2), encoding="utf-8"
        )

        # 9. Full serialized GenerationPackage
        (output_dir / "generation-package.json").write_text(
            pkg.model_dump_json(indent=2), encoding="utf-8"
        )

        # 10. Write human-readable README.md
        readme_content = _generate_package_readme(pkg)
        (output_dir / "README.md").write_text(readme_content, encoding="utf-8")

        logger.info(
            f"Successfully assembled GenerationPackage {pkg.task_id} at {output_dir} (SHA256: {pkg.package_sha256[:12]}...)"
        )
        return output_dir

    except Exception as exc:
        logger.exception("Failed to assemble generation package")
        raise PackageAssemblyError(f"Failed to assemble package at {output_dir}: {exc}") from exc


def _generate_package_readme(pkg: GenerationPackage) -> str:
    """Generates human-readable Markdown README for the package."""
    req_lines = "\n".join(f"- **{r.id}** ({r.priority}): {r.description}" for r in pkg.task_spec.requirements)
    ac_lines = "\n".join(
        f"- [{ac.id}] {ac.description} (Testable: {ac.testable})"
        for ac in pkg.task_spec.acceptance_criteria
    )
    constraint_lines = "\n".join(f"- {c}" for c in pkg.task_spec.constraints) or "None"
    out_of_scope_lines = "\n".join(f"- {o}" for o in pkg.task_spec.out_of_scope) or "None"
    changed_files = "\n".join(f"- `{f}`" for f in pkg.reference_patch.changed_files)

    return f"""# Task Benchmark: {pkg.task_spec.task_title}

**Task ID:** `{pkg.task_id}`  
**Candidate ID:** `{pkg.candidate_id}`  
**Repository:** `{pkg.repository_name}` (`{pkg.repository_revision}`)  
**Difficulty:** `{pkg.task_spec.difficulty}` | **Category:** `{pkg.task_spec.task_category}`  
**Canonical Hash:** `{pkg.package_sha256}`  
**Quality Score:** `{pkg.task_quality_review.quality_score}/100` ({pkg.task_quality_review.quality_band})  
**Validation Status:** `{pkg.validation_status}`  

---

## Problem Statement

{pkg.task_spec.problem_statement}

### Background Context
{pkg.task_spec.background_context or "N/A"}

### Expected Behavior
{pkg.task_spec.expected_behavior}

---

## Requirements
{req_lines}

## Acceptance Criteria
{ac_lines}

## Constraints
{constraint_lines}

## Out of Scope
{out_of_scope_lines}

---

## Reference Implementation
- **Patch Additions:** +{pkg.reference_patch.additions} lines
- **Patch Deletions:** -{pkg.reference_patch.deletions} lines
- **Files Modified:**
{changed_files}

---

## Validation Instructions

Validate this benchmark candidate using CodeForge differential validation:

```bash
codeforge validate <path-to-repo> {pkg.task_id}/package.json --allow-local-exec
```
"""
