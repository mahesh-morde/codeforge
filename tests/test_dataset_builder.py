"""
Tests for DatasetBuilder: inclusion rules, dry-run, deterministic content hashing,
and portable dataset structure assembly.
"""

import json
from pathlib import Path
import shutil

from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.models import DatasetBuildConfig
from conftest import create_synthetic_task_package


def test_dataset_build_qualified_only_by_default(tmp_path: Path):
    """DatasetBuilder includes qualified tasks and excludes provisional tasks by default."""
    pkgs_root = tmp_path / "packages"
    # Task 1: Qualified (live docker simulation)
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)
    # Task 2: Provisional (mock docker simulation)
    create_synthetic_task_package(pkgs_root, "task-02", is_mock=True, is_valid=True)
    # Task 3: Rejected (broken patch / failed validation)
    create_synthetic_task_package(pkgs_root, "task-03", is_mock=False, is_valid=False)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="core-benchmark",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
        include_provisional=False,
    )

    builder = DatasetBuilder(config)
    report = builder.build()

    assert report.total_discovered == 3
    assert report.included_tasks == 1
    assert report.qualified_count == 1
    assert report.provisional_count == 0
    assert report.excluded_tasks == 2

    dataset_dir = out_root / "core-benchmark" / "1.0.0"
    assert (dataset_dir / "manifest.json").exists()
    assert (dataset_dir / "manifest.sha256").exists()
    assert (dataset_dir / "dataset.json").exists()
    assert (dataset_dir / "README.md").exists()
    assert (dataset_dir / "tasks" / "task-01").exists()
    assert not (dataset_dir / "tasks" / "task-02").exists()


def test_dataset_build_include_provisional(tmp_path: Path):
    """When include_provisional is True, provisional tasks are included and tagged."""
    pkgs_root = tmp_path / "packages"
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)
    create_synthetic_task_package(pkgs_root, "task-02", is_mock=True, is_valid=True)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="core-benchmark",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
        include_provisional=True,
    )

    builder = DatasetBuilder(config)
    report = builder.build()

    assert report.included_tasks == 2
    assert report.qualified_count == 1
    assert report.provisional_count == 1
    assert any("PROVISIONAL" in w for w in report.warnings)

    dataset_dir = out_root / "core-benchmark" / "1.0.0"
    manifest_data = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["contains_provisional_tasks"] is True
    assert (dataset_dir / "tasks" / "task-02").exists()


def test_dataset_build_dry_run(tmp_path: Path):
    """Dry-run returns preview report without creating directories or writing files."""
    pkgs_root = tmp_path / "packages"
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="dry-dataset",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
        dry_run=True,
    )

    builder = DatasetBuilder(config)
    report = builder.build()

    assert report.dry_run is True
    assert report.included_tasks == 1
    # Verify no directory created on disk
    assert not (out_root / "dry-dataset").exists()


def test_dataset_build_deterministic_hash(tmp_path: Path):
    """Building dataset twice from identical inputs yields identical content and manifest hashes."""
    pkgs_root = tmp_path / "packages"
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)
    create_synthetic_task_package(pkgs_root, "task-02", is_mock=False, is_valid=True)

    out1 = tmp_path / "ds1"
    config1 = DatasetBuildConfig(
        dataset_name="det-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out1),
    )
    b1 = DatasetBuilder(config1)
    rep1 = b1.build()

    out2 = tmp_path / "ds2"
    config2 = DatasetBuildConfig(
        dataset_name="det-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out2),
    )
    b2 = DatasetBuilder(config2)
    rep2 = b2.build()

    # Hashes must be 100% identical
    assert rep1.dataset_hash == rep2.dataset_hash
    assert rep1.included_tasks == rep2.included_tasks
