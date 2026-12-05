import hashlib
from typing import Any, TypeVar
from pydantic import BaseModel

from codeforge.generation.errors import (
    ProviderRateLimitError,
    ProviderTimeoutError,
    StructuredOutputError,
)
from codeforge.generation.models import (
    AcceptanceCriterion,
    GenerationMetadata,
    PatchArtifact,
    RequirementSpec,
    TaskSpec,
    TestArtifact,
)
from codeforge.generation.providers.base import LLMProvider

T = TypeVar("T", bound=BaseModel)


class MockProvider(LLMProvider):
    """
    Deterministic mock provider for automated tests and offline dry runs.
    Requires no API keys, no internet access, and no network dependencies.
    """

    def __init__(
        self,
        model: str = "mock-model-v1",
        simulate_timeout: bool = False,
        simulate_rate_limit: bool = False,
        simulate_malformed: bool = False,
        fail_quality_gate: bool = False,
        unsafe_patch_path: bool = False,
        out_of_scope_patch: bool = False,
        malformed_tests: bool = False,
    ) -> None:
        self.model = model
        self.simulate_timeout = simulate_timeout
        self.simulate_rate_limit = simulate_rate_limit
        self.simulate_malformed = simulate_malformed
        self.fail_quality_gate = fail_quality_gate
        self.unsafe_patch_path = unsafe_patch_path
        self.out_of_scope_patch = out_of_scope_patch
        self.malformed_tests = malformed_tests
        self.call_count = 0

    def get_provider_info(self) -> dict[str, Any]:
        return {
            "provider": "mock",
            "model": self.model,
            "has_api_key": False,
            "is_mock": True,
            "call_count": self.call_count,
        }

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        stage: str,
        metadata: dict[str, Any] | None = None,
    ) -> T:
        self.call_count += 1
        meta = metadata or {}

        if self.simulate_timeout:
            raise ProviderTimeoutError("MockProvider simulated a provider timeout after 30s")

        if self.simulate_rate_limit:
            raise ProviderRateLimitError("MockProvider simulated HTTP 429 Too Many Requests")

        if self.simulate_malformed:
            raise StructuredOutputError("MockProvider simulated malformed JSON unparseable by Pydantic")

        target_file = meta.get("target_file", "src/module.py")
        target_symbol = meta.get("target_symbol", "calculate_discount")
        task_id = meta.get("task_id", "task-mock-001")
        candidate_id = meta.get("candidate_id", "OPP-MOCK-001")
        repo_name = meta.get("repository_name", "mock_repo")
        repo_rev = meta.get("repository_revision", "HEAD")

        # 1. TaskSpec Synthesis
        if schema is TaskSpec or issubclass(schema, TaskSpec):
            if self.fail_quality_gate:
                # Deliberately fails quality check (too short problem statement, no ACs)
                return TaskSpec(  # type: ignore
                    task_id=task_id,
                    candidate_id=candidate_id,
                    repository_name=repo_name,
                    repository_revision=repo_rev,
                    task_title="Bad Task",
                    task_slug="bad-task",
                    task_category="bug_fix",
                    difficulty="easy",
                    problem_statement="Short statement",  # triggers warning
                    expected_behavior="Does stuff",
                    requirements=[RequirementSpec(id="REQ-001", description="Do something must be done")],
                    acceptance_criteria=[AcceptanceCriterion(id="AC-001", description="Passes testable check", testable=False)],  # untestable
                    target_files=[target_file],
                )

            return TaskSpec(  # type: ignore
                task_id=task_id,
                candidate_id=candidate_id,
                repository_name=repo_name,
                repository_revision=repo_rev,
                task_title=f"Implement robust verification for {target_symbol}",
                task_slug=f"verify-{target_symbol.replace('_', '-')}",
                task_category="feature_development",
                difficulty="medium",
                problem_statement=(
                    f"The current implementation of {target_symbol} in `{target_file}` lacks boundary verification "
                    f"and input validation for boundary states. Implement handling for negative inputs and boundary thresholds."
                ),
                background_context=f"Module `{target_file}` handles core business calculation and state management.",
                expected_behavior=f"When {target_symbol} receives valid inputs, it applies expected calculation. Invalid inputs raise ValueError.",
                requirements=[
                    RequirementSpec(id="REQ-001", description=f"{target_symbol} must correctly process valid inputs.", priority="must"),
                    RequirementSpec(id="REQ-002", description=f"{target_symbol} must validate boundaries and reject negative values.", priority="must"),
                ],
                acceptance_criteria=[
                    AcceptanceCriterion(id="AC-001", description="Returns calculated result when parameters are within boundary thresholds.", testable=True),
                    AcceptanceCriterion(id="AC-002", description="Raises ValueError when negative or exceeding boundary input is passed.", testable=True),
                ],
                constraints=["Do not modify public function signature.", "Maintain backwards compatibility with existing consumers."],
                out_of_scope=["UI redesign", "Database schema modifications"],
                target_files=[target_file],
                target_symbols=[target_symbol],
                affected_components=["core_service"],
                expected_test_framework="pytest",
                expected_test_command=["pytest", "-q"],
                variation_dimensions={"boundary": "upper/lower thresholds", "error_handling": "ValueError"},
                estimated_complexity="medium",
            )

        # 2. PatchArtifact Generation
        if schema is PatchArtifact or issubclass(schema, PatchArtifact):
            diff_file = "../outside.py" if self.unsafe_patch_path else (
                "unrelated/unauthorized.py" if self.out_of_scope_patch else target_file
            )
            patch_text = (
                f"--- a/{diff_file}\n"
                f"+++ b/{diff_file}\n"
                "@@ -1,2 +1,4 @@\n"
                f" def {target_symbol}(amount: float, percentage: float) -> float:\n"
                "+    if percentage < 0:\n"
                "+        raise ValueError('Percentage cannot be negative')\n"
                "+    return amount * (1.0 - percentage / 100.0)\n"
                "-    return amount\n"
            )
            sha256_hash = hashlib.sha256(patch_text.encode("utf-8")).hexdigest()

            return PatchArtifact(  # type: ignore
                artifact_id=f"patch-{task_id}",
                task_id=task_id,
                base_revision=repo_rev,
                patch_content=patch_text,
                changed_files=[diff_file],
                additions=3,
                deletions=1,
                patch_sha256=sha256_hash,
                validation_status="pending",
            )

        # 3. TestArtifact Generation
        if schema is TestArtifact or issubclass(schema, TestArtifact):
            test_type = meta.get("test_type", "feature")
            test_file_path = f"tests/test_{target_symbol}_{test_type}.py"
            if self.malformed_tests:
                test_code = "def broken_syntax(:\n    assert True\n"
            elif test_type == "feature":
                test_code = (
                    f"import pytest\n"
                    f"from discount import {target_symbol}\n\n"
                    f"def test_{target_symbol}_calculates_correctly():\n"
                    f"    assert {target_symbol}(100.0, 10.0) == 90.0\n\n"
                    f"def test_{target_symbol}_rejects_negative():\n"
                    f"    with pytest.raises(ValueError):\n"
                    f"        {target_symbol}(100.0, -5.0)\n"
                )
            else:
                test_code = (
                    f"from discount import {target_symbol}\n\n"
                    f"def test_{target_symbol}_zero_discount_regression():\n"
                    f"    assert {target_symbol}(100.0, 0.0) == 100.0\n"
                )

            return TestArtifact(  # type: ignore
                artifact_id=f"test-{test_type}-{task_id}",
                task_id=task_id,
                test_type=test_type,
                framework="pytest",
                test_files=[test_file_path],
                test_content={test_file_path: test_code},
                expected_behavior_covered=[f"Validates behavior of {target_symbol} under {test_type} scenarios"],
                acceptance_criteria_covered=["AC-001", "AC-002"],
                validation_status="pending",
            )

        raise ValueError(f"MockProvider does not have a predefined mock generator for schema {schema}")
