"""
Unit and API integration tests for CodeForge Interactive Web UI.
"""

import hashlib
import json
from pathlib import Path
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from codeforge.cli import app as cli_app
from codeforge.repository import derive_repo_slug, is_remote_git_url, validate_public_git_url
from codeforge.evaluation.models import (
    AttemptRecord,
    EvaluationManifest,
    EvaluationMetrics,
    EvaluationRunConfig,
    EvaluationStatus,
    TaskEvaluationSummary,
)
from codeforge.evaluation.reproducibility import EvaluationArtifactManager
from codeforge.ui.app import create_app


def _seed_workspace(ws: Path) -> None:
    """Populates a temporary workspace with representative artifacts from all phases."""
    # 1. Sample git repo
    repo = ws / "sample_repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), capture_output=True, check=True)

    # 2. Analysis output
    analysis_dir = ws / "output" / "analysis"
    analysis_dir.mkdir(parents=True)
    (analysis_dir / "repository-manifest.json").write_text(
        json.dumps({
            "repository_name": "sample_repo",
            "commit_sha": "abcdef123456",
            "branch": "main",
            "total_files_analyzed": 1,
            "languages": [{"language": "Python", "files": 1}],
        }),
        encoding="utf-8",
    )
    (analysis_dir / "opportunities.json").write_text(
        json.dumps({
            "total_opportunities": 1,
            "opportunities": [{
                "candidate_id": "OPP-UNTESTED-111111",
                "category": "untested_module",
                "title": "Add tests for src/calc.py",
                "score": 70,
                "potential": "medium",
            }],
        }),
        encoding="utf-8",
    )
    (analysis_dir / "analysis-report.md").write_text("# Sample Analysis Report\nAnalyzed sample_repo.", encoding="utf-8")

    # 3. Generated task package
    task_dir = ws / "output" / "tasks" / "task-opp-1"
    (task_dir / "tests").mkdir(parents=True)
    (task_dir / "README.md").write_text("# Task OPP-1\nDetailed benchmark readme.", encoding="utf-8")
    (task_dir / "package.json").write_text(
        json.dumps({
            "schema_version": "1.0",
            "task": {
                "task_id": "task-opp-1",
                "title": "Validate negative arguments in add",
                "difficulty": "medium",
                "starting_revision": "abcdef123456",
                "problem_statement": "Ensure add handles boundary inputs clearly and safely across consumers.",
                "requirements": ["Validate numeric bounds"],
                "acceptance_criteria": ["Raises ValueError on invalid inputs"],
                "constraints": ["Keep signature unchanged"],
            },
            "reference_patch": "reference.patch",
            "tests_path": "tests",
        }),
        encoding="utf-8",
    )
    (task_dir / "reference.patch").write_text(
        "--- a/src/calc.py\n+++ b/src/calc.py\n@@ -1,2 +1,4 @@\n def add(a, b):\n+    if a < 0:\n+        raise ValueError('negative')\n     return a + b\n",
        encoding="utf-8",
    )
    (task_dir / "tests" / "test_calc.py").write_text(
        "def test_add():\n    assert 1 + 2 == 3\n",
        encoding="utf-8",
    )

    # 4. Evaluation run
    att = AttemptRecord(
        attempt_id="att-ui-001",
        task_id="task-opp-1",
        attempt_number=1,
        status=EvaluationStatus.PASSED,
        agent_id="mock",
        agent_version="1.0.0",
        duration_seconds=0.5,
        agent_duration_seconds=0.1,
        validation_duration_seconds=0.4,
        candidate_patch_diff="--- a/src/calc.py\n+++ b/src/calc.py\n@@ -1 +1 @@\n-a\n+b\n",
        candidate_patch_sha256="abc",
        is_mock=True,
        evaluated_at="2026-12-03T00:00:00Z",
    )
    manifest = EvaluationManifest(
        run_id="run-ui-test",
        evaluated_at="2026-12-03T00:00:00Z",
        dataset_id="ds-test",
        dataset_version="1.0.0",
        dataset_manifest_hash="h1",
        dataset_content_hash="h2",
        agent_id="mock",
        agent_version="1.0.0",
        agent_config_hash="cfg",
        is_mock=True,
        sandbox_image="python:3.11-slim",
        sandbox_provenance="unsafe_local",
        config=EvaluationRunConfig(
            run_id="run-ui-test",
            dataset_path="datasets/ds-test/1.0.0",
            dataset_id="ds-test",
            dataset_version="1.0.0",
            agent_id="mock",
            allow_local_exec=True,
        ),
        metrics=EvaluationMetrics(
            total_tasks=1,
            evaluated_tasks=1,
            passed_tasks=1,
            task_success_rate=1.0,
            pass_at_1=1.0,
            agent_error_rate=0.0,
            timeout_rate=0.0,
            invalid_patch_rate=0.0,
            mean_agent_duration_seconds=0.1,
            mean_validation_duration_seconds=0.4,
            mean_total_duration_seconds=0.5,
        ),
        task_summaries=[
            TaskEvaluationSummary(
                task_id="task-opp-1",
                attempts_count=1,
                passed_count=1,
                is_passed=True,
                status=EvaluationStatus.PASSED,
                attempts=[att],
            )
        ],
    )
    EvaluationArtifactManager(base_output_dir=ws / "evaluations").save_run(manifest)


