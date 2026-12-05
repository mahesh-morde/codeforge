import subprocess
from pathlib import Path
import pytest
from typer.testing import CliRunner

from codeforge.cli import app

runner = CliRunner()


@pytest.fixture
def cli_repo(tmp_path: Path):
    repo = tmp_path / "cli_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=repo, check=True)

    (repo / "calc.py").write_text(
        "def compute_discount(price: float, discount: float) -> float:\n"
        "    if discount < 0:\n"
        "        return price\n"
        "    return price * (1.0 - discount)\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo, check=True)
    return repo


def test_cli_provider_status_mock():
    result = runner.invoke(app, ["provider", "status", "--provider", "mock"])
    assert result.exit_code == 0
    assert "ONLINE (Mock Mode)" in result.stdout
    assert "mock-model-v1" in result.stdout
    assert "SECURE" in result.stdout


def test_cli_provider_status_openai_compatible():
    result = runner.invoke(app, ["provider", "status", "--provider", "openai-compatible"])
    assert result.exit_code == 0
    assert "openai-compatible" in result.stdout
    assert "CODEFORGE_LLM_API_KEY" in result.stdout
    assert "SECURE" in result.stdout


def test_cli_provider_status_cohere(monkeypatch):
    from codeforge.generation.providers import CohereProvider, get_provider

    monkeypatch.setenv("COHERE_API_KEY", "test-cohere-secret-xyz")
    prov = get_provider("cohere")
    assert isinstance(prov, CohereProvider)
    info = prov.get_provider_info()
    assert info["provider"] == "cohere"
    assert info["base_url"] == "https://api.cohere.com/compatibility/v1"
    assert info["model"] == "command-a-03-2025"
    assert info["has_api_key"] is True
    assert "test-cohere-secret-xyz" not in str(info)

    result = runner.invoke(app, ["provider", "status", "--provider", "cohere"])
    assert result.exit_code == 0
    assert "cohere" in result.stdout
    assert "command-a-03-2025" in result.stdout
    assert "test-cohere-secret-xyz" not in result.stdout
    assert "SECURE" in result.stdout


def test_cli_generate_dry_run(cli_repo: Path):
    result = runner.invoke(app, ["generate", str(cli_repo), "--dry-run", "--provider", "mock"])
    assert result.exit_code == 0
    assert "Dry Run" in result.stdout
    assert "Suitability Score:" in result.stdout
    assert "Dry run complete." in result.stdout


def test_cli_generate_and_package_inspect(cli_repo: Path, tmp_path: Path):
    pkg_output = tmp_path / "output_package"
    result = runner.invoke(
        app,
        ["generate", str(cli_repo), "--output", str(pkg_output), "--provider", "mock"],
    )
    assert result.exit_code == 0
    assert "CodeForge Benchmark Task Generated" in result.stdout
    assert (pkg_output / "package.json").exists()
    assert (pkg_output / "generation-package.json").exists()

    # Inspect package via CLI
    inspect_result = runner.invoke(app, ["package", "inspect", str(pkg_output)])
    assert inspect_result.exit_code == 0
    assert "CodeForge Generation Package" in inspect_result.stdout
    assert "Task ID:" in inspect_result.stdout
    assert "Acceptance Criteria" in inspect_result.stdout
    assert "Reference Patch:" in inspect_result.stdout
