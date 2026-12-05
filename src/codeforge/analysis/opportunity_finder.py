import hashlib
import logging
from pathlib import Path

from codeforge.analysis.ingestion import IngestionResult
from codeforge.analysis.models import (
    CandidateOpportunity,
    DependencySummary,
    OpportunityCategory,
    OpportunityPotential,
    StructuralSummary,
)

logger = logging.getLogger(__name__)


def generate_candidate_id(category: OpportunityCategory, target_files: list[str], target_symbols: list[str]) -> str:
    """Generates a stable, deterministic candidate ID derived from category and targets."""
    prefix_map = {
        OpportunityCategory.UNTESTED_MODULE: "UNTESTED",
        OpportunityCategory.COMPLEXITY_HOTSPOT: "COMPLEX",
        OpportunityCategory.LARGE_FUNCTION: "LARGE_FN",
        OpportunityCategory.TODO_FIXME: "TODO",
        OpportunityCategory.EXTENSION_POINT: "EXT_PT",
        OpportunityCategory.ERROR_HANDLING_GAP: "ERR_GAP",
        OpportunityCategory.BOUNDARY_CONDITION: "BOUNDARY",
        OpportunityCategory.TEST_EDGE_CASE_GAP: "TEST_GAP",
        OpportunityCategory.FEATURE_EXTENSION: "FEAT_EXT",
        OpportunityCategory.REFACTORING: "REFACTOR",
    }
    short_code = prefix_map.get(category, "OPP")
    key = f"{category.value}:{sorted(target_files)}:{sorted(target_symbols)}"
    hash_hex = hashlib.sha256(key.encode("utf-8")).hexdigest()[:6]
    return f"OPP-{short_code}-{hash_hex}"


