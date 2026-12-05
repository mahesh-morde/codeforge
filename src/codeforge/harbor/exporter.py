"""
Harbor v0.25.x task package exporter for CodeForge.

Transforms CodeForge TaskPackages / GenerationPackages into Harbor v0.25.x
directory trees containing:
  - instruction.md
  - task.toml (schema_version = "1.4", full 40-char base_commit in [metadata])
  - environment/Dockerfile
  - solution/solve.sh + solution/reference.patch
  - tests/test.sh + tests/fail_to_pass.json + tests/pass_to_pass.json + feature/regression tests
"""

from __future__ import annotations

import ast
import json
import logging
from pathlib import Path
import re
import stat
from typing import Any, Literal

from pydantic import BaseModel, Field

from codeforge.generation.models import GenerationPackage
from codeforge.models import TaskPackage

logger = logging.getLogger(__name__)


# Official Innodata AI Hackathon starter repositories & verified execution stacks
REPO_PRESETS: dict[str, dict[str, Any]] = {
    "pallets/click": {
        "repo_url": "https://github.com/pallets/click.git",
        "language": "python",
        "license": "BSD-3-Clause",
        "base_image": "python:3.12-slim",
        "test_runner": "pytest",
        "default_regression_tests": [
            "tests/test_basic.py",
            "tests/test_arguments.py",
            "tests/test_options.py",
        ],
    },
    "colinhacks/zod": {
        "repo_url": "https://github.com/colinhacks/zod.git",
        "language": "typescript",
        "license": "MIT",
        "base_image": "node:20-slim",
        "test_runner": "vitest",
        "default_regression_tests": [],
    },
    "open-source-parsers/jsoncpp": {
        "repo_url": "https://github.com/open-source-parsers/jsoncpp.git",
        "language": "cpp",
        "license": "MIT",
        "base_image": "gcc:13-bookworm",
        "test_runner": "ctest",
        "default_regression_tests": [],
    },
}


class HarborExportConfig(BaseModel):
    """Configuration controlling Harbor v0.25.x package emission."""

    org: str = Field(default="codeforge", min_length=1)
    version: str = Field(default="1.0.0", min_length=1)
    repository_url: str | None = None
    repository_slug: str | None = None
    base_commit: str | None = None
    language: Literal["python", "typescript", "cpp"] | None = None
    license_name: str | None = None
    author_name: str = "CodeForge Task Factory"
    author_email: str | None = None
    verifier_mode: Literal["separate", "shared"] = "separate"
    timeout_sec: float = Field(default=600.0, ge=30.0, le=3600.0)
    regression_tests: list[str] = Field(default_factory=list)


