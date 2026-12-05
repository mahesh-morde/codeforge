"""
Tests for Duplicate and Near-Duplicate Detection:
Jaccard shingling, normalized diff similarity, exact content hash detection,
near-duplicate thresholding, and duplicate clustering.
"""

from pathlib import Path
import pytest

from codeforge.quality.duplicates import DuplicateDetector, extract_task_features
from codeforge.quality.models import DuplicateClassification
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.similarity import (
    build_shingles,
    compute_task_pair_similarity,
    normalized_diff_similarity,
    set_overlap_similarity,
    token_jaccard_similarity,
    tokenize_text,
)
from conftest import create_synthetic_task_package


def test_similarity_primitives():
    """Verifies tokenization, shingling, and Jaccard similarity metrics."""
    tokens = tokenize_text("Implement cache invalidation with TTL expiry!")
    assert "cache" in tokens
    assert "invalidation" in tokens
    assert "ttl" in tokens

    shingles = build_shingles(tokens, k=2)
    assert len(shingles) == len(tokens) - 1
    assert ("cache", "invalidation") in shingles

    # Identical texts have 1.0 similarity
    assert token_jaccard_similarity("hello world test", "hello world test") == 1.0
    # Completely disjoint texts have 0.0 similarity
    assert token_jaccard_similarity("apple banana cherry", "quantum physics relativity") == 0.0
    # Partial overlap
    sim = token_jaccard_similarity("implement cache eviction", "implement cache expiry")
    assert 0.0 < sim < 1.0


def test_normalized_diff_similarity():
    """Normalized diff similarity ignores headers and comments, focusing on semantic diffs."""
    diff1 = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1,5 +1,6 @@\n"
        "+# Add cache lookup\n"
        "+return self.cache.get(key)\n"
    )
    diff2 = (
        "--- a/src/other.py\n"
        "+++ b/src/other.py\n"
        "@@ -10,3 +10,4 @@\n"
        "+// Lookup in cache\n"
        "+return self.cache.get(key)\n"
    )
    sim = normalized_diff_similarity(diff1, diff2)
    assert sim >= 0.80


def test_set_overlap_similarity():
    """Set overlap computes accurate Jaccard index for symbol and test sets."""
    s1 = {"test_add", "test_sub", "test_mul"}
    s2 = {"test_add", "test_sub", "test_div"}
    sim = set_overlap_similarity(s1, s2)
    # intersection=2, union=4 -> 0.5
    assert sim == 0.5


def test_duplicate_detector_exact_and_near_duplicates(tmp_path: Path):
    """
    DuplicateDetector identifies exact duplicates, near duplicates, and clusters.
    """
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()

    # Task 1
    p1 = create_synthetic_task_package(
        pkgs_dir,
        task_id="dup-01",
        problem_statement="Comprehensive problem statement describing cache token eviction.",
        is_docker_verified=True,
    )
    # Task 2: Exact duplicate of Task 1 (identical spec, patch, tests)
    p2 = create_synthetic_task_package(
        pkgs_dir,
        task_id="dup-02",
        problem_statement="Comprehensive problem statement describing cache token eviction.",
        is_docker_verified=True,
    )
    # Task 3: Near duplicate with slightly rephrased statement
    p3 = create_synthetic_task_package(
        pkgs_dir,
        task_id="dup-03",
        problem_statement="Comprehensive problem statement describing cache token eviction and TTL invalidation.",
        is_docker_verified=True,
    )
    # Task 4: Unrelated distinct task
    p4 = create_synthetic_task_package(
        pkgs_dir,
        task_id="distinct-04",
        problem_statement="Compute geometric distance between two geocoded coordinates.",
        is_docker_verified=True,
    )

    detector = DuplicateDetector()
    report = detector.analyze_packages([p1, p2, p3, p4])

    assert report.total_tasks_analyzed == 4
    assert report.exact_duplicates_count >= 1

    # Check findings classifications
    classifications = {f.classification for f in report.findings}
    assert DuplicateClassification.EXACT_DUPLICATE in classifications

    # Clusters should group dup-01, dup-02, and dup-03
    assert len(report.clusters) >= 1
    main_cluster = max(report.clusters, key=len)
    assert "dup-01" in main_cluster
    assert "dup-02" in main_cluster
    assert "distinct-04" not in main_cluster


def test_duplicate_detector_analyze_directory(tmp_path: Path):
    """DuplicateDetector.analyze_directory discovers packages and analyzes duplicates."""
    pkgs_dir = tmp_path / "batch_pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="t1")
    create_synthetic_task_package(pkgs_dir, task_id="t2")

    detector = DuplicateDetector()
    report = detector.analyze_directory(pkgs_dir)
    assert report.total_tasks_analyzed == 2
