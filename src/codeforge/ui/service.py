"""
Backend discovery and pipeline execution services for CodeForge Web UI.
Provides safe workspace artifact scanning and subprocess-based pipeline action execution.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from codeforge.dataset.verifier import DatasetVerifier
from codeforge.evaluation.agent_registry import default_registry
from codeforge.evaluation.reproducibility import EvaluationVerifier
from codeforge.quality.task_assessment import TaskQualityAssessor


class JobRecord(BaseModel):
    """Represents a background CLI action job triggered from the UI."""
    job_id: str
    action: str
    status: str  # queued, running, succeeded, failed
    command: list[str]
    display_command: str | None = None
    cwd: str | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float | None = None
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


class WorkspaceDiscoveryService:
    """
    Discovers repositories, analyses, generated task packages, datasets,
    and evaluation runs inside a CodeForge workspace root.
    """

    DELETABLE_ROOTS = (
        "repos",
        "output",
        "datasets",
        "evaluations",
        "examples/phase-7-demo/demo_workspace",
        "examples/phase-7-demo/sample_repo",
    )

    def __init__(self, workspace_root: Path):
        self.workspace_root = Path(workspace_root).resolve()

    def _is_deletable_rel(self, rel_path: str) -> bool:
        cleaned = (rel_path or "").strip().strip("/")
        if not cleaned or cleaned in (".", ".."):
            return False
        return any(
            cleaned == root or cleaned.startswith(root + "/")
            for root in self.DELETABLE_ROOTS
        )

    def delete_artifact(self, raw_path: str) -> dict[str, Any]:
        """Safely deletes a generated analysis, task, dataset, evaluation, or cloned repo inside runtime roots."""
        target = self.resolve_safe_path(raw_path, must_exist=True)
        rel = self._rel(target)
        if target == self.workspace_root or not self._is_deletable_rel(rel):
            raise PermissionError(
                f"Protected path cannot be deleted: '{rel}'. Only cloned repos and generated outputs/reports can be removed."
            )
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return {"deleted": rel}

    def reset_workspace(self) -> dict[str, Any]:
        """Deletes all cloned repositories and generated analyses, tasks, datasets, evaluations, and demo outputs."""
        deleted_roots: list[str] = []
        for rel_root in self.DELETABLE_ROOTS:
            target = (self.workspace_root / rel_root).resolve()
            try:
                target.relative_to(self.workspace_root)
            except ValueError:
                continue
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
                deleted_roots.append(rel_root)
        return {"deleted_roots": deleted_roots}

    def resolve_safe_path(self, raw_path: str | Path, must_exist: bool = False) -> Path:
        """
        Resolves a relative or workspace-contained path and rejects traversal escapes.
        """
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = self.workspace_root / candidate
        resolved = candidate.resolve()

        try:
            resolved.relative_to(self.workspace_root)
        except ValueError as exc:
            raise ValueError(
                f"Access denied: path '{raw_path}' resolves outside workspace '{self.workspace_root}'."
            ) from exc

        if must_exist and not resolved.exists():
            raise FileNotFoundError(f"Path not found: {raw_path}")

        return resolved

    def _rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.workspace_root).as_posix()
        except ValueError:
            return str(path)

    def _read_json_safe(self, path: Path) -> dict[str, Any] | None:
        if not path.exists() or not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def get_environment_status(self) -> dict[str, Any]:
        """Returns registered agents and execution environment info."""
        agents = [a.model_dump(mode="json") for a in default_registry.list_agents()]

        return {
            "workspace_root": str(self.workspace_root),
            "agents": agents,
            "execution_mode": "local_worktree",
            "cohere_configured": bool(
                os.environ.get("COHERE_API_KEY") or os.environ.get("CODEFORGE_LLM_API_KEY")
            ),
            "openai_compatible_configured": bool(os.environ.get("CODEFORGE_LLM_API_KEY")),
        }

    def list_repositories(self) -> list[dict[str, Any]]:
        """Finds candidate Git repositories inside the workspace."""
        repos: list[dict[str, Any]] = []
        seen: set[Path] = set()

        search_candidates = [self.workspace_root]
        demo_sample = self.workspace_root / "examples" / "phase-7-demo" / "sample_repo"
        if demo_sample.exists():
            search_candidates.append(demo_sample)

        for root_cand in search_candidates:
            if (root_cand / ".git").exists() and root_cand.resolve() not in seen:
                seen.add(root_cand.resolve())
                rel = self._rel(root_cand) or "."
                repos.append({
                    "name": root_cand.name,
                    "path": rel,
                    "is_sample_repo": root_cand == demo_sample,
                    "is_workspace_self": root_cand.resolve() == self.workspace_root,
                    "deletable": self._is_deletable_rel(rel),
                })

        # Also check immediate subdirectories and repos/ for cloned or extra repos
        extra_dirs = []
        if self.workspace_root.exists():
            extra_dirs.extend(sorted(self.workspace_root.iterdir()))
        repos_root = self.workspace_root / "repos"
        if repos_root.exists() and repos_root.is_dir():
            extra_dirs.extend(sorted(repos_root.iterdir()))

        for child in extra_dirs:
            if child.is_dir() and not child.name.startswith(".") and (child / ".git").exists():
                resolved_child = child.resolve()
                if resolved_child not in seen:
                    seen.add(resolved_child)
                    remote_url = None
                    try:
                        proc = subprocess.run(
                            ["git", "-C", str(resolved_child), "remote", "get-url", "origin"],
                            capture_output=True,
                            text=True,
                            timeout=5,
                            shell=False,
                        )
                        if proc.returncode == 0 and proc.stdout.strip():
                            remote_url = proc.stdout.strip()
                    except Exception:
                        pass
                    rel = self._rel(child)
                    repos.append({
                        "name": child.name,
                        "path": rel,
                        "is_sample_repo": False,
                        "is_workspace_self": False,
                        "deletable": self._is_deletable_rel(rel),
                        "remote_url": remote_url,
                    })

        return repos

    def list_analyses(self) -> list[dict[str, Any]]:
        """Finds repository analysis output directories."""
        analyses: list[dict[str, Any]] = []
        seen: set[Path] = set()

        for manifest_path in sorted(self.workspace_root.rglob("repository-manifest.json")):
            if ".venv" in manifest_path.parts or ".git" in manifest_path.parts:
                continue
            parent = manifest_path.parent.resolve()
            if parent in seen:
                continue
            seen.add(parent)

            manifest_data = self._read_json_safe(manifest_path) or {}
            opps_data = self._read_json_safe(parent / "opportunities.json") or {}
            report_md_path = parent / "analysis-report.md"
            report_md = (
                report_md_path.read_text(encoding="utf-8", errors="replace")
                if report_md_path.exists() and report_md_path.is_file()
                else ""
            )

            lang_stats = manifest_data.get("language_statistics") or {}
            languages = [
                {
                    "language": k,
                    "files": v.get("file_count", 0),
                    "lines": v.get("total_lines", 0),
                    "percentage": v.get("percentage", 0.0),
                }
                for k, v in sorted(
                    lang_stats.items(),
                    key=lambda item: item[1].get("file_count", 0),
                    reverse=True,
                )
            ] or manifest_data.get("languages", [])
            frameworks = [
                f.get("name", str(f)) if isinstance(f, dict) else str(f)
                for f in (manifest_data.get("detected_frameworks") or manifest_data.get("frameworks") or [])
            ]
            test_frameworks = [
                t.get("framework") or t.get("name") or str(t)
                if isinstance(t, dict)
                else str(t)
                for t in (manifest_data.get("detected_test_frameworks") or [])
            ]

            analyses.append({
                "id": self._rel(parent),
                "path": self._rel(parent),
                "repository_name": manifest_data.get("repository_name", "unknown"),
                "commit_sha": manifest_data.get("commit_sha", ""),
                "branch": manifest_data.get("branch", ""),
                "languages": languages,
                "frameworks": frameworks,
                "test_frameworks": test_frameworks,
                "total_files": (
                    manifest_data.get("analyzed_files")
                    or manifest_data.get("total_files")
                    or manifest_data.get("total_files_analyzed", 0)
                ),
                "total_opportunities": opps_data.get("total_opportunities", len(opps_data.get("opportunities", []))),
                "opportunities": opps_data.get("opportunities", []),
                "report_markdown": report_md,
                "manifest": manifest_data,
            })

        return analyses

    def list_tasks(self) -> list[dict[str, Any]]:
        """Discovers generated task packages (outside assembled dataset copies unless standalone)."""
        tasks: list[dict[str, Any]] = []
        seen: set[Path] = set()

        for marker_name in ("package.json", "generation-package.json", "task.json"):
            for marker_path in sorted(self.workspace_root.rglob(marker_name)):
                if any(p in marker_path.parts for p in (".venv", ".git", "node_modules", "__pycache__", "datasets", "dataset")):
                    continue
                task_dir = marker_path.parent.resolve()
                if task_dir in seen:
                    continue
                # Avoid raw source repo package.json files (must look like CodeForge task)
                data = self._read_json_safe(marker_path)
                if not data:
                    continue
                if "task" not in data and "task_spec" not in data and "task_id" not in data:
                    continue

                seen.add(task_dir)
                tasks.append(self._summarize_task(task_dir))

        return tasks

    def _summarize_task(self, task_dir: Path) -> dict[str, Any]:
        pkg_data = (
            self._read_json_safe(task_dir / "package.json")
            or self._read_json_safe(task_dir / "task.json")
            or self._read_json_safe(task_dir / "generation-package.json")
            or {}
        )
        spec_data = self._read_json_safe(task_dir / "task-spec.json") or {}
        task_obj = pkg_data.get("task") or pkg_data.get("task_spec") or pkg_data
        val_data = self._read_json_safe(task_dir / "validation.json")
        qual_data = self._read_json_safe(task_dir / "qualification.json")
        quality_data = (
            self._read_json_safe(task_dir / "quality-report.json")
            or self._read_json_safe(task_dir / "quality.json")
        )
        mutation_data = self._read_json_safe(task_dir / "mutation-report.json")

        # Compute live static quality score quickly if no saved file exists
        if quality_data is None:
            try:
                val_path = task_dir / "validation.json"
                assessment = TaskQualityAssessor().assess(
                    task_dir,
                    validation_report_path=val_path if val_path.exists() else None,
                )
                quality_data = assessment.model_dump(mode="json")
            except Exception:
                quality_data = None

        task_id = task_obj.get("task_id") or pkg_data.get("task_id") or task_dir.name
        title = task_obj.get("title") or spec_data.get("title") or task_id
        difficulty = task_obj.get("difficulty") or spec_data.get("difficulty") or "medium"
        category = spec_data.get("category") or task_obj.get("category") or "feature_development"
        repository_name = task_obj.get("repository_name") or spec_data.get("repository_name") or ""
        provider = (
            (pkg_data.get("generation_metadata") or {}).get("provider")
            or (spec_data.get("generation_metadata") or {}).get("provider")
            or (task_obj.get("generation_metadata") or {}).get("provider")
            or "unknown"
        )
        variation_dimensions = (
            task_obj.get("variation_dimensions")
            or spec_data.get("variation_dimensions")
            or {}
        )

        val_status = None
        if val_data is not None:
            val_status = "pass" if val_data.get("overall_passed") else "fail"

        return {
            "task_id": task_id,
            "path": self._rel(task_dir),
            "title": title,
            "repository_name": repository_name,
            "provider": provider,
            "difficulty": difficulty,
            "category": category,
            "variation_dimensions": variation_dimensions,
            "has_validation": val_data is not None,
            "validation_status": val_status,
            "validation_backend": (val_data or {}).get("backend"),
            "has_qualification": qual_data is not None,
            "qualification_status": (qual_data or {}).get("status"),
            "quality_score": (quality_data or {}).get("overall_score"),
            "quality_band": (quality_data or {}).get("quality_band"),
            "mutation_score": (mutation_data or {}).get("mutation_score"),
        }

    def get_task_detail(self, raw_task_path: str) -> dict[str, Any]:
        """Loads complete task details, patch diff, test files, validation, qualification, and quality reports."""
        task_dir = self.resolve_safe_path(raw_task_path, must_exist=True)
        summary = self._summarize_task(task_dir)

        pkg_data = (
            self._read_json_safe(task_dir / "package.json")
            or self._read_json_safe(task_dir / "task.json")
            or self._read_json_safe(task_dir / "generation-package.json")
            or {}
        )
        spec_data = self._read_json_safe(task_dir / "task-spec.json") or {}
        task_obj = pkg_data.get("task") or pkg_data.get("task_spec") or pkg_data

        patch_text = ""
        for pname in ("reference.patch", "solution.diff"):
            p = task_dir / pname
            if p.exists() and p.is_file():
                patch_text = p.read_text(encoding="utf-8", errors="replace")
                break

        test_files: list[dict[str, str]] = []
        tests_dir = task_dir / "tests"
        if tests_dir.exists() and tests_dir.is_dir():
            for tf in sorted(tests_dir.rglob("*")):
                if tf.is_file() and not tf.name.startswith("."):
                    test_files.append({
                        "name": tf.relative_to(tests_dir).as_posix(),
                        "content": tf.read_text(encoding="utf-8", errors="replace"),
                    })

        val_data = self._read_json_safe(task_dir / "validation.json")
        qual_data = self._read_json_safe(task_dir / "qualification.json")
        quality_data = (
            self._read_json_safe(task_dir / "quality-report.json")
            or self._read_json_safe(task_dir / "quality.json")
        )
        if quality_data is None:
            try:
                val_path = task_dir / "validation.json"
                quality_data = TaskQualityAssessor().assess(
                    task_dir,
                    validation_report_path=val_path if val_path.exists() else None,
                ).model_dump(mode="json")
            except Exception:
                quality_data = None
        mutation_data = self._read_json_safe(task_dir / "mutation-report.json")
        readme_path = task_dir / "README.md"
        readme_md = (
            readme_path.read_text(encoding="utf-8", errors="replace")
            if readme_path.exists() and readme_path.is_file()
            else ""
        )
        artifact_files = [
            f.relative_to(task_dir).as_posix()
            for f in sorted(task_dir.rglob("*"))
            if f.is_file() and not f.name.startswith(".") and "__pycache__" not in f.parts
        ]

        return {
            **summary,
            "task_spec": spec_data or task_obj,
            "package": pkg_data,
            "reference_patch": patch_text,
            "test_files": test_files,
            "validation": val_data,
            "qualification": qual_data,
            "quality": quality_data,
            "mutation": mutation_data,
            "readme_markdown": readme_md,
            "artifact_files": artifact_files,
        }

    def list_datasets(self) -> list[dict[str, Any]]:
        """Discovers assembled benchmark datasets."""
        datasets: list[dict[str, Any]] = []
        seen: set[Path] = set()

        for manifest_path in sorted(self.workspace_root.rglob("manifest.json")):
            if any(p in manifest_path.parts for p in (".venv", ".git", "node_modules")):
                continue
            ds_dir = manifest_path.parent.resolve()
            if ds_dir in seen:
                continue
            data = self._read_json_safe(manifest_path)
            if not data or "dataset_id" not in data:
                continue
            seen.add(ds_dir)

            ds_repos = sorted({
                t.get("repository_name") or t.get("repository")
                for t in (data.get("tasks") or [])
                if t.get("repository_name") or t.get("repository")
            }) or sorted((data.get("repository_distribution") or {}).keys())

            datasets.append({
                "dataset_id": data.get("dataset_id"),
                "name": data.get("dataset_name", ds_dir.parent.name),
                "version": data.get("dataset_version", ds_dir.name),
                "path": self._rel(ds_dir),
                "task_count": data.get("task_count", len(data.get("tasks", []))),
                "qualified_count": data.get("qualified_count", 0),
                "provisional_count": data.get("provisional_count", 0),
                "repositories": ds_repos,
                "content_hash": data.get("dataset_hash", ""),
                "created_at": data.get("created_at", ""),
                "has_sha256": (ds_dir / "manifest.sha256").exists(),
                "manifest": data,
            })

        return datasets

    def verify_dataset(self, raw_dataset_path: str) -> dict[str, Any]:
        """Runs DatasetVerifier read-only verification on a dataset directory."""
        ds_dir = self.resolve_safe_path(raw_dataset_path, must_exist=True)
        report = DatasetVerifier(ds_dir).verify(save_report=False)
        return report.model_dump(mode="json")

    def list_evaluations(self) -> list[dict[str, Any]]:
        """Discovers evaluation runs."""
        runs: list[dict[str, Any]] = []
        seen: set[Path] = set()

        for eval_path in sorted(self.workspace_root.rglob("evaluation.json")):
            if any(p in eval_path.parts for p in (".venv", ".git", "node_modules")):
                continue
            run_dir = eval_path.parent.resolve()
            if run_dir in seen:
                continue
            data = self._read_json_safe(eval_path)
            if not data or "run_id" not in data:
                continue
            seen.add(run_dir)

            metrics = data.get("metrics") or {}
            runs.append({
                "run_id": data.get("run_id"),
                "path": self._rel(run_dir),
                "evaluated_at": data.get("evaluated_at", ""),
                "dataset_id": data.get("dataset_id", ""),
                "dataset_version": data.get("dataset_version", ""),
                "agent_id": data.get("agent_id", ""),
                "is_mock": bool(data.get("is_mock", False)),
                "sandbox_provenance": data.get("sandbox_provenance", "unknown"),
                "pass_at_1": metrics.get("pass_at_1", 0.0),
                "task_success_rate": metrics.get("task_success_rate", 0.0),
                "total_tasks": metrics.get("total_tasks", 0),
                "evaluated_tasks": metrics.get("evaluated_tasks", 0),
                "passed_tasks": metrics.get("passed_tasks", 0),
            })

        runs.sort(key=lambda r: r.get("evaluated_at", ""), reverse=True)
        return runs

    def get_evaluation_detail(self, raw_run_path: str) -> dict[str, Any]:
        """Loads detailed manifest, attempts, patches, and verification status for an evaluation run."""
        run_dir = self.resolve_safe_path(raw_run_path, must_exist=True)
        eval_data = self._read_json_safe(run_dir / "evaluation.json")
        if not eval_data:
            raise FileNotFoundError(f"evaluation.json not found in {raw_run_path}")

        verification = None
        try:
            ver_res = EvaluationVerifier().verify(run_dir)
            verification = {
                "is_valid": ver_res.is_valid,
                "manifest_sha256_match": ver_res.manifest_sha256_match,
                "checked_files": ver_res.checked_files,
                "corrupted_files": ver_res.corrupted_files,
                "missing_files": ver_res.missing_files,
                "unexpected_files": ver_res.unexpected_files,
                "errors": ver_res.errors,
            }
        except Exception as exc:
            verification = {"is_valid": False, "errors": [str(exc)]}

        report_md = None
        for rname in ("REPORT.md", "summary.md"):
            rp = run_dir / rname
            if rp.exists() and rp.is_file():
                report_md = rp.read_text(encoding="utf-8", errors="replace")
                break

        if not report_md:
            metrics = eval_data.get("metrics") or {}
            lines = [
                f"# Evaluation Report: {eval_data.get('run_id', run_dir.name)}",
                "",
                f"- **Dataset:** `{eval_data.get('dataset_id', 'unknown')}` (v{eval_data.get('dataset_version', 'N/A')})",
                f"- **Agent:** `{eval_data.get('agent_id', 'unknown')}` (`is_mock={bool(eval_data.get('is_mock', False))}`)",
                f"- **Provenance:** `{eval_data.get('sandbox_provenance', 'unknown')}`",
                f"- **Pass@1:** `{(metrics.get('pass_at_1', 0.0) * 100):.1f}%`",
                f"- **Task Success Rate:** `{(metrics.get('task_success_rate', 0.0) * 100):.1f}%` ({metrics.get('passed_tasks', 0)}/{metrics.get('evaluated_tasks', 0)})",
                f"- **Anti-Tamper Seal:** `{'VALID' if (verification or {}).get('is_valid') else 'FAILED'}` ({(verification or {}).get('checked_files', 0)} files verified)",
                "",
                "## Task & Attempt Results",
                "| Task ID | Attempt | Status | Diagnostics |",
                "| --- | --- | --- | --- |",
            ]
            for ts in eval_data.get("task_summaries") or []:
                for att in ts.get("attempts") or []:
                    lines.append(
                        f"| `{ts.get('task_id')}` | #{att.get('attempt_number')} | `{att.get('status')}` | {att.get('diagnostics') or 'OK'} |"
                    )
            report_md = "\n".join(lines)

        return {
            "path": self._rel(run_dir),
            "manifest": eval_data,
            "verification": verification,
            "report_markdown": report_md,
        }

    def verify_evaluation(self, raw_run_path: str) -> dict[str, Any]:
        """Runs EvaluationVerifier audit on a run directory."""
        run_dir = self.resolve_safe_path(raw_run_path, must_exist=True)
        res = EvaluationVerifier().verify(run_dir)
        return {
            "is_valid": res.is_valid,
            "run_id": res.run_id,
            "manifest_sha256_match": res.manifest_sha256_match,
            "checked_files": res.checked_files,
            "corrupted_files": res.corrupted_files,
            "missing_files": res.missing_files,
            "unexpected_files": res.unexpected_files,
            "errors": res.errors,
        }

    def get_hackathon_compliance(
        self,
        environment: dict[str, Any] | None = None,
        repositories: list[dict[str, Any]] | None = None,
        analyses: list[dict[str, Any]] | None = None,
        tasks: list[dict[str, Any]] | None = None,
        datasets: list[dict[str, Any]] | None = None,
        evaluations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Computes live evidence and readiness against Innodata AI Hackathon Challenge 01
        ('Coding Task Factory') evaluation criteria.
        """
        env = environment if environment is not None else self.get_environment_status()
        repos = repositories if repositories is not None else self.list_repositories()
        ans = analyses if analyses is not None else self.list_analyses()
        tsks = tasks if tasks is not None else self.list_tasks()
        dss = datasets if datasets is not None else self.list_datasets()
        evals = evaluations if evaluations is not None else self.list_evaluations()

        opp_categories = sorted({
            str(o.get("category"))
            for a in ans
            for o in (a.get("opportunities") or [])
            if o.get("category")
        })
        task_categories = sorted({str(t.get("category")) for t in tsks if t.get("category")})
        task_difficulties = sorted({str(t.get("difficulty")) for t in tsks if t.get("difficulty")})
        task_repos = sorted({str(t.get("repository_name")) for t in tsks if t.get("repository_name")})
        task_providers = sorted({str(t.get("provider")) for t in tsks if t.get("provider")})
        variation_dims = sorted({
            f"{k}={v}"
            for t in tsks
            for k, v in (t.get("variation_dimensions") or {}).items()
            if k and v
        })

        validated = [t for t in tsks if t.get("has_validation")]
        val_passed = [t for t in tsks if t.get("validation_status") == "pass"]
        qualified = [t for t in tsks if str(t.get("qualification_status") or "").lower() == "qualified"]
        provisional = [t for t in tsks if str(t.get("qualification_status") or "").lower() == "provisional"]
        mutated = [t for t in tsks if t.get("mutation_score") is not None]
        scores = [t["quality_score"] for t in tsks if isinstance(t.get("quality_score"), (int, float))]
        avg_quality = round(sum(scores) / len(scores), 1) if scores else None
        sha_datasets = [d for d in dss if d.get("has_sha256")]

        criteria = [
            {
                "id": "working_implementation",
                "name": "Working Implementation",
                "weight_pct": 25,
                "status": "met" if (len(ans) >= 1 and len(tsks) >= 1) else ("in_progress" if len(repos) >= 1 else "pending"),
                "summary": f"{len(repos)} repo(s), {len(ans)} analysis report(s), {len(tsks)} generated task(s).",
            },
            {
                "id": "accuracy_validation",
                "name": "Accuracy & Validation",
                "weight_pct": 25,
                "status": "met" if (len(val_passed) >= 1 and len(qualified) >= 1) else ("in_progress" if len(validated) >= 1 else "pending"),
                "summary": (
                    f"{len(val_passed)}/{len(tsks)} Phase A/B differential pass, "
                    f"{len(qualified)} qualified Q1-Q9, {len(mutated)} AST mutation tested"
                    + (f", avg quality {avg_quality}/100" if avg_quality is not None else "")
                ),
            },
            {
                "id": "meaningful_variation",
                "name": "Meaningful Variation",
                "weight_pct": 20,
                "status": "met" if (len(task_categories) >= 2 or len(opp_categories) >= 3) else ("in_progress" if (len(tsks) >= 1 or len(ans) >= 1) else "pending"),
                "summary": (
                    f"{len(opp_categories)} opportunity type(s), {len(task_categories)} task category(s), "
                    f"{len(task_difficulties)} difficulty level(s), {len(task_repos)} repo(s)."
                ),
            },
            {
                "id": "originality_engineering",
                "name": "Originality & Engineering",
                "weight_pct": 15,
                "status": "met" if (len(sha_datasets) >= 1 and len(evals) >= 1) else ("in_progress" if (len(dss) >= 1 or len(evals) >= 1) else "pending"),
                "summary": (
                    f"Isolated Git worktree engine (zero Docker dependency), AST mutation testing, "
                    f"{len(sha_datasets)} SHA-256 dataset(s), {len(evals)} sealed evaluation run(s)."
                ),
            },
            {
                "id": "practical_impact_clarity",
                "name": "Practical Impact & Clarity",
                "weight_pct": 15,
                "status": "met",
                "summary": (
                    f"Guided 4-step Web UI + CLI, live Cohere ({'env ready' if env.get('cohere_configured') else 'UI key input'}) + offline mock mode, "
                    f"1-click evidence report."
                ),
            },
        ]

        return {
            "event": "Innodata AI Hackathon 2026",
            "challenge": "Challenge 01: Coding Task Factory",
            "variation": {
                "opportunity_categories": opp_categories,
                "task_categories": task_categories,
                "difficulties": task_difficulties,
                "repositories": task_repos,
                "providers": task_providers,
                "variation_dimensions": variation_dims,
            },
            "evidence": {
                "repositories_count": len(repos),
                "analyses_count": len(ans),
                "tasks_total": len(tsks),
                "validated_count": len(validated),
                "validation_passed_count": len(val_passed),
                "qualified_count": len(qualified),
                "provisional_count": len(provisional),
                "mutation_tested_count": len(mutated),
                "avg_quality_score": avg_quality,
                "datasets_total": len(dss),
                "sha256_signed_datasets": len(sha_datasets),
                "evaluations_total": len(evals),
            },
            "criteria": criteria,
        }

    def _format_hackathon_markdown(self, env: dict[str, Any], hk: dict[str, Any]) -> str:
        """Formats the Challenge 01 Hackathon evidence & readiness report in Markdown."""
        ev = hk["evidence"]
        var = hk["variation"]
        lines = [
            "# CodeForge — Innodata AI Hackathon Challenge 01 Submission Evidence",
            "",
            f"**Track:** {hk['challenge']} ({hk['event']})",
            "**Execution Mode:** Isolated Git Worktrees (Zero Docker Required)",
            f"**Workspace Root:** `{env.get('workspace_root', '')}`",
            "",
            "## 1. Architecture & Pipeline Summary",
            "CodeForge converts existing Git repositories into validated, reproducible coding benchmarks in 4 stages:",
            "1. **Repository Intelligence (Analyze)**: Clones any public Git URL or local repo, builds AST & symbol maps, and ranks candidate task opportunities.",
            "2. **Task & Solution Synthesis (Generate)**: Synthesizes structured requirements, unified reference patches (with hunk normalization & deterministic SHA-256), and independent feature/regression tests using **Cohere Command A** or offline Mock mode.",
            "3. **Differential Validation & Qualification**: Executes Phase A (feature tests MUST fail pre-patch) and Phase B (feature + regression suites MUST pass post-patch) in isolated Git worktrees, scores 7 quality dimensions (0-100), runs AST mutation testing, and enforces Q1-Q9 qualification gates.",
            "4. **Versioned Datasets & Agent Evaluation**: Exports SHA-256 verified benchmark datasets (`manifest.sha256`) and evaluates coding agents with `Pass@1` metrics and cryptographic anti-tamper seals.",
            "",
            "## 2. Hackathon Evaluation Criteria Readiness",
            "| Criterion | Weight | Status | Live Workspace Evidence |",
            "| --- | --- | --- | --- |",
        ]
        for c in hk["criteria"]:
            lines.append(f"| {c['name']} | {c['weight_pct']}% | `{c['status'].upper()}` | {c['summary']} |")

        lines.extend([
            "",
            "## 3. Meaningful Variation & Validation Evidence",
            f"- **Repositories Analyzed:** {ev['analyses_count']} (from {ev['repositories_count']} workspace repos)",
            f"- **Tasks Generated:** {ev['tasks_total']} (Validated: {ev['validated_count']}, Passed Phase A/B: {ev['validation_passed_count']}, Qualified Q1-Q9: {ev['qualified_count']})",
            f"- **AST Mutation Tested Tasks:** {ev['mutation_tested_count']}",
            f"- **Average Quality Score:** {ev['avg_quality_score'] if ev['avg_quality_score'] is not None else 'N/A'}",
            f"- **Discovered Opportunity Categories:** {', '.join(var['opportunity_categories']) or 'None yet'}",
            f"- **Task Categories:** {', '.join(var['task_categories']) or 'None yet'}",
            f"- **Task Difficulties:** {', '.join(var['difficulties']) or 'None yet'}",
            f"- **Datasets (SHA-256 Signed):** {ev['sha256_signed_datasets']} / {ev['datasets_total']}",
            f"- **Agent Evaluation Runs:** {ev['evaluations_total']}",
            "",
            "## 4. Setup & Quick Verification",
            "```bash",
            "export COHERE_API_KEY=\"<your-cohere-key>\"",
            "codeforge ui --open",
            "# Or run the 5-second end-to-end sample pipeline:",
            "python examples/phase-7-demo/run_demo.py",
            "```",
            "",
        ])
        return "\n".join(lines)

    def build_hackathon_evidence_markdown(self) -> tuple[str, dict[str, Any]]:
        """Generates a clean submission-ready Markdown validation & architecture evidence report."""
        ov = self.get_overview()
        hk = ov["hackathon"]
        return hk.get("report_markdown") or self._format_hackathon_markdown(ov["environment"], hk), hk

    def get_overview(self) -> dict[str, Any]:
        """Returns consolidated dashboard summary."""
        env = self.get_environment_status()
        repos = self.list_repositories()
        analyses = self.list_analyses()
        tasks = self.list_tasks()
        datasets = self.list_datasets()
        evaluations = self.list_evaluations()
        hackathon = self.get_hackathon_compliance(
            environment=env,
            repositories=repos,
            analyses=analyses,
            tasks=tasks,
            datasets=datasets,
            evaluations=evaluations,
        )
        hackathon["report_markdown"] = self._format_hackathon_markdown(env, hackathon)
        return {
            "environment": env,
            "repositories": repos,
            "analyses": analyses,
            "tasks": tasks,
            "datasets": datasets,
            "evaluations": evaluations,
            "hackathon": hackathon,
        }


