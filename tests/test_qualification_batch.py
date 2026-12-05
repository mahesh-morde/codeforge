"""
Tests for batch qualification: discovery, deterministic ordering, error containment,
filtering, and summary report generation.
"""

import json
from pathlib import Path
import shutil

from codeforge.qualification.batch import discover_task_packages, run_batch_qualification
from codeforge.qualification.models import QualificationStatus


def _setup_multi_package_fixture(base_dir: Path, source_pkg_dir: Path) -> Path:
    """Sets up multiple test packages in base_dir."""
    packages_root = base_dir / "packages"
    packages_root.mkdir()

    # Package 1: Valid package (Provisional/Qualified)
    pkg1 = packages_root / "task-pkg-01"
    shutil.copytree(source_pkg_dir, pkg1)

    # Package 2: Valid package with another task ID
    pkg2 = packages_root / "task-pkg-02"
    shutil.copytree(source_pkg_dir, pkg2)
    # Update manifest task ID
    p2_manifest = pkg2 / "package.json"
    if not p2_manifest.exists():
        p2_manifest = pkg2 / "task-package.json"
    data = json.loads(p2_manifest.read_text(encoding="utf-8"))
    data["task"]["task_id"] = "discount-002"
    p2_manifest.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Package 3: Corrupt package (missing required files / malformed JSON)
    pkg3 = packages_root / "task-pkg-03-corrupt"
    pkg3.mkdir()
    (pkg3 / "package.json").write_text("{ malformed json ", encoding="utf-8")

    # Regular directory (not a package)
    (packages_root / "ignore_me").mkdir()
    (packages_root / "ignore_me" / "random.txt").write_text("hello", encoding="utf-8")

    return packages_root


def test_discover_task_packages(tmp_path: Path, discount_fixture):
    """discover_task_packages discovers valid package dirs and skips non-package directories."""
    f = discount_fixture
    pkgs_dir = _setup_multi_package_fixture(tmp_path, f["pkg_dir"])

    discovered = discover_task_packages(pkgs_dir)
    names = [p.name for p in discovered]

    assert "task-pkg-01" in names
    assert "task-pkg-02" in names
    assert "task-pkg-03-corrupt" in names
    assert "ignore_me" not in names


def test_run_batch_qualification(tmp_path: Path, discount_fixture):
    """Batch qualification processes packages, isolates errors, and produces batch-summary.json."""
    f = discount_fixture
    pkgs_dir = _setup_multi_package_fixture(tmp_path, f["pkg_dir"])
    out_dir = tmp_path / "qual_results"

    report = run_batch_qualification(
        input_dir=pkgs_dir,
        output_dir=out_dir,
        save_individual_reports=True,
    )

    assert report.total_discovered == 3
    # 2 valid packages (blocked because no validation report yet), 1 corrupt (rejected)
    assert report.rejected_count == 1
    assert report.blocked_count == 2
    assert report.processing_failures == 0
    assert len(report.task_summaries) == 3

    # Check batch-summary.json exists and is valid
    summary_file = out_dir / "batch-summary.json"
    assert summary_file.exists()
    summary_data = json.loads(summary_file.read_text(encoding="utf-8"))
    assert summary_data["total_discovered"] == 3


def test_batch_qualification_max_packages_and_filter(tmp_path: Path, discount_fixture):
    """Batch qualification honors max_packages and task_id_filter."""
    f = discount_fixture
    pkgs_dir = _setup_multi_package_fixture(tmp_path, f["pkg_dir"])

    # Test max_packages = 1
    rep1 = run_batch_qualification(input_dir=pkgs_dir, max_packages=1)
    assert rep1.total_discovered == 1

    # Test filter by task_pkg-02
    rep2 = run_batch_qualification(input_dir=pkgs_dir, task_id_filter="02")
    assert rep2.total_discovered == 1
    assert rep2.task_summaries[0]["task_id"] == "discount-002"
