"""
Deterministic heuristic scoring algorithms for the 6 benchmark quality dimensions.
Evaluates task clarity, scope feasibility, test effectiveness, repository relevance,
difficulty calibration, and uniqueness.
"""

import ast
import re
from typing import Any

from codeforge.quality.models import (
    DimensionScore,
    MutationSummary,
    QualityDimension,
    QualityFinding,
)
from codeforge.quality.policy import QualityPolicy

AMBIGUOUS_TERMS = {
    "etc", "maybe", "somehow", "as needed", "do whatever", "anything",
    "if possible", "might", "could possibly", "and so on", "tbd", "todo"
}


# =============================================================================
# 1. TASK CLARITY (Weight: 20 default)
# =============================================================================

def evaluate_task_clarity(
    task_spec: dict[str, Any],
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.TASK_CLARITY)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    problem_stmt = str(task_spec.get("problem_statement") or task_spec.get("description") or "").strip()
    requirements = task_spec.get("requirements") or []
    acceptance_criteria = task_spec.get("acceptance_criteria") or []

    raw_points = 0.0

    # 1. Problem Statement Length and Structure (max 6 pts)
    if len(problem_stmt) >= 100:
        raw_points += 6.0
        positive.append(f"Comprehensive problem statement ({len(problem_stmt)} chars).")
    elif len(problem_stmt) >= 40:
        raw_points += 4.5
        positive.append(f"Concise problem statement ({len(problem_stmt)} chars).")
    elif len(problem_stmt) >= 15:
        raw_points += 2.5
        negative.append(f"Problem statement is brief ({len(problem_stmt)} chars).")
    else:
        raw_points += 0.0
        negative.append("Problem statement is missing or under 15 characters.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TASK_CLARITY,
            severity="warning",
            message="Problem statement is too short to clearly convey requirements.",
            evidence={"length": len(problem_stmt)},
        ))

    # 2. Acceptance Criteria Quality (max 7 pts)
    if acceptance_criteria:
        testable_count = 0
        for ac in acceptance_criteria:
            if isinstance(ac, dict) and ac.get("testable", True):
                testable_count += 1
            elif isinstance(ac, str):
                testable_count += 1
        ratio = testable_count / len(acceptance_criteria)
        if len(acceptance_criteria) >= 2 and ratio >= 0.8:
            raw_points += 7.0
            positive.append(f"Well-structured acceptance criteria ({len(acceptance_criteria)} items, {ratio*100:.0f}% testable).")
        elif len(acceptance_criteria) >= 1:
            raw_points += 4.5
            positive.append(f"Acceptance criteria provided ({len(acceptance_criteria)} items).")
        else:
            raw_points += 2.0
    else:
        negative.append("Missing explicit acceptance criteria.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TASK_CLARITY,
            severity="negative",
            message="Task lacks formal acceptance criteria.",
        ))

    # 3. Requirements list (max 4 pts)
    if isinstance(requirements, list) and len(requirements) >= 2:
        raw_points += 4.0
        positive.append(f"Explicit requirements breakdown ({len(requirements)} items).")
    elif isinstance(requirements, list) and len(requirements) == 1:
        raw_points += 2.5
    else:
        negative.append("No structured requirements list.")

    # 4. Ambiguity and Vagueness Check (max 3 pts)
    text_lower = (problem_stmt + " " + " ".join(str(r) for r in requirements)).lower()
    found_ambiguous = [w for w in AMBIGUOUS_TERMS if re.search(r"\b" + re.escape(w) + r"\b", text_lower)]
    if not found_ambiguous:
        raw_points += 3.0
        positive.append("Zero ambiguous or hand-waving terms detected.")
    else:
        penalty = min(len(found_ambiguous) * 1.0, 3.0)
        raw_points += max(3.0 - penalty, 0.0)
        negative.append(f"Found ambiguous terms: {', '.join(found_ambiguous)}.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TASK_CLARITY,
            severity="warning",
            message="Task specification contains ambiguous wording.",
            evidence={"ambiguous_terms": found_ambiguous},
        ))

    normalized = min(raw_points / 20.0, 1.0)
    final_score = round(normalized * max_score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.TASK_CLARITY,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Task clarity scored {final_score}/{max_score} based on specification completeness and unambiguous criteria.",
        ),
        findings,
    )


# =============================================================================
# 2. SCOPE & FEASIBILITY (Weight: 15 default)
# =============================================================================