class ActionJobManager:
    """
    Executes CodeForge CLI pipeline commands safely in background threads.
    Uses strict argument lists (shell=False) inside workspace_root.
    """

    def __init__(self, workspace_root: Path):
        self.workspace_root = Path(workspace_root).resolve()
        self._executor = ThreadPoolExecutor(max_workers=2)
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}
        self._job_order: list[str] = []

    def _codeforge_cmd(self) -> list[str]:
        venv_bin = Path(sys.executable).parent / "codeforge"
        if venv_bin.exists():
            return [str(venv_bin)]
        found = shutil.which("codeforge")
        if found:
            return [found]
        return [sys.executable, "-m", "codeforge.cli"]

    def submit_job(
        self,
        action: str,
        cmd: list[str],
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
        display_command: str | None = None,
    ) -> JobRecord:
        """Queues a command job and launches execution."""
        run_cwd = Path(cwd or self.workspace_root).resolve()
        try:
            rel_cwd = run_cwd.relative_to(self.workspace_root).as_posix() or "."
        except ValueError:
            rel_cwd = "."

        job_id = f"job-{uuid.uuid4().hex[:8]}"
        record = JobRecord(
            job_id=job_id,
            action=action,
            status="queued",
            command=cmd,
            display_command=display_command,
            cwd=rel_cwd,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._jobs[job_id] = record
            self._job_order.insert(0, job_id)
            if len(self._job_order) > 50:
                old_id = self._job_order.pop()
                self._jobs.pop(old_id, None)

        self._executor.submit(self._run_job, job_id, extra_env, run_cwd)
        return record

    def submit_pipeline_job(
        self,
        action: str,
        steps: list[tuple[str, list[str]]],
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
        display_command: str | None = None,
    ) -> JobRecord:
        """Queues a sequential multi-step CLI pipeline job."""
        run_cwd = Path(cwd or self.workspace_root).resolve()
        try:
            rel_cwd = run_cwd.relative_to(self.workspace_root).as_posix() or "."
        except ValueError:
            rel_cwd = "."

        job_id = f"job-{uuid.uuid4().hex[:8]}"
        record = JobRecord(
            job_id=job_id,
            action=action,
            status="queued",
            command=steps[0][1] if steps else [],
            display_command=display_command or " && ".join(label for label, _ in steps),
            cwd=rel_cwd,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._jobs[job_id] = record
            self._job_order.insert(0, job_id)
            if len(self._job_order) > 50:
                old_id = self._job_order.pop()
                self._jobs.pop(old_id, None)

        self._executor.submit(self._run_pipeline_job, job_id, steps, extra_env, run_cwd)
        return record

    def _run_pipeline_job(
        self,
        job_id: str,
        steps: list[tuple[str, list[str]]],
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
    ) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if not rec:
                return
            rec.status = "running"
            rec.started_at = datetime.now(timezone.utc).isoformat()

        proc_env = dict(os.environ)
        if extra_env:
            proc_env.update(extra_env)

        start = time.monotonic()
        out_chunks: list[str] = []
        err_chunks: list[str] = []
        last_rc = 0
        try:
            for idx, (label, cmd) in enumerate(steps, 1):
                out_chunks.append(f"=== [{idx}/{len(steps)}] {label} ===")
                proc = subprocess.run(
                    cmd,
                    cwd=str(cwd or self.workspace_root),
                    env=proc_env,
                    capture_output=True,
                    text=True,
                    timeout=300,
                    shell=False,
                )
                if proc.stdout.strip():
                    out_chunks.append(proc.stdout.strip())
                if proc.stderr.strip():
                    err_chunks.append(f"[{label}]\n{proc.stderr.strip()}")
                last_rc = proc.returncode
                with self._lock:
                    rec.stdout = "\n".join(out_chunks)[-50000:]
                    rec.stderr = "\n".join(err_chunks)[-50000:]
                if proc.returncode != 0:
                    break
            dur = round(time.monotonic() - start, 2)
            with self._lock:
                rec.finished_at = datetime.now(timezone.utc).isoformat()
                rec.duration_seconds = dur
                rec.exit_code = last_rc
                rec.status = "succeeded" if last_rc == 0 else "failed"
        except Exception as exc:
            dur = round(time.monotonic() - start, 2)
            with self._lock:
                rec.finished_at = datetime.now(timezone.utc).isoformat()
                rec.duration_seconds = dur
                rec.exit_code = 1
                rec.error = str(exc)
                rec.status = "failed"

    def _run_job(
        self,
        job_id: str,
        extra_env: dict[str, str] | None = None,
        cwd: Path | None = None,
    ) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if not rec:
                return
            rec.status = "running"
            rec.started_at = datetime.now(timezone.utc).isoformat()
            cmd = list(rec.command)

        proc_env = dict(os.environ)
        if extra_env:
            proc_env.update(extra_env)

        start = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd or self.workspace_root),
                env=proc_env,
                capture_output=True,
                text=True,
                timeout=300,
                shell=False,
            )
            dur = round(time.monotonic() - start, 2)
            with self._lock:
                rec.finished_at = datetime.now(timezone.utc).isoformat()
                rec.duration_seconds = dur
                rec.exit_code = proc.returncode
                rec.stdout = proc.stdout[-50000:]
                rec.stderr = proc.stderr[-50000:]
                rec.status = "succeeded" if proc.returncode == 0 else "failed"
        except subprocess.TimeoutExpired as exc:
            dur = round(time.monotonic() - start, 2)
            with self._lock:
                rec.finished_at = datetime.now(timezone.utc).isoformat()
                rec.duration_seconds = dur
                rec.exit_code = 124
                rec.stdout = (exc.stdout or "")[-25000:]
                rec.stderr = (exc.stderr or "")[-25000:]
                rec.error = "Command timed out after 300 seconds."
                rec.status = "failed"
        except Exception as exc:
            dur = round(time.monotonic() - start, 2)
            with self._lock:
                rec.finished_at = datetime.now(timezone.utc).isoformat()
                rec.duration_seconds = dur
                rec.exit_code = 1
                rec.error = str(exc)
                rec.status = "failed"

    def clear_finished_jobs(self) -> int:
        """Removes completed/failed jobs while retaining active queued/running jobs."""
        removed = 0
        with self._lock:
            kept_order: list[str] = []
            for jid in self._job_order:
                rec = self._jobs.get(jid)
                if rec and rec.status in ("queued", "running"):
                    kept_order.append(jid)
                else:
                    self._jobs.pop(jid, None)
                    removed += 1
            self._job_order = kept_order
        return removed

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._jobs[jid].model_dump(mode="json") for jid in self._job_order if jid in self._jobs]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            return rec.model_dump(mode="json") if rec else None
