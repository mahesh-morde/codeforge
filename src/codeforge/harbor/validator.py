"""
Static & runtime validation helpers for Harbor v0.25.x task packages.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib
from typing import Any

from pydantic import BaseModel, Field


class HarborLintIssue(BaseModel):
    rule: str
    path: str
    message: str


class HarborValidationSummary(BaseModel):
    task_dir: str
    is_valid_structure: bool
    base_commit: str | None = None
    package_name: str | None = None
    fail_to_pass_count: int = 0
    pass_to_pass_count: int = 0
    issues: list[HarborLintIssue] = Field(default_factory=list)


_ORG_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def validate_harbor_task_dir(task_dir: str | Path) -> HarborValidationSummary:
    """Performs strict static schema & layout validation for Harbor v0.25.x packages."""
    root = Path(task_dir).resolve()
    issues: list[HarborLintIssue] = []

    def add_issue(rule: str, path: Path, msg: str) -> None:
        issues.append(HarborLintIssue(rule=rule, path=str(path), message=msg))

    if not root.is_dir():
        add_issue("missing-dir", root, "Harbor task directory does not exist.")
        return HarborValidationSummary(task_dir=str(root), is_valid_structure=False, issues=issues)

    # 1. Required files & directories
    instr = root / "instruction.md"
    if not instr.is_file() or not instr.read_text(encoding="utf-8").strip():
        add_issue("invalid-task-files", instr, "instruction.md is missing or empty.")

    dockerfile = root / "environment" / "Dockerfile"
    if not dockerfile.is_file() or not dockerfile.read_text(encoding="utf-8").strip():
        add_issue("invalid-task-files", dockerfile, "environment/Dockerfile is missing or empty.")

    solve_sh = root / "solution" / "solve.sh"
    if not solve_sh.is_file() or not solve_sh.read_text(encoding="utf-8").strip():
        add_issue("invalid-task-files", solve_sh, "solution/solve.sh is missing or empty.")
    elif not os.access(solve_sh, os.X_OK):
        add_issue("non-executable-script", solve_sh, "solution/solve.sh must be executable (+x).")

    test_sh = root / "tests" / "test.sh"
    if not test_sh.is_file() or not test_sh.read_text(encoding="utf-8").strip():
        add_issue("invalid-task-files", test_sh, "tests/test.sh is missing or empty.")
    elif not os.access(test_sh, os.X_OK):
        add_issue("non-executable-script", test_sh, "tests/test.sh must be executable (+x).")

    f2p_file = root / "tests" / "fail_to_pass.json"
    p2p_file = root / "tests" / "pass_to_pass.json"
    f2p_count = 0
    p2p_count = 0

    for label, jf in (("fail_to_pass.json", f2p_file), ("pass_to_pass.json", p2p_file)):
        if not jf.is_file():
            add_issue("missing-test-index", jf, f"tests/{label} is required.")
        else:
            try:
                arr = json.loads(jf.read_text(encoding="utf-8"))
                if not isinstance(arr, list):
                    add_issue("invalid-test-index", jf, f"tests/{label} must be a JSON array.")
                elif label == "fail_to_pass.json":
                    f2p_count = len(arr)
                    if f2p_count == 0:
                        add_issue("empty-fail-to-pass", jf, "tests/fail_to_pass.json must list >= 1 feature test.")
                else:
                    p2p_count = len(arr)
            except Exception as exc:
                add_issue("invalid-json", jf, f"tests/{label} invalid JSON: {exc}")

    # 2. task.toml validation
    toml_path = root / "task.toml"
    base_commit: str | None = None
    pkg_name: str | None = None
    if not toml_path.is_file():
        add_issue("invalid-task-files", toml_path, "task.toml is missing.")
    else:
        try:
            parsed = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            task_sec = parsed.get("task") or {}
            pkg_name = task_sec.get("name")
            if not isinstance(pkg_name, str) or not _ORG_NAME_RE.match(pkg_name) or ".." in pkg_name:
                add_issue("invalid-task-config", toml_path, "task.name must follow 'org/name' format.")
            meta_sec = parsed.get("metadata") or {}
            base_commit = meta_sec.get("base_commit")
            if not isinstance(base_commit, str) or not _SHA40_RE.match(base_commit):
                add_issue(
                    "invalid-base-commit",
                    toml_path,
                    "metadata.base_commit must be a 40-character hexadecimal git commit SHA.",
                )
            verifier_sec = parsed.get("verifier") or {}
            if not isinstance(verifier_sec, dict) or verifier_sec.get("environment_mode") not in ("separate", "shared"):
                add_issue(
                    "invalid-verifier-mode",
                    toml_path,
                    "verifier.environment_mode must be 'separate' or 'shared'.",
                )
        except Exception as exc:
            add_issue("invalid-task-config", toml_path, f"Malformed task.toml: {exc}")

    return HarborValidationSummary(
        task_dir=str(root),
        is_valid_structure=len(issues) == 0,
        base_commit=base_commit,
        package_name=pkg_name,
        fail_to_pass_count=f2p_count,
        pass_to_pass_count=p2p_count,
        issues=issues,
    )


def find_harbor_executable() -> str | None:
    """Locates the Harbor CLI binary on PATH or standard venv locations."""
    found = shutil.which("harbor")
    if found:
        return found
    for cand in (
        Path("/tmp/harbor_venv/bin/harbor"),
        Path.home() / ".local" / "bin" / "harbor",
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def run_harbor_cli_lint(task_dir: str | Path) -> dict[str, Any]:
    """Executes `harbor lint <task_dir>` if Harbor CLI is installed."""
    harbor_bin = find_harbor_executable()
    if not harbor_bin:
        return {"available": False, "passed": None, "output": "Harbor CLI not installed."}
    proc = subprocess.run(
        [harbor_bin, "lint", str(Path(task_dir).resolve())],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {
        "available": True,
        "passed": proc.returncode == 0,
        "exit_code": proc.returncode,
        "output": (proc.stdout + "\n" + proc.stderr).strip(),
    }


def run_harbor_run_matrix(
    task_dir: str | Path,
    out_root: str | Path,
) -> dict[str, Any]:
    """Runs Harbor `nop` (expected 0.0) and `oracle` (expected 1.0) container verification."""
    harbor_bin = find_harbor_executable()
    if not harbor_bin:
        return {"available": False, "passed": False, "error": "Harbor CLI not installed."}

    task_path = Path(task_dir).resolve()
    out_dir = Path(out_root).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {"available": True}

    for agent_name in ("nop", "oracle"):
        agent_out = out_dir / agent_name
        cmd = [
            harbor_bin,
            "run",
            "-p",
            str(task_path),
            "-a",
            agent_name,
            "-k",
            "1",
            "-o",
            str(agent_out),
            "--no-delete",
            "-y",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        results[agent_name] = {
            "command": " ".join(cmd),
            "exit_code": proc.returncode,
            "stdout_tail": proc.stdout[-1500:],
            "stderr_tail": proc.stderr[-1500:],
        }

    results["passed"] = (
        results.get("nop", {}).get("exit_code") == 0
        and results.get("oracle", {}).get("exit_code") == 0
    )
    return results
