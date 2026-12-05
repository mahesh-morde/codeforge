import hashlib
import json
import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator


class RequirementSpec(BaseModel):
    id: str = Field(description="Unique requirement ID, e.g., REQ-001")
    description: str = Field(min_length=5, description="Clear, verifiable description of requirement")
    priority: Literal["must", "should", "could"] = "must"
    verification: str = "automated_test"


class AcceptanceCriterion(BaseModel):
    id: str = Field(description="Unique acceptance criterion ID, e.g., AC-001")
    description: str = Field(min_length=5, description="Observable testable condition")
    testable: bool = True


class GenerationMetadata(BaseModel):
    provider: str
    model: str
    prompt_version: str = "1.0"
    generation_timestamp: str
    seed: int | None = None
    source_candidate_id: str
    source_manifest_hash: str
    source_revision: str
    generation_stage: str
    token_usage: dict[str, int] = Field(default_factory=dict)
    estimated_cost: float | None = None
    generation_warnings: list[str] = Field(default_factory=list)

    @field_validator("provider", "model")
    @classmethod
    def reject_secrets_in_metadata(cls, v: str) -> str:
        sensitive_patterns = ["bearer", "api_key", "sk-", "token", "password", "secret"]
        low = v.lower()
        if any(p in low for p in sensitive_patterns if len(v) > 20):
            raise ValueError("Possible secret detected in metadata field")
        return v


class TaskSpec(BaseModel):
    task_id: str = Field(min_length=3)
    candidate_id: str = Field(min_length=3)
    repository_name: str
    repository_revision: str
    task_title: str = Field(min_length=5)
    task_slug: str
    task_category: str
    difficulty: Literal["easy", "medium", "hard", "expert"]
    problem_statement: str = Field(min_length=15)
    background_context: str = Field(default="")
    expected_behavior: str = Field(min_length=10)
    requirements: list[RequirementSpec] = Field(min_length=1)
    acceptance_criteria: list[AcceptanceCriterion] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    target_files: list[str] = Field(min_length=1)
    target_symbols: list[str] = Field(default_factory=list)
    affected_components: list[str] = Field(default_factory=list)
    expected_test_framework: str = "pytest"
    expected_test_command: list[str] = Field(default_factory=lambda: ["pytest", "-q"])
    variation_dimensions: dict[str, str] = Field(default_factory=dict)
    estimated_complexity: str = "medium"
    task_quality_warnings: list[str] = Field(default_factory=list)
    generation_metadata: GenerationMetadata | None = None

    @field_validator("target_files")
    @classmethod
    def validate_safe_target_files(cls, files: list[str]) -> list[str]:
        for f in files:
            if ".." in f or f.startswith("/") or "\\" in f:
                raise ValueError(f"Unsafe target file path: '{f}'")
        return files

    @model_validator(mode="after")
    def validate_unique_ids(self):
        req_ids = [r.id for r in self.requirements]
        if len(req_ids) != len(set(req_ids)):
            raise ValueError(f"Duplicate requirement IDs found: {req_ids}")

        ac_ids = [ac.id for ac in self.acceptance_criteria]
        if len(ac_ids) != len(set(ac_ids)):
            raise ValueError(f"Duplicate acceptance criterion IDs found: {ac_ids}")

        return self


class CandidateSuitability(BaseModel):
    candidate_id: str
    suitability_score: int = Field(ge=0, le=100)
    suitability_band: Literal["high", "medium", "low"]
    reasons: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    required_human_review: bool = False


class TaskQualityReview(BaseModel):
    task_id: str
    quality_score: int = Field(ge=0, le=100)
    quality_band: Literal["high", "medium", "low"]
    warnings: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)
    passed: bool


class PatchArtifact(BaseModel):
    artifact_id: str
    task_id: str
    base_revision: str
    patch_content: str
    changed_files: list[str] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0
    patch_sha256: str = ""
    generation_metadata: GenerationMetadata | None = None
    validation_status: str = "pending"

    @field_validator("patch_content")
    @classmethod
    def validate_unified_diff(cls, content: str) -> str:
        if not content.strip():
            raise ValueError("Patch content cannot be empty")
        # Check standard unified diff headers: '--- ' and '+++ '
        if "--- " not in content or "+++ " not in content:
            raise ValueError("Patch must be a valid unified diff containing '---' and '+++' headers")
        return content

    @model_validator(mode="after")
    def ensure_patch_sha256(self) -> "PatchArtifact":
        if not re.fullmatch(r"[0-9a-fA-F]{64}", self.patch_sha256):
            self.patch_sha256 = hashlib.sha256(self.patch_content.encode("utf-8")).hexdigest()
        return self


class PatchReview(BaseModel):
    patch_sha256: str
    criteria_coverage: list[str] = Field(default_factory=list)
    scope_compliance: bool
    unrelated_changes: list[str] = Field(default_factory=list)
    risky_changes: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    review_warnings: list[str] = Field(default_factory=list)
    review_status: Literal["passed", "failed", "needs_review"]


class TestArtifact(BaseModel):
    __test__ = False
    artifact_id: str
    task_id: str
    test_type: Literal["feature", "regression"]
    framework: str
    test_files: list[str] = Field(min_length=1)
    test_content: dict[str, str] = Field(default_factory=dict)
    expected_behavior_covered: list[str] = Field(default_factory=list)
    acceptance_criteria_covered: list[str] = Field(default_factory=list)
    generation_metadata: GenerationMetadata | None = None
    validation_status: str = "pending"

    @field_validator("test_files")
    @classmethod
    def validate_safe_test_paths(cls, paths: list[str]) -> list[str]:
        for p in paths:
            if ".." in p or p.startswith("/") or "\\" in p:
                raise ValueError(f"Unsafe test file path: '{p}'")
        return paths


class GenerationPackage(BaseModel):
    package_schema_version: Literal["1.0"] = "1.0"
    task_id: str
    candidate_id: str
    repository_name: str
    repository_revision: str
    repository_manifest_hash: str
    task_spec: TaskSpec
    reference_patch: PatchArtifact
    feature_tests: TestArtifact
    regression_tests: TestArtifact
    task_quality_review: TaskQualityReview
    patch_review: PatchReview
    candidate_suitability: CandidateSuitability
    package_metadata: GenerationMetadata
    generation_status: Literal["completed", "failed", "needs_review"] = "completed"
    validation_status: Literal["not_run", "validated", "validation_failed"] = "not_run"
    warnings: list[str] = Field(default_factory=list)
    package_sha256: str = ""


def generation_package_canonical_sha256(pkg: GenerationPackage) -> str:
    """Computes deterministic SHA256 of the generation package excluding volatile self-hash."""
    data = pkg.model_dump(mode="json", exclude={"package_sha256"})
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