def evaluate_scope_feasibility(
    task_spec: dict[str, Any],
    patch_text: str,
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.SCOPE_FEASIBILITY)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    # Parse unified diff statistics
    added_lines = 0
    deleted_lines = 0
    modified_files: list[str] = []

    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            modified_files.append(line[6:].strip())
        elif line.startswith("+") and not line.startswith("+++"):
            added_lines += 1
        elif line.startswith("-") and not line.startswith("---"):
            deleted_lines += 1

    total_diff_lines = added_lines + deleted_lines
    file_count = len(modified_files)

    raw_points = 0.0

    # 1. File Count Scope (max 6 pts)
    if file_count == 1:
        raw_points += 6.0
        positive.append("Single-file scope: highly focused benchmark unit.")
    elif 2 <= file_count <= 3:
        raw_points += 5.5
        positive.append(f"Multi-file scope: realistic modular change ({file_count} files).")
    elif 4 <= file_count <= 6:
        raw_points += 3.5
        negative.append(f"Broad change spanning {file_count} files.")
    elif file_count > 6:
        raw_points += 1.0
        negative.append(f"Excessive file footprint ({file_count} files).")
        findings.append(QualityFinding(
            dimension=QualityDimension.SCOPE_FEASIBILITY,
            severity="warning",
            message="Patch touches more than 6 files, which may indicate an overly broad benchmark task.",
            evidence={"file_count": file_count},
        ))
    else:
        negative.append("Reference patch modifies zero files.")

    # 2. Patch Size (max 5 pts)
    if 5 <= total_diff_lines <= 100:
        raw_points += 5.0
        positive.append(f"Ideal patch size ({total_diff_lines} lines changed).")
    elif 101 <= total_diff_lines <= 250:
        raw_points += 4.0
        positive.append(f"Moderate patch size ({total_diff_lines} lines changed).")
    elif total_diff_lines > 250:
        raw_points += 2.0
        negative.append(f"Very large patch size ({total_diff_lines} lines).")
    elif 1 <= total_diff_lines < 5:
        raw_points += 2.5
        negative.append("Very small patch (under 5 lines), potential trivial change.")

    # 3. Target Alignment & Cleanliness (max 4 pts)
    target_files = task_spec.get("target_files") or []
    if target_files and modified_files:
        overlap = set(target_files).intersection(set(modified_files))
        if len(overlap) == len(modified_files):
            raw_points += 4.0
            positive.append("All patch changes strictly match declared target files.")
        elif overlap:
            raw_points += 2.5
            negative.append("Patch modifies some files outside declared target files.")
        else:
            raw_points += 1.0
            negative.append("Patch targets do not overlap with declared task target files.")
    else:
        raw_points += 3.0

    normalized = min(raw_points / 15.0, 1.0)
    final_score = round(normalized * max_score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.SCOPE_FEASIBILITY,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Scope feasibility scored {final_score}/{max_score} across {file_count} files and {total_diff_lines} lines diff.",
        ),
        findings,
    )


# =============================================================================
# 3. TEST EFFECTIVENESS (Weight: 20 default)
# =============================================================================

def evaluate_test_effectiveness(
    test_files_content: dict[str, str],
    validation_report: dict[str, Any] | None,
    mutation_summary: MutationSummary | None,
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.TEST_EFFECTIVENESS)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    raw_points = 0.0

    # 1. Test Functions and Assertions (max 7 pts)
    total_test_funcs = 0
    total_assertions = 0
    descriptive_names = 0

    for path, code in test_files_content.items():
        if path.endswith(".py"):
            try:
                tree = ast.parse(code)
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                        total_test_funcs += 1
                        if len(node.name) >= 10 and not re.match(r"^test_\d+$", node.name):
                            descriptive_names += 1
                    elif isinstance(node, ast.Assert):
                        total_assertions += 1
            except Exception:
                pass
        else:
            # Non-python fallback
            total_test_funcs += code.count("test(") + code.count("it(")
            total_assertions += code.count("expect(") + code.count("assert")

    if total_test_funcs >= 3 and total_assertions >= 4:
        raw_points += 7.0
        positive.append(f"Substantial test suite: {total_test_funcs} test functions, {total_assertions} assertions.")
    elif total_test_funcs >= 1 and total_assertions >= 1:
        raw_points += 4.5
        positive.append(f"Functional test suite: {total_test_funcs} test functions, {total_assertions} assertions.")
    else:
        raw_points += 1.0
        negative.append("Sparse test suite with few or no explicit assertions.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TEST_EFFECTIVENESS,
            severity="warning",
            message="Test suite lacks sufficient test assertions.",
            evidence={"test_funcs": total_test_funcs, "assertions": total_assertions},
        ))

    # 2. Differential Validation Evidence (max 7 pts)
    if validation_report and validation_report.get("overall_passed"):
        raw_points += 7.0
        positive.append("Verified differential validation evidence: pre-patch baseline fails, post-patch passes.")
    elif validation_report:
        raw_points += 3.0
        negative.append("Validation report indicates partial or failed test execution.")
    else:
        raw_points += 2.0
        negative.append("No differential validation report provided for test verification.")

    # 3. Mutation Testing Feedback (max 6 pts)
    if mutation_summary and mutation_summary.valid_mutants > 0:
        score = mutation_summary.mutation_score or 0.0
        if score >= 0.80:
            raw_points += 6.0
            positive.append(f"High mutation kill score ({score*100:.1f}%): tests actively detect code mutations.")
        elif score >= 0.50:
            raw_points += 4.5
            positive.append(f"Moderate mutation kill score ({score*100:.1f}%).")
        else:
            raw_points += 2.0
            negative.append(f"Low mutation score ({score*100:.1f}%): mutants survived test suite.")
            findings.append(QualityFinding(
                dimension=QualityDimension.TEST_EFFECTIVENESS,
                severity="warning",
                message="Multiple synthetic mutants survived the test suite, indicating potential test coverage gaps.",
                evidence={"mutation_score": score, "survived": mutation_summary.survived_mutants},
            ))
    elif mutation_summary and not mutation_summary.runtime_supported:
        raw_points += 4.0
        positive.append(f"Mutation testing not run: runtime '{mutation_summary.runtime}' unsupported.")
    else:
        # Default neutral baseline for static assessment without mutation execution
        raw_points += 4.0

    normalized = min(raw_points / 20.0, 1.0)
    final_score = round(normalized * max_score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.TEST_EFFECTIVENESS,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Test effectiveness scored {final_score}/{max_score} based on {total_assertions} assertions and validation evidence.",
        ),
        findings,
    )


