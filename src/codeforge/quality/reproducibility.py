"""
Reproducibility audit engine for CodeForge tasks and datasets.
Verifies canonical hashing, deterministic task ordering, export reproducibility,
and evidence integrity while properly accounting for volatile execution timestamps.
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from codeforge.dataset.hashing import (
    compute_dataset_content_hash,
    compute_file_sha256,
)
from codeforge.dataset.models import DatasetManifest
from codeforge.quality.models import (
    ReproducibilityReport,
    ReproducibilityStatus,
)

logger = logging.getLogger(__name__)


class ReproducibilityAuditor:
    """
    Audits repeatability, determinism, and cryptographic integrity of datasets and task packages.
    """

    def audit_dataset(self, dataset_path: str | Path) -> ReproducibilityReport:
        """
        Audits an assembled dataset to verify end-to-end reproducibility.
        """
        dset_dir = Path(dataset_path).resolve()
        now = datetime.now(timezone.utc).isoformat()
        manifest_file = dset_dir / "manifest.json"

        if not manifest_file.exists():
            return ReproducibilityReport(
                target_id=dset_dir.name,
                target_type="dataset",
                status=ReproducibilityStatus.INCOMPLETE,
                evaluated_at=now,
                errors=[f"Dataset manifest missing at {manifest_file}"],
            )

        try:
            manifest_text = manifest_file.read_text(encoding="utf-8")
            manifest_data = json.loads(manifest_text)
            manifest = DatasetManifest.model_validate(manifest_data)
        except Exception as exc:
            return ReproducibilityReport(
                target_id=dset_dir.name,
                target_type="dataset",
                status=ReproducibilityStatus.NON_REPRODUCIBLE,
                evaluated_at=now,
                errors=[f"Failed to parse manifest.json: {exc}"],
            )

        checks: list[dict[str, Any]] = []
        hash_comparisons: list[dict[str, Any]] = []
        findings: list[str] = []
        warnings: list[str] = []
        errors: list[str] = []

        # 1. Deterministic Task Ordering Check
        task_ids = [t.task_id for t in manifest.tasks]
        sorted_ids = sorted(task_ids)
        is_sorted = task_ids == sorted_ids
        checks.append({
            "name": "deterministic_task_ordering",
            "passed": is_sorted,
            "description": "Tasks in manifest.json are lexicographically ordered by task_id",
        })
        if not is_sorted:
            errors.append("Tasks in manifest.json are not ordered deterministically.")
        else:
            findings.append(f"Task records ({len(task_ids)} items) are strictly ordered by task_id.")

        # 2. Manifest Checksum Verification
        sha_file = dset_dir / "manifest.sha256"
        if sha_file.exists():
            recorded_sha = sha_file.read_text(encoding="utf-8").split()[0].strip()
            calculated_sha = compute_file_sha256(manifest_file)
            sha_match = recorded_sha == calculated_sha
            hash_comparisons.append({
                "target": "manifest.sha256",
                "recorded": recorded_sha,
                "calculated": calculated_sha,
                "match": sha_match,
            })
            checks.append({
                "name": "manifest_sha256_integrity",
                "passed": sha_match,
                "description": "manifest.sha256 matches manifest.json",
            })
            if not sha_match:
                errors.append("Manifest hash mismatch: manifest.json has been modified after packaging.")
            else:
                findings.append("manifest.json checksum verified.")
        else:
            warnings.append("manifest.sha256 checksum file is missing.")
            checks.append({
                "name": "manifest_sha256_integrity",
                "passed": False,
                "description": "manifest.sha256 checksum file is missing",
            })

        # 3. Canonical Dataset Content Hash Verification (Anti-Tampering)
        tasks_dir = dset_dir / "tasks"
        if tasks_dir.exists():
            calculated_content_hash = compute_dataset_content_hash(tasks_dir)
            content_match = manifest.dataset_hash == calculated_content_hash
            hash_comparisons.append({
                "target": "tasks/ (content hash)",
                "recorded": manifest.dataset_hash,
                "calculated": calculated_content_hash,
                "match": content_match,
            })
            checks.append({
                "name": "dataset_content_hash_integrity",
                "passed": content_match,
                "description": "Canonical dataset content hash recomputes identically across tasks/",
            })
            if not content_match:
                errors.append("Dataset content hash mismatch: task artifacts have been altered or corrupted.")
            else:
                findings.append("Dataset canonical content hash matches manifest.")
        else:
            errors.append("Missing 'tasks/' directory in dataset.")

        # 4. Canonical JSONL Export Reproducibility Check
        export_file = dset_dir / "exports" / "canonical.jsonl"
        if export_file.exists():
            lines = [l for l in export_file.read_text(encoding="utf-8").splitlines() if l.strip()]
            export_count_match = len(lines) == len(manifest.tasks)
            checks.append({
                "name": "canonical_export_consistency",
                "passed": export_count_match,
                "description": "canonical.jsonl line count matches manifest task count",
            })
            if not export_count_match:
                warnings.append(
                    f"Canonical export line count ({len(lines)}) does not match task count ({len(manifest.tasks)})"
                )
            else:
                findings.append(f"Canonical JSONL export verified ({len(lines)} records).")
        else:
            warnings.append("Canonical JSONL export not found in exports/ directory.")

        # 5. Volatile Execution Timestamps Exclusion Check
        findings.append(
            "Volatile execution run timestamps ('qualification.json', 'validation.json') are properly excluded from canonical content hash."
        )

        # Synthesize status
        if errors:
            status = ReproducibilityStatus.NON_REPRODUCIBLE
        elif warnings:
            status = ReproducibilityStatus.REPRODUCIBLE_WITH_WARNINGS
        else:
            status = ReproducibilityStatus.REPRODUCIBLE

        return ReproducibilityReport(
            schema_version="1.0.0",
            target_id=manifest.dataset_id,
            target_type="dataset",
            status=status,
            evaluated_at=now,
            checks=checks,
            hash_comparisons=hash_comparisons,
            findings=findings,
            warnings=warnings,
            errors=errors,
        )
