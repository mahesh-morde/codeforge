"""
Dataset verification engine for CodeForge.
Performs read-only audit of dataset manifest, task artifacts, cryptographic hashes,
anti-tampering detection, path security, and export consistency.
"""

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.dataset.hashing import (
    compute_dataset_content_hash,
    compute_file_sha256,
)
from codeforge.dataset.models import (
    DatasetManifest,
    DatasetVerificationReport,
)

logger = logging.getLogger(__name__)

SECRET_PATTERNS = [
    re.compile(r"sk-[a-zA-Z0-9]{20,}", re.IGNORECASE),
    re.compile(r"ghp_[a-zA-Z0-9]{20,}", re.IGNORECASE),
    re.compile(r"AKIA[0-9A-Z]{16}", re.IGNORECASE),
    re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----"),
    re.compile(r"bearer\s+[a-zA-Z0-9_\-\.]{25,}", re.IGNORECASE),
]


class DatasetVerifier:
    """
    Audits the structural integrity and cryptographic authenticity of an assembled dataset.
    Strictly read-only; never modifies files or executes benchmark code.
    """

    def __init__(self, dataset_path: str | Path) -> None:
        self.dataset_dir = Path(dataset_path).resolve()

    def verify(self, save_report: bool = False) -> DatasetVerificationReport:
        """Runs the complete verification audit."""
        verified_at = datetime.now(timezone.utc).isoformat()
        errors: list[str] = []
        warnings: list[str] = []
        missing_artifacts: list[str] = []
        hash_mismatches: list[dict[str, str]] = []
        path_violations: list[str] = []

        if not self.dataset_dir.exists() or not self.dataset_dir.is_dir():
            return DatasetVerificationReport(
                dataset_path=str(self.dataset_dir),
                verified_at=verified_at,
                is_valid=False,
                errors=[f"Dataset directory does not exist or is not a directory: {self.dataset_dir}"],
            )

        # 1. Verify Manifest Presence and Parse
        manifest_file = self.dataset_dir / "manifest.json"
        if not manifest_file.exists():
            return DatasetVerificationReport(
                dataset_path=str(self.dataset_dir),
                verified_at=verified_at,
                is_valid=False,
                missing_artifacts=["manifest.json"],
                errors=["Dataset is missing mandatory manifest.json"],
            )

        try:
            manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
            manifest = DatasetManifest.model_validate(manifest_data)
        except Exception as exc:
            return DatasetVerificationReport(
                dataset_path=str(self.dataset_dir),
                verified_at=verified_at,
                is_valid=False,
                errors=[f"Corrupted or invalid manifest.json schema: {exc}"],
            )

        # 2. Verify Manifest SHA256 Checksum File
        manifest_hash_valid = True
        sha_file = self.dataset_dir / "manifest.sha256"
        if sha_file.exists():
            try:
                recorded_hash = sha_file.read_text(encoding="utf-8").split()[0].strip()
                calculated_hash = compute_file_sha256(manifest_file)
                if recorded_hash != calculated_hash:
                    manifest_hash_valid = False
                    hash_mismatches.append({
                        "file": "manifest.json",
                        "recorded": recorded_hash,
                        "calculated": calculated_hash,
                    })
                    errors.append("Manifest hash mismatch! manifest.json has been modified since assembly.")
            except Exception as exc:
                warnings.append(f"Could not parse manifest.sha256: {exc}")
        else:
            warnings.append("manifest.sha256 checksum file is missing.")

        # 3. Verify Dataset Content Hash (Anti-Tampering Detection)
        tasks_dir = self.dataset_dir / "tasks"
        if not tasks_dir.exists():
            missing_artifacts.append("tasks/")
            errors.append("Missing mandatory 'tasks/' directory in dataset.")
            calculated_content_hash = ""
        else:
            calculated_content_hash = compute_dataset_content_hash(tasks_dir)
            if manifest.dataset_hash and manifest.dataset_hash != calculated_content_hash:
                hash_mismatches.append({
                    "file": "tasks/ (content hash)",
                    "recorded": manifest.dataset_hash,
                    "calculated": calculated_content_hash,
                })
                errors.append(
                    f"Dataset content hash mismatch! Task artifacts have been tampered with or modified. "
                    f"(Recorded: {manifest.dataset_hash[:12]}... != Calculated: {calculated_content_hash[:12]}...)"
                )

        # 4. Verify Individual Tasks & Artifact Hashes
        tasks_verified = 0
        tasks_corrupted = 0
        seen_task_ids: set[str] = set()

        for task_rec in manifest.tasks:
            # Check for duplicate task IDs
            if task_rec.task_id in seen_task_ids:
                errors.append(f"Duplicate task ID discovered in manifest: '{task_rec.task_id}'")
            seen_task_ids.add(task_rec.task_id)

            # Check path traversal
            if ".." in task_rec.relative_path or task_rec.relative_path.startswith("/"):
                path_violations.append(task_rec.relative_path)
                errors.append(f"Path security violation: relative_path '{task_rec.relative_path}' escapes root")

            task_dir = self.dataset_dir / task_rec.relative_path
            if not task_dir.exists():
                missing_artifacts.append(task_rec.relative_path)
                tasks_corrupted += 1
                errors.append(f"Task directory missing for task '{task_rec.task_id}' at {task_rec.relative_path}")
                continue

            # Verify task.json
            task_json = task_dir / "task.json"
            if not task_json.exists():
                missing_artifacts.append(f"{task_rec.relative_path}/task.json")
                tasks_corrupted += 1
                errors.append(f"Missing task.json for task '{task_rec.task_id}'")
            else:
                calc_pkg_hash = compute_file_sha256(task_json)
                if task_rec.package_sha256 and task_rec.package_sha256 != calc_pkg_hash:
                    hash_mismatches.append({
                        "file": f"{task_rec.relative_path}/task.json",
                        "recorded": task_rec.package_sha256,
                        "calculated": calc_pkg_hash,
                    })
                    tasks_corrupted += 1
                    errors.append(f"Package SHA256 mismatch for task '{task_rec.task_id}'")

            # Verify reference.patch
            patch_file = task_dir / "reference.patch"
            if patch_file.exists():
                calc_patch_hash = compute_file_sha256(patch_file)
                if task_rec.patch_sha256 and task_rec.patch_sha256 != calc_patch_hash:
                    hash_mismatches.append({
                        "file": f"{task_rec.relative_path}/reference.patch",
                        "recorded": task_rec.patch_sha256,
                        "calculated": calc_patch_hash,
                    })
                    tasks_corrupted += 1
                    errors.append(f"Reference patch SHA256 mismatch for task '{task_rec.task_id}'")

            # Verify tests/ directory
            test_dir = task_dir / "tests"
            if not test_dir.exists():
                missing_artifacts.append(f"{task_rec.relative_path}/tests")
                tasks_corrupted += 1
                errors.append(f"Missing tests directory for task '{task_rec.task_id}'")

            tasks_verified += 1

        # 5. Check Export Consistency
        exports_dir = self.dataset_dir / "exports"
        export_consistency_valid = True
        canonical_export = exports_dir / "canonical.jsonl"
        if canonical_export.exists():
            try:
                lines = [l for l in canonical_export.read_text(encoding="utf-8").splitlines() if l.strip()]
                if len(lines) != len(manifest.tasks):
                    export_consistency_valid = False
                    warnings.append(
                        f"Canonical JSONL export line count ({len(lines)}) does not match task count ({len(manifest.tasks)})"
                    )
            except Exception as exc:
                export_consistency_valid = False
                warnings.append(f"Corrupted canonical.jsonl export: {exc}")

        # 6. Audit for Secret Leakage
        for check_file in [manifest_file, self.dataset_dir / "dataset.json"]:
            if check_file.exists():
                text = check_file.read_text(encoding="utf-8", errors="ignore")
                for pat in SECRET_PATTERNS:
                    if pat.search(text):
                        errors.append(f"Possible unredacted secret credential detected in {check_file.name}!")

        is_valid = (
            len(errors) == 0
            and manifest_hash_valid
            and tasks_corrupted == 0
            and len(hash_mismatches) == 0
        )

        report = DatasetVerificationReport(
            dataset_path=str(self.dataset_dir),
            verified_at=verified_at,
            is_valid=is_valid,
            task_count=len(manifest.tasks),
            manifest_hash_valid=manifest_hash_valid,
            tasks_verified=tasks_verified,
            tasks_corrupted=tasks_corrupted,
            missing_artifacts=missing_artifacts,
            hash_mismatches=hash_mismatches,
            path_security_violations=path_violations,
            export_consistency_valid=export_consistency_valid,
            errors=errors,
            warnings=warnings,
        )

        if save_report:
            rep_file = self.dataset_dir / "reports" / "verification.json"
            rep_file.parent.mkdir(parents=True, exist_ok=True)
            rep_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")
            logger.info(f"Saved verification report to {rep_file}")

        return report
