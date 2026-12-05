"""
Automated multi-task feature factory for CodeForge.

Produces N (default: 5) substantively distinct feature-development coding
tasks from a single clean Git commit, enforces Harbor v0.25.x exports,
validates them differentially, and generates a batch variation summary.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import subprocess
from typing import Any

from pydantic import BaseModel, Field

from codeforge.analysis import analyze_repository
from codeforge.analysis.models import CandidateOpportunity
from codeforge.generation.errors import TaskQualityError
from codeforge.generation.pipeline import run_generation_pipeline
from codeforge.generation.providers.base import LLMProvider
from codeforge.repository import git_revision
from codeforge.validation import validate_package

logger = logging.getLogger(__name__)


_FEATURE_PREFERRED_CATEGORIES = [
    "feature_extension",
    "extension_point",
    "boundary_condition",
    "error_handling_gap",
    "complexity_hotspot",
    "large_function",
    "untested_module",
    "test_edge_case_gap",
    "todo_fixme",
    "refactoring",
]


class FactoryTaskResult(BaseModel):
    candidate_id: str
    category: str
    task_id: str
    task_title: str
    difficulty: str
    target_files: list[str]
    codeforge_dir: str
    harbor_dir: str | None = None
    harbor_valid: bool = False
    validation_passed: bool | None = None


class FeatureFactorySummary(BaseModel):
    repository_name: str
    repository_url: str | None = None
    base_commit: str
    requested_count: int
    generated_count: int
    distinct_categories: list[str] = Field(default_factory=list)
    distinct_target_files: list[str] = Field(default_factory=list)
    tasks: list[FactoryTaskResult] = Field(default_factory=list)
    failures: list[dict[str, str]] = Field(default_factory=list)


def _is_git_clean(repo_root: Path) -> bool:
    if not (repo_root / ".git").exists():
        return False
    proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        return False
    dirty_lines = [
        line for line in proc.stdout.splitlines() if line.strip() and not line.strip().endswith(".codeforge")
    ]
    return len(dirty_lines) == 0


def select_diverse_candidates(
    opportunities: list[CandidateOpportunity],
    count: int = 5,
) -> list[CandidateOpportunity]:
    """
    Selects `count` substantively diverse candidates across distinct target files
    and opportunity categories rather than emitting repetitive variants of one file.
    """
    if count <= 0 or not opportunities:
        return []

    by_cat: dict[str, list[CandidateOpportunity]] = {}
    for opp in sorted(opportunities, key=lambda o: (-o.score, o.candidate_id)):
        by_cat.setdefault(opp.category.value, []).append(opp)

    ordered_cats = [c for c in _FEATURE_PREFERRED_CATEGORIES if c in by_cat]
    for c in sorted(by_cat):
        if c not in ordered_cats:
            ordered_cats.append(c)

    selected: list[CandidateOpportunity] = []
    seen_ids: set[str] = set()
    used_files: set[str] = set()

    # Pass 1: maximize diversity across BOTH category and primary target file
    idx_map = {c: 0 for c in ordered_cats}
    while len(selected) < count:
        progressed = False
        for cat in ordered_cats:
            if len(selected) >= count:
                break
            pool = by_cat[cat]
            while idx_map[cat] < len(pool):
                cand = pool[idx_map[cat]]
                idx_map[cat] += 1
                primary = cand.target_files[0] if cand.target_files else ""
                if cand.candidate_id in seen_ids:
                    continue
                if primary and primary in used_files:
                    continue
                selected.append(cand)
                seen_ids.add(cand.candidate_id)
                if primary:
                    used_files.add(primary)
                progressed = True
                break
        if not progressed:
            break

    # Pass 2: fill remaining slots by unique category/candidate if files repeat
    if len(selected) < count:
        for opp in sorted(opportunities, key=lambda o: (-o.score, o.candidate_id)):
            if len(selected) >= count:
                break
            if opp.candidate_id not in seen_ids:
                selected.append(opp)
                seen_ids.add(opp.candidate_id)

    return selected


def run_feature_factory(
    repo_path: str | Path,
    output_dir: str | Path,
    *,
    count: int = 5,
    provider_name: str = "mock",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    provider: LLMProvider | None = None,
    repository_url: str | None = None,
    export_harbor: bool = True,
    harbor_dir: str | Path | None = None,
    validate: bool = False,
    allow_local_exec: bool = False,
    allow_dirty: bool = False,
    feature_only: bool = True,
    harbor_org: str = "codeforge",
) -> FeatureFactorySummary:
    """
    Runs end-to-end multi-task varied feature generation on a repository and
    exports standardized CodeForge + Harbor v0.25.x task directories.
    """
    repo_root = Path(repo_path).resolve()
    if not repo_root.is_dir():
        raise ValueError(f"Repository path does not exist: {repo_root}")

    if not allow_dirty and (repo_root / ".git").exists() and not _is_git_clean(repo_root):
        raise ValueError(
            "Repository has uncommitted modifications. Every task must start from a clean Git commit."
        )

    base_commit = git_revision(repo_root)
    manifest, opp_report = analyze_repository(repo_root)
    candidates = select_diverse_candidates(opp_report.opportunities, count=count)

    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    harbor_root = Path(harbor_dir).resolve() if harbor_dir else (out_root / "harbor")
    if export_harbor:
        harbor_root.mkdir(parents=True, exist_ok=True)

    results: list[FactoryTaskResult] = []
    failures: list[dict[str, str]] = []

    for idx, cand in enumerate(candidates, start=1):
        slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", cand.candidate_id.lower()).strip("-")
        task_out = out_root / f"task-{idx:02d}-{slug}"
        try:
            gen_pkg, written_dir = run_generation_pipeline(
                repo_path=repo_root,
                candidate_id=cand.candidate_id,
                output_dir=task_out,
                provider_name=provider_name,
                model=model,
                api_key=api_key,
                base_url=base_url,
                provider=provider,
            )
            assert written_dir is not None
            if feature_only and getattr(gen_pkg.task_spec, "task_category", "") == "bug_fix":
                raise TaskQualityError(
                    f"Candidate {cand.candidate_id} produced a bug_fix task; only feature-development tasks are permitted."
                )

            val_passed: bool | None = None
            if validate and allow_local_exec:
                report = validate_package(
                    repo_path=repo_root,
                    package_path=written_dir / "package.json",
                    allow_local_exec=True,
                )
                val_passed = report.overall_passed
                (written_dir / "validation.json").write_text(
                    report.model_dump_json(indent=2), encoding="utf-8"
                )

            harbor_out_str: str | None = None
            harbor_valid = False
            if export_harbor:
                from codeforge.harbor.exporter import HarborExportConfig, export_package_to_harbor
                from codeforge.harbor.validator import validate_harbor_task_dir

                h_slug = re.sub(
                    r"[^a-zA-Z0-9._-]+",
                    "-",
                    f"{repo_root.name}-{gen_pkg.task_spec.task_slug or cand.candidate_id}".lower(),
                ).strip(".-")
                h_dest = harbor_root / h_slug
                export_package_to_harbor(
                    gen_pkg,
                    written_dir,
                    h_dest,
                    config=HarborExportConfig(
                        org=harbor_org,
                        repository_url=repository_url,
                        repository_slug=repo_root.name,
                        base_commit=base_commit,
                    ),
                )
                h_summary = validate_harbor_task_dir(h_dest)
                harbor_valid = h_summary.is_valid_structure
                harbor_out_str = str(h_dest)

            results.append(
                FactoryTaskResult(
                    candidate_id=cand.candidate_id,
                    category=cand.category.value,
                    task_id=gen_pkg.task_id,
                    task_title=gen_pkg.task_spec.task_title,
                    difficulty=gen_pkg.task_spec.difficulty,
                    target_files=list(gen_pkg.task_spec.target_files),
                    codeforge_dir=str(written_dir),
                    harbor_dir=harbor_out_str,
                    harbor_valid=harbor_valid,
                    validation_passed=val_passed,
                )
            )
        except Exception as exc:
            logger.warning(f"Factory failed for candidate {cand.candidate_id}: {exc}")
            failures.append({"candidate_id": cand.candidate_id, "error": str(exc)})

    distinct_cats = sorted({r.category for r in results})
    distinct_files = sorted({f for r in results for f in r.target_files})

    summary = FeatureFactorySummary(
        repository_name=manifest.repository_name,
        repository_url=repository_url,
        base_commit=base_commit,
        requested_count=count,
        generated_count=len(results),
        distinct_categories=distinct_cats,
        distinct_target_files=distinct_files,
        tasks=results,
        failures=failures,
    )
    (out_root / "factory-summary.json").write_text(
        summary.model_dump_json(indent=2), encoding="utf-8"
    )
    (out_root / "factory-report.md").write_text(
        _render_factory_markdown(summary), encoding="utf-8"
    )
    return summary


def _render_factory_markdown(summary: FeatureFactorySummary) -> str:
    lines = [
        f"# CodeForge Feature Factory Report — {summary.repository_name}",
        "",
        f"- **Base Commit:** `{summary.base_commit}`",
        f"- **Generated Tasks:** `{summary.generated_count}/{summary.requested_count}`",
        f"- **Distinct Categories:** `{', '.join(summary.distinct_categories) or 'None'}`",
        f"- **Distinct Target Modules:** `{len(summary.distinct_target_files)}`",
        "",
        "| # | Task ID | Category | Difficulty | Target Files | Harbor Format |",
        "| :-: | :--- | :--- | :--- | :--- | :---: |",
    ]
    for idx, t in enumerate(summary.tasks, start=1):
        files_s = ", ".join(t.target_files)
        h_s = "VALID" if t.harbor_valid else ("EXPORTED" if t.harbor_dir else "SKIPPED")
        lines.append(
            f"| {idx} | `{t.task_id}` | `{t.category}` | `{t.difficulty}` | `{files_s}` | {h_s} |"
        )
    if summary.failures:
        lines.extend(["", "## Failures", ""])
        for f in summary.failures:
            lines.append(f"- `{f['candidate_id']}`: {f['error']}")
    lines.append("")
    return "\n".join(lines)
