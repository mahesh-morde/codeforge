"""
CLI integration tests for Phase 5 Qualification and Dataset management commands.
"""

import json
from pathlib import Path
from typer.testing import CliRunner
from conftest import create_synthetic_task_package

from codeforge.cli import app

runner = CliRunner()


def test_cli_qualify_single_package(tmp_path: Path):
    """Test `codeforge qualify <package>` outputs gates table and passes with provisional/qualified status."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="qual-001",
        problem_statement="A comprehensive and detailed problem statement describing a valid feature requirement.",
        is_docker_verified=False,
    )

    out_json = tmp_path / "qual_report.json"
    result = runner.invoke(app, ["qualify", str(pkg_dir), "--save", "--out", str(out_json)])

    assert result.exit_code == 0
    assert "Benchmark Qualification: qual-001" in result.output
    assert "Q1" in result.output
    assert "Q2" in result.output
    assert "STATUS: PROVISIONAL" in result.output
    assert out_json.exists()
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["task_id"] == "qual-001"
    assert data["status"] == "provisional"


def test_cli_qualify_single_package_rejected(tmp_path: Path):
    """Test `codeforge qualify <package>` fails closed with exit code 1 when package fails mandatory gate."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="qual-fail",
        problem_statement="Too short",  # Gate Q2 requires >= 15 chars
    )

    result = runner.invoke(app, ["qualify", str(pkg_dir)])

    assert result.exit_code == 1
    assert "STATUS: REJECTED" in result.output
    assert "Q2" in result.output


def test_cli_qualify_batch(tmp_path: Path):
    """Test `codeforge qualify-batch <input-dir>` processes all packages and writes batch summary."""
    packages_dir = tmp_path / "all_packages"
    packages_dir.mkdir()

    for i in range(3):
        create_synthetic_task_package(
            packages_dir,
            task_id=f"batch-task-{i}",
            problem_statement="Valid descriptive problem statement for batch qualification task.",
            is_docker_verified=(i == 0),
        )

    out_reports = tmp_path / "batch_out"
    result = runner.invoke(app, ["qualify-batch", str(packages_dir), "--output", str(out_reports)])

    assert result.exit_code == 0
    assert "Batch Qualification Summary" in result.output
    assert "Total Discovered Packages" in result.output
    assert (out_reports / "batch-summary.json").exists()

    summary_data = json.loads((out_reports / "batch-summary.json").read_text(encoding="utf-8"))
    assert summary_data["total_discovered"] == 3
    assert summary_data["qualified_count"] == 1
    assert summary_data["provisional_count"] == 2


def test_cli_dataset_build_and_dry_run(tmp_path: Path):
    """Test `codeforge dataset build` supports dry-run mode and real building."""
    pkgs_dir = tmp_path / "build_pkgs"
    pkgs_dir.mkdir()

    create_synthetic_task_package(
        pkgs_dir,
        task_id="live-task-1",
        problem_statement="Valid descriptive problem statement for live docker qualified task.",
        is_docker_verified=True,
    )
    create_synthetic_task_package(
        pkgs_dir,
        task_id="mock-task-1",
        problem_statement="Valid descriptive problem statement for mock provisional task.",
        is_docker_verified=False,
    )

    datasets_dir = tmp_path / "datasets_out"

    # 1. Dry run
    dry_result = runner.invoke(
        app,
        [
            "dataset", "build",
            "--name", "dry-run-set",
            "--version", "1.0.0",
            "--input", str(pkgs_dir),
            "--output", str(datasets_dir),
            "--include-provisional",
            "--dry-run",
        ],
    )
    assert dry_result.exit_code == 0
    assert "(DRY RUN)" in dry_result.output
    assert not (datasets_dir / "dry-run-set" / "1.0.0").exists()

    # 2. Real build
    build_result = runner.invoke(
        app,
        [
            "dataset", "build",
            "--name", "live-set",
            "--version", "1.0.0",
            "--input", str(pkgs_dir),
            "--output", str(datasets_dir),
            "--include-provisional",
        ],
    )
    assert build_result.exit_code == 0
    dataset_path = datasets_dir / "live-set" / "1.0.0"
    assert dataset_path.exists()
    assert (dataset_path / "manifest.json").exists()
    assert (dataset_path / "manifest.sha256").exists()
    assert (dataset_path / "tasks" / "live-task-1").exists()
    assert (dataset_path / "tasks" / "mock-task-1").exists()


