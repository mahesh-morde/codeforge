"""
Batch qualification processor for CodeForge benchmark task packages.
Discovers packages safely, executes deterministic qualification, contains per-task errors,
and generates structured batch summary reports.
"""

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codeforge.qualification.engine import QualificationEngine
from codeforge.qualification.models import (
    BatchQualificationReport,
    BenchmarkQualification,
    QualificationPolicy,
    QualificationStatus,
)

logger = logging.getLogger(__name__)


def discover_task_packages(base_dir: str | Path) -> list[Path]:
    """
    Safely discovers task package directories within a base directory.
    Rejects symlink escapes and validates presence of package manifest.
    Returns deterministically sorted list of package paths.
    """
    base = Path(base_dir).resolve()
    if not base.exists() or not base.is_dir():
        return []

    discovered: list[Path] = []

    # If base itself is a task package
    if (base / "package.json").exists() or (base / "task-package.json").exists():
        return [base]

    for item in sorted(base.iterdir()):
        # Avoid symlink traversal
        if item.is_symlink():
            continue
        if item.is_dir():
            # Check for package manifest
            if (item / "package.json").exists() or (item / "task-package.json").exists():
                discovered.append(item)

    return sorted(discovered, key=lambda p: p.name)


def run_batch_qualification(
    input_dir: str | Path,
    output_dir: str | Path | None = None,
    policy: QualificationPolicy | None = None,
    max_packages: int | None = None,
    status_filter: list[QualificationStatus] | None = None,
    task_id_filter: str | None = None,
    save_individual_reports: bool = True,
) -> BatchQualificationReport:
    """
    Executes batch qualification across discovered task packages.
    """
    start_time = time.time()
    batch_id = f"batch-qual-{uuid.uuid4().hex[:8]}"
    evaluated_at = datetime.now(timezone.utc).isoformat()
    engine = QualificationEngine(policy=policy or QualificationPolicy())

    input_path = Path(input_dir).resolve()
    package_dirs = discover_task_packages(input_path)

    if task_id_filter:
        package_dirs = [p for p in package_dirs if task_id_filter in p.name]

    if max_packages and max_packages > 0:
        package_dirs = package_dirs[:max_packages]

    out_path = Path(output_dir).resolve() if output_dir else None
    if out_path:
        out_path.mkdir(parents=True, exist_ok=True)

    task_summaries: list[dict[str, Any]] = []
    failure_details: list[dict[str, str]] = []
    qualified_cnt = 0
    provisional_cnt = 0
    rejected_cnt = 0
    blocked_cnt = 0
    not_run_cnt = 0
    processing_failures = 0

    for pkg_dir in package_dirs:
        try:
            decision: BenchmarkQualification = engine.qualify(pkg_dir)

            if status_filter and decision.status not in status_filter:
                continue

            if decision.status == QualificationStatus.QUALIFIED:
                qualified_cnt += 1
            elif decision.status == QualificationStatus.PROVISIONAL:
                provisional_cnt += 1
            elif decision.status == QualificationStatus.REJECTED:
                rejected_cnt += 1
            elif decision.status == QualificationStatus.BLOCKED:
                blocked_cnt += 1
            else:
                not_run_cnt += 1

            summary_item = {
                "task_id": decision.task_id,
                "package_path": str(pkg_dir),
                "status": decision.status.value,
                "failure_reasons": decision.failure_reasons,
                "provisional_reasons": decision.provisional_reasons,
                "evaluated_at": decision.evaluated_at,
            }
            task_summaries.append(summary_item)

            if out_path and save_individual_reports:
                report_file = out_path / f"{decision.task_id}.qualification.json"
                report_file.write_text(decision.model_dump_json(indent=2), encoding="utf-8")

        except Exception as exc:
            processing_failures += 1
            logger.exception(f"Unhandled error qualifying package at {pkg_dir}")
            failure_details.append({
                "package_path": str(pkg_dir),
                "error": str(exc),
            })

    duration_sec = round(time.time() - start_time, 2)

    report = BatchQualificationReport(
        batch_id=batch_id,
        input_directory=str(input_path),
        evaluated_at=evaluated_at,
        policy_version=engine.policy.policy_version,
        total_discovered=len(package_dirs),
        qualified_count=qualified_cnt,
        provisional_count=provisional_cnt,
        rejected_count=rejected_cnt,
        blocked_count=blocked_cnt,
        not_run_count=not_run_cnt,
        processing_failures=processing_failures,
        duration_seconds=duration_sec,
        task_summaries=task_summaries,
        failure_details=failure_details,
    )

    if out_path:
        summary_file = out_path / "batch-summary.json"
        summary_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        logger.info(f"Saved batch qualification summary to {summary_file}")

    return report
