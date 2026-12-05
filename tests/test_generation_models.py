import pytest
from pydantic import ValidationError

from codeforge.generation.models import (
    AcceptanceCriterion,
    GenerationMetadata,
    PatchArtifact,
    RequirementSpec,
    TaskSpec,
    TestArtifact,
)
from codeforge.generation.providers import MockProvider, OpenAICompatibleProvider, get_provider
from codeforge.generation.errors import (
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    StructuredOutputError,
)


def test_task_spec_validation_unique_ids():
    # Duplicate requirement IDs should fail validation
    with pytest.raises(ValidationError):
        TaskSpec(
            task_id="t-001",
            candidate_id="c-001",
            repository_name="repo",
            repository_revision="abc",
            task_title="Title",
            task_slug="slug",
            task_category="feature",
            difficulty="easy",
            problem_statement="Problem statement with adequate length for validation.",
            expected_behavior="Expected behavior clearly defined.",
            requirements=[
                RequirementSpec(id="REQ-001", description="Requirement one"),
                RequirementSpec(id="REQ-001", description="Requirement duplicate"),
            ],
            acceptance_criteria=[AcceptanceCriterion(id="AC-001", description="Criterion one")],
            target_files=["src/main.py"],
        )


def test_task_spec_unsafe_target_path():
    with pytest.raises(ValidationError):
        TaskSpec(
            task_id="t-001",
            candidate_id="c-001",
            repository_name="repo",
            repository_revision="abc",
            task_title="Title",
            task_slug="slug",
            task_category="feature",
            difficulty="easy",
            problem_statement="Problem statement with adequate length for validation.",
            expected_behavior="Expected behavior clearly defined.",
            requirements=[RequirementSpec(id="REQ-001", description="Requirement one")],
            acceptance_criteria=[AcceptanceCriterion(id="AC-001", description="Criterion one")],
            target_files=["../escape.py"],
        )


def test_patch_artifact_validation():
    # Empty patch should fail
    with pytest.raises(ValidationError):
        PatchArtifact(
            artifact_id="p-1",
            task_id="t-1",
            base_revision="abc",
            patch_content="",
            patch_sha256="a" * 64,
        )

    # Missing diff headers should fail
    with pytest.raises(ValidationError):
        PatchArtifact(
            artifact_id="p-1",
            task_id="t-1",
            base_revision="abc",
            patch_content="just some text without unified diff headers",
            patch_sha256="a" * 64,
        )

    # Omitted or placeholder patch_sha256 should auto-compute deterministically
    auto_patch = PatchArtifact(
        artifact_id="p-2",
        task_id="t-1",
        base_revision="abc",
        patch_content="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
        patch_sha256="short-placeholder",
    )
    assert len(auto_patch.patch_sha256) == 64


def test_normalize_unified_diff_hunks():
    from codeforge.generation.patch_generator import normalize_unified_diff_hunks

    broken = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1,99 +1,99 @@\n"
        " def f():\n"
        "\n"
        "-    return 1\n"
        "+    return 2\n"
    )
    fixed = normalize_unified_diff_hunks(broken)
    assert "@@ -1,3 +1,3 @@" in fixed
    assert "\n \n" in fixed
    assert fixed.endswith("\n")


def test_mock_provider_generation():
    provider = MockProvider()
    meta = {
        "target_file": "src/calc.py",
        "target_symbol": "add",
        "task_id": "task-100",
        "candidate_id": "OPP-1",
    }

    # Generate TaskSpec
    task = provider.generate_structured("prompt", TaskSpec, stage="task_synthesis", metadata=meta)
    assert task.task_id == "task-100"
    assert len(task.requirements) >= 1
    assert len(task.acceptance_criteria) >= 1

    # Generate PatchArtifact
    patch = provider.generate_structured("prompt", PatchArtifact, stage="patch_generation", metadata=meta)
    assert patch.task_id == "task-100"
    assert "--- a/src/calc.py" in patch.patch_content
    assert len(patch.patch_sha256) == 64

    # Generate TestArtifact
    meta["test_type"] = "feature"
    test_art = provider.generate_structured("prompt", TestArtifact, stage="feature_tests", metadata=meta)
    assert test_art.task_id == "task-100"
    assert test_art.test_type == "feature"


def test_mock_provider_error_simulations():
    timeout_provider = MockProvider(simulate_timeout=True)
    with pytest.raises(ProviderTimeoutError):
        timeout_provider.generate_structured("prompt", TaskSpec, stage="test")

    rate_limit_provider = MockProvider(simulate_rate_limit=True)
    with pytest.raises(ProviderRateLimitError):
        rate_limit_provider.generate_structured("prompt", TaskSpec, stage="test")

    malformed_provider = MockProvider(simulate_malformed=True)
    with pytest.raises(StructuredOutputError):
        malformed_provider.generate_structured("prompt", TaskSpec, stage="test")


def test_provider_factory():
    p1 = get_provider("mock")
    assert isinstance(p1, MockProvider)

    p2 = get_provider("openai-compatible", api_key="test-key")
    assert isinstance(p2, OpenAICompatibleProvider)
    info = p2.get_provider_info()
    assert info["has_api_key"] is True
    # Ensure raw secret is not in info
    assert "test-key" not in str(info)

    with pytest.raises(ProviderConfigurationError):
        get_provider("invalid-unknown-provider")
