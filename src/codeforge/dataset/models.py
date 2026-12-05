"""
Typed data models for CodeForge Benchmark Datasets, Manifests, Reports, and Verifications.
"""

from typing import Any, Literal
from pydantic import BaseModel, Field


class DatasetBuildConfig(BaseModel):
    """Configuration driving the dataset assembly pipeline."""
    dataset_name: str
    dataset_version: str = "1.0.0"
    description: str = ""
    input_directory: str
    qualification_directory: str | None = None
    output_directory: str = "codeforge-datasets"
    include_provisional: bool = False
    allow_development_override: bool = False
    max_tasks: int | None = None
    task_id_filter: str | None = None
    dry_run: bool = False


class DatasetTaskRecord(BaseModel):
    """Normalized manifest record for an included benchmark task."""
    task_id: str
    relative_path: str
    qualification_status: str
    repository: str
    commit_sha: str
    difficulty: str
    runtime: str = "python"
    language: str = "python"
    patch_sha256: str
    tests_sha256: str
    package_sha256: str
    validation_passed: bool
    sandbox_backend: str


class DatasetManifest(BaseModel):
    """
    Authoritative dataset manifest recording benchmark provenance, task entries,
    and the deterministic dataset content hash.
    """
    dataset_id: str
    dataset_name: str
    dataset_version: str
    schema_version: str = "1.0.0"
    description: str
    created_at: str
    codeforge_version: str = "1.0.0"
    qualification_policy_version: str = "1.0.0"
    dataset_hash: str = ""
    task_count: int = 0
    qualified_count: int = 0
    provisional_count: int = 0
    rejected_count: int = 0
    contains_provisional_tasks: bool = False
    task_ids: list[str] = Field(default_factory=list)
    tasks: list[DatasetTaskRecord] = Field(default_factory=list)
    repositories: list[str] = Field(default_factory=list)
    runtimes: list[str] = Field(default_factory=list)
    build_config: dict[str, Any] = Field(default_factory=dict)


class DatasetBuildReport(BaseModel):
    """Execution report returned upon completion of dataset assembly."""
    dataset_id: str
    dataset_path: str
    dataset_hash: str
    built_at: str
    dry_run: bool = False
    total_discovered: int = 0
    included_tasks: int = 0
    excluded_tasks: int = 0
    qualified_count: int = 0
    provisional_count: int = 0
    manifest_sha256: str = ""
    duration_seconds: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    task_decisions: list[dict[str, Any]] = Field(default_factory=list)


class DatasetVerificationReport(BaseModel):
    """Integrity verification report auditing dataset manifest, files, hashes, and exports."""
    dataset_path: str
    verified_at: str
    is_valid: bool
    task_count: int = 0
    manifest_hash_valid: bool = True
    tasks_verified: int = 0
    tasks_corrupted: int = 0
    missing_artifacts: list[str] = Field(default_factory=list)
    hash_mismatches: list[dict[str, str]] = Field(default_factory=list)
    path_security_violations: list[str] = Field(default_factory=list)
    export_consistency_valid: bool = True
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DatasetSummary(BaseModel):
    """High-level inspection summary of an assembled benchmark dataset."""
    dataset_name: str
    dataset_version: str
    dataset_id: str
    description: str
    created_at: str
    dataset_hash: str
    task_count: int
    qualified_count: int
    provisional_count: int
    language_distribution: dict[str, int] = Field(default_factory=dict)
    runtime_distribution: dict[str, int] = Field(default_factory=dict)
    difficulty_distribution: dict[str, int] = Field(default_factory=dict)
    repository_distribution: dict[str, int] = Field(default_factory=dict)
    verification_status: str = "unknown"
