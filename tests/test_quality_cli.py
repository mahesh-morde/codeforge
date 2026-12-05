"""
Integration tests for Phase 6 CLI commands:
- codeforge quality assess
- codeforge quality mutate
- codeforge quality batch
- codeforge quality duplicates
- codeforge dataset diversity
- codeforge dataset quality
- codeforge dataset reproducibility
"""

import json
from pathlib import Path
from typer.testing import CliRunner

from codeforge.cli import app
from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.models import DatasetBuildConfig
from conftest import create_synthetic_task_package

runner = CliRunner()


def test_cli_quality_assess(tmp_path: Path):
    """Test `codeforge quality assess <package>` prints overview and dimension tables."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="cli-qual-001",
        problem_statement="A comprehensive problem statement for assessing caching behavior.",
        is_docker_verified=True,
    )

    out_file = tmp_path / "assess_report.json"
    result = runner.invoke(app, ["quality", "assess", str(pkg_dir), "--out", str(out_file)])

    assert result.exit_code == 0
    assert "cli-qual-001" in result.output
    assert "Quality Dimension Breakdown" in result.output
    assert "Overall Quality Score" in result.output
    assert out_file.exists()

    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["task_id"] == "cli-qual-001"
    assert "dimensions" in data
    assert "task_clarity" in data["dimensions"]


def test_cli_quality_mutate_dry_run(tmp_path: Path):
    """Test `codeforge quality mutate <package> --dry-run` generates mutant planning table without running tests."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="cli-mut-001",
        is_docker_verified=True,
    )

    out_file = tmp_path / "mut_report.json"
    result = runner.invoke(
        app,
        ["quality", "mutate", str(pkg_dir), "--max-mutants", "5", "--dry-run", "--out", str(out_file)],
    )

    assert result.exit_code == 0
    assert "Mutation Testing: pkg-cli-mut-001 (DRY RUN)" in result.output
    assert "Total Generated Mutants" in result.output
    assert out_file.exists()


def test_cli_quality_batch(tmp_path: Path):
    """Test `codeforge quality batch <input-dir>` processes packages and saves reports."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="batch-01")
    create_synthetic_task_package(pkgs_dir, task_id="batch-02")

    out_dir = tmp_path / "quality_reports"
    result = runner.invoke(app, ["quality", "batch", str(pkgs_dir), "--output", str(out_dir)])

    assert result.exit_code == 0
    assert "Batch Benchmark Quality Summary" in result.output
    assert "Total Packages Assessed" in result.output
    assert (out_dir / "batch-01-quality.json").exists()
    assert (out_dir / "batch-02-quality.json").exists()


def test_cli_quality_duplicates(tmp_path: Path):
    """Test `codeforge quality duplicates <input-dir>` outputs pairwise similarity and findings."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="dup-a", problem_statement="Cache statement")
    create_synthetic_task_package(pkgs_dir, task_id="dup-b", problem_statement="Cache statement")

    out_file = tmp_path / "dup_report.json"
    result = runner.invoke(app, ["quality", "duplicates", str(pkgs_dir), "--out", str(out_file)])

    assert result.exit_code == 0
    assert "Duplicate Benchmark Tasks Analysis" in result.output
    assert "dup-a" in result.output
    assert "dup-b" in result.output
    assert out_file.exists()


def test_cli_dataset_diversity(tmp_path: Path):
    """Test `codeforge dataset diversity <dataset-path>` outputs multi-dimensional breakdown."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="t1")
    create_synthetic_task_package(pkgs_dir, task_id="t2")

    datasets_dir = tmp_path / "datasets"
    runner.invoke(
        app,
        ["dataset", "build", "--name", "div-bench", "--version", "1.0.0", "--input", str(pkgs_dir), "--output", str(datasets_dir)],
    )
    dataset_dir = datasets_dir / "div-bench" / "1.0.0"

    out_file = tmp_path / "div_report.json"
    result = runner.invoke(app, ["dataset", "diversity", str(dataset_dir), "--out", str(out_file)])

    assert result.exit_code == 0
    assert "Dataset Diversity & Representation" in result.output
    assert "Languages" in result.output
    assert "Dominant" in result.output
    assert out_file.exists()


def test_cli_dataset_quality(tmp_path: Path):
    """Test `codeforge dataset quality <dataset-path>` outputs overview and selection tables."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="t1", is_docker_verified=True)

    datasets_dir = tmp_path / "datasets"
    runner.invoke(
        app,
        ["dataset", "build", "--name", "qual-bench", "--version", "1.0.0", "--input", str(pkgs_dir), "--output", str(datasets_dir)],
    )
    dataset_dir = datasets_dir / "qual-bench" / "1.0.0"

    out_file = tmp_path / "qual_report.json"
    result = runner.invoke(app, ["dataset", "quality", str(dataset_dir), "--out", str(out_file)])

    assert result.exit_code == 0
    assert "Dataset Benchmark Quality: ds-qual-bench-1.0.0" in result.output
    assert "Task Selection Recommendations" in result.output
    assert "t1" in result.output
    assert out_file.exists()


def test_cli_dataset_reproducibility(tmp_path: Path):
    """Test `codeforge dataset reproducibility <dataset-path>` verifies hashes and checks."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(pkgs_dir, task_id="t1", is_docker_verified=True)

    datasets_dir = tmp_path / "datasets"
    runner.invoke(
        app,
        ["dataset", "build", "--name", "repro-cli-bench", "--version", "1.0.0", "--input", str(pkgs_dir), "--output", str(datasets_dir)],
    )
    dataset_dir = datasets_dir / "repro-cli-bench" / "1.0.0"

    out_file = tmp_path / "repro_report.json"
    result = runner.invoke(app, ["dataset", "reproducibility", str(dataset_dir), "--out", str(out_file)])

    assert result.exit_code == 0
    assert "Dataset Reproducibility Audit: ds-repro-cli-bench-1.0.0" in result.output
    assert "DATASET FULLY REPRODUCIBLE (PASS)" in result.output
    assert out_file.exists()
