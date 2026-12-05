import json
import os
import subprocess
import sys
from pathlib import Path
import pytest
from typer.testing import CliRunner

from codeforge.analysis import (
    analyze_repository,
    manifest_canonical_sha256,
)
from codeforge.analysis.models import (
    OpportunityCategory,
    OpportunityPotential,
)
from codeforge.cli import app

runner = CliRunner()


# ==============================================================
# 15 Representative Fixture Tests
# ==============================================================

# 1. Small Python project
def test_fixture_1_small_python_project(tmp_path: Path):
    repo = tmp_path / "py_small"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "small-pkg"\nversion = "0.1.0"\ndependencies = ["fastapi>=0.100.0"]\n',
        encoding="utf-8",
    )
    src_dir = repo / "src"
    src_dir.mkdir()
    (src_dir / "main.py").write_text(
        'def add(a: int, b: int) -> int:\n    """Adds two integers."""\n    return a + b\n',
        encoding="utf-8",
    )
    tests_dir = repo / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_main.py").write_text(
        "from src.main import add\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )

    manifest, opp_report = analyze_repository(repo)
    assert manifest.repository_name == "py_small"
    assert "Python" in manifest.language_statistics
    assert any(fw.name == "FastAPI" for fw in manifest.detected_frameworks)
    assert any(tf.framework == "pytest" for tf in manifest.detected_test_frameworks)
    assert manifest.source_to_test_mapping.get("src/main.py") == ["tests/test_main.py"]


# 2. Python project with missing tests
def test_fixture_2_python_missing_tests(tmp_path: Path):
    repo = tmp_path / "py_untested"
    repo.mkdir()
    (repo / "service.py").write_text(
        "def process_order(order_id: str, amount: float) -> bool:\n"
        "    if amount <= 0:\n"
        "        return False\n"
        "    return True\n",
        encoding="utf-8",
    )

    manifest, opp_report = analyze_repository(repo)
    assert "service.py" in manifest.source_files
    assert len(manifest.test_files) == 0

    untested_opps = [o for o in opp_report.opportunities if o.category == OpportunityCategory.UNTESTED_MODULE]
    assert len(untested_opps) >= 1
    assert "service.py" in untested_opps[0].target_files


# 3. Python complexity hotspot
def test_fixture_3_python_complexity_hotspot(tmp_path: Path):
    repo = tmp_path / "py_complex"
    repo.mkdir()
    (repo / "complex_logic.py").write_text(
        "def evaluate_rules(a, b, c, d, e):\n"
        "    if a > 0 and b > 0:\n"
        "        if c:\n"
        "            return 1\n"
        "        elif d:\n"
        "            for i in range(10):\n"
        "                if i == e:\n"
        "                    return 2\n"
        "    while e > 0:\n"
        "        e -= 1\n"
        "        if e == 2:\n"
        "            break\n"
        "    return 0\n",
        encoding="utf-8",
    )

    manifest, opp_report = analyze_repository(repo)
    hotspots = [o for o in opp_report.opportunities if o.category == OpportunityCategory.COMPLEXITY_HOTSPOT]
    assert len(hotspots) >= 1
    assert "evaluate_rules" in hotspots[0].target_symbols
    assert hotspots[0].score >= 70


# 4. Python TODO/FIXME markers
def test_fixture_4_python_todo_markers(tmp_path: Path):
    repo = tmp_path / "py_todos"
    repo.mkdir()
    (repo / "app.py").write_text(
        "# TODO: Implement stripe webhook verification\n"
        "def webhook():\n"
        "    # FIXME: handle signature mismatch\n"
        "    pass\n",
        encoding="utf-8",
    )

    manifest, opp_report = analyze_repository(repo)
    assert manifest.structural_analysis.total_todos >= 2
    todo_opps = [o for o in opp_report.opportunities if o.category == OpportunityCategory.TODO_FIXME]
    assert len(todo_opps) >= 2


# 5. TypeScript project
def test_fixture_5_typescript_project(tmp_path: Path):
    repo = tmp_path / "ts_project"
    repo.mkdir()
    (repo / "tsconfig.json").write_text('{"compilerOptions": {"target": "ES2022"}}', encoding="utf-8")
    (repo / "user.ts").write_text(
        "export interface User {\n  id: string;\n  name: string;\n}\n\n"
        "export function getUser(id: string): User {\n  return { id, name: 'Alice' };\n}\n",
        encoding="utf-8",
    )

    manifest, opp_report = analyze_repository(repo)
    assert "TypeScript" in manifest.language_statistics
    user_analysis = manifest.structural_analysis.files.get("user.ts")
    assert user_analysis is not None
    assert any(c.name == "User" for c in user_analysis.classes)
    assert any(f.name == "getUser" for f in user_analysis.functions)