def _toml_str(value: str) -> str:
    """Escapes a string safely for TOML basic string literals."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _sanitize_slug(raw: str, fallback: str = "task") -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", (raw or "").strip().lower()).strip(".-")
    return slug or fallback


def infer_repo_runtime_spec(
    repository_name: str,
    repository_url: str | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """Infers Dockerfile stack and default baseline regression suites for a repo."""
    norm = (repository_url or repository_name or "").lower()
    for key, preset in REPO_PRESETS.items():
        short = key.split("/")[-1]
        if key in norm or norm.endswith(f"/{short}") or norm == short:
            return dict(preset)

    inferred_lang = (language or "python").lower()
    if inferred_lang in ("typescript", "javascript", "ts", "js"):
        return {
            "repo_url": repository_url or repository_name,
            "language": "typescript",
            "license": "MIT",
            "base_image": "node:20-slim",
            "test_runner": "vitest",
            "default_regression_tests": [],
        }
    if inferred_lang in ("cpp", "c++", "c"):
        return {
            "repo_url": repository_url or repository_name,
            "language": "cpp",
            "license": "MIT",
            "base_image": "gcc:13-bookworm",
            "test_runner": "ctest",
            "default_regression_tests": [],
        }
    return {
        "repo_url": repository_url or repository_name,
        "language": "python",
        "license": "MIT",
        "base_image": "python:3.12-slim",
        "test_runner": "pytest",
        "default_regression_tests": [],
    }


def _extract_python_test_node_ids(test_file: Path, rel_prefix: str = "/tests") -> list[str]:
    """Parses Python AST to extract deterministic pytest node IDs for fail_to_pass.json."""
    try:
        tree = ast.parse(test_file.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        return [f"{rel_prefix}/{test_file.name}"]

    node_ids: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            node_ids.append(f"{rel_prefix}/{test_file.name}::{node.name}")
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    node_ids.append(f"{rel_prefix}/{test_file.name}::{node.name}::{item.name}")
    return node_ids or [f"{rel_prefix}/{test_file.name}"]


def _build_instruction_md(
    title: str,
    problem_statement: str,
    expected_behavior: str,
    requirements: list[str],
    acceptance_criteria: list[str],
    constraints: list[str],
    out_of_scope: list[str],
) -> str:
    """
    Renders agent-facing instruction.md with strict zero-leakage:
    no reference patches, no line numbers from solutions, no hidden test names.
    """
    lines: list[str] = [f"# {title}", "", "## Problem Statement", "", problem_statement.strip(), ""]
    if expected_behavior.strip():
        lines.extend(["## Expected Behavior", "", expected_behavior.strip(), ""])
    if requirements:
        lines.append("## Requirements")
        lines.append("")
        lines.extend(f"- {item}" for item in requirements)
        lines.append("")
    if acceptance_criteria:
        lines.append("## Acceptance Criteria")
        lines.append("")
        lines.extend(f"- {item}" for item in acceptance_criteria)
        lines.append("")
    if constraints:
        lines.append("## Constraints")
        lines.append("")
        lines.extend(f"- {item}" for item in constraints)
        lines.append("")
    if out_of_scope:
        lines.append("## Out of Scope")
        lines.append("")
        lines.extend(f"- {item}" for item in out_of_scope)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _build_task_toml(
    *,
    package_name: str,
    version: str,
    description: str,
    keywords: list[str],
    author_name: str,
    author_email: str | None,
    metadata: dict[str, str],
    verifier_mode: str,
    timeout_sec: float,
) -> str:
    """Emits Harbor v0.25.x schema_version = '1.4' task.toml."""
    kw_toml = ", ".join(_toml_str(k) for k in keywords)
    lines = [
        'schema_version = "1.4"',
        'artifacts = ["/app"]',
        "",
        "[task]",
        f"name = {_toml_str(package_name)}",
        f"version = {_toml_str(version)}",
        f"description = {_toml_str(description)}",
    ]
    if author_email:
        lines.append(
            f'authors = [{{ name = {_toml_str(author_name)}, email = {_toml_str(author_email)} }}]'
        )
    else:
        lines.append(f'authors = [{{ name = {_toml_str(author_name)} }}]')
    lines.append(f"keywords = [{kw_toml}]")
    lines.append("")
    lines.append("[metadata]")
    for k, v in metadata.items():
        lines.append(f"{k} = {_toml_str(str(v))}")
    lines.extend([
        "",
        "[verifier]",
        f"timeout_sec = {float(timeout_sec)}",
        f"environment_mode = {_toml_str(verifier_mode)}",
        "collect = []",
        "",
        "[verifier.env]",
        "",
        "[agent]",
        f"timeout_sec = {float(timeout_sec)}",
        "",
        "[environment]",
        'network_mode = "public"',
        "build_timeout_sec = 600.0",
        'os = "linux"',
        "mcp_servers = []",
        "",
        "[environment.env]",
        "",
        "[solution.env]",
        "",
    ])
    return "\n".join(lines)


def _build_dockerfile(repo_url: str, base_commit: str, language: str) -> str:
    """Builds a pinned, reproducible Harbor Dockerfile for Python, TS/Zod, or C++/JsonCpp."""
    is_remote = repo_url.startswith(("https://", "http://", "git://"))
    clone_block = (
        f"RUN git clone {_sh_quote(repo_url)} /app && git -C /app checkout {_sh_quote(base_commit)}"
        if is_remote
        else "WORKDIR /app"
    )
    if language == "typescript":
        return "\n".join([
            "FROM node:20-slim",
            "",
            "RUN apt-get update && apt-get install -y --no-install-recommends \\",
            "    git \\",
            "    patch \\",
            "    python3 \\",
            "    && rm -rf /var/lib/apt/lists/*",
            "",
            "RUN npm install -g pnpm==9.15.0",
            "",
            "WORKDIR /app",
            clone_block,
            "RUN pnpm install --frozen-lockfile || pnpm install",
            "",
        ])
    if language == "cpp":
        return "\n".join([
            "FROM gcc:13-bookworm",
            "",
            "RUN apt-get update && apt-get install -y --no-install-recommends \\",
            "    git \\",
            "    patch \\",
            "    cmake \\",
            "    python3 \\",
            "    && rm -rf /var/lib/apt/lists/*",
            "",
            "WORKDIR /app",
            clone_block,
            "RUN cmake -B build -DBUILD_TESTING=ON && cmake --build build -j",
            "",
        ])

    return "\n".join([
        "FROM python:3.12-slim",
        "",
        "RUN apt-get update && apt-get install -y --no-install-recommends \\",
        "    git \\",
        "    patch \\",
        "    && rm -rf /var/lib/apt/lists/*",
        "",
        "WORKDIR /app",
        clone_block,
        "RUN pip install --no-cache-dir pytest==8.4.1 pytest-json-ctrf==0.3.5",
        "RUN if [ -f /app/pyproject.toml ] || [ -f /app/setup.py ]; then pip install --no-cache-dir -e /app; fi",
        "",
    ])


def _sh_quote(val: str) -> str:
    return "'" + val.replace("'", "'\"'\"'") + "'"


def _build_solve_sh() -> str:
    return """#!/bin/bash
