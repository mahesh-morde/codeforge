"""
Tests for DatasetExporter and DatasetInspector: canonical JSONL export,
SWE-bench-inspired export, and inspection breakdowns.
"""

import json
from pathlib import Path

from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.exporter import DatasetExporter
from codeforge.dataset.inspector import DatasetInspector
from codeforge.dataset.models import DatasetBuildConfig
from conftest import create_synthetic_task_package


def _setup_dataset(tmp_path: Path) -> Path:
    pkgs_root = tmp_path / "packages"
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)
    create_synthetic_task_package(pkgs_root, "task-02", is_mock=False, is_valid=True)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="export-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
    )
    builder = DatasetBuilder(config)
    builder.build()
    return out_root / "export-bench" / "1.0.0"


def test_export_canonical_jsonl(tmp_path: Path):
    """Exports canonical JSONL format with one valid JSON object per task."""
    dataset_dir = _setup_dataset(tmp_path)
    exporter = DatasetExporter(dataset_dir)
    export_file = tmp_path / "canonical.jsonl"
    res = exporter.export_canonical_jsonl(export_file)

    assert res.exists()
    lines = [l for l in res.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 2

    records = [json.loads(l) for l in lines]
    assert records[0]["task_id"] == "task-01"
    assert records[1]["task_id"] == "task-02"
    assert records[0]["qualification_status"] == "qualified"
    assert records[0]["artifacts"]["task_spec"] == "tasks/task-01/task.json"
    assert "patch_sha256" in records[0]["hashes"]


def test_export_swebench_inspired(tmp_path: Path):
    """Exports SWE-bench-inspired format with instance_id, patch diff, and codeforge_metadata."""
    dataset_dir = _setup_dataset(tmp_path)
    exporter = DatasetExporter(dataset_dir)
    export_file = tmp_path / "swebench.jsonl"
    res = exporter.export_swebench_inspired(export_file)

    assert res.exists()
    lines = [l for l in res.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 2

    records = [json.loads(l) for l in lines]
    assert records[0]["instance_id"] == "task-01"
    assert "--- a/src/app.py" in records[0]["patch"]
    assert "FAIL_TO_PASS" in records[0]
    assert "codeforge_metadata" in records[0]
    assert records[0]["codeforge_metadata"]["qualification_status"] == "qualified"


def test_dataset_inspector(tmp_path: Path):
    """DatasetInspector aggregates language, runtime, difficulty, and repository breakdowns."""
    dataset_dir = _setup_dataset(tmp_path)
    inspector = DatasetInspector(dataset_dir)
    summary = inspector.inspect()

    assert summary.dataset_name == "export-bench"
    assert summary.dataset_version == "1.0.0"
    assert summary.task_count == 2
    assert summary.qualified_count == 2
    assert summary.language_distribution.get("python") == 2
    assert summary.runtime_distribution.get("python") == 2
    assert summary.difficulty_distribution.get("medium") == 2


def test_dataset_inspector_missing_manifest(tmp_path: Path):
    """DatasetInspector raises FileNotFoundError when manifest is absent."""
    import pytest
    inspector = DatasetInspector(tmp_path / "empty")
    with pytest.raises(FileNotFoundError):
        inspector.inspect()


def test_dataset_inspector_with_verification_report(tmp_path: Path):
    """DatasetInspector parses verification status from reports/verification.json."""
    dataset_dir = _setup_dataset(tmp_path)
    reports_dir = dataset_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "verification.json").write_text(json.dumps({"is_valid": True}), encoding="utf-8")

    inspector = DatasetInspector(dataset_dir)
    summary = inspector.inspect()
    assert summary.verification_status == "valid"

    # Corrupt verification file
    (reports_dir / "verification.json").write_text("{corrupt", encoding="utf-8")
    summary_err = inspector.inspect()
    assert summary_err.verification_status == "error"


def test_hashing_utilities(tmp_path: Path):
    """Test deterministic hashing helper functions."""
    from codeforge.dataset.hashing import (
        canonical_object_sha256,
        canonical_json_dumps,
        compute_dataset_content_hash,
    )

    data = {"b": 2, "a": 1, "volatile": 999}
    hash1 = canonical_object_sha256(data, exclude_keys={"volatile"})
    hash2 = canonical_object_sha256({"a": 1, "b": 2})
    assert hash1 == hash2

    # canonical dumps formatting
    dumps = canonical_json_dumps({"z": 1, "a": 2})
    assert dumps == '{"a":2,"z":1}'

    # compute content hash on empty or nonexistent directory
    empty_hash = compute_dataset_content_hash(tmp_path / "nonexistent")
    assert isinstance(empty_hash, str)
    assert len(empty_hash) == 64

