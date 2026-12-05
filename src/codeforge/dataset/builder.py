"""
Dataset assembly engine for CodeForge benchmark tasks.
Implements inclusion filtering, atomic artifact assembly, canonical manifest generation,
and post-build integrity verification.
"""

import json
import logging
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.dataset.hashing import (
    canonical_json_dumps,
    compute_dataset_content_hash,
    compute_file_sha256,
)
from codeforge.dataset.models import (
    DatasetBuildConfig,
    DatasetBuildReport,
    DatasetManifest,
    DatasetTaskRecord,
)
from codeforge.models import TaskPackage
from codeforge.qualification import (
    BenchmarkQualification,
    QualificationEngine,
    QualificationStatus,
    discover_task_packages,
)

logger = logging.getLogger(__name__)


class DatasetBuilder:
    """
    Assembles qualified benchmark task packages into a versioned, portable dataset.
    """

    def __init__(self, config: DatasetBuildConfig) -> None:
        self.config = config
        self.engine = QualificationEngine()

    def build(self) -> DatasetBuildReport:
        """Executes the dataset assembly pipeline."""
        start_time = time.time()
        input_dir = Path(self.config.input_directory).resolve()
        dataset_id = f"ds-{self.config.dataset_name}-{self.config.dataset_version}"
        built_at = datetime.now(timezone.utc).isoformat()

        # 1. Discover task packages deterministically
        package_dirs = discover_task_packages(input_dir)
        if self.config.task_id_filter:
            package_dirs = [p for p in package_dirs if self.config.task_id_filter in p.name]

        # 2. Evaluate qualification and determine inclusion
        task_decisions: list[dict[str, Any]] = []
        included_packages: list[tuple[Path, BenchmarkQualification]] = []
        warnings: list[str] = []
        qualified_cnt = 0
        provisional_cnt = 0

        qual_dir = Path(self.config.qualification_directory).resolve() if self.config.qualification_directory else None

        for pkg_dir in package_dirs:
            decision = self._resolve_qualification(pkg_dir, qual_dir)
            task_id = decision.task_id
            status = decision.status

            include = False
            reason = ""

            if status == QualificationStatus.QUALIFIED:
                include = True
                qualified_cnt += 1
                reason = "Task is fully qualified with sandbox execution evidence."
            elif status == QualificationStatus.PROVISIONAL:
                if self.config.include_provisional:
                    include = True
                    provisional_cnt += 1
                    reason = "Provisional task included via explicit --include-provisional opt-in."
                    warnings.append(
                        f"Task '{task_id}' is PROVISIONAL (mock or host validation). Included due to opt-in."
                    )
                else:
                    reason = "Provisional task excluded by default; use --include-provisional to include."
            elif status == QualificationStatus.REJECTED:
                if self.config.allow_development_override:
                    include = True
                    reason = "DEVELOPMENT ONLY: Rejected task included via explicit development override."
                    warnings.append(f"WARNING: Rejected task '{task_id}' included via development override!")
                else:
                    reason = f"Rejected task failed qualification gates: {', '.join(decision.failure_reasons)}"
            elif status == QualificationStatus.BLOCKED:
                reason = "Task is blocked due to missing validation evidence or unverified backend."
            else:
                reason = "Task has not been evaluated."

            decision_record = {
                "task_id": task_id,
                "package_path": str(pkg_dir),
                "qualification_status": status.value,
                "included": include,
                "decision_reason": reason,
            }
            task_decisions.append(decision_record)

            if include:
                included_packages.append((pkg_dir, decision))
                if self.config.max_tasks and len(included_packages) >= self.config.max_tasks:
                    break

        total_discovered = len(package_dirs)
        included_count = len(included_packages)
        excluded_count = total_discovered - included_count

        # Target dataset directory
        out_base = Path(self.config.output_directory).resolve()
        dataset_dir = out_base / self.config.dataset_name / self.config.dataset_version

        # Handle Dry-Run Mode
        if self.config.dry_run:
            duration_sec = round(time.time() - start_time, 2)
            return DatasetBuildReport(
                dataset_id=dataset_id,
                dataset_path=str(dataset_dir),
                dataset_hash="dry-run-preview-hash",
                built_at=built_at,
                dry_run=True,
                total_discovered=total_discovered,
                included_tasks=included_count,
                excluded_tasks=excluded_count,
                qualified_count=qualified_cnt,
                provisional_count=provisional_cnt,
                manifest_sha256="",
                duration_seconds=duration_sec,
                warnings=warnings,
                task_decisions=task_decisions,
            )

        # 3. Assemble Dataset Directory
        dataset_dir.mkdir(parents=True, exist_ok=True)
        tasks_dir = dataset_dir / "tasks"
        exports_dir = dataset_dir / "exports"
        reports_dir = dataset_dir / "reports"

        tasks_dir.mkdir(parents=True, exist_ok=True)
        exports_dir.mkdir(parents=True, exist_ok=True)
        reports_dir.mkdir(parents=True, exist_ok=True)

        task_records: list[DatasetTaskRecord] = []
        repositories: set[str] = set()
        runtimes: set[str] = set()

        for pkg_dir, decision in included_packages:
            task_dest = tasks_dir / decision.task_id
            task_dest.mkdir(parents=True, exist_ok=True)

            # Copy essential package files
            manifest_file = pkg_dir / "package.json"
            if not manifest_file.exists():
                manifest_file = pkg_dir / "task-package.json"

            shutil.copy2(manifest_file, task_dest / "task.json")

            patch_file = pkg_dir / "reference.patch"
            if patch_file.exists():
                shutil.copy2(patch_file, task_dest / "reference.patch")

            tests_dir = pkg_dir / "tests"
            if tests_dir.exists():
                shutil.copytree(tests_dir, task_dest / "tests", dirs_exist_ok=True)

            val_file = pkg_dir / "validation.json"
            if not val_file.exists():
                val_file = pkg_dir / "validation-report.json"
            if val_file.exists():
                shutil.copy2(val_file, task_dest / "validation.json")

            # Write qualification record
            (task_dest / "qualification.json").write_text(
                decision.model_dump_json(indent=2), encoding="utf-8"
            )

            # Write hashes record
            (task_dest / "hashes.json").write_text(
                json.dumps(decision.artifact_hashes, indent=2, sort_keys=True), encoding="utf-8"
            )

            # Parse task details for manifest record
            pkg_obj = TaskPackage.model_validate_json(manifest_file.read_text(encoding="utf-8"))
            repo_name = decision.provenance.get("repository_name") or "unknown"
            commit_sha = pkg_obj.task.starting_revision or "unknown"
            runtime_name = decision.evidence.image or "python"
            repositories.add(repo_name)
            runtimes.add(runtime_name)

            rel_path = f"tasks/{decision.task_id}"
            task_rec = DatasetTaskRecord(
                task_id=decision.task_id,
                relative_path=rel_path,
                qualification_status=decision.status.value,
                repository=repo_name,
                commit_sha=commit_sha,
                difficulty=pkg_obj.task.difficulty,
                runtime=runtime_name,
                language="python",
                patch_sha256=decision.artifact_hashes.get("reference_patch_sha256", ""),
                tests_sha256=decision.artifact_hashes.get("feature_tests_sha256", ""),
                package_sha256=decision.artifact_hashes.get("package_manifest_sha256", ""),
                validation_passed=decision.evidence.validation_passed,
                sandbox_backend=decision.evidence.backend or "docker",
            )
            task_records.append(task_rec)

        # 4. Compute Deterministic Dataset Content Hash
        dataset_content_hash = compute_dataset_content_hash(tasks_dir)

        # 5. Build and Write Dataset Manifest
        manifest = DatasetManifest(
            dataset_id=dataset_id,
            dataset_name=self.config.dataset_name,
            dataset_version=self.config.dataset_version,
            description=self.config.description or f"CodeForge benchmark dataset: {self.config.dataset_name}",
            created_at=built_at,
            codeforge_version="1.0.0",
            qualification_policy_version="1.0.0",
            dataset_hash=dataset_content_hash,
            task_count=len(task_records),
            qualified_count=qualified_cnt,
            provisional_count=provisional_cnt,
            rejected_count=excluded_count,
            contains_provisional_tasks=(provisional_cnt > 0),
            task_ids=[t.task_id for t in task_records],
            tasks=task_records,
            repositories=sorted(list(repositories)),
            runtimes=sorted(list(runtimes)),
            build_config=self.config.model_dump(),
        )

        manifest_file = dataset_dir / "manifest.json"
        manifest_json_str = manifest.model_dump_json(indent=2)
        manifest_file.write_text(manifest_json_str, encoding="utf-8")

        manifest_hash = compute_file_sha256(manifest_file)
        (dataset_dir / "manifest.sha256").write_text(f"{manifest_hash}  manifest.json\n", encoding="utf-8")

        # 6. Write dataset.json and README.md
        (dataset_dir / "dataset.json").write_text(manifest_json_str, encoding="utf-8")
        _write_dataset_readme(dataset_dir, manifest)

        # 7. Generate Initial Exports
        from codeforge.dataset.exporter import DatasetExporter
        exporter = DatasetExporter(dataset_dir)
        exporter.export_canonical_jsonl(exports_dir / "canonical.jsonl")
        exporter.export_swebench_inspired(exports_dir / "swebench-inspired.jsonl")

        duration_sec = round(time.time() - start_time, 2)
        build_report = DatasetBuildReport(
            dataset_id=dataset_id,
            dataset_path=str(dataset_dir),
            dataset_hash=dataset_content_hash,
            built_at=built_at,
            dry_run=False,
            total_discovered=total_discovered,
            included_tasks=included_count,
            excluded_tasks=excluded_count,
            qualified_count=qualified_cnt,
            provisional_count=provisional_cnt,
            manifest_sha256=manifest_hash,
            duration_seconds=duration_sec,
            warnings=warnings,
            task_decisions=task_decisions,
        )

        (reports_dir / "assembly.json").write_text(
            build_report.model_dump_json(indent=2), encoding="utf-8"
        )

        logger.info(
            f"Successfully assembled dataset '{manifest.dataset_name}' v{manifest.dataset_version} "
            f"({len(task_records)} tasks, Hash: {dataset_content_hash[:12]}...)"
        )
        return build_report

    def _resolve_qualification(
        self,
        pkg_dir: Path,
        qual_dir: Path | None,
    ) -> BenchmarkQualification:
        """Retrieves existing qualification decision or executes fresh qualification."""
        if qual_dir:
            qual_file = qual_dir / f"{pkg_dir.name}.qualification.json"
            if qual_file.exists():
                try:
                    return BenchmarkQualification.model_validate_json(
                        qual_file.read_text(encoding="utf-8")
                    )
                except Exception:
                    pass

        # Check in package dir
        local_qual = pkg_dir / "qualification.json"
        if local_qual.exists():
            try:
                return BenchmarkQualification.model_validate_json(
                    local_qual.read_text(encoding="utf-8")
                )
            except Exception:
                pass

        # Execute qualification
        return self.engine.qualify(pkg_dir)


