import ast
import logging
from datetime import datetime, timezone
from pathlib import Path

from codeforge.generation.context_builder import BoundedContext
from codeforge.generation.errors import TestArtifactError, UnsafeArtifactPathError
from codeforge.generation.models import GenerationMetadata, TaskSpec, TestArtifact
from codeforge.generation.prompt_templates import (
    FEATURE_TEST_PROMPT,
    PROMPT_VERSION,
    REGRESSION_TEST_PROMPT,
    SYSTEM_SAFETY_PREAMBLE,
)
from codeforge.generation.providers.base import LLMProvider

logger = logging.getLogger(__name__)


def validate_test_artifact(artifact: TestArtifact) -> None:
    """
    Validates a generated test artifact.
    Checks for safe relative paths, non-empty files, and syntax validity for Python.
    """
    if not artifact.test_files:
        raise TestArtifactError(f"Test artifact '{artifact.artifact_id}' contains no test files.")

    for test_path in artifact.test_files:
        # Path traversal checks
        if ".." in test_path or test_path.startswith("/") or "\\" in test_path:
            raise UnsafeArtifactPathError(f"Unsafe path traversal detected in test path: '{test_path}'")

        content = artifact.test_content.get(test_path, "")
        if not content.strip():
            raise TestArtifactError(f"Test file '{test_path}' has empty content in test artifact.")

        # Python syntax validation
        if test_path.endswith(".py"):
            try:
                ast.parse(content, filename=test_path)
            except SyntaxError as e:
                raise TestArtifactError(
                    f"Generated test file '{test_path}' contains syntax error: {e.msg} at line {e.lineno}"
                ) from e


def _generate_and_validate_tests(
    provider: LLMProvider,
    context: BoundedContext,
    task_spec: TaskSpec,
    prompt: str,
    stage: str,
    meta: dict[str, str],
) -> TestArtifact:
    """Generates a TestArtifact and validates syntax, retrying once for non-mock LLMs on syntax errors."""
    provider_info = provider.get_provider_info()
    max_attempts = 1 if provider_info.get("is_mock", False) else 2
    current_prompt = prompt
    last_exc: Exception | None = None

    for _ in range(max_attempts):
        test_artifact = provider.generate_structured(
            prompt=current_prompt,
            schema=TestArtifact,
            stage=stage,
            metadata=meta,
        )
        test_artifact.generation_metadata = GenerationMetadata(
            provider=provider_info.get("provider", "unknown"),
            model=provider_info.get("model", "unknown"),
            prompt_version=PROMPT_VERSION,
            generation_timestamp=datetime.now(timezone.utc).isoformat(),
            source_candidate_id=task_spec.candidate_id,
            source_manifest_hash=context.manifest_hash,
            source_revision=context.commit_sha,
            generation_stage=stage,
        )
        try:
            validate_test_artifact(test_artifact)
            return test_artifact
        except TestArtifactError as exc:
            last_exc = exc
            current_prompt = (
                prompt
                + f"\n\nPREVIOUS OUTPUT FAILED VALIDATION ({exc}). "
                "Fix the Python syntax and indentation inside test_content so ast.parse succeeds."
            )

    raise last_exc  # type: ignore[misc]


def generate_feature_tests(
    provider: LLMProvider,
    context: BoundedContext,
    task_spec: TaskSpec,
) -> TestArtifact:
    """
    Generates independent feature tests based solely on the task specification and acceptance criteria.
    CRITICAL: Never receives the reference patch, ensuring tests remain independent ground truth.
    """
    formatted_context_files = "\n\n".join(
        f"--- File: {cf.path} (Role: {cf.role}) ---\n{cf.content}" for cf in context.files
    )

    formatted_ac = "\n".join(
        f"- [{ac.id}] {ac.description} (Testable: {ac.testable})"
        for ac in task_spec.acceptance_criteria
    )

    prompt = FEATURE_TEST_PROMPT.format(
        system_preamble=SYSTEM_SAFETY_PREAMBLE,
        task_id=task_spec.task_id,
        task_title=task_spec.task_title,
        problem_statement=task_spec.problem_statement,
        acceptance_criteria=formatted_ac,
        target_files=", ".join(task_spec.target_files),
        test_framework=task_spec.expected_test_framework,
        context_files=formatted_context_files,
    )

    primary_target = task_spec.target_files[0] if task_spec.target_files else "src/module.py"
    primary_symbol = task_spec.target_symbols[0] if task_spec.target_symbols else "target_function"

    meta = {
        "task_id": task_spec.task_id,
        "candidate_id": task_spec.candidate_id,
        "repository_name": task_spec.repository_name,
        "repository_revision": task_spec.repository_revision,
        "target_file": primary_target,
        "target_symbol": primary_symbol,
        "test_type": "feature",
    }

    return _generate_and_validate_tests(
        provider=provider,
        context=context,
        task_spec=task_spec,
        prompt=prompt,
        stage="feature_tests",
        meta=meta,
    )


def generate_regression_tests(
    provider: LLMProvider,
    context: BoundedContext,
    task_spec: TaskSpec,
) -> TestArtifact:
    """
    Generates regression tests guarding existing neighboring behavior around target symbols.
    """
    formatted_context_files = "\n\n".join(
        f"--- File: {cf.path} (Role: {cf.role}) ---\n{cf.content}" for cf in context.files
    )

    prompt = REGRESSION_TEST_PROMPT.format(
        system_preamble=SYSTEM_SAFETY_PREAMBLE,
        task_id=task_spec.task_id,
        task_title=task_spec.task_title,
        target_files=", ".join(task_spec.target_files),
        target_symbols=", ".join(task_spec.target_symbols) or "None",
        test_framework=task_spec.expected_test_framework,
        context_files=formatted_context_files,
    )

    primary_target = task_spec.target_files[0] if task_spec.target_files else "src/module.py"
    primary_symbol = task_spec.target_symbols[0] if task_spec.target_symbols else "target_function"

    meta = {
        "task_id": task_spec.task_id,
        "candidate_id": task_spec.candidate_id,
        "repository_name": task_spec.repository_name,
        "repository_revision": task_spec.repository_revision,
        "target_file": primary_target,
        "target_symbol": primary_symbol,
        "test_type": "regression",
    }

    return _generate_and_validate_tests(
        provider=provider,
        context=context,
        task_spec=task_spec,
        prompt=prompt,
        stage="regression_tests",
        meta=meta,
    )
