"""
Task Presenter for CodeForge Evaluation Engine.
Enforces the critical security boundary: constructs public, candidate-facing
task specifications while strictly isolating reference patches, hidden tests,
and private evaluation artifacts.
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from codeforge.evaluation.exceptions import TaskIneligibleError
from codeforge.evaluation.models import CandidateTaskPackage


@dataclass
class HiddenEvaluationArtifacts:
    """
    Private artifacts reserved exclusively for the trusted evaluator.
    NEVER passed to coding agents, candidate workspaces, or agent prompts.
    """
    task_id: str
    reference_patch: str
    test_files: dict[str, str] = field(default_factory=dict)
    test_command: str = "pytest"
    baseline_test_command: str | None = None
    runtime: str = "python:3.11-slim"
    metadata: dict[str, Any] = field(default_factory=dict)


class TaskPresenter:
    """
    Constructs sanitized, candidate-facing TaskPackage instances from raw benchmark
    task package directories or assembled dataset directories.
    """

    def prepare(
        self,
        task_dir: Path,
        repo_dir: Path | None = None,
    ) -> tuple[CandidateTaskPackage, HiddenEvaluationArtifacts]:
        """
        Parses task artifacts and returns (public_candidate_pkg, private_hidden_artifacts).
        Guarantees that public_candidate_pkg contains no hidden tests or reference diffs.
        """
        task_path = Path(task_dir).resolve()
        if not task_path.exists() or not task_path.is_dir():
            raise TaskIneligibleError(f"Task directory does not exist: {task_path}")

        # 1. Locate and parse manifest / task specification
        manifest_file = None
        for candidate_name in ["task.json", "package.json", "task-package.json", "generation-package.json"]:
            p = task_path / candidate_name
            if p.exists() and p.is_file():
                manifest_file = p
                break

        if not manifest_file:
            raise TaskIneligibleError(f"No valid task manifest found in: {task_path}")

        manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))

        # Extract task spec fields
        task_id = manifest_data.get("task_id", task_path.name)
        spec = manifest_data.get("task_spec", manifest_data.get("task", manifest_data))

        problem_statement = spec.get("problem_statement") or spec.get("description") or ""
        requirements = spec.get("requirements", [])
        acceptance_criteria = spec.get("acceptance_criteria", [])
        constraints = spec.get("constraints", [])
        difficulty = spec.get("difficulty", "medium")
        runtime = manifest_data.get("runtime", spec.get("runtime", "python:3.11-slim"))
        repo_commit_sha = manifest_data.get("commit_sha", spec.get("commit_sha", "HEAD"))
        build_instructions = spec.get("build_instructions") or manifest_data.get("build_instructions")

        # 2. Extract public available files (files to be inspected or edited)
        files_available: list[str] = []
        if "target_files" in spec:
            files_available.extend(spec["target_files"])
        elif "files" in spec:
            files_available.extend(spec["files"])
        elif repo_dir and repo_dir.exists():
            for f in repo_dir.glob("src/**/*"):
                if f.is_file() and not f.name.startswith("."):
                    files_available.append(str(f.relative_to(repo_dir)))

        # 3. Load private reference patch
        reference_patch = ""
        ref_patch_file = task_path / "reference.patch"
        if ref_patch_file.exists():
            reference_patch = ref_patch_file.read_text(encoding="utf-8", errors="replace")
        elif "reference_patch" in manifest_data:
            rp_val = manifest_data["reference_patch"]
            if isinstance(rp_val, str) and (task_path / rp_val).exists():
                reference_patch = (task_path / rp_val).read_text(encoding="utf-8", errors="replace")
            elif isinstance(rp_val, dict) and "diff" in rp_val:
                reference_patch = rp_val["diff"]

        # 4. Load private hidden test files
        test_files: dict[str, str] = {}
        tests_dir = task_path / (manifest_data.get("tests_path") or "tests")
        if not tests_dir.exists():
            tests_dir = task_path / "feature-tests"
        if tests_dir.exists() and tests_dir.is_dir():
            for tf in tests_dir.rglob("*"):
                if tf.is_file() and not tf.name.startswith("."):
                    rel_name = tf.relative_to(tests_dir).as_posix()
                    test_files[rel_name] = tf.read_text(encoding="utf-8", errors="replace")

        test_command = manifest_data.get("test_command", "pytest")
        baseline_test_command = manifest_data.get("baseline_test_command")

        # 5. Construct public CandidateTaskPackage
        # SECURITY INVARIANT: Absolutely zero hidden tests, zero patch diffs, zero internal answer keys
        candidate_pkg = CandidateTaskPackage(
            task_id=task_id,
            problem_statement=problem_statement,
            requirements=requirements,
            acceptance_criteria=acceptance_criteria,
            constraints=constraints,
            difficulty=difficulty,
            runtime=runtime,
            repo_commit_sha=repo_commit_sha,
            build_instructions=build_instructions,
            files_available=files_available,
            metadata={
                "task_category": spec.get("category", "feature"),
                "language": spec.get("language", "python"),
            },
        )

        hidden_artifacts = HiddenEvaluationArtifacts(
            task_id=task_id,
            reference_patch=reference_patch,
            test_files=test_files,
            test_command=test_command,
            baseline_test_command=baseline_test_command,
            runtime=runtime,
            metadata={
                "has_reference_patch": bool(reference_patch.strip()),
                "test_file_count": len(test_files),
            },
        )

        return candidate_pkg, hidden_artifacts
