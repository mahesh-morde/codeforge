"""
Integration tests for CodeForge Evaluation CLI commands:
agent list, agent inspect, evaluate run, evaluate task, evaluate inspect,
evaluate report, evaluate verify, and evaluate compare.
"""

from pathlib import Path
import pytest
from typer.testing import CliRunner

from codeforge.cli import app
from conftest import create_synthetic_task_package

runner = CliRunner()


def test_cli_agent_list():
    """`codeforge agent list` displays registered agents in formatted table."""
    result = runner.invoke(app, ["agent", "list"])
    assert result.exit_code == 0
    assert "mock" in result.output
    assert "command" in result.output
    assert "Registered Coding Agent Adapters" in result.output


def test_cli_agent_inspect():
    """`codeforge agent inspect` displays agent metadata and capabilities."""
    result = runner.invoke(app, ["agent", "inspect", "mock"])
    assert result.exit_code == 0
    assert "Agent Details: mock" in result.output
    assert "Deterministic Mock Agent" in result.output
    assert "offline_simulation" in result.output


def test_cli_evaluate_task_and_run(tmp_path: Path):
    """`codeforge evaluate run` and `codeforge evaluate task` execute benchmark evaluations."""
    pkg_dir = create_synthetic_task_package(
        tmp_path,
        task_id="cli-eval-001",
        is_docker_verified=True,
    )

    # 1. Evaluate single task
    res_task = runner.invoke(
        app,
        ["evaluate", "task", str(pkg_dir), "--task", "cli-eval-001", "--agent", "mock", "--allow-local-exec"],
    )
    assert res_task.exit_code == 0
    assert "Task Evaluation: cli-eval-001" in res_task.output

    # 2. Evaluate dataset / package collection
    res_run = runner.invoke(
        app,
        [
            "evaluate",
            "run",
            str(tmp_path),
            "--agent",
            "mock",
            "--allow-local-exec",
            "--out",
            str(tmp_path / "results_run_1"),
        ],
    )
    assert res_run.exit_code == 0
    assert "Evaluation Results:" in res_run.output
    assert "Pass@1:" in res_run.output

    run_dir = tmp_path / "results_run_1"
    assert (run_dir / "evaluation.json").exists()
    assert (run_dir / "evaluation.sha256").exists()

    # 3. Inspect evaluation run
    res_inspect = runner.invoke(app, ["evaluate", "inspect", str(run_dir)])
    assert res_inspect.exit_code == 0
    assert "Evaluation Run Inspection:" in res_inspect.output
    assert "Pass@1" in res_inspect.output

    # 4. Generate Markdown report
    res_report = runner.invoke(app, ["evaluate", "report", str(run_dir)])
    assert res_report.exit_code == 0
    assert "# CodeForge Evaluation Report:" in res_report.output

    # 5. Verify cryptographic anti-tampering
    res_verify = runner.invoke(app, ["evaluate", "verify", str(run_dir)])
    assert res_verify.exit_code == 0
    assert "EVALUATION VERIFIED UNTAMPERED" in res_verify.output

    # 6. Compare runs
    res_run_2 = runner.invoke(
        app,
        [
            "evaluate",
            "run",
            str(tmp_path),
            "--agent",
            "mock",
            "--scenario",
            "incorrect",
            "--allow-local-exec",
            "--out",
            str(tmp_path / "results_run_2"),
        ],
    )
    assert res_run_2.exit_code == 0

    res_compare = runner.invoke(
        app,
        ["evaluate", "compare", str(run_dir), str(tmp_path / "results_run_2")],
    )
    assert res_compare.exit_code == 0
    assert "Evaluation Run Comparison" in res_compare.output
    assert "Pass@1" in res_compare.output
