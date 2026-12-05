import hashlib
import json
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field

class LanguageStat(BaseModel):
    name: str
    file_count: int
    total_lines: int
    percentage: float

class DetectedFramework(BaseModel):
    name: str
    category: str  # web, testing, runtime, build, orm, etc.
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)

class DetectedManifest(BaseModel):
    path: str
    ecosystem: str
    project_name: str | None = None

class SuggestedCommand(BaseModel):
    name: str
    argv: list[str]
    working_directory: str = "."
    confidence: float = 0.9
    note: str = "Suggested command for test runner. Not executed automatically."

class DetectedTestFramework(BaseModel):
    framework: str
    confidence: float = Field(ge=0.0, le=1.0)
    test_files: list[str] = Field(default_factory=list)
    commands: list[SuggestedCommand] = Field(default_factory=list)

class DeclaredDependency(BaseModel):
    name: str
    specifier: str | None = None
    is_dev: bool = False
    source_manifest: str = ""

class DependencySummary(BaseModel):
    manifests: list[str] = Field(default_factory=list)
    dependencies: list[DeclaredDependency] = Field(default_factory=list)
    scripts: dict[str, str] = Field(default_factory=dict)
    runtime_constraints: dict[str, str] = Field(default_factory=dict)

class ParameterModel(BaseModel):
    name: str
    type_annotation: str | None = None
    default_value: str | None = None

class FunctionModel(BaseModel):
    name: str
    lineno: int
    end_lineno: int
    line_count: int
    is_method: bool = False
    class_name: str | None = None
    parameters: list[ParameterModel] = Field(default_factory=list)
    return_type: str | None = None
    docstring: str | None = None
    complexity: int = 1
    has_branches: bool = False
    has_loops: bool = False
    has_try_except: bool = False
    calls: list[str] = Field(default_factory=list)
    is_public: bool = True

class ClassModel(BaseModel):
    name: str
    lineno: int
    end_lineno: int
    docstring: str | None = None
    bases: list[str] = Field(default_factory=list)
    method_count: int = 0
    is_abstract_or_interface: bool = False

class TodoMarker(BaseModel):
    marker_type: Literal["TODO", "FIXME"]
    text: str
    lineno: int

class FileStructuralAnalysis(BaseModel):
    file_path: str
    language: str
    parser_type: str = "ast"  # ast, structural_parser, fallback
    is_partial: bool = False
    classes: list[ClassModel] = Field(default_factory=list)
    functions: list[FunctionModel] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    exports: list[str] = Field(default_factory=list)
    todo_markers: list[TodoMarker] = Field(default_factory=list)
    total_lines: int = 0
    max_complexity: int = 1
    error_message: str | None = None

class StructuralSummary(BaseModel):
    total_classes: int = 0
    total_functions: int = 0
    total_methods: int = 0
    total_todos: int = 0
    average_complexity: float = 1.0
    high_complexity_functions: list[str] = Field(default_factory=list)
    files: dict[str, FileStructuralAnalysis] = Field(default_factory=dict)

class OpportunityCategory(str, Enum):
    UNTESTED_MODULE = "untested_module"
    COMPLEXITY_HOTSPOT = "complexity_hotspot"
    LARGE_FUNCTION = "large_function"
    TODO_FIXME = "todo_fixme"
    EXTENSION_POINT = "extension_point"
    ERROR_HANDLING_GAP = "error_handling_gap"
    BOUNDARY_CONDITION = "boundary_condition"
    TEST_EDGE_CASE_GAP = "test_edge_case_gap"
    FEATURE_EXTENSION = "feature_extension"
    REFACTORING = "refactoring"

class OpportunityPotential(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

class CandidateOpportunity(BaseModel):
    candidate_id: str
    category: OpportunityCategory
    title: str
    target_files: list[str]
    target_symbols: list[str] = Field(default_factory=list)
    potential: OpportunityPotential
    score: int = Field(ge=0, le=100)
    positive_factors: list[str] = Field(default_factory=list)
    negative_factors: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    ranking_reason: str = ""

class OpportunityReport(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    repository_name: str
    commit_sha: str
    total_opportunities: int
    high_potential_count: int
    medium_potential_count: int
    low_potential_count: int
    opportunities: list[CandidateOpportunity] = Field(default_factory=list)

class RepositoryManifest(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    repository_root: str
    repository_name: str
    commit_sha: str
    branch: str | None = None
    is_dirty: bool = False
    analyzed_at: str
    analyzer_version: str = "0.2.0"
    total_files: int = 0
    analyzed_files: int = 0
    skipped_files: int = 0
    language_statistics: dict[str, LanguageStat] = Field(default_factory=dict)
    detected_frameworks: list[DetectedFramework] = Field(default_factory=list)
    detected_manifests: list[DetectedManifest] = Field(default_factory=list)
    detected_test_frameworks: list[DetectedTestFramework] = Field(default_factory=list)
    test_files: list[str] = Field(default_factory=list)
    source_files: list[str] = Field(default_factory=list)
    configuration_files: list[str] = Field(default_factory=list)
    documentation_files: list[str] = Field(default_factory=list)
    ci_files: list[str] = Field(default_factory=list)
    source_to_test_mapping: dict[str, list[str]] = Field(default_factory=dict)
    dependency_summary: DependencySummary = Field(default_factory=DependencySummary)
    structural_analysis: StructuralSummary = Field(default_factory=StructuralSummary)
    analysis_warnings: list[str] = Field(default_factory=list)


def manifest_canonical_sha256(manifest: RepositoryManifest) -> str:
    """Computes a deterministic SHA256 of the manifest excluding volatile fields like analyzed_at."""
    data = manifest.model_dump(mode="json", exclude={"analyzed_at"})
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
