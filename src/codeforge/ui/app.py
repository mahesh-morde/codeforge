"""
FastAPI Web Application for CodeForge Dashboard & Pipeline Runner.
"""

from pathlib import Path
import re
import shlex
import sys
import uuid

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from codeforge.repository import derive_repo_slug, is_remote_git_url, validate_public_git_url
from codeforge.ui.service import ActionJobManager, WorkspaceDiscoveryService


STATIC_DIR = Path(__file__).parent / "static"


class CloneRepoRequest(BaseModel):
    repo_url: str = Field(..., min_length=1)
    branch: str | None = None
    folder_name: str | None = None
    depth: int = Field(default=1, ge=0, le=1000)
    auto_analyze: bool = True


class AnalyzeRequest(BaseModel):
    repo_path: str = Field(..., min_length=1)
    output_dir: str | None = "output/analysis"


class GenerateRequest(BaseModel):
    repo_path: str = Field(..., min_length=1)
    candidate_id: str | None = None
    provider: str = Field(default="mock")
    model: str | None = None
    api_key: str | None = None
    output_dir: str | None = None


class ValidateRequest(BaseModel):
    repo_path: str = Field(..., min_length=1)
    task_path: str = Field(..., min_length=1)
    allow_local_exec: bool = False


class TaskActionRequest(BaseModel):
    task_path: str = Field(..., min_length=1)
    allow_local_exec: bool = False
    max_mutants: int = Field(default=3, ge=1, le=20)


class DatasetBuildRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    input_dir: str = Field(default="output/tasks", min_length=1)
    output_dir: str = Field(default="datasets", min_length=1)
    include_provisional: bool = True


class EvaluateRunRequest(BaseModel):
    dataset_path: str = Field(..., min_length=1)
    agent: str = Field(default="mock", min_length=1)
    attempts: int = Field(default=1, ge=1, le=10)
    scenario: str | None = None
    allow_local_exec: bool = False
    out_dir: str | None = None


class TerminalCommandRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=2000)
    cwd: str = Field(default=".")


class DeleteArtifactRequest(BaseModel):
    path: str = Field(..., min_length=1)


class HarborExportRequest(BaseModel):
    task_path: str = Field(..., min_length=1)
    out_dir: str | None = None
    repo_url: str | None = None
    base_commit: str | None = None


class FactoryRequest(BaseModel):
    repo_path: str = Field(..., min_length=1)
    count: int = Field(default=5, ge=1, le=10)
    provider: str = Field(default="mock")
    model: str | None = None
    api_key: str | None = None
    repo_url: str | None = None
    validate_tasks: bool = False
    allow_local_exec: bool = False
    out_dir: str | None = None


ALLOWED_TERMINAL_COMMANDS = {
    "codeforge",
    "harbor",
    "python",
    "python3",
    "pytest",
    "git",
    "ls",
    "cat",
    "head",
    "tail",
    "pwd",
    "echo",
    "find",
    "grep",
    "rg",
    "wc",
    "which",
    "npm",
    "npx",
    "node",
    "ruff",
    "mypy",
}


def _validate_slug(value: str, field_name: str) -> str:
    if not re.match(r"^[A-Za-z0-9._-]+$", value):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid characters in {field_name}. Allowed: letters, digits, ., _, -",
        )
    return value