# =============================================================================
# 4. REPOSITORY RELEVANCE (Weight: 15 default)
# =============================================================================

def evaluate_repository_relevance(
    task_spec: dict[str, Any],
    patch_text: str,
    repository_manifest: dict[str, Any] | None,
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.REPOSITORY_RELEVANCE)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    raw_points = 0.0

    # 1. Target Symbols presence (max 6 pts)
    target_symbols = task_spec.get("target_symbols") or []
    if target_symbols:
        raw_points += 6.0
        positive.append(f"Explicit target symbols identified ({', '.join(target_symbols[:3])}).")
    else:
        raw_points += 3.0
        negative.append("No specific target symbols defined in task specification.")

    # 2. Patch touches existing codebase files (max 5 pts)
    modified_files = [l[6:].strip() for l in patch_text.splitlines() if l.startswith("+++ b/")]
    if modified_files:
        # Check if modifies tests or doc only
        source_files = [f for f in modified_files if not f.startswith("test") and "test" not in f.lower() and not f.endswith(".md")]
        if source_files:
            raw_points += 5.0
            positive.append(f"Modifies primary repository source files ({', '.join(source_files[:2])}).")
        else:
            raw_points += 2.0
            negative.append("Patch only touches tests or documentation files.")
    else:
        raw_points += 1.0
        negative.append("Empty reference patch.")

    # 3. Architecture Alignment (max 4 pts)
    category = task_spec.get("task_category") or task_spec.get("category") or "feature"
    if category in ("feature", "bugfix", "refactor", "optimization"):
        raw_points += 4.0
        positive.append(f"Standard repository engineering category: '{category}'.")
    else:
        raw_points += 2.0

    normalized = min(raw_points / 15.0, 1.0)
    final_score = round(normalized * max_score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.REPOSITORY_RELEVANCE,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Repository relevance scored {final_score}/{max_score} based on symbol mapping and source file targets.",
        ),
        findings,
    )


# =============================================================================
# 5. DIFFICULTY CALIBRATION (Weight: 15 default)
# =============================================================================

