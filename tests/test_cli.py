import json
import subprocess
import sys
from pathlib import Path
import pytest
from typer.testing import CliRunner

from codeforge.cli import app

runner = CliRunner()


def test_cli_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "CodeForge" in result.output
    assert "inspect" in result.output
    assert "validate" in result.output


def test_cli_inspect(tmp_path: Path):
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    (repo / "sample.py").write_text("print(1)", encoding="utf-8")
    manifest_out = tmp_path / "manifest.json"

    result = runner.invoke(app, ["inspect", str(repo), "--out", str(manifest_out)])
    assert result.exit_code == 0
    assert manifest_out.exists()

    data = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert data["file_count"] == 1
    assert "sample.py" in data["files"]


def test_cli_validate_security_warning_without_opt_in(discount_fixture, tmp_path: Path):
    f = discount_fixture
    out_file = tmp_path / "report.json"

    result = runner.invoke(app, ["validate", str(f["repo"]), str(f["pkg_file"]), "--out", str(out_file)])
    assert "SECURITY ADVISORY" in result.output
    assert "--allow-local-exec" in result.output
    assert out_file.exists()

    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["overall_passed"] is False
    assert any("Local command execution is disabled by default" in r for r in report["failure_reasons"])


def test_cli_validate_success_with_opt_in(discount_fixture, tmp_path: Path):
    f = discount_fixture
    out_file = tmp_path / "report.json"

    result = runner.invoke(
        app,
        ["validate", str(f["repo"]), str(f["pkg_file"]), "--allow-local-exec", "--out", str(out_file)],
    )
    assert result.exit_code == 0
    assert "Phase A" in result.output
    assert "Phase B" in result.output
    assert "Reference Patch: APPLIED" in result.output
    assert "Overall Status: PASS" in result.output

    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["overall_passed"] is True
    assert data["patch_result"]["applied"] is True