def create_app(workspace_root: Path | None = None) -> FastAPI:
    """Creates and configures the CodeForge FastAPI dashboard application."""
    root = Path(workspace_root or Path.cwd()).resolve()
    discovery = WorkspaceDiscoveryService(root)
    jobs = ActionJobManager(root)

    app = FastAPI(
        title="CodeForge UI",
        description="Interactive Dashboard & Pipeline Runner for CodeForge Benchmark Factory",
        version="0.7.0",
    )

    # Store services on app.state for testing / inspection
    app.state.discovery = discovery
    app.state.jobs = jobs

    @app.get("/", response_class=HTMLResponse)
    def serve_index():
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="UI frontend asset index.html not found.")
        return FileResponse(
            index_file,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @app.get("/api/health")
    def health():
        return {"status": "ok", "workspace_root": str(root)}

    @app.get("/api/overview")
    def overview():
        return discovery.get_overview()

    @app.get("/api/hackathon/report")
    def hackathon_report():
        markdown, compliance = discovery.build_hackathon_evidence_markdown()
        return {"markdown": markdown, "compliance": compliance}

    @app.get("/api/tasks/detail")
    def task_detail(path: str = Query(..., min_length=1)):
        try:
            return discovery.get_task_detail(path)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/datasets/verify")
    def dataset_verify(path: str = Query(..., min_length=1)):
        try:
            return discovery.verify_dataset(path)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/evaluations/detail")
    def evaluation_detail(path: str = Query(..., min_length=1)):
        try:
            return discovery.get_evaluation_detail(path)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/evaluations/verify")
    def evaluation_verify(path: str = Query(..., min_length=1)):
        try:
            return discovery.verify_evaluation(path)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/jobs")
    def list_jobs():
        return {"jobs": jobs.list_jobs()}

    @app.post("/api/jobs/clear")
    def clear_jobs():
        removed = jobs.clear_finished_jobs()
        return {"removed": removed}

    @app.post("/api/artifacts/delete")
    def delete_artifact(req: DeleteArtifactRequest):
        try:
            return discovery.delete_artifact(req.path)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/artifacts/reset")
    def reset_workspace():
        res = discovery.reset_workspace()
        removed_jobs = jobs.clear_finished_jobs()
        return {**res, "cleared_jobs": removed_jobs}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        rec = jobs.get_job(job_id)
        if not rec:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return rec

    # ==========================================================================
    # Pipeline Action Endpoints (Subprocess array execution, shell=False)
    # ==========================================================================

    @app.post("/api/actions/setup-sample-repo")
    def action_setup_sample_repo():
        script = root / "examples" / "phase-7-demo" / "setup_sample_repo.py"
        if not script.exists():
            raise HTTPException(status_code=404, detail="Sample repo setup script not found.")
        rec = jobs.submit_job("setup-sample-repo", [sys.executable, str(script)])
        return rec.model_dump(mode="json")

    @app.post("/api/actions/run-demo")
    def action_run_demo():
        script = root / "examples" / "phase-7-demo" / "run_demo.py"
        if not script.exists():
            raise HTTPException(status_code=404, detail="Demo runner script not found.")
        rec = jobs.submit_job("run-demo", [sys.executable, str(script)])
        return rec.model_dump(mode="json")

    @app.post("/api/actions/clone-repo")
    def action_clone_repo(req: CloneRepoRequest):
        try:
            safe_url = validate_public_git_url(req.repo_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        slug = _validate_slug(req.folder_name, "folder_name") if req.folder_name else derive_repo_slug(safe_url)
        try:
            target_dir = discovery.resolve_safe_path(f"repos/{slug}", must_exist=False)
            analysis_out = discovery.resolve_safe_path(f"output/analysis/{slug}", must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "clone",
            safe_url,
            "--output",
            str(target_dir),
            "--depth",
            str(req.depth),
        ]
        if req.branch and req.branch.strip():
            cleaned_branch = req.branch.strip()
            if cleaned_branch.startswith("-") or not re.match(r"^[A-Za-z0-9._/-]+$", cleaned_branch):
                raise HTTPException(status_code=400, detail="Invalid branch name.")
            cmd.extend(["--branch", cleaned_branch])
        if req.auto_analyze:
            cmd.extend(["--analyze", "--analysis-out", str(analysis_out)])

        return jobs.submit_job("clone-repo", cmd).model_dump(mode="json")

    @app.post("/api/actions/analyze")
    def action_analyze(req: AnalyzeRequest):
        cleaned_out = (req.output_dir or "").strip()
        if is_remote_git_url(req.repo_path):
            try:
                safe_url = validate_public_git_url(req.repo_path)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            slug = derive_repo_slug(safe_url)
            try:
                out_raw = cleaned_out if (cleaned_out and cleaned_out != "output/analysis") else f"output/analysis/{slug}"
                out = discovery.resolve_safe_path(out_raw, must_exist=False)
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc

            cmd = jobs._codeforge_cmd() + ["analyze", safe_url, "--output", str(out)]
            return jobs.submit_job("analyze", cmd).model_dump(mode="json")

        try:
            repo = discovery.resolve_safe_path(req.repo_path, must_exist=True)
            out_raw = cleaned_out if (cleaned_out and cleaned_out != "output/analysis") else f"output/analysis/{repo.name}"
            out = discovery.resolve_safe_path(out_raw, must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + ["analyze", str(repo), "--output", str(out)]
        return jobs.submit_job("analyze", cmd).model_dump(mode="json")

    @app.post("/api/actions/generate")
    def action_generate(req: GenerateRequest):
        if req.provider not in ("mock", "cohere", "openai-compatible"):
            raise HTTPException(
                status_code=400,
                detail="Provider must be 'mock', 'cohere', or 'openai-compatible'.",
            )
        try:
            repo = discovery.resolve_safe_path(req.repo_path, must_exist=True)
            cleaned_out = (req.output_dir or "").strip()
            if not cleaned_out or cleaned_out in ("output/tasks/task-generated", "output/tasks"):
                repo_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", repo.name).strip("-") or "repo"
                cand_part = (
                    re.sub(r"[^A-Za-z0-9._-]+", "-", req.candidate_id.lower()).strip("-")
                    if req.candidate_id
                    else f"auto-{uuid.uuid4().hex[:6]}"
                )
                cleaned_out = f"output/tasks/{repo_slug}/task-{cand_part}"
            out = discovery.resolve_safe_path(cleaned_out, must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "generate",
            str(repo),
            "--provider",
            req.provider,
            "--output",
            str(out),
        ]
        if req.candidate_id:
            _validate_slug(req.candidate_id, "candidate_id")
            cmd.extend(["--candidate-id", req.candidate_id])
        if req.model and req.model.strip():
            model_name = _validate_slug(req.model.strip(), "model")
            cmd.extend(["--model", model_name])

        extra_env: dict[str, str] | None = None
        if req.api_key and req.api_key.strip():
            key_val = req.api_key.strip()
            extra_env = {
                "COHERE_API_KEY": key_val,
                "CODEFORGE_LLM_API_KEY": key_val,
            }

        return jobs.submit_job("generate", cmd, extra_env=extra_env).model_dump(mode="json")

    @app.post("/api/actions/harbor-export")
    def action_harbor_export(req: HarborExportRequest):
        try:
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
            out_raw = (req.out_dir or "").strip() or f"output/harbor/{task_dir.name}"
            out_dir = discovery.resolve_safe_path(out_raw, must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "harbor-export",
            str(task_dir),
            "--out",
            str(out_dir),
        ]
        if req.repo_url and req.repo_url.strip():
            safe_url = validate_public_git_url(req.repo_url.strip())
            cmd.extend(["--repo-url", safe_url])
        if req.base_commit and req.base_commit.strip():
            cleaned_sha = _validate_slug(req.base_commit.strip(), "base_commit")
            cmd.extend(["--base-commit", cleaned_sha])
        return jobs.submit_job("harbor-export", cmd).model_dump(mode="json")

    @app.post("/api/actions/factory")
    def action_factory(req: FactoryRequest):
        if req.provider not in ("mock", "cohere", "openai-compatible"):
            raise HTTPException(
                status_code=400,
                detail="Provider must be 'mock', 'cohere', or 'openai-compatible'.",
            )
        try:
            repo = discovery.resolve_safe_path(req.repo_path, must_exist=True)
            out_raw = (req.out_dir or "").strip() or f"output/factory/{repo.name}"
            out_dir = discovery.resolve_safe_path(out_raw, must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "factory",
            str(repo),
            "--count",
            str(req.count),
            "--out",
            str(out_dir),
            "--provider",
            req.provider,
            "--harbor",
        ]
        if req.model and req.model.strip():
            cmd.extend(["--model", _validate_slug(req.model.strip(), "model")])
        if req.repo_url and req.repo_url.strip():
            cmd.extend(["--repo-url", validate_public_git_url(req.repo_url.strip())])
        if req.validate_tasks and req.allow_local_exec:
            cmd.extend(["--validate", "--allow-local-exec"])

        extra_env: dict[str, str] | None = None
        if req.api_key and req.api_key.strip():
            key_val = req.api_key.strip()
            extra_env = {
                "COHERE_API_KEY": key_val,
                "CODEFORGE_LLM_API_KEY": key_val,
            }
        return jobs.submit_job("factory", cmd, extra_env=extra_env).model_dump(mode="json")

    @app.post("/api/actions/validate")
    def action_validate(req: ValidateRequest):
        try:
            repo = discovery.resolve_safe_path(req.repo_path, must_exist=True)
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        val_out = task_dir / "validation.json"
        cmd = jobs._codeforge_cmd() + [
            "validate",
            str(repo),
            str(task_dir),
            "--out",
            str(val_out),
        ]
        if req.allow_local_exec:
            cmd.append("--allow-local-exec")

        return jobs.submit_job("validate", cmd).model_dump(mode="json")

    @app.post("/api/actions/verify-task")
    def action_verify_task(req: ValidateRequest):
        """Runs Validate -> Quality Assess -> AST Mutate -> Qualify Q1-Q9 in one job."""
        try:
            repo = discovery.resolve_safe_path(req.repo_path, must_exist=True)
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        base_cmd = jobs._codeforge_cmd()
        val_cmd = base_cmd + [
            "validate",
            str(repo),
            str(task_dir),
            "--out",
            str(task_dir / "validation.json"),
        ]
        assess_cmd = base_cmd + [
            "quality",
            "assess",
            str(task_dir),
            "--out",
            str(task_dir / "quality-report.json"),
        ]
        mutate_cmd = base_cmd + [
            "quality",
            "mutate",
            str(task_dir),
            "--max-mutants",
            "3",
            "--out",
            str(task_dir / "mutation-report.json"),
        ]
        if req.allow_local_exec:
            val_cmd.append("--allow-local-exec")
            mutate_cmd.append("--allow-local-exec")
        qualify_cmd = base_cmd + ["qualify", str(task_dir), "--save"]

        return jobs.submit_pipeline_job(
            "verify-task",
            [
                ("Differential Validation", val_cmd),
                ("Quality Assessment (0-100)", assess_cmd),
                ("AST Mutation Testing", mutate_cmd),
                ("Qualification Gates Q1-Q9", qualify_cmd),
            ],
            display_command=f"verify-task {discovery._rel(task_dir)}",
        ).model_dump(mode="json")

    @app.post("/api/actions/qualify")
    def action_qualify(req: TaskActionRequest):
        try:
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + ["qualify", str(task_dir), "--save"]
        return jobs.submit_job("qualify", cmd).model_dump(mode="json")

    @app.post("/api/actions/quality-assess")
    def action_quality_assess(req: TaskActionRequest):
        try:
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        out_path = task_dir / "quality-report.json"
        cmd = jobs._codeforge_cmd() + ["quality", "assess", str(task_dir), "--out", str(out_path)]
        return jobs.submit_job("quality-assess", cmd).model_dump(mode="json")

    @app.post("/api/actions/quality-mutate")
    def action_quality_mutate(req: TaskActionRequest):
        try:
            task_dir = discovery.resolve_safe_path(req.task_path, must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        out_path = task_dir / "mutation-report.json"
        cmd = jobs._codeforge_cmd() + [
            "quality",
            "mutate",
            str(task_dir),
            "--max-mutants",
            str(req.max_mutants),
            "--out",
            str(out_path),
        ]
        if req.allow_local_exec:
            cmd.append("--allow-local-exec")
        return jobs.submit_job("quality-mutate", cmd).model_dump(mode="json")

    @app.post("/api/actions/dataset-build")
    def action_dataset_build(req: DatasetBuildRequest):
        name = _validate_slug(req.name, "name")
        version = _validate_slug(req.version, "version")
        try:
            in_dir = discovery.resolve_safe_path(req.input_dir, must_exist=True)
            out_dir = discovery.resolve_safe_path(req.output_dir, must_exist=False)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "dataset",
            "build",
            "--name",
            name,
            "--version",
            version,
            "--input",
            str(in_dir),
            "--output",
            str(out_dir),
        ]
        if req.include_provisional:
            cmd.append("--include-provisional")

        return jobs.submit_job("dataset-build", cmd).model_dump(mode="json")

    @app.post("/api/actions/evaluate-run")
    def action_evaluate_run(req: EvaluateRunRequest):
        agent = _validate_slug(req.agent, "agent")
        try:
            ds_dir = discovery.resolve_safe_path(req.dataset_path, must_exist=True)
            out_path = (
                discovery.resolve_safe_path(req.out_dir, must_exist=False)
                if req.out_dir
                else None
            )
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        cmd = jobs._codeforge_cmd() + [
            "evaluate",
            "run",
            str(ds_dir),
            "--agent",
            agent,
            "--attempts",
            str(req.attempts),
        ]
        if req.scenario:
            _validate_slug(req.scenario, "scenario")
            cmd.extend(["--scenario", req.scenario])
        if req.allow_local_exec:
            cmd.append("--allow-local-exec")
        if out_path is not None:
            cmd.extend(["--out", str(out_path)])

        return jobs.submit_job("evaluate-run", cmd).model_dump(mode="json")

    @app.post("/api/actions/terminal")
    def action_terminal(req: TerminalCommandRequest):
        raw_cmd = req.command.strip()
        if not raw_cmd:
            raise HTTPException(status_code=400, detail="Command cannot be empty.")

        try:
            cwd_path = discovery.resolve_safe_path((req.cwd or ".").strip() or ".", must_exist=True)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        if not cwd_path.is_dir():
            raise HTTPException(status_code=400, detail=f"Working directory is not a folder: {req.cwd}")

        try:
            tokens = shlex.split(raw_cmd)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid command syntax: {exc}") from exc

        if not tokens:
            raise HTTPException(status_code=400, detail="Command cannot be empty.")

        head = tokens[0]
        if head == "clear":
            removed = jobs.clear_finished_jobs()
            return {"type": "clear", "removed": removed}

        if head == "help":
            allowed_str = ", ".join(sorted(ALLOWED_TERMINAL_COMMANDS))
            return {
                "type": "message",
                "command": raw_cmd,
                "cwd": discovery._rel(cwd_path) or ".",
                "output": (
                    "CodeForge Integrated Terminal (workspace-confined, shell=False)\n"
                    "Built-ins: cd <dir>, clear, help\n"
                    f"Supported CLIs: {allowed_str}\n"
                    "Examples:\n"
                    "  codeforge --help\n"
                    "  harbor lint examples/harbor-samples/click/tasks/click-choice-aliases\n"
                    "  python examples/phase-7-demo/run_demo.py\n"
                    "  pytest -q"
                ),
            }

        if head == "cd":
            target_arg = tokens[1] if len(tokens) > 1 else "."
            candidate = Path(target_arg)
            target_raw = candidate if candidate.is_absolute() else (cwd_path / candidate)
            try:
                resolved_target = discovery.resolve_safe_path(target_raw, must_exist=True)
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=f"Directory not found: {target_arg}") from exc
            if not resolved_target.is_dir():
                raise HTTPException(status_code=400, detail=f"Not a directory: {target_arg}")
            rel_cwd = discovery._rel(resolved_target) or "."
            return {"type": "cd", "cwd": rel_cwd}

        # Enforce bare command names or workspace-local .venv/bin executables
        exe_name = Path(head).name
        if "/" in head or "\\" in head:
            try:
                resolved_bin = discovery.resolve_safe_path(head, must_exist=True)
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(
                    status_code=403,
                    detail=f"Executable path '{head}' must be a bare command name or inside workspace.",
                ) from exc
            exe_name = resolved_bin.name

        if exe_name not in ALLOWED_TERMINAL_COMMANDS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Command '{exe_name}' is not allowed in the UI terminal. "
                    f"Type 'help' to see supported workspace commands."
                ),
            )

        if exe_name == "codeforge":
            cmd = jobs._codeforge_cmd() + tokens[1:]
        elif exe_name == "harbor":
            from codeforge.harbor.validator import find_harbor_executable

            harbor_bin = find_harbor_executable() or "harbor"
            cmd = [harbor_bin] + tokens[1:]
        elif exe_name in ("python", "python3"):
            cmd = [sys.executable] + tokens[1:]
        elif exe_name == "pytest":
            pytest_bin = Path(sys.executable).parent / "pytest"
            cmd = [str(pytest_bin) if pytest_bin.exists() else "pytest"] + tokens[1:]
        else:
            cmd = [exe_name] + tokens[1:]

        rec = jobs.submit_job("terminal", cmd, cwd=cwd_path, display_command=raw_cmd)
        return {"type": "job", "job": rec.model_dump(mode="json")}

    return app