def test_cli_dataset_verify_and_tamper(tmp_path: Path):
    """Test `codeforge dataset verify` verifies authentic dataset and rejects tampered files."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(
        pkgs_dir,
        task_id="verify-task-1",
        problem_statement="Valid descriptive problem statement for live docker qualified task.",
        is_docker_verified=True,
    )

    datasets_dir = tmp_path / "datasets"
    build_result = runner.invoke(
        app,
        [
            "dataset", "build",
            "--name", "verified-set",
            "--version", "1.0.0",
            "--input", str(pkgs_dir),
            "--output", str(datasets_dir),
        ],
    )
    assert build_result.exit_code == 0
    dataset_path = datasets_dir / "verified-set" / "1.0.0"

    # Verify original authentic dataset
    verify_result = runner.invoke(app, ["dataset", "verify", str(dataset_path), "--save"])
    assert verify_result.exit_code == 0
    assert "DATASET INTEGRITY VERIFIED (PASS)" in verify_result.output
    assert (dataset_path / "reports" / "verification.json").exists()

    # Tamper with an artifact
    task_file = dataset_path / "tasks" / "verify-task-1" / "task.json"
    task_file.write_text("{\"tampered\": true}", encoding="utf-8")

    tamper_result = runner.invoke(app, ["dataset", "verify", str(dataset_path)])
    assert tamper_result.exit_code == 1
    assert "DATASET INTEGRITY AUDIT FAILED" in tamper_result.output


def test_cli_dataset_inspect(tmp_path: Path):
    """Test `codeforge dataset inspect` outputs metadata and breakdown tables."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(
        pkgs_dir,
        task_id="inspect-task-1",
        problem_statement="Valid descriptive problem statement for live docker qualified task.",
        is_docker_verified=True,
    )

    datasets_dir = tmp_path / "datasets"
    runner.invoke(
        app,
        [
            "dataset", "build",
            "--name", "inspect-set",
            "--version", "2.1.0",
            "--input", str(pkgs_dir),
            "--output", str(datasets_dir),
        ],
    )
    dataset_path = datasets_dir / "inspect-set" / "2.1.0"

    inspect_result = runner.invoke(app, ["dataset", "inspect", str(dataset_path)])
    assert inspect_result.exit_code == 0
    assert "Dataset Overview: inspect-set (v2.1.0)" in inspect_result.output
    assert "Dataset Task Distributions" in inspect_result.output
    assert "ds-inspect-set-2.1.0" in inspect_result.output


def test_cli_dataset_export(tmp_path: Path):
    """Test `codeforge dataset export` creates both canonical and SWE-bench-inspired formats."""
    pkgs_dir = tmp_path / "pkgs"
    pkgs_dir.mkdir()
    create_synthetic_task_package(
        pkgs_dir,
        task_id="export-task-1",
        problem_statement="Valid descriptive problem statement for live docker qualified task.",
        is_docker_verified=True,
    )

    datasets_dir = tmp_path / "datasets"
    runner.invoke(
        app,
        [
            "dataset", "build",
            "--name", "export-set",
            "--version", "1.0.0",
            "--input", str(pkgs_dir),
            "--output", str(datasets_dir),
        ],
    )
    dataset_path = datasets_dir / "export-set" / "1.0.0"

    # Export canonical JSONL
    out_canonical = tmp_path / "custom_canonical.jsonl"
    res1 = runner.invoke(app, ["dataset", "export", str(dataset_path), "--format", "canonical-jsonl", "--out", str(out_canonical)])
    assert res1.exit_code == 0
    assert out_canonical.exists()
    assert "export-task-1" in out_canonical.read_text(encoding="utf-8")

    # Export SWE-bench-inspired
    out_swe = tmp_path / "custom_swe.jsonl"
    res2 = runner.invoke(app, ["dataset", "export", str(dataset_path), "--format", "swebench-inspired", "--out", str(out_swe)])
    assert res2.exit_code == 0
    assert out_swe.exists()
    assert "export-task-1" in out_swe.read_text(encoding="utf-8")

    # Invalid format fails
    res3 = runner.invoke(app, ["dataset", "export", str(dataset_path), "--format", "unknown-format"])
    assert res3.exit_code == 1
    assert "Unsupported export format" in res3.output