class OpportunityFinder:
    """
    Deterministic rule-based opportunity discovery engine.
    Analyzes ingestion metrics and AST structures to discover candidate coding tasks.
    """

    def __init__(
        self,
        ingestion: IngestionResult,
        structural: StructuralSummary,
        dependencies: DependencySummary,
        complexity_threshold: int = 8,
        large_function_threshold: int = 35,
    ) -> None:
        self.ingestion = ingestion
        self.structural = structural
        self.dependencies = dependencies
        self.complexity_threshold = complexity_threshold
        self.large_function_threshold = large_function_threshold

    def discover_opportunities(self) -> list[CandidateOpportunity]:
        opportunities: list[CandidateOpportunity] = []

        # ==============================================================
        # Rule A: Untested Modules
        # ==============================================================
        for src in self.ingestion.source_files:
            file_analysis = self.structural.files.get(src)
            mapped_tests = self.ingestion.source_to_test_mapping.get(src, [])

            if not mapped_tests and file_analysis and (file_analysis.functions or file_analysis.classes):
                fn_names = [f.name for f in file_analysis.functions if f.is_public][:3]
                cid = generate_candidate_id(OpportunityCategory.UNTESTED_MODULE, [src], fn_names)
                opportunities.append(
                    CandidateOpportunity(
                        candidate_id=cid,
                        category=OpportunityCategory.UNTESTED_MODULE,
                        title=f"Untested module opportunity in {src}",
                        target_files=[src],
                        target_symbols=fn_names,
                        potential=OpportunityPotential.HIGH if len(file_analysis.functions) >= 2 else OpportunityPotential.MEDIUM,
                        score=75 if len(file_analysis.functions) >= 2 else 65,
                        positive_factors=[
                            "Source module defines active functions/classes",
                            "No corresponding unit test file identified in test suite",
                        ],
                        negative_factors=["Test relationship detection is heuristic"],
                        evidence=[
                            f"Discovered {len(file_analysis.functions)} functions and {len(file_analysis.classes)} classes",
                            "No test file matching stem found in test paths",
                        ],
                        limitations=[
                            "Module might be tested indirectly via integration tests or submodules",
                            "No runtime coverage instrumentation is available in Phase 2",
                        ],
                        ranking_reason="Untested business modules provide ideal targets for writing ground-truth feature tests.",
                    )
                )

        # ==============================================================
        # File-Level Iterations for Structural Rules (B, C, D, E, F, G, I, J)
        # ==============================================================
        for rel_path, file_analysis in sorted(self.structural.files.items()):
            # Rule D: TODO/FIXME markers
            for todo in file_analysis.todo_markers:
                cid = generate_candidate_id(OpportunityCategory.TODO_FIXME, [rel_path], [f"line_{todo.lineno}"])
                opportunities.append(
                    CandidateOpportunity(
                        candidate_id=cid,
                        category=OpportunityCategory.TODO_FIXME,
                        title=f"Incomplete development marker ({todo.marker_type}) at {rel_path}:{todo.lineno}",
                        target_files=[rel_path],
                        target_symbols=[f"line_{todo.lineno}"],
                        potential=OpportunityPotential.MEDIUM,
                        score=55,
                        positive_factors=[f"Explicit {todo.marker_type} comment found in source code"],
                        negative_factors=["Requires contextual understanding to formalize into a task"],
                        evidence=[f"Comment marker: '{todo.marker_type}: {todo.text}' at line {todo.lineno}"],
                        limitations=["Comment intent depends on developer notes"],
                        ranking_reason=f"Developer left a concrete {todo.marker_type} comment indicating pending work.",
                    )
                )

            # Rule E: Extension Points (Abstract classes & interfaces)
            for cls in file_analysis.classes:
                if cls.is_abstract_or_interface:
                    cid = generate_candidate_id(OpportunityCategory.EXTENSION_POINT, [rel_path], [cls.name])
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.EXTENSION_POINT,
                            title=f"Extension point interface in {cls.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[cls.name],
                            potential=OpportunityPotential.HIGH,
                            score=78,
                            positive_factors=[
                                f"Explicit abstract class or interface defining {cls.method_count} methods",
                                "Inherits from standard extension base (e.g. ABC, Protocol)",
                            ],
                            negative_factors=[],
                            evidence=[
                                f"Class {cls.name} has bases {', '.join(cls.bases) or 'None'}",
                                f"Declares {cls.method_count} methods",
                            ],
                            limitations=["New implementations require defining cohesive domain requirements"],
                            ranking_reason="Abstract interfaces and protocols provide clean, natural extension points for benchmark tasks.",
                        )
                    )

            # Function-level rules
            for fn in file_analysis.functions:
                # Rule B: Complexity Hotspots
                if fn.complexity >= self.complexity_threshold:
                    cid = generate_candidate_id(OpportunityCategory.COMPLEXITY_HOTSPOT, [rel_path], [fn.name])
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.COMPLEXITY_HOTSPOT,
                            title=f"Complexity hotspot in {fn.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[fn.name],
                            potential=OpportunityPotential.HIGH,
                            score=min(70 + (fn.complexity * 2), 92),
                            positive_factors=[
                                f"High cyclomatic complexity ({fn.complexity})",
                                f"Multiple decision branches ({fn.line_count} lines of code)",
                            ],
                            negative_factors=[],
                            evidence=[
                                f"Cyclomatic complexity of {fn.complexity} exceeds threshold {self.complexity_threshold}",
                                f"Spans lines {fn.lineno} to {fn.end_lineno}",
                            ],
                            limitations=["Static complexity does not indicate whether complexity is accidental or inherent"],
                            ranking_reason="High branch complexity implies rich logic with high probability of missing edge-case tests.",
                        )
                    )

                # Rule C: Large Functions
                if fn.line_count >= self.large_function_threshold and fn.complexity < self.complexity_threshold:
                    cid = generate_candidate_id(OpportunityCategory.LARGE_FUNCTION, [rel_path], [fn.name])
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.LARGE_FUNCTION,
                            title=f"Large function candidate in {fn.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[fn.name],
                            potential=OpportunityPotential.MEDIUM,
                            score=62,
                            positive_factors=[f"Function length is {fn.line_count} lines"],
                            negative_factors=["Branch complexity is below threshold"],
                            evidence=[f"Function length ({fn.line_count} lines) exceeds threshold ({self.large_function_threshold})"],
                            limitations=["May be a linear configuration sequence or initialization routine"],
                            ranking_reason="Large functions are prime candidates for modular decomposition or sub-routine extraction.",
                        )
                    )

                # Rule F: Error Handling Gaps
                if fn.is_public and fn.has_branches and not fn.has_try_except and fn.complexity >= 4:
                    cid = generate_candidate_id(OpportunityCategory.ERROR_HANDLING_GAP, [rel_path], [fn.name])
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.ERROR_HANDLING_GAP,
                            title=f"Potential error-handling or validation gap in {fn.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[fn.name],
                            potential=OpportunityPotential.MEDIUM,
                            score=66,
                            positive_factors=[
                                f"Public function with {len(fn.parameters)} parameters and complexity {fn.complexity}",
                                "Contains branching decisions without local exception handling",
                            ],
                            negative_factors=["Exceptions might be caught by outer caller functions"],
                            evidence=[
                                f"Parameters: {[p.name for p in fn.parameters]}",
                                f"Complexity: {fn.complexity}, has_try_except: False",
                            ],
                            limitations=["Conservative heuristic; callers may provide global validation"],
                            ranking_reason="Complex branching without local error handling often benefits from edge-case validation tasks.",
                        )
                    )

                # Rule G: Boundary Conditions (numeric/input sensitive)
                param_names = [p.name.lower() for p in fn.parameters]
                boundary_keywords = {"amount", "count", "idx", "index", "price", "discount", "rate", "limit", "offset", "size", "key", "id"}
                if any(k in param_names for k in boundary_keywords) and fn.has_branches and fn.is_public:
                    cid = generate_candidate_id(OpportunityCategory.BOUNDARY_CONDITION, [rel_path], [fn.name])
                    matched_params = [p for p in param_names if p in boundary_keywords]
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.BOUNDARY_CONDITION,
                            title=f"Boundary condition verification opportunity in {fn.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[fn.name],
                            potential=OpportunityPotential.HIGH if fn.complexity >= 5 else OpportunityPotential.MEDIUM,
                            score=74 if fn.complexity >= 5 else 64,
                            positive_factors=[
                                f"Function accepts boundary-sensitive inputs: {matched_params}",
                                "Branching behavior controls numeric or collection processing",
                            ],
                            negative_factors=[],
                            evidence=[
                                f"Matched boundary parameters: {matched_params}",
                                f"Cyclomatic complexity: {fn.complexity}",
                            ],
                            limitations=["Requires behavioral testing to identify if boundary conditions are already guarded"],
                            ranking_reason="Functions with boundary-sensitive parameters offer prime opportunities for edge-case test creation.",
                        )
                    )

                # Rule J: Refactoring Opportunities (high complexity + high length)
                if fn.complexity >= 10 and fn.line_count >= 30:
                    cid = generate_candidate_id(OpportunityCategory.REFACTORING, [rel_path], [fn.name])
                    opportunities.append(
                        CandidateOpportunity(
                            candidate_id=cid,
                            category=OpportunityCategory.REFACTORING,
                            title=f"Refactoring opportunity in {fn.name} ({rel_path})",
                            target_files=[rel_path],
                            target_symbols=[fn.name],
                            potential=OpportunityPotential.HIGH,
                            score=85,
                            positive_factors=[
                                f"Very high complexity ({fn.complexity})",
                                f"Significant code length ({fn.line_count} lines)",
                            ],
                            negative_factors=[],
                            evidence=[
                                f"Function {fn.name} exhibits {fn.complexity} complexity and {fn.line_count} lines",
                            ],
                            limitations=["Refactoring tasks require rigorous existing tests to prevent regression"],
                            ranking_reason="Functions with both high complexity and large line counts are classic refactoring targets.",
                        )
                    )

        # Sort opportunities deterministically by score descending, then candidate_id ascending
        return sorted(opportunities, key=lambda o: (-o.score, o.candidate_id))
