"""
Tests for DatasetVerifier: manifest checksums, anti-tampering detection,
artifact integrity, and path security audits.
"""

import json
from pathlib import Path

from codeforge.dataset.builder import DatasetBuilder
from codeforge.dataset.models import DatasetBuildConfig
from codeforge.dataset.verifier import DatasetVerifier
from conftest import create_synthetic_task_package


def _build_test_dataset(tmp_path: Path) -> Path:
    pkgs_root = tmp_path / "packages"
    create_synthetic_task_package(pkgs_root, "task-01", is_mock=False, is_valid=True)
    create_synthetic_task_package(pkgs_root, "task-02", is_mock=False, is_valid=True)

    out_root = tmp_path / "datasets"
    config = DatasetBuildConfig(
        dataset_name="verify-bench",
        dataset_version="1.0.0",
        input_directory=str(pkgs_root),
        output_directory=str(out_root),
    )
    builder = DatasetBuilder(config)
    builder.build()
    return out_root / "verify-bench" / "1.0.0"


def test_dataset_verifier_valid_dataset(tmp_path: Path):
    """DatasetVerifier passes on a freshly assembled, untampered dataset."""
    dataset_dir = _build_test_dataset(tmp_path)
    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify(save_report=True)

    assert report.is_valid is True
    assert report.task_count == 2
    assert report.tasks_verified == 2
    assert report.tasks_corrupted == 0
    assert report.manifest_hash_valid is True
    assert len(report.errors) == 0

    assert (dataset_dir / "reports" / "verification.json").exists()


def test_dataset_verifier_tamper_detection(tmp_path: Path):
    """Tampering with any task file in tasks/ is caught by anti-tampering content hash audit."""
    dataset_dir = _build_test_dataset(tmp_path)
    # Tamper with reference.patch of task-01
    patch_file = dataset_dir / "tasks" / "task-01" / "reference.patch"
    patch_file.write_text("--- a/tampered.py\n+++ b/tampered.py\n@@ -1 +1 @@\n-tampered\n", encoding="utf-8")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()

    assert report.is_valid is False
    assert any("tampered" in err.lower() for err in report.errors)
    assert any("tasks/" in str(m.get("file", "")) for m in report.hash_mismatches)


def test_dataset_verifier_manifest_tamper_detection(tmp_path: Path):
    """Modifying manifest.json is caught by manifest.sha256 checksum check."""
    dataset_dir = _build_test_dataset(tmp_path)
    manifest_file = dataset_dir / "manifest.json"
    data = json.loads(manifest_file.read_text(encoding="utf-8"))
    data["description"] = "Tampered manifest description!"
    manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()

    assert report.is_valid is False
    assert report.manifest_hash_valid is False
    assert any("Manifest hash mismatch" in err for err in report.errors)


def test_dataset_verifier_missing_artifact(tmp_path: Path):
    """Deleting a required task file is caught as a corrupted task."""
    dataset_dir = _build_test_dataset(tmp_path)
    task_json = dataset_dir / "tasks" / "task-01" / "task.json"
    task_json.unlink()

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()

    assert report.is_valid is False
    assert report.tasks_corrupted > 0
    assert any("task.json" in m for m in report.missing_artifacts)


def test_dataset_verifier_secret_detection(tmp_path: Path):
    """Detects unredacted secret tokens if leaked into manifest."""
    dataset_dir = _build_test_dataset(tmp_path)
    manifest_file = dataset_dir / "manifest.json"
    data = json.loads(manifest_file.read_text(encoding="utf-8"))
    data["description"] = "Leaked secret: sk-abcdef1234567890abcdef1234567890"
    manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()

    assert report.is_valid is False
    assert any("secret credential detected" in err for err in report.errors)


def test_dataset_verifier_nonexistent_directory(tmp_path: Path):
    """DatasetVerifier handles missing directory cleanly."""
    verifier = DatasetVerifier(tmp_path / "does_not_exist")
    report = verifier.verify()
    assert report.is_valid is False
    assert any("does not exist" in e for e in report.errors)


def test_dataset_verifier_missing_manifest(tmp_path: Path):
    """DatasetVerifier catches missing manifest.json."""
    empty_dir = tmp_path / "empty_dataset"
    empty_dir.mkdir()
    verifier = DatasetVerifier(empty_dir)
    report = verifier.verify()
    assert report.is_valid is False
    assert any("missing mandatory manifest.json" in e.lower() for e in report.errors)


def test_dataset_verifier_corrupt_manifest_schema(tmp_path: Path):
    """DatasetVerifier catches invalid json in manifest."""
    d = tmp_path / "corrupt_dataset"
    d.mkdir()
    (d / "manifest.json").write_text("{not valid json", encoding="utf-8")
    verifier = DatasetVerifier(d)
    report = verifier.verify()
    assert report.is_valid is False
    assert any("Corrupted or invalid manifest.json" in e for e in report.errors)


def test_dataset_verifier_missing_tasks_dir_and_missing_sha_file(tmp_path: Path):
    """DatasetVerifier flags missing tasks/ directory and warns on missing manifest.sha256."""
    dataset_dir = _build_test_dataset(tmp_path)
    (dataset_dir / "manifest.sha256").unlink()
    import shutil
    shutil.rmtree(dataset_dir / "tasks")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()
    assert report.is_valid is False
    assert any("tasks/" in m for m in report.missing_artifacts)
    assert any("manifest.sha256 checksum file is missing" in w for w in report.warnings)


def test_dataset_verifier_path_violations_and_duplicates(tmp_path: Path):
    """DatasetVerifier detects relative path traversal and duplicate task IDs."""
    dataset_dir = _build_test_dataset(tmp_path)
    manifest_file = dataset_dir / "manifest.json"
    data = json.loads(manifest_file.read_text(encoding="utf-8"))
    # Add path traversal and duplicate
    data["tasks"][0]["relative_path"] = "../escaped/task-01"
    duplicate_task = dict(data["tasks"][0])
    duplicate_task["task_id"] = data["tasks"][1]["task_id"]  # Duplicate task-02
    data["tasks"].append(duplicate_task)
    manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()
    assert report.is_valid is False
    assert len(report.path_security_violations) > 0
    assert any("Duplicate task ID" in e for e in report.errors)


def test_dataset_verifier_export_line_mismatch(tmp_path: Path):
    """DatasetVerifier warns if canonical.jsonl has line mismatch."""
    dataset_dir = _build_test_dataset(tmp_path)
    canonical_file = dataset_dir / "exports" / "canonical.jsonl"
    canonical_file.write_text("{\"extra\": 1}\n{\"extra\": 2}\n{\"extra\": 3}\n", encoding="utf-8")

    verifier = DatasetVerifier(dataset_dir)
    report = verifier.verify()
    assert report.export_consistency_valid is False
    assert any("Canonical JSONL export line count" in w for w in report.warnings)

