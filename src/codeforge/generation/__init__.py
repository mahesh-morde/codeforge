"""CodeForge Phase 3: Task Specification, Reference Patch & Independent Test Generation Engine."""

from codeforge.generation.artifact_writer import write_generation_package
from codeforge.generation.context_builder import BoundedContext, ContextBuilder
from codeforge.generation.errors import (
    CandidateNotFoundError,
    CandidateStaleError,
    CandidateUnsuitableError,
    ContextBuildError,
    ContextLimitExceededError,
    GenerationError,
    PackageAssemblyError,
    PatchFormatError,
    PatchScopeError,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    StructuredOutputError,
    TaskQualityError,
    TestArtifactError,
    UnsafeArtifactPathError,
)
from codeforge.generation.models import (
    AcceptanceCriterion,
    CandidateSuitability,
    GenerationMetadata,
    GenerationPackage,
    PatchArtifact,
    PatchReview,
    RequirementSpec,
    TaskQualityReview,
    TaskSpec,
    TestArtifact,
    generation_package_canonical_sha256,
)
from codeforge.generation.patch_generator import (
    generate_reference_patch,
    review_patch_structure,
)
from codeforge.generation.pipeline import run_generation_pipeline
from codeforge.generation.factory import (
    FactoryTaskResult,
    FeatureFactorySummary,
    run_feature_factory,
    select_diverse_candidates,
)
from codeforge.generation.providers import (
    LLMProvider,
    MockProvider,
    OpenAICompatibleProvider,
    get_provider,
)
from codeforge.generation.task_synthesizer import (
    evaluate_candidate_suitability,
    evaluate_task_quality,
    synthesize_task,
)
from codeforge.generation.test_generator import (
    generate_feature_tests,
    generate_regression_tests,
    validate_test_artifact,
)

__all__ = [
    "RequirementSpec",
    "AcceptanceCriterion",
    "GenerationMetadata",
    "TaskSpec",
    "CandidateSuitability",
    "TaskQualityReview",
    "PatchArtifact",
    "PatchReview",
    "TestArtifact",
    "GenerationPackage",
    "generation_package_canonical_sha256",
    "LLMProvider",
    "MockProvider",
    "OpenAICompatibleProvider",
    "get_provider",
    "ContextBuilder",
    "BoundedContext",
    "synthesize_task",
    "evaluate_task_quality",
    "evaluate_candidate_suitability",
    "generate_reference_patch",
    "review_patch_structure",
    "generate_feature_tests",
    "generate_regression_tests",
    "validate_test_artifact",
    "write_generation_package",
    "run_generation_pipeline",
    "FactoryTaskResult",
    "FeatureFactorySummary",
    "run_feature_factory",
    "select_diverse_candidates",
    "GenerationError",
    "CandidateNotFoundError",
    "CandidateStaleError",
    "CandidateUnsuitableError",
    "ContextBuildError",
    "ContextLimitExceededError",
    "ProviderConfigurationError",
    "ProviderTimeoutError",
    "ProviderRateLimitError",
    "StructuredOutputError",
    "TaskQualityError",
    "PatchFormatError",
    "PatchScopeError",
    "UnsafeArtifactPathError",
    "TestArtifactError",
    "PackageAssemblyError",
]
