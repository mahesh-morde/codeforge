"""
Tests for Harbor v0.25.x task exporter, validator, multi-task feature factory,
CLI commands, and Web UI endpoints.
"""

import json
from pathlib import Path
import subprocess
import tomllib

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from codeforge.cli import app as cli_app
from codeforge.dataset import DatasetBuildConfig, DatasetBuilder
from codeforge.generation import MockProvider, run_feature_factory, run_generation_pipeline
from codeforge.harbor import (
    HarborExportConfig,
    export_task_to_harbor,
    infer_repo_runtime_spec,
    validate_harbor_task_dir,
)
from codeforge.ui.app import create_app


def _make_clean_python_repo(root: Path, files: int = 5) -> Path:
    repo = root / "sample_click_like"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    for i in range(files):
        mod = repo / "src" / f"mod_{i}.py"
        mod.write_text(
            f"def process_{i}(value: int) -> int:\n"
            f"    if value > 100:\n"
            f"        return value * 2\n"
            f"    if value > 50:\n"
            f"        return value + 10\n"
            f"    if value > 20:\n"
            f"        return value + 5\n"
            f"    if value > 10:\n"
            f"        return value + 2\n"
            f"    return value + {i + 1}\n",
            encoding="utf-8",
        )
    (repo / "tests" / "test_baseline.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=str(repo), capture_output=True, check=True)
    return repo


def test_harbor_export_and_static_validation(tmp_path: Path):
    repo = _make_clean_python_repo(tmp_path, files=1)
    commit_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True, check=True
    ).stdout.strip()

    from codeforge.analysis import analyze_repository

    _, opp_report = analyze_repository(repo)
    cand_id = opp_report.opportunities[0].candidate_id
    cf_dir = tmp_path / "cf_task"
    run_generation_pipeline(repo_path=repo, candidate_id=cand_id, output_dir=cf_dir, provider=MockProvider())

    harbor_dir = tmp_path / "harbor_task"
    export_task_to_harbor(
        cf_dir,
        harbor_dir,
        config=HarborExportConfig(
            org="codeforge",
            repository_url="https://github.com/pallets/click.git",
            repository_slug="pallets/click",
            base_commit=commit_sha,
        ),
    )

    summary = validate_harbor_task_dir(harbor_dir)
    assert summary.is_valid_structure is True, summary.issues
    assert summary.base_commit == commit_sha
    assert summary.fail_to_pass_count >= 1
    assert summary.pass_to_pass_count >= 1

    parsed_toml = tomllib.loads((harbor_dir / "task.toml").read_text(encoding="utf-8"))
    assert parsed_toml["schema_version"] == "1.4"
    assert parsed_toml["metadata"]["base_commit"] == commit_sha
    assert parsed_toml["verifier"]["environment_mode"] == "separate"
    assert "/app" in parsed_toml["artifacts"]

    instr = (harbor_dir / "instruction.md").read_text(encoding="utf-8")
    assert "reference.patch" not in instr
    dockerfile = (harbor_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert commit_sha in dockerfile
    assert "https://github.com/pallets/click.git" in dockerfile
    assert "solve.sh" in (harbor_dir / "solution" / "solve.sh").name

    # Mutating task.toml to invalid commit is caught by validator
    bad_toml = (harbor_dir / "task.toml").read_text(encoding="utf-8").replace(commit_sha, "shortsha")
    (harbor_dir / "task.toml").write_text(bad_toml, encoding="utf-8")
    bad_summary = validate_harbor_task_dir(harbor_dir)
    assert bad_summary.is_valid_structure is False
    assert any(i.rule == "invalid-base-commit" for i in bad_summary.issues)


def test_runtime_presets_for_designated_repos():
    click_spec = infer_repo_runtime_spec("pallets/click")
    zod_spec = infer_repo_runtime_spec("colinhacks/zod")
    cpp_spec = infer_repo_runtime_spec("open-source-parsers/jsoncpp")

    assert click_spec["language"] == "python"
    assert zod_spec["language"] == "typescript"
    assert cpp_spec["language"] == "cpp"


def test_feature_factory_generates_5_varied_harbor_tasks(tmp_path: Path):
    repo = _make_clean_python_repo(tmp_path, files=6)
    factory_out = tmp_path / "factory_out"

    summary = run_feature_factory(
        repo_path=repo,
        output_dir=factory_out,
        count=5,
        provider=MockProvider(),
        repository_url="https://github.com/pallets/click.git",
        export_harbor=True,
    )

    assert summary.generated_count == 5
    assert len(summary.distinct_target_files) == 5
    assert all(t.harbor_valid for t in summary.tasks)
    assert (factory_out / "factory-summary.json").is_file()
    assert (factory_out / "factory-report.md").is_file()


def test_cli_harbor_and_factory_and_dataset_export(tmp_path: Path):
    repo = _make_clean_python_repo(tmp_path, files=2)
    runner = CliRunner()

    factory_out = tmp_path / "cli_factory"
    res = runner.invoke(
        cli_app,
        ["factory", str(repo), "--count", "2", "--out", str(factory_out), "--provider", "mock"],
    )
    assert res.exit_code == 0, res.output
    assert "Factory generated 2/2" in res.output

    # Verify factory emitted 2 valid Harbor task directories
    assert len(list((factory_out / "harbor").iterdir())) == 2

    # Export a qualified dataset using CLI `dataset export --format harbor`
    sample_ds = Path(__file__).resolve().parents[1] / "examples" / "harbor-samples" / "click" / "dataset" / "click-harbor-bench" / "1.0.0"
    assert sample_ds.is_dir()

    harbor_ds_export = tmp_path / "harbor_ds_export"
    res_exp = runner.invoke(
        cli_app,
        ["dataset", "export", str(sample_ds), "--format", "harbor", "--out", str(harbor_ds_export)],
    )
    assert res_exp.exit_code == 0, res_exp.output
    exported_dirs = [p for p in harbor_ds_export.iterdir() if p.is_dir()]
    assert len(exported_dirs) == 5
    for hd in exported_dirs:
        assert validate_harbor_task_dir(hd).is_valid_structure


def test_ui_harbor_and_factory_endpoints(tmp_path: Path):
    repo = _make_clean_python_repo(tmp_path, files=2)
    from codeforge.analysis import analyze_repository

    _, opp_report = analyze_repository(repo)
    cf_task = tmp_path / "output" / "tasks" / "sample_click_like" / "task-1"
    run_generation_pipeline(repo_path=repo, candidate_id=opp_report.opportunities[0].candidate_id, output_dir=cf_task, provider=MockProvider())

    app = create_app(workspace_root=tmp_path)
    client = TestClient(app)

    html = client.get("/").text
    assert "Export Harbor v0.25.x" in html
    assert "Run 5-Task Factory" in html
    assert "pallets/click" in html

    r_exp = client.post("/api/actions/harbor-export", json={"task_path": "output/tasks/sample_click_like/task-1"})
    assert r_exp.status_code == 200
    assert r_exp.json()["action"] == "harbor-export"

    r_fac = client.post("/api/actions/factory", json={"repo_path": "sample_click_like", "count": 2, "provider": "mock"})
    assert r_fac.status_code == 200
    assert r_fac.json()["action"] == "factory"


def test_committed_click_harbor_sample_packages_valid():
    samples_dir = Path(__file__).resolve().parents[1] / "examples" / "harbor-samples" / "click" / "tasks"
    if not samples_dir.exists():
        return
    task_dirs = sorted(p for p in samples_dir.iterdir() if p.is_dir())
    assert len(task_dirs) == 5
    seen_targets = set()
    for td in task_dirs:
        summary = validate_harbor_task_dir(td)
        assert summary.is_valid_structure is True, f"{td.name}: {summary.issues}"
        assert summary.base_commit and len(summary.base_commit) == 40
        parsed = tomllib.loads((td / "task.toml").read_text(encoding="utf-8"))
        seen_targets.add(parsed["task"]["name"])
    assert len(seen_targets) == 5
