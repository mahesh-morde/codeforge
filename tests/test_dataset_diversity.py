"""
Tests for Dataset Diversity Analysis:
Mathematical validation of Shannon entropy, Herfindahl-Hirschman Index (HHI),
dominant category detection, and multi-dimensional distribution analytics.
"""

from pathlib import Path
import pytest

from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.models import DatasetBuildConfig
from codeforge.quality.diversity import (
    DatasetDiversityAnalyzer,
    compute_diversity_dimension,
)
from codeforge.quality.policy import QualityPolicy
from conftest import create_synthetic_task_package


def test_diversity_dimension_entropy_and_hhi_math():
    """Verifies normalized Shannon entropy and HHI calculation."""
    policy = QualityPolicy()

    # 1. Monolithic single-category distribution
    dim_mono = compute_diversity_dimension("lang", ["python", "python", "python"], policy)
    assert dim_mono.unique_categories == 1
    assert dim_mono.dominant_share == 1.0
    assert dim_mono.concentration_hhi == 1.0
    assert dim_mono.normalized_entropy == 0.0
    assert any("Monolithic" in w for w in dim_mono.warnings)

    # 2. Perfectly uniform distribution across 4 categories
    items_uniform = ["python", "typescript", "go", "rust"]
    dim_uniform = compute_diversity_dimension("lang", items_uniform, policy)
    assert dim_uniform.unique_categories == 4
    assert dim_uniform.dominant_share == 0.25
    # HHI for 4 equal categories is 4 * (0.25)^2 = 0.25
    assert dim_uniform.concentration_hhi == 0.25
    # Shannon entropy of uniform distribution is log2(4) = 2.0 -> normalized = 1.0
    assert dim_uniform.normalized_entropy == 1.0
    assert not dim_uniform.warnings

    # 3. High concentration (8 out of 10 in one category)
    items_skewed = ["python"] * 8 + ["typescript", "go"]
    dim_skewed = compute_diversity_dimension("lang", items_skewed, policy)
    assert dim_skewed.dominant_share == 0.80
    assert any("High concentration" in w for w in dim_skewed.warnings)

    # 4. Empty list
    dim_empty = compute_diversity_dimension("lang", [], policy)
    assert dim_empty.total_items == 0
    assert dim_empty.unique_categories == 0


def test_dataset_diversity_analyzer_end_to_end(tmp_path: Path):
    """DatasetDiversityAnalyzer loads an assembled dataset and computes full diversity report."""
    pkgs_root = tmp_path / "pkgs"
    pkgs_root.mkdir()

    create_synthetic_task_package(pkgs_root, task_id="t1")
    create_synthetic_task_package(pkgs_root, task_id="t2")
    create_synthetic_task_package(pkgs_root, task_id="t3")

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="diverse-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
    )
    builder = DatasetBuilder(config)
    builder.build()
    dataset_dir = out_root / "diverse-bench" / "1.0.0"

    analyzer = DatasetDiversityAnalyzer()
    report = analyzer.analyze(dataset_dir)

    assert report.total_tasks == 3
    assert "languages" in report.dimensions
    assert "repositories" in report.dimensions
    assert "runtimes" in report.dimensions
    assert "difficulties" in report.dimensions
    assert report.dimensions["languages"].total_items == 3
    assert len(report.findings) > 0


def test_dataset_diversity_missing_manifest_raises(tmp_path: Path):
    """Analyzing directory without manifest raises FileNotFoundError."""
    analyzer = DatasetDiversityAnalyzer()
    with pytest.raises(FileNotFoundError):
        analyzer.analyze(tmp_path / "nonexistent")