def evaluate_difficulty_calibration(
    task_spec: dict[str, Any],
    patch_text: str,
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.DIFFICULTY_CALIBRATION)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    declared_diff = str(task_spec.get("difficulty") or "medium").lower()

    # Calculate objective complexity metrics
    added_lines = sum(1 for l in patch_text.splitlines() if l.startswith("+") and not l.startswith("+++"))
    deleted_lines = sum(1 for l in patch_text.splitlines() if l.startswith("-") and not l.startswith("---"))
    diff_lines = added_lines + deleted_lines
    file_count = len([l for l in patch_text.splitlines() if l.startswith("+++ b/")])
    criteria_count = len(task_spec.get("acceptance_criteria") or [])

    # Predicted difficulty rule
    if diff_lines <= 25 and file_count <= 1 and criteria_count <= 2:
        predicted = "easy"
    elif diff_lines > 120 or file_count > 3 or criteria_count >= 5:
        predicted = "hard"
    else:
        predicted = "medium"

    raw_points = 0.0

    if declared_diff == predicted:
        raw_points = 15.0
        positive.append(f"Accurately calibrated difficulty: declared '{declared_diff}' matches heuristic signals.")
    else:
        # Distance calculation
        levels = {"easy": 1, "medium": 2, "hard": 3}
        dist = abs(levels.get(declared_diff, 2) - levels.get(predicted, 2))
        if dist == 1:
            raw_points = 10.0
            negative.append(f"Minor difficulty calibration divergence: declared '{declared_diff}', predicted '{predicted}'.")
            findings.append(QualityFinding(
                dimension=QualityDimension.DIFFICULTY_CALIBRATION,
                severity="info",
                message=f"Difficulty calibration divergence: declared '{declared_diff}', metrics suggest '{predicted}'.",
                evidence={"declared": declared_diff, "predicted": predicted, "diff_lines": diff_lines, "files": file_count},
            ))
        else:
            raw_points = 5.0
            negative.append(f"Significant difficulty mismatch: declared '{declared_diff}', but metrics indicate '{predicted}'.")
            findings.append(QualityFinding(
                dimension=QualityDimension.DIFFICULTY_CALIBRATION,
                severity="warning",
                message=f"Significant difficulty miscalibration: declared '{declared_diff}', metrics indicate '{predicted}'.",
                evidence={"declared": declared_diff, "predicted": predicted, "diff_lines": diff_lines, "files": file_count},
            ))

    normalized = min(raw_points / 15.0, 1.0)
    final_score = round(normalized * max_score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.DIFFICULTY_CALIBRATION,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Difficulty calibration scored {final_score}/{max_score} (declared: {declared_diff}, predicted: {predicted}).",
        ),
        findings,
    )


# =============================================================================
# 6. TASK UNIQUENESS (Weight: 15 default)
# =============================================================================

def evaluate_task_uniqueness(
    task_id: str,
    uniqueness_evidence: dict[str, Any] | None,
    policy: QualityPolicy,
) -> tuple[DimensionScore, list[QualityFinding]]:
    max_score = policy.get_dimension_weight(QualityDimension.TASK_UNIQUENESS)
    findings: list[QualityFinding] = []
    positive: list[str] = []
    negative: list[str] = []

    # If no collection context, default to distinct
    if not uniqueness_evidence:
        return (
            DimensionScore(
                dimension=QualityDimension.TASK_UNIQUENESS,
                score=max_score,
                max_score=max_score,
                normalized_score=1.0,
                positive_findings=["Task evaluated in standalone mode; no duplicates detected."],
                negative_findings=[],
                explanation=f"Task uniqueness scored {max_score}/{max_score} (standalone evaluation).",
            ),
            findings,
        )

    is_exact_dup = uniqueness_evidence.get("is_exact_duplicate", False)
    max_similarity = uniqueness_evidence.get("max_similarity", 0.0)
    duplicate_of = uniqueness_evidence.get("duplicate_of")

    if is_exact_dup:
        score = 0.0
        negative.append(f"Exact duplicate of task '{duplicate_of}'.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TASK_UNIQUENESS,
            severity="negative",
            message=f"Task is an exact duplicate of '{duplicate_of}'.",
            evidence={"duplicate_of": duplicate_of},
        ))
    elif max_similarity >= policy.near_duplicate_threshold:
        score = max_score * 0.35
        negative.append(f"High near-duplicate similarity ({max_similarity*100:.1f}%) with '{duplicate_of}'.")
        findings.append(QualityFinding(
            dimension=QualityDimension.TASK_UNIQUENESS,
            severity="warning",
            message=f"Task has high similarity ({max_similarity*100:.1f}%) with '{duplicate_of}'.",
            evidence={"duplicate_of": duplicate_of, "similarity": max_similarity},
        ))
    elif max_similarity >= policy.related_task_threshold:
        score = max_score * 0.70
        positive.append(f"Related task variant sharing patterns with '{duplicate_of}'.")
    else:
        score = max_score
        positive.append("Distinct task with unique specification, patch, and test suite.")

    normalized = min(score / max_score, 1.0)
    final_score = round(score, 2)

    return (
        DimensionScore(
            dimension=QualityDimension.TASK_UNIQUENESS,
            score=final_score,
            max_score=max_score,
            normalized_score=round(normalized, 3),
            positive_findings=positive,
            negative_findings=negative,
            explanation=f"Task uniqueness scored {final_score}/{max_score} (max similarity: {max_similarity*100:.1f}%).",
        ),
        findings,
    )