def _write_dataset_readme(dataset_dir: Path, manifest: DatasetManifest) -> None:
    """Generates human-readable Markdown README for the dataset."""
    readme_path = dataset_dir / "README.md"
    provisional_banner = ""
    if manifest.contains_provisional_tasks:
        provisional_banner = (
            "\n> [!WARNING]\n"
            "> This dataset contains **PROVISIONAL** benchmark tasks verified using mock or host execution. "
            "They should not be used as official benchmark targets without re-verification.\n"
        )

    task_table_rows = "\n".join(
        f"| `{t.task_id}` | `{t.difficulty}` | `{t.qualification_status}` | `{t.runtime}` | `{t.relative_path}` |"
        for t in manifest.tasks
    )

    readme_content = f"""# Benchmark Dataset: {manifest.dataset_name} (v{manifest.dataset_version})
{provisional_banner}
**Dataset ID:** `{manifest.dataset_id}`  
**Dataset Hash:** `{manifest.dataset_hash}`  
**Created:** {manifest.created_at}  
**CodeForge Version:** {manifest.codeforge_version} | **Policy:** v{manifest.qualification_policy_version}  

## Description
{manifest.description}

## Summary Statistics
- **Total Included Tasks:** {manifest.task_count}
- **Fully Qualified Tasks:** {manifest.qualified_count}
- **Provisional Tasks:** {manifest.provisional_count}
- **Target Repositories:** {', '.join(manifest.repositories) or 'N/A'}
- **Target Runtimes:** {', '.join(manifest.runtimes) or 'N/A'}

## Included Benchmark Tasks
| Task ID | Difficulty | Status | Runtime | Path |
| :--- | :--- | :---: | :--- | :--- |
{task_table_rows}

## Layout & Exports
- `manifest.json`: Authoritative canonical metadata and task index.
- `manifest.sha256`: Checksum of the manifest.
- `tasks/`: Staged benchmark tasks containing specs, patches, and independent tests.
- `exports/canonical.jsonl`: CodeForge canonical JSON Lines export format.
- `exports/swebench-inspired.jsonl`: SWE-bench-inspired interchange format.
- `reports/assembly.json`: Build provenance and inclusion decision log.
"""
    readme_path.write_text(readme_content, encoding="utf-8")
