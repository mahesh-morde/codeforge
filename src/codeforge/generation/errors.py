class GenerationError(Exception):
    """Base exception for all generation pipeline errors."""
    pass


class CandidateNotFoundError(GenerationError):
    """Raised when the specified candidate opportunity ID is not found."""
    pass


class CandidateStaleError(GenerationError):
    """Raised when repository commit revision or manifest hash mismatches candidate."""
    pass


class CandidateUnsuitableError(GenerationError):
    """Raised when candidate does not satisfy minimum benchmark suitability."""
    pass


class ContextBuildError(GenerationError):
    """Raised when context construction fails."""
    pass


class ContextLimitExceededError(GenerationError):
    """Raised when context exceeds size or file limits."""
    pass


class ProviderConfigurationError(GenerationError):
    """Raised when provider configuration or credentials are missing/invalid."""
    pass


class ProviderTimeoutError(GenerationError):
    """Raised when LLM provider exceeds timeout."""
    pass


class ProviderRateLimitError(GenerationError):
    """Raised when LLM provider rate limit is encountered."""
    pass


class StructuredOutputError(GenerationError):
    """Raised when provider returns output that cannot be validated against Pydantic schema."""
    pass


class TaskQualityError(GenerationError):
    """Raised when generated task specification fails quality gates."""
    pass


class PatchFormatError(GenerationError):
    """Raised when generated patch is not a valid unified diff."""
    pass


class PatchScopeError(GenerationError):
    """Raised when patch alters files or symbols outside permitted scope."""
    pass


class UnsafeArtifactPathError(GenerationError):
    """Raised when an artifact path attempts directory traversal or escapes target directory."""
    pass


class TestArtifactError(GenerationError):
    """Raised when generated test artifact is malformed or invalid."""
    __test__ = False
    pass


class PackageAssemblyError(GenerationError):
    """Raised when artifact assembly or packaging fails."""
    pass