set -euo pipefail

cd /app
if ! git apply --whitespace=nowarn /solution/reference.patch; then
  patch -p1 --forward --batch < /solution/reference.patch
fi
"""


def _build_python_test_sh() -> str:
    return r"""#!/bin/bash
set -u

mkdir -p /logs/verifier

# When running with Harbor [verifier].environment_mode = "separate", restore agent /app snapshot
if [ -d /logs/artifacts/app ]; then
  rm -rf /app
  cp -a /logs/artifacts/app /app
fi

cd /app || { echo "0.0" > /logs/verifier/reward.txt; exit 0; }
export PYTHONPATH="/app/src:/app:${PYTHONPATH:-}"

# 1. Execute pass_to_pass baseline regression tests first.
# Per Innodata Harbor rubric: if any regression test fails, reward must be 0.0.
if [ -f /tests/pass_to_pass.json ]; then
  mapfile -t REGRESSION_TARGETS < <(python3 -c '
import json
with open("/tests/pass_to_pass.json", encoding="utf-8") as fh:
    items = json.load(fh)
for item in items:
    if isinstance(item, str) and item.strip():
        print(item.strip())
')
  if [ "${#REGRESSION_TARGETS[@]}" -gt 0 ]; then
    if ! pytest -q "${REGRESSION_TARGETS[@]}" > /logs/verifier/regression.log 2>&1; then
      cat /logs/verifier/regression.log || true
      echo "0.0" > /logs/verifier/reward.txt
      exit 0
    fi
  fi
fi

# 2. Execute fail_to_pass feature tests and compute exact share of passing tests.
mapfile -t FEATURE_TARGETS < <(python3 -c '
import json, pathlib
p = pathlib.Path("/tests/fail_to_pass.json")
if p.exists():
    items = json.loads(p.read_text(encoding="utf-8"))
    for item in items:
        if isinstance(item, str) and item.strip():
            print(item.strip())
')

if [ "${#FEATURE_TARGETS[@]}" -eq 0 ]; then
  FEATURE_TARGETS=(/tests)
fi

pytest --ctrf /logs/verifier/ctrf.json -rA "${FEATURE_TARGETS[@]}" > /logs/verifier/feature.log 2>&1 || true
cat /logs/verifier/feature.log || true

python3 - <<'PYEOF'
import json
from pathlib import Path

ctrf_path = Path("/logs/verifier/ctrf.json")
reward_path = Path("/logs/verifier/reward.txt")
if not ctrf_path.exists():
    reward_path.write_text("0.0\n", encoding="utf-8")
    raise SystemExit(0)

try:
    data = json.loads(ctrf_path.read_text(encoding="utf-8"))
    summary = data.get("results", {}).get("summary", {})
    tests = data.get("results", {}).get("tests", [])
    total = int(summary.get("tests") or len(tests) or 0)
    passed = int(summary.get("passed") or sum(1 for t in tests if t.get("status") == "passed") or 0)
    failed = int(summary.get("failed") or 0)
    other = int(summary.get("other") or 0)
    if total <= 0:
        reward = "0.0"
    elif passed == total and failed == 0 and other == 0:
        reward = "1.0"
    else:
        reward = f"{passed / total:.4f}".rstrip("0").rstrip(".") or "0.0"
        if reward in {"0", "1"}:
            reward = f"{reward}.0"
    reward_path.write_text(reward + "\n", encoding="utf-8")
except Exception:
    reward_path.write_text("0.0\n", encoding="utf-8")
PYEOF
"""


def _build_ts_test_sh() -> str:
    return """#!/bin/bash
set -u

mkdir -p /logs/verifier
if [ -d /logs/artifacts/app ]; then
  rm -rf /app
  cp -a /logs/artifacts/app /app
fi
cd /app || { echo "0.0" > /logs/verifier/reward.txt; exit 0; }
cp -f /tests/*.test.ts /app/ 2>/dev/null || true

if pnpm vitest run > /logs/verifier/feature.log 2>&1; then
  echo "1.0" > /logs/verifier/reward.txt
else
  echo "0.0" > /logs/verifier/reward.txt
fi
cat /logs/verifier/feature.log || true
"""


def _build_cpp_test_sh() -> str:
    return """#!/bin/bash
set -u

mkdir -p /logs/verifier
if [ -d /logs/artifacts/app ]; then
  rm -rf /app
  cp -a /logs/artifacts/app /app
fi
cd /app || { echo "0.0" > /logs/verifier/reward.txt; exit 0; }

if cmake --build build -j > /logs/verifier/build.log 2>&1 && ctest --test-dir build --output-on-failure > /logs/verifier/feature.log 2>&1; then
  echo "1.0" > /logs/verifier/reward.txt
else
  echo "0.0" > /logs/verifier/reward.txt
fi
cat /logs/verifier/feature.log || true
"""


def _chmod_exec(path: Path) -> None:
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def export_task_to_harbor(
    task_dir: str | Path,
    output_dir: str | Path,
    config: HarborExportConfig | None = None,
) -> Path:
    """Exports an on-disk CodeForge task directory into Harbor v0.25.x format."""
    cfg = config or HarborExportConfig()
    src_dir = Path(task_dir).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Task directory not found: {src_dir}")

    gen_pkg_file = src_dir / "generation-package.json"
    if gen_pkg_file.exists():
        gen_pkg = GenerationPackage.model_validate_json(gen_pkg_file.read_text(encoding="utf-8"))
        return export_package_to_harbor(gen_pkg, src_dir, output_dir, cfg)

    for candidate_name in ("package.json", "task.json", "task-package.json"):
        pkg_file = src_dir / candidate_name
        if pkg_file.exists():
            legacy_pkg = TaskPackage.model_validate_json(pkg_file.read_text(encoding="utf-8"))
            return _write_harbor_from_legacy_package(legacy_pkg, src_dir, Path(output_dir), cfg)

    raise FileNotFoundError(
        f"Expected generation-package.json, package.json, or task.json in {src_dir}"
    )


def export_package_to_harbor(
    pkg: GenerationPackage,
    source_task_dir: str | Path,
    output_dir: str | Path,
    config: HarborExportConfig | None = None,
) -> Path:
    """Exports a GenerationPackage + on-disk tests/patch to Harbor v0.25.x layout."""
    cfg = config or HarborExportConfig()
    src_dir = Path(source_task_dir).resolve()
    repo_spec = infer_repo_runtime_spec(
        repository_name=cfg.repository_slug or pkg.repository_name,
        repository_url=cfg.repository_url,
        language=cfg.language,
    )
    base_commit = (cfg.base_commit or pkg.repository_revision or "").strip()
    short_name = _sanitize_slug(pkg.task_spec.task_slug or pkg.task_id, fallback="coding-task")
    org = _sanitize_slug(cfg.org, fallback="codeforge")

    instruction_text = _build_instruction_md(
        title=pkg.task_spec.task_title,
        problem_statement=pkg.task_spec.problem_statement,
        expected_behavior=pkg.task_spec.expected_behavior,
        requirements=[f"[{r.id}] ({r.priority}) {r.description}" for r in pkg.task_spec.requirements],
        acceptance_criteria=[f"[{a.id}] {a.description}" for a in pkg.task_spec.acceptance_criteria],
        constraints=pkg.task_spec.constraints,
        out_of_scope=pkg.task_spec.out_of_scope,
    )

    patch_content = pkg.reference_patch.patch_content
    if not patch_content.strip():
        patch_file = src_dir / "reference.patch"
        if patch_file.exists():
            patch_content = patch_file.read_text(encoding="utf-8")

    feature_test_files: dict[str, str] = {}
    for rel_path, content in pkg.feature_tests.test_content.items():
        feature_test_files[Path(rel_path).name] = content

    regression_test_files: dict[str, str] = {}
    for rel_path, content in pkg.regression_tests.test_content.items():
        regression_test_files[Path(rel_path).name] = content

    # Also pick up on-disk feature/regression test files if any extra exist
    for disk_dir, bucket in (
        (src_dir / "feature-tests", feature_test_files),
        (src_dir / "regression-tests", regression_test_files),
    ):
        if disk_dir.is_dir():
            for fp in sorted(disk_dir.iterdir()):
                if fp.is_file() and fp.suffix in (".py", ".ts", ".js", ".cpp"):
                    bucket.setdefault(fp.name, fp.read_text(encoding="utf-8"))

    metadata = {
        "base_commit": base_commit,
        "repository": repo_spec["repo_url"],
        "repository_name": pkg.repository_name,
        "language": cfg.language or repo_spec["language"],
        "category": pkg.task_spec.task_category,
        "difficulty": pkg.task_spec.difficulty,
        "license": cfg.license_name or repo_spec["license"],
        "task_id": pkg.task_id,
        "candidate_id": pkg.candidate_id,
        "source_manifest_hash": pkg.repository_manifest_hash,
        "package_sha256": pkg.package_sha256,
    }
    keywords = list(dict.fromkeys([
        "coding-task-factory",
        _sanitize_slug(pkg.repository_name, "repo"),
        _sanitize_slug(pkg.task_spec.task_category, "feature"),
        _sanitize_slug(pkg.task_spec.difficulty, "medium"),
    ]))

    reg_targets = list(cfg.regression_tests) if cfg.regression_tests else list(
        repo_spec.get("default_regression_tests", [])
    )

    return _emit_harbor_directory(
        out_dir=Path(output_dir),
        package_name=f"{org}/{short_name}",
        version=cfg.version,
        description=pkg.task_spec.task_title,
        keywords=keywords,
        author_name=cfg.author_name,
        author_email=cfg.author_email,
        metadata=metadata,
        instruction_text=instruction_text,
        patch_content=patch_content,
        feature_test_files=feature_test_files,
        regression_test_files=regression_test_files,
        repo_regression_targets=reg_targets,
        repo_url=repo_spec["repo_url"],
        base_commit=base_commit,
        language=cfg.language or repo_spec["language"],
        verifier_mode=cfg.verifier_mode,
        timeout_sec=cfg.timeout_sec,
    )


def _write_harbor_from_legacy_package(
    pkg: TaskPackage,
    src_dir: Path,
    out_dir: Path,
    cfg: HarborExportConfig,
) -> Path:
    repo_name = cfg.repository_slug or "repository"
    repo_spec = infer_repo_runtime_spec(
        repository_name=repo_name,
        repository_url=cfg.repository_url,
        language=cfg.language,
    )
    base_commit = (cfg.base_commit or pkg.task.starting_revision or "").strip()
    org = _sanitize_slug(cfg.org, fallback="codeforge")
    short_name = _sanitize_slug(pkg.task.task_id, fallback="coding-task")

    instruction_text = _build_instruction_md(
        title=pkg.task.title,
        problem_statement=pkg.task.problem_statement,
        expected_behavior="",
        requirements=pkg.task.requirements,
        acceptance_criteria=pkg.task.acceptance_criteria,
        constraints=pkg.task.constraints,
        out_of_scope=[],
    )

    patch_content = ""
    if pkg.reference_patch:
        p = src_dir / pkg.reference_patch
        if p.exists():
            patch_content = p.read_text(encoding="utf-8")

    feature_files: dict[str, str] = {}
    regression_files: dict[str, str] = {}
    tests_root = src_dir / (pkg.tests_path or "tests")
    if tests_root.is_dir():
        for tf in sorted(tests_root.iterdir()):
            if tf.is_file() and tf.suffix in (".py", ".ts", ".js", ".cpp"):
                if "regression" in tf.name.lower():
                    regression_files[tf.name] = tf.read_text(encoding="utf-8")
                else:
                    feature_files[tf.name] = tf.read_text(encoding="utf-8")

    metadata = {
        "base_commit": base_commit,
        "repository": repo_spec["repo_url"],
        "repository_name": repo_name,
        "language": cfg.language or repo_spec["language"],
        "category": "feature_development",
        "difficulty": pkg.task.difficulty,
        "license": cfg.license_name or repo_spec["license"],
        "task_id": pkg.task.task_id,
    }
    reg_targets = list(cfg.regression_tests) if cfg.regression_tests else list(
        repo_spec.get("default_regression_tests", [])
    )

    return _emit_harbor_directory(
        out_dir=out_dir,
        package_name=f"{org}/{short_name}",
        version=cfg.version,
        description=pkg.task.title,
        keywords=["coding-task-factory", _sanitize_slug(repo_name, "repo"), pkg.task.difficulty],
        author_name=cfg.author_name,
        author_email=cfg.author_email,
        metadata=metadata,
        instruction_text=instruction_text,
        patch_content=patch_content,
        feature_test_files=feature_files,
        regression_test_files=regression_files,
        repo_regression_targets=reg_targets,
        repo_url=repo_spec["repo_url"],
        base_commit=base_commit,
        language=cfg.language or repo_spec["language"],
        verifier_mode=cfg.verifier_mode,
        timeout_sec=cfg.timeout_sec,
    )


def _emit_harbor_directory(
    *,
    out_dir: Path,
    package_name: str,
    version: str,
    description: str,
    keywords: list[str],
    author_name: str,
    author_email: str | None,
    metadata: dict[str, str],
    instruction_text: str,
    patch_content: str,
    feature_test_files: dict[str, str],
    regression_test_files: dict[str, str],
    repo_regression_targets: list[str],
    repo_url: str,
    base_commit: str,
    language: str,
    verifier_mode: str,
    timeout_sec: float,
) -> Path:
    dest = out_dir.resolve()
    env_dir = dest / "environment"
    sol_dir = dest / "solution"
    tests_dir = dest / "tests"
    env_dir.mkdir(parents=True, exist_ok=True)
    sol_dir.mkdir(parents=True, exist_ok=True)
    tests_dir.mkdir(parents=True, exist_ok=True)

    (dest / "instruction.md").write_text(instruction_text, encoding="utf-8")
    (dest / "task.toml").write_text(
        _build_task_toml(
            package_name=package_name,
            version=version,
            description=description,
            keywords=keywords,
            author_name=author_name,
            author_email=author_email,
            metadata=metadata,
            verifier_mode=verifier_mode,
            timeout_sec=timeout_sec,
        ),
        encoding="utf-8",
    )
    (dest / ".gitignore").write_text("__pycache__/\n*.pyc\n.DS_Store\n", encoding="utf-8")
    (dest / "README.md").write_text(
        f"# {package_name}\n\n{description}\n\n"
        f"- **Base Commit:** `{base_commit}`\n"
        f"- **Repository:** {repo_url}\n"
        f"- **Harbor Schema:** `1.4` (`harbor==0.25.*`)\n",
        encoding="utf-8",
    )

    (env_dir / "Dockerfile").write_text(
        _build_dockerfile(repo_url=repo_url, base_commit=base_commit, language=language),
        encoding="utf-8",
    )

    (sol_dir / "reference.patch").write_text(
        patch_content.rstrip("\n") + ("\n" if patch_content.strip() else ""),
        encoding="utf-8",
    )
    solve_sh = sol_dir / "solve.sh"
    solve_sh.write_text(_build_solve_sh(), encoding="utf-8")
    _chmod_exec(solve_sh)

    fail_to_pass_ids: list[str] = []
    for fname, content in sorted(feature_test_files.items()):
        fp = tests_dir / fname
        fp.write_text(content, encoding="utf-8")
        if fp.suffix == ".py":
            fail_to_pass_ids.extend(_extract_python_test_node_ids(fp, rel_prefix="/tests"))
        else:
            fail_to_pass_ids.append(f"/tests/{fname}")

    pass_to_pass_ids: list[str] = list(repo_regression_targets)
    for fname, content in sorted(regression_test_files.items()):
        fp = tests_dir / fname
        fp.write_text(content, encoding="utf-8")
        if fp.suffix == ".py":
            pass_to_pass_ids.extend(_extract_python_test_node_ids(fp, rel_prefix="/tests"))
        else:
            pass_to_pass_ids.append(f"/tests/{fname}")

    (tests_dir / "fail_to_pass.json").write_text(
        json.dumps(fail_to_pass_ids, indent=2) + "\n", encoding="utf-8"
    )
    (tests_dir / "pass_to_pass.json").write_text(
        json.dumps(pass_to_pass_ids, indent=2) + "\n", encoding="utf-8"
    )

    test_sh = tests_dir / "test.sh"
    if language == "typescript":
        test_sh.write_text(_build_ts_test_sh(), encoding="utf-8")
    elif language == "cpp":
        test_sh.write_text(_build_cpp_test_sh(), encoding="utf-8")
    else:
        test_sh.write_text(_build_python_test_sh(), encoding="utf-8")
    _chmod_exec(test_sh)

    logger.info(f"Exported Harbor v0.25.x task package '{package_name}' to {dest}")
    return dest
