"""
Deterministic similarity algorithms for benchmark duplicate and near-duplicate detection.
Implements token n-gram shingling, Jaccard similarity, normalized diff comparison,
and set overlap for symbols and test cases.
"""

import re
from typing import Any


def tokenize_text(text: str) -> list[str]:
    """Extracts lowercase alphanumeric words from text."""
    return [w.lower() for w in re.findall(r"\b[a-zA-Z0-9_]+\b", text) if len(w) >= 2]


def build_shingles(tokens: list[str], k: int = 2) -> set[tuple[str, ...]]:
    """Builds a set of word k-shingles (n-grams)."""
    if len(tokens) < k:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def token_jaccard_similarity(text1: str, text2: str, k: int = 2) -> float:
    """
    Computes Jaccard similarity between two texts using word k-shingles.
    Returns float in range [0.0, 1.0].
    """
    if not text1.strip() and not text2.strip():
        return 1.0
    if not text1.strip() or not text2.strip():
        return 0.0

    shingles1 = build_shingles(tokenize_text(text1), k=k)
    shingles2 = build_shingles(tokenize_text(text2), k=k)

    if not shingles1 and not shingles2:
        return 1.0
    if not shingles1 or not shingles2:
        return 0.0

    intersection = len(shingles1.intersection(shingles2))
    union = len(shingles1.union(shingles2))
    return round(intersection / union, 4) if union > 0 else 0.0


def set_overlap_similarity(set1: set[str], set2: set[str]) -> float:
    """Computes Jaccard index between two sets."""
    if not set1 and not set2:
        return 1.0
    if not set1 or not set2:
        return 0.0
    intersection = len(set1.intersection(set2))
    union = len(set1.union(set2))
    return round(intersection / union, 4) if union > 0 else 0.0


def normalize_diff_lines(diff_text: str) -> str:
    """
    Extracts semantic added and removed lines from unified diff,
    stripping diff headers, file paths, and chunk markers.
    """
    semantic_lines = []
    for line in diff_text.splitlines():
        if (
            line.startswith("+")
            and not line.startswith("+++")
            or line.startswith("-")
            and not line.startswith("---")
        ):
            clean = line[1:].strip()
            if clean and not clean.startswith("#") and not clean.startswith("//"):
                semantic_lines.append(clean)
    return "\n".join(semantic_lines)


def normalized_diff_similarity(diff1: str, diff2: str) -> float:
    """
    Computes semantic similarity between two unified patches.
    """
    norm1 = normalize_diff_lines(diff1)
    norm2 = normalize_diff_lines(diff2)
    return token_jaccard_similarity(norm1, norm2, k=2)


def compute_task_pair_similarity(
    task1: dict[str, Any],
    task2: dict[str, Any],
) -> dict[str, Any]:
    """
    Computes composite similarity across task specification, reference patch, and test suite.
    Weights:
      - spec_similarity: 0.40
      - patch_similarity: 0.40
      - test_similarity: 0.20
    """
    # 1. Spec similarity
    spec_text1 = task1.get("problem_statement", "") + " " + " ".join(task1.get("requirements", []))
    spec_text2 = task2.get("problem_statement", "") + " " + " ".join(task2.get("requirements", []))
    spec_sim = token_jaccard_similarity(spec_text1, spec_text2, k=2)

    # 2. Patch similarity
    patch1 = task1.get("patch_text", "")
    patch2 = task2.get("patch_text", "")
    patch_sim = normalized_diff_similarity(patch1, patch2)

    # 3. Test similarity
    tests1 = set(task1.get("test_names", []))
    tests2 = set(task2.get("test_names", []))
    test_sim = set_overlap_similarity(tests1, tests2)

    # 4. Symbol overlap
    syms1 = set(task1.get("target_symbols", []))
    syms2 = set(task2.get("target_symbols", []))
    symbol_overlap = sorted(syms1.intersection(syms2))

    # Composite similarity
    overall_sim = round(0.40 * spec_sim + 0.40 * patch_sim + 0.20 * test_sim, 4)

    return {
        "overall_similarity": overall_sim,
        "spec_similarity": spec_sim,
        "patch_similarity": patch_sim,
        "test_similarity": test_sim,
        "symbol_overlap": symbol_overlap,
    }
