"""
Dataset export engine for CodeForge.
Exports benchmark datasets to canonical JSONL and SWE-bench-inspired interchange formats.
"""

import json
import logging
from pathlib import Path
from typing import Any

from codeforge.dataset.models import DatasetManifest
from codeforge.models import TaskPackage

logger = logging.getLogger(__name__)


class DatasetExporter:
    """
    Exports benchmark datasets to standardized, reproducible line-delimited JSON formats.
    """

    def __init__(self, dataset_path: str | Path) -> None:
        self.dataset_dir = Path(dataset_path).resolve()
        manifest_file = self.dataset_dir / "manifest.json"
        if not manifest_file.exists():
            raise FileNotFoundError(f"Dataset manifest not found at: {manifest_file}")
        self.manifest = DatasetManifest.model_validate_json(
            manifest_file.read_text(encoding="utf-8")
        )

    def export_canonical_jsonl(self, output_path: str | Path) -> Path:
        """
        Exports dataset to the canonical CodeForge JSON Lines format.
        One complete, deterministic JSON object per line.
        """
        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        lines: list[str] = []
        for task_rec in sorted(self.manifest.tasks, key=lambda t: t.task_id):
            task_dir = self.dataset_dir / task_rec.relative_path
            task_json = task_dir / "task.json"
            patch_file = task_dir / "reference.patch"
            tests_dir = task_dir / "tests"
            hashes_file = task_dir / "hashes.json"

            # Load task details
            task_data: dict[str, Any] = {}
            if task_json.exists():
                try:
                    task_pkg = TaskPackage.model_validate_json(task_json.read_text(encoding="utf-8"))
                    task_data = {
                        "statement": task_pkg.task.problem_statement,
                        "title": task_pkg.task.title,
                        "difficulty": task_pkg.task.difficulty,
                        "acceptance_criteria": task_pkg.task.acceptance_criteria,
                        "requirements": task_pkg.task.requirements,
                        "constraints": task_pkg.task.constraints,
                    }
                except Exception:
                    pass

            # Load hashes
            hashes: dict[str, str] = {}
            if hashes_file.exists():
                try:
                    hashes = json.loads(hashes_file.read_text(encoding="utf-8"))
                except Exception:
                    pass

            # Discover relative test paths
            feature_tests: list[str] = []
            if tests_dir.exists():
                for tf in sorted(tests_dir.rglob("*.py")):
                    feature_tests.append(f"{task_rec.relative_path}/tests/{tf.name}")

            record = {
                "schema_version": "1.0.0",
                "dataset_id": self.manifest.dataset_id,
                "dataset_version": self.manifest.dataset_version,
                "task_id": task_rec.task_id,
                "qualification_status": task_rec.qualification_status,
                "repository": {
                    "source": task_rec.repository,
                    "commit_sha": task_rec.commit_sha,
                },
                "task": task_data,
                "artifacts": {
                    "task_spec": f"{task_rec.relative_path}/task.json",
                    "reference_patch": f"{task_rec.relative_path}/reference.patch" if patch_file.exists() else None,
                    "feature_tests": feature_tests,
                    "regression_tests": [],
                },
                "validation": {
                    "status": "passed" if task_rec.validation_passed else "failed",
                    "sandbox_backend": task_rec.sandbox_backend,
                    "runtime": task_rec.runtime,
                },
                "hashes": {
                    "package_sha256": task_rec.package_sha256,
                    "patch_sha256": task_rec.patch_sha256,
                    "tests_sha256": task_rec.tests_sha256,
                },
            }
            # Stable single-line JSON serialization
            lines.append(json.dumps(record, sort_keys=True, separators=(",", ":")))

        content = "\n".join(lines) + ("\n" if lines else "")
        out_file.write_text(content, encoding="utf-8")
        logger.info(f"Exported {len(lines)} canonical records to {out_file}")
        return out_file

    def export_swebench_inspired(self, output_path: str | Path) -> Path:
        """
        Exports dataset to a SWE-bench-inspired JSON Lines interchange format.
        Preserves CodeForge validation evidence in the extension object `codeforge_metadata`.
        """
        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        lines: list[str] = []
        for task_rec in sorted(self.manifest.tasks, key=lambda t: t.task_id):
            task_dir = self.dataset_dir / task_rec.relative_path
            task_json = task_dir / "task.json"
            patch_file = task_dir / "reference.patch"

            problem_statement = ""
            if task_json.exists():
                try:
                    task_pkg = TaskPackage.model_validate_json(task_json.read_text(encoding="utf-8"))
                    problem_statement = task_pkg.task.problem_statement
                except Exception:
                    pass

            patch_content = ""
            if patch_file.exists():
                patch_content = patch_file.read_text(encoding="utf-8")

            # In SWE-bench schema, instance_id uniquely identifies the benchmark challenge
            swe_record = {
                "instance_id": task_rec.task_id,
                "repo": task_rec.repository,
                "base_commit": task_rec.commit_sha,
                "problem_statement": problem_statement,
                "patch": patch_content,
                "hints_text": "",
                "created_at": self.manifest.created_at,
                "version": self.manifest.dataset_version,
                "environment_setup_commit": task_rec.commit_sha,
                "FAIL_TO_PASS": [f"{task_rec.task_id}::feature_test"],
                "PASS_TO_PASS": [f"{task_rec.task_id}::baseline_test"],
                "codeforge_metadata": {
                    "dataset_id": self.manifest.dataset_id,
                    "qualification_status": task_rec.qualification_status,
                    "sandbox_backend": task_rec.sandbox_backend,
                    "runtime_image": task_rec.runtime,
                    "patch_sha256": task_rec.patch_sha256,
                    "package_sha256": task_rec.package_sha256,
                    "tests_sha256": task_rec.tests_sha256,
                    "validation_passed": task_rec.validation_passed,
                },
            }
            lines.append(json.dumps(swe_record, sort_keys=True, separators=(",", ":")))

        content = "\n".join(lines) + ("\n" if lines else "")
        out_file.write_text(content, encoding="utf-8")
        logger.info(f"Exported {len(lines)} SWE-bench-inspired records to {out_file}")
        return out_file