def test_ui_index_and_overview(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Index HTML
    res_html = client.get("/")
    assert res_html.status_code == 200
    assert "CodeForge UI" in res_html.text

    # Health check
    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert res_health.json()["status"] == "ok"

    # Overview discovery
    res_ov = client.get("/api/overview")
    assert res_ov.status_code == 200
    ov = res_ov.json()
    assert len(ov["repositories"]) >= 1
    assert len(ov["analyses"]) == 1
    assert "Sample Analysis Report" in ov["analyses"][0]["report_markdown"]
    assert ov["analyses"][0]["opportunities"][0]["candidate_id"] == "OPP-UNTESTED-111111"
    assert len(ov["tasks"]) == 1
    assert ov["tasks"][0]["task_id"] == "task-opp-1"
    assert len(ov["evaluations"]) == 1
    assert ov["evaluations"][0]["run_id"] == "run-ui-test"


def test_ui_task_and_evaluation_detail_and_verification(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Task detail
    res_task = client.get("/api/tasks/detail", params={"path": "output/tasks/task-opp-1"})
    assert res_task.status_code == 200
    td = res_task.json()
    assert td["task_id"] == "task-opp-1"
    assert "reference.patch" or "ValueError" in td["reference_patch"]
    assert len(td["test_files"]) == 1
    assert td["quality"] is not None
    assert "Detailed benchmark readme" in td["readme_markdown"]
    assert "package.json" in td["artifact_files"]

    # Evaluation detail + verify
    res_ev = client.get("/api/evaluations/detail", params={"path": "evaluations/run-ui-test"})
    assert res_ev.status_code == 200
    ev = res_ev.json()
    assert ev["verification"]["is_valid"] is True
    assert "Evaluation Report: run-ui-test" in ev["report_markdown"]

    res_ver = client.get("/api/evaluations/verify", params={"path": "evaluations/run-ui-test"})
    assert res_ver.status_code == 200
    assert res_ver.json()["is_valid"] is True


def test_ui_security_path_traversal_rejected(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Attempt path traversal on detail & action endpoints
    r1 = client.get("/api/tasks/detail", params={"path": "../../etc/passwd"})
    assert r1.status_code == 403

    r2 = client.get("/api/evaluations/verify", params={"path": "../outside"})
    assert r2.status_code == 403

    r3 = client.post("/api/actions/analyze", json={"repo_path": "../../etc", "output_dir": "output/analysis"})
    assert r3.status_code == 403

    r4 = client.post("/api/actions/dataset-build", json={"name": "bad name!!", "version": "1.0.0"})
    assert r4.status_code == 400


def test_ui_job_execution_and_polling(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    res = client.post("/api/actions/analyze", json={
        "repo_path": "sample_repo",
        "output_dir": "output/analysis-ui-test",
    })
    assert res.status_code == 200
    job = res.json()
    job_id = job["job_id"]
    assert job["action"] == "analyze"

    # Poll until complete
    final_job = None
    for _ in range(40):
        jr = client.get(f"/api/jobs/{job_id}")
        assert jr.status_code == 200
        final_job = jr.json()
        if final_job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.2)

    assert final_job is not None
    assert final_job["status"] == "succeeded"
    assert (tmp_path / "output" / "analysis-ui-test" / "opportunities.json").exists()


def test_cli_ui_help_registered():
    runner = CliRunner()
    result = runner.invoke(cli_app, ["ui", "--help"])
    assert result.exit_code == 0
    assert "Web UI dashboard" in result.stdout

    res_clone = runner.invoke(cli_app, ["clone", "--help"])
    assert res_clone.exit_code == 0
    assert "Public Git repository URL" in res_clone.stdout


def test_public_git_url_validation_and_slug():
    assert is_remote_git_url("https://github.com/pallets/click.git")
    assert validate_public_git_url("https://github.com/pallets/click.git") == "https://github.com/pallets/click.git"
    assert validate_public_git_url("https://gitlab.com/org/my-project") == "https://gitlab.com/org/my-project"
    assert derive_repo_slug("https://github.com/pallets/click.git") == "click"
    assert derive_repo_slug("https://bitbucket.org/team/repo_name") == "repo_name"

    for bad in [
        "",
        "file:///etc/passwd",
        "ext::sh -c touch /tmp/x",
        "-upload-pack=evil",
        "https://user:secret@github.com/a/b.git",
        "ssh://git@github.com/a/b.git",
    ]:
        with pytest.raises(ValueError):
            validate_public_git_url(bad)


def test_ui_clone_repo_validation_and_discovery(tmp_path: Path):
    _seed_workspace(tmp_path)

    # Simulate a previously cloned repo under workspace/repos/demo-public
    cloned = tmp_path / "repos" / "demo-public"
    cloned.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=str(cloned), capture_output=True, check=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/example/demo-public.git"],
        cwd=str(cloned),
        capture_output=True,
        check=True,
    )

    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    ov = client.get("/api/overview").json()
    repo_names = {r["name"]: r for r in ov["repositories"]}
    assert "demo-public" in repo_names
    assert repo_names["demo-public"]["remote_url"] == "https://github.com/example/demo-public.git"

    # Reject unsafe URLs and bad branch names
    r_bad_url = client.post("/api/actions/clone-repo", json={"repo_url": "file:///etc/passwd"})
    assert r_bad_url.status_code == 400

    r_bad_branch = client.post(
        "/api/actions/clone-repo",
        json={"repo_url": "https://github.com/pallets/click.git", "branch": "--exec=bad"},
    )
    assert r_bad_branch.status_code == 400

    r_bad_analyze_url = client.post(
        "/api/actions/analyze",
        json={"repo_path": "file:///etc/passwd", "output_dir": "output/analysis"},
    )
    assert r_bad_analyze_url.status_code == 400

    # Blank output_dir falls back cleanly instead of 422
    r_blank_out = client.post(
        "/api/actions/analyze",
        json={"repo_path": "https://github.com/example/demo-public.git", "output_dir": ""},
    )
    assert r_blank_out.status_code == 200
    assert "output/analysis/demo-public" in " ".join(r_blank_out.json()["command"])

    # Generate with cohere must never expose api_key in JobRecord command
    r_cohere = client.post(
        "/api/actions/generate",
        json={
            "repo_path": "sample_repo",
            "provider": "cohere",
            "model": "command-a-03-2025",
            "api_key": "secret-ui-key-never-log",
            "output_dir": "output/tasks/task-cohere-test",
        },
    )
    assert r_cohere.status_code == 200
    job_payload = r_cohere.json()
    assert "--provider" in job_payload["command"]
    assert "cohere" in job_payload["command"]
    assert "secret-ui-key-never-log" not in json.dumps(job_payload)


def test_cli_clone_with_analyze_flag(tmp_path: Path, monkeypatch):
    _seed_workspace(tmp_path)
    sample_repo = tmp_path / "sample_repo"
    out_dir = tmp_path / "analysis_out"

    monkeypatch.setattr("codeforge.cli.clone_public_repository", lambda *a, **kw: sample_repo)
    runner = CliRunner()
    res = runner.invoke(
        cli_app,
        [
            "clone",
            "https://github.com/example/sample_repo.git",
            "--output",
            str(sample_repo),
            "--analyze",
            "--analysis-out",
            str(out_dir),
        ],
    )
    assert res.exit_code == 0, res.output
    assert (out_dir / "repository-manifest.json").exists()
    assert (out_dir / "opportunities.json").exists()


def test_ui_hackathon_compliance_and_report(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    ov = client.get("/api/overview").json()
    assert "cohere_configured" in ov["environment"]
    assert "hackathon" in ov
    hk = ov["hackathon"]
    assert hk["challenge"] == "Challenge 01: Coding Task Factory"
    assert sum(c["weight_pct"] for c in hk["criteria"]) == 100
    assert hk["evidence"]["tasks_total"] == 1
    assert "untested_module" in hk["variation"]["opportunity_categories"]

    rep = client.get("/api/hackathon/report")
    assert rep.status_code == 200
    payload = rep.json()
    assert "Challenge 01: Coding Task Factory" in payload["markdown"]
    assert "25%" in payload["markdown"]
    assert "Working Implementation" in payload["markdown"]

    html = client.get("/").text
    assert "4-Step Factory Flow" in html
    assert "Innodata AI Hackathon" in html
    assert "downloadHackathonReport" in html
    assert "View Reports Hub" in html
    assert '<option value="cohere" selected>' in html
    assert "terminal-input" in html
    assert "Reports Hub" in html
    assert 'data-tab="reports"' in html
    assert "hero-readiness-pct" in html
    assert "Run Complete Verification" in html
    assert "renderMarkdown" in html


def test_ui_verify_task_endpoint_and_security(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Traversal rejected
    r_bad = client.post(
        "/api/actions/verify-task",
        json={"repo_path": "../../etc", "task_path": "output/tasks/task-opp-1", "allow_local_exec": True},
    )
    assert r_bad.status_code == 403

    # Queues combined 4-stage pipeline job
    r_ok = client.post(
        "/api/actions/verify-task",
        json={"repo_path": "sample_repo", "task_path": "output/tasks/task-opp-1", "allow_local_exec": True},
    )
    assert r_ok.status_code == 200
    payload = r_ok.json()
    assert payload["action"] == "verify-task"
    assert "verify-task" in payload["display_command"]


def test_ui_terminal_console_and_security(tmp_path: Path):
    _seed_workspace(tmp_path)
    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Built-in help
    r_help = client.post("/api/actions/terminal", json={"command": "help", "cwd": "."})
    assert r_help.status_code == 200
    assert r_help.json()["type"] == "message"
    assert "Supported CLIs" in r_help.json()["output"]

    # Built-in cd within workspace + escape rejection
    r_cd = client.post("/api/actions/terminal", json={"command": "cd sample_repo", "cwd": "."})
    assert r_cd.status_code == 200
    assert r_cd.json()["type"] == "cd"
    assert r_cd.json()["cwd"] == "sample_repo"

    r_escape = client.post("/api/actions/terminal", json={"command": "cd ../../etc", "cwd": "."})
    assert r_escape.status_code == 403

    # Disallowed command and external binary path rejected
    r_disallowed = client.post("/api/actions/terminal", json={"command": "rm -rf .", "cwd": "."})
    assert r_disallowed.status_code == 400

    r_ext_bin = client.post("/api/actions/terminal", json={"command": "/bin/ls", "cwd": "."})
    assert r_ext_bin.status_code == 403

    # Real command execution (git status inside sample_repo)
    r_git = client.post("/api/actions/terminal", json={"command": "git status", "cwd": "sample_repo"})
    assert r_git.status_code == 200
    payload = r_git.json()
    assert payload["type"] == "job"
    job = payload["job"]
    assert job["action"] == "terminal"
    assert job["display_command"] == "git status"
    assert job["cwd"] == "sample_repo"

    final_job = None
    for _ in range(30):
        jr = client.get(f"/api/jobs/{job['job_id']}")
        assert jr.status_code == 200
        final_job = jr.json()
        if final_job["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.15)
    assert final_job is not None
    assert final_job["status"] == "succeeded"

    # Clear finished jobs
    r_clear = client.post("/api/jobs/clear")
    assert r_clear.status_code == 200
    assert r_clear.json()["removed"] >= 1
    assert client.get("/api/jobs").json()["jobs"] == []


def test_ui_delete_and_reset_artifacts(tmp_path: Path):
    _seed_workspace(tmp_path)
    subprocess.run(["git", "init"], cwd=str(tmp_path), capture_output=True, check=True)
    # Add protected project files and a cloned repo under repos/
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "keep.py").write_text("# protected source\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Keep Readme\n", encoding="utf-8")
    cloned = tmp_path / "repos" / "cloned_demo"
    cloned.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=str(cloned), capture_output=True, check=True)

    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Check HTML includes filter and delete/reset UI controls
    html = client.get("/").text
    assert "global-repo-filter" in html
    assert "resetWorkspaceArtifacts" in html
    assert "deleteArtifact" in html
    assert "ds-source-select" in html

    # Overview flags workspace root vs cloned repo deletable status
    ov = client.get("/api/overview").json()
    repos_by_path = {r["path"]: r for r in ov["repositories"]}
    assert repos_by_path["."]["is_workspace_self"] is True
    assert repos_by_path["."]["deletable"] is False
    assert repos_by_path["repos/cloned_demo"]["deletable"] is True

    # Protected paths and traversal rejected with 403
    for forbidden in [".", "src", "src/keep.py", "README.md", "../../etc"]:
        r_bad = client.post("/api/artifacts/delete", json={"path": forbidden})
        assert r_bad.status_code == 403, f"Expected 403 for {forbidden}, got {r_bad.status_code}"

    # Nonexistent path under deletable root returns 404
    assert client.post("/api/artifacts/delete", json={"path": "output/does-not-exist"}).status_code == 404

    # Deleting individual generated analysis and cloned repo succeeds
    r_del_an = client.post("/api/artifacts/delete", json={"path": "output/analysis"})
    assert r_del_an.status_code == 200
    assert not (tmp_path / "output" / "analysis").exists()

    r_del_repo = client.post("/api/artifacts/delete", json={"path": "repos/cloned_demo"})
    assert r_del_repo.status_code == 200
    assert not cloned.exists()

    # Protected source files remain untouched
    assert (tmp_path / "src" / "keep.py").exists()
    assert (tmp_path / "README.md").exists()

    # Create a finished terminal job, then reset workspace artifacts
    client.post("/api/actions/terminal", json={"command": "git status", "cwd": "sample_repo"})
    time.sleep(0.3)
    r_reset = client.post("/api/artifacts/reset")
    assert r_reset.status_code == 200
    reset_payload = r_reset.json()
    assert "output" in reset_payload["deleted_roots"]
    assert not (tmp_path / "output").exists()
    assert not (tmp_path / "datasets").exists()
    assert not (tmp_path / "evaluations").exists()
    assert client.get("/api/jobs").json()["jobs"] == []
    assert (tmp_path / "src" / "keep.py").exists()
    assert (tmp_path / "README.md").exists()


def test_ui_per_repo_isolation_paths(tmp_path: Path):
    for name in ("repo-alpha", "repo-beta"):
        rp = tmp_path / "repos" / name
        (rp / "src").mkdir(parents=True)
        (rp / "src" / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        subprocess.run(["git", "init"], cwd=str(rp), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=str(rp), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(rp), capture_output=True, check=True)
        subprocess.run(["git", "add", "-A"], cwd=str(rp), capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(rp), capture_output=True, check=True)

    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    # Default analyze calls scope outputs per repo name
    r_a = client.post("/api/actions/analyze", json={"repo_path": "repos/repo-alpha"})
    r_b = client.post("/api/actions/analyze", json={"repo_path": "repos/repo-beta"})
    assert r_a.status_code == 200 and r_b.status_code == 200
    assert "output/analysis/repo-alpha" in " ".join(r_a.json()["command"])
    assert "output/analysis/repo-beta" in " ".join(r_b.json()["command"])

    # Default generate calls scope outputs under output/tasks/<repo>/...
    g_a = client.post(
        "/api/actions/generate",
        json={"repo_path": "repos/repo-alpha", "candidate_id": "OPP-1"},
    )
    g_b = client.post(
        "/api/actions/generate",
        json={"repo_path": "repos/repo-beta", "candidate_id": "OPP-1"},
    )
    assert g_a.status_code == 200 and g_b.status_code == 200
    assert "output/tasks/repo-alpha/task-opp-1" in " ".join(g_a.json()["command"])
    assert "output/tasks/repo-beta/task-opp-1" in " ".join(g_b.json()["command"])