# 6. Angular project
def test_fixture_6_angular_project(tmp_path: Path):
    repo = tmp_path / "angular_app"
    repo.mkdir()
    (repo / "angular.json").write_text('{"version": 1, "projects": {}}', encoding="utf-8")
    (repo / "package.json").write_text(
        json.dumps({
            "name": "my-angular-app",
            "dependencies": {"@angular/core": "^17.0.0", "@angular/common": "^17.0.0"}
        }),
        encoding="utf-8",
    )
    (repo / "app.component.ts").write_text("export class AppComponent {}\n", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    angular_fw = next((fw for fw in manifest.detected_frameworks if fw.name == "Angular"), None)
    assert angular_fw is not None
    assert angular_fw.confidence >= 0.95


# 7. Node/React project
def test_fixture_7_node_react_project(tmp_path: Path):
    repo = tmp_path / "react_app"
    repo.mkdir()
    (repo / "package.json").write_text(
        json.dumps({
            "name": "react-frontend",
            "dependencies": {"react": "^18.2.0", "react-dom": "^18.2.0"},
            "devDependencies": {"jest": "^29.5.0"}
        }),
        encoding="utf-8",
    )
    (repo / "App.tsx").write_text("export function App() { return <div>Hello</div>; }\n", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    assert any(fw.name == "React" for fw in manifest.detected_frameworks)
    assert any(fw.name == "Jest" for fw in manifest.detected_frameworks)


# 8. Java/Maven project
def test_fixture_8_java_maven_project(tmp_path: Path):
    repo = tmp_path / "java_maven"
    repo.mkdir()
    (repo / "pom.xml").write_text(
        "<project>\n"
        "  <modelVersion>4.0.0</modelVersion>\n"
        "  <groupId>com.example</groupId>\n"
        "  <artifactId>demo-app</artifactId>\n"
        "  <version>1.0.0</version>\n"
        "  <dependencies>\n"
        "    <dependency>\n"
        "      <groupId>org.springframework.boot</groupId>\n"
        "      <artifactId>spring-boot-starter-web</artifactId>\n"
        "    </dependency>\n"
        "  </dependencies>\n"
        "</project>\n",
        encoding="utf-8",
    )
    src_main = repo / "src/main/java"
    src_main.mkdir(parents=True)
    (src_main / "Application.java").write_text("public class Application {}\n", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    assert "Java" in manifest.language_statistics
    assert any(fw.name == "Maven" for fw in manifest.detected_frameworks)
    assert any(fw.name == "Spring" for fw in manifest.detected_frameworks)


# 9. Monorepo
def test_fixture_9_monorepo(tmp_path: Path):
    repo = tmp_path / "monorepo"
    repo.mkdir()
    # Backend service
    backend = repo / "packages/backend"
    backend.mkdir(parents=True)
    (backend / "pyproject.toml").write_text('[project]\nname = "backend-service"\n', encoding="utf-8")
    (backend / "app.py").write_text("def run(): pass\n", encoding="utf-8")

    # Frontend app
    frontend = repo / "packages/frontend"
    frontend.mkdir(parents=True)
    (frontend / "package.json").write_text('{"name": "frontend-app", "dependencies": {"vue": "^3.0.0"}}', encoding="utf-8")
    (frontend / "index.js").write_text("console.log('hello');\n", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    assert len(manifest.detected_manifests) == 2
    assert "Python" in manifest.language_statistics
    assert "JavaScript" in manifest.language_statistics
    assert any(fw.name == "Vue" for fw in manifest.detected_frameworks)


# 10. Repository with malformed source files
def test_fixture_10_malformed_source_files(tmp_path: Path):
    repo = tmp_path / "malformed_repo"
    repo.mkdir()
    # Invalid Python syntax
    (repo / "broken.py").write_text("def broken_syntax(:\n    return {\n", encoding="utf-8")
    # Invalid JSON in manifest
    (repo / "package.json").write_text("{ unquoted_key: invalid json ...", encoding="utf-8")

    # Analyzer must NEVER crash on malformed files
    manifest, opp_report = analyze_repository(repo)
    assert len(manifest.analysis_warnings) >= 1
    broken_analysis = manifest.structural_analysis.files.get("broken.py")
    assert broken_analysis is not None
    assert broken_analysis.error_message is not None
    assert "SyntaxError" in broken_analysis.error_message


# 11. Repository with oversized files
def test_fixture_11_large_files(tmp_path: Path):
    repo = tmp_path / "large_files_repo"
    repo.mkdir()
    (repo / "normal.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "huge_data.txt").write_text("A" * 50_000, encoding="utf-8")

    # Run with small max_file_size_bytes
    manifest, opp_report = analyze_repository(repo, max_file_size_bytes=10_000)
    assert "huge_data.txt" not in manifest.configuration_files
    assert any("exceeded size limit" in w for w in manifest.analysis_warnings)


# 12. Repository containing ignored and generated files
def test_fixture_12_ignored_generated_files(tmp_path: Path):
    repo = tmp_path / "ignored_files_repo"
    repo.mkdir()
    (repo / ".gitignore").write_text("secrets/\n*.log\n", encoding="utf-8")

    # Real source file
    (repo / "main.py").write_text("print('hello')\n", encoding="utf-8")

    # Ignored directory & files
    (repo / ".DS_Store").write_text("junk", encoding="utf-8")
    (repo / "debug.log").write_text("ignored log", encoding="utf-8")

    venv_dir = repo / ".venv/lib"
    venv_dir.mkdir(parents=True)
    (venv_dir / "lib.py").write_text("should be skipped", encoding="utf-8")

    secrets_dir = repo / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "key.txt").write_text("my_key", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    assert "main.py" in manifest.source_files
    assert not any(".venv" in f for f in manifest.source_files)
    assert not any("secrets" in f for f in manifest.source_files)
    assert not any(".DS_Store" in f for f in manifest.source_files)
    assert not any("debug.log" in f for f in manifest.source_files)


# 13. Repository with symlinks
def test_fixture_13_symlink_safety(tmp_path: Path):
    repo = tmp_path / "symlink_repo"
    repo.mkdir()
    (repo / "local.py").write_text("print(1)\n", encoding="utf-8")

    outside_file = tmp_path / "outside_target.txt"
    outside_file.write_text("classified outside content\n", encoding="utf-8")

    # Create escaping symlink inside repo pointing outside
    escaping_symlink = repo / "escape_link.txt"
    try:
        os.symlink(str(outside_file), str(escaping_symlink))
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks not supported on this filesystem")

    manifest, opp_report = analyze_repository(repo)
    # Escaping symlink must be rejected
    assert not any("escape_link" in f for f in manifest.source_files)
    assert any("Skipped symlink escaping repository root" in w for w in manifest.analysis_warnings)


# 14. Repository without Git
def test_fixture_14_repository_without_git(tmp_path: Path):
    repo = tmp_path / "no_git_repo"
    repo.mkdir()
    (repo / "main.py").write_text("print('no git')\n", encoding="utf-8")

    manifest, opp_report = analyze_repository(repo)
    assert manifest.commit_sha == "unavailable"
    assert manifest.branch is None
    assert manifest.is_dirty is False


# 15. Empty repository
def test_fixture_15_empty_repository(tmp_path: Path):
    repo = tmp_path / "empty_repo"
    repo.mkdir()

    manifest, opp_report = analyze_repository(repo)
    assert manifest.total_files == 0
    assert manifest.analyzed_files == 0
    assert len(opp_report.opportunities) == 0


# ==============================================================
# Determinism, Hashing, Scoring and CLI Tests
# ==============================================================

def test_deterministic_manifest_hashing(tmp_path: Path):
    repo = tmp_path / "det_repo"
    repo.mkdir()
    (repo / "calc.py").write_text("def mul(a, b): return a * b\n", encoding="utf-8")

    manifest1, _ = analyze_repository(repo)
    manifest2, _ = analyze_repository(repo)

    # analyzed_at will differ by milliseconds, but canonical hash must be identical
    hash1 = manifest_canonical_sha256(manifest1)
    hash2 = manifest_canonical_sha256(manifest2)

    assert hash1 == hash2
    assert len(hash1) == 64


def test_deterministic_opportunity_ordering_and_stable_ids(tmp_path: Path):
    repo = tmp_path / "stable_repo"
    repo.mkdir()
    (repo / "billing.py").write_text(
        "def compute_invoice(subtotal, tax, discount):\n"
        "    if discount > subtotal:\n"
        "        return 0\n"
        "    return subtotal - discount + tax\n",
        encoding="utf-8",
    )

    _, report1 = analyze_repository(repo)
    _, report2 = analyze_repository(repo)

    ids1 = [o.candidate_id for o in report1.opportunities]
    ids2 = [o.candidate_id for o in report2.opportunities]

    assert ids1 == ids2
    assert all(o.candidate_id.startswith("OPP-") for o in report1.opportunities)


def test_cli_analyze_command(tmp_path: Path):
    repo = tmp_path / "cli_repo"
    repo.mkdir()
    (repo / "app.py").write_text("def run(): return True\n", encoding="utf-8")
    out_dir = tmp_path / "cli_output"

    res = runner.invoke(app, ["analyze", str(repo), "-o", str(out_dir), "-f", "both"])
    assert res.exit_code == 0
    assert "CodeForge Repository Intelligence" in res.output
    assert "Language Distribution" in res.output
    assert "Reports Generated" in res.output

    assert (out_dir / "repository-manifest.json").exists()
    assert (out_dir / "opportunities.json").exists()
    assert (out_dir / "analysis-report.md").exists()

    md_content = (out_dir / "analysis-report.md").read_text(encoding="utf-8")
    assert "DETECTED FACTS" in md_content
    assert "HEURISTIC SIGNALS" in md_content
    assert "ANALYSIS LIMITATIONS" in md_content
