"""
Generic Command-Line Coding Agent Adapter for CodeForge.
Invokes an external coding-agent executable via secure subprocess execution.
Enforces strict argument array semantics, timeout bounding, and environment scrubbing.
"""

from pathlib import Path
import os
import shutil
import subprocess
import time

from codeforge.evaluation.agent_protocol import BaseAgentAdapter
from codeforge.evaluation.models import (
    AgentExecutionResult,
    AgentInvocationConfig,
    AgentType,
    CandidateTaskPackage,
)
from codeforge.evaluation.policy import EvaluationPolicy


class GenericCommandAgent(BaseAgentAdapter):
    """
    Adapter that executes an external coding-agent CLI tool.
    Never uses shell=True; passes sanitized environment and enforces timeouts.
    """

    def __init__(
        self,
        agent_id: str = "command",
        name: str = "Generic Command-Line Coding Agent",
        version: str = "1.0.0",
        description: str = "Adapter for external command-line coding agents.",
        executable_path: str | None = None,
        default_args: list[str] | None = None,
    ):
        self._agent_id = agent_id
        self._name = name
        self._version = version
        self.description = description
        self.executable_path = executable_path
        self.default_args = default_args or []
        self.capabilities = [
            "subprocess_isolation",
            "argument_arrays",
            "environment_sanitization",
            "workspace_diff_capture",
        ]

    @property
    def agent_id(self) -> str:
        return self._agent_id

    @property
    def name(self) -> str:
        return self._name

    @property
    def version(self) -> str:
        return self._version

    @property
    def agent_type(self) -> AgentType:
        return AgentType.COMMAND

    @property
    def is_mock(self) -> bool:
        return False

    def execute(
        self,
        task: CandidateTaskPackage,
        workspace_dir: Path,
        config: AgentInvocationConfig,
        policy: EvaluationPolicy,
    ) -> AgentExecutionResult:
        """
        Invokes external command agent against the candidate workspace.
        """
        # 1. Determine executable and arguments
        cmd_args: list[str] = []
        if config.command:
            cmd_args = list(config.command)
        elif self.executable_path:
            cmd_args = [self.executable_path] + list(self.default_args)
        else:
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=127,
                stdout="",
                stderr="No executable path or command configured for GenericCommandAgent.",
                duration_seconds=0.0,
                timed_out=False,
                error_message="Command agent executable is not configured.",
                patch_diff=None,
                metadata={"is_mock": False},
            )

        executable = cmd_args[0]
        # Verify executable exists
        resolved_exe = shutil.which(executable)
        if not resolved_exe and not Path(executable).exists():
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=127,
                stdout="",
                stderr=f"Executable not found on PATH or disk: {executable}",
                duration_seconds=0.0,
                timed_out=False,
                error_message=f"Executable not found: {executable}",
                patch_diff=None,
                metadata={"executable": executable, "is_mock": False},
            )

        # 2. Prepare task specification prompt file in workspace
        prompt_file = workspace_dir / ".codeforge_task_prompt.md"
        prompt_content = (
            f"# Coding Task: {task.task_id}\n\n"
            f"## Problem Statement\n{task.problem_statement}\n\n"
            "## Requirements\n" + "\n".join(f"- {r}" for r in task.requirements) + "\n\n"
            "## Acceptance Criteria\n" + "\n".join(f"- {a}" for a in task.acceptance_criteria) + "\n\n"
            "## Constraints\n" + "\n".join(f"- {c}" for c in task.constraints) + "\n"
        )
        prompt_file.write_text(prompt_content, encoding="utf-8")

        # 3. Sanitize Environment
        timeout = policy.validate_timeout(config.timeout_seconds)
        clean_env = policy.sanitize_environment(
            base_env=dict(os.environ),
            extra_env=config.extra_env,
        )

        # 4. Execute Subprocess (NO shell=True)
        start_time = time.monotonic()
        try:
            proc = subprocess.run(
                cmd_args,
                cwd=str(workspace_dir),
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
            )
            duration = time.monotonic() - start_time
            stdout = proc.stdout[: policy.max_output_capture_bytes]
            stderr = proc.stderr[: policy.max_output_capture_bytes]

            # Collect patch produced by agent
            patch_diff = self._extract_candidate_patch(workspace_dir, stdout)

            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=proc.returncode,
                stdout=stdout,
                stderr=stderr,
                duration_seconds=round(duration, 3),
                timed_out=False,
                error_message=None if proc.returncode == 0 else f"Process exited with {proc.returncode}",
                patch_diff=patch_diff,
                metadata={
                    "command": [os.path.basename(cmd_args[0])] + cmd_args[1:],
                    "is_mock": False,
                },
            )

        except subprocess.TimeoutExpired as exc:
            duration = time.monotonic() - start_time
            stdout_out = (exc.stdout or "")[: policy.max_output_capture_bytes]
            stderr_out = (exc.stderr or "")[: policy.max_output_capture_bytes]
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=124,
                stdout=stdout_out,
                stderr=stderr_out,
                duration_seconds=round(duration, 3),
                timed_out=True,
                error_message=f"Agent exceeded execution timeout of {timeout}s",
                patch_diff=None,
                metadata={"is_mock": False},
            )
        except Exception as exc:
            duration = time.monotonic() - start_time
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=1,
                stdout="",
                stderr=str(exc),
                duration_seconds=round(duration, 3),
                timed_out=False,
                error_message=f"Subprocess invocation failed: {exc}",
                patch_diff=None,
                metadata={"is_mock": False},
            )
        finally:
            if prompt_file.exists():
                try:
                    prompt_file.unlink()
                except OSError:
                    pass

    def _extract_candidate_patch(self, workspace_dir: Path, stdout: str) -> str | None:
        """
        Attempts to collect patch from:
        1. candidate.patch or patch.diff file in workspace.
        2. Git status/diff of modified files in workspace.
        3. stdout containing unified diff block.
        """
        # Check explicit patch files
        for candidate_name in ["candidate.patch", "patch.diff", "changes.patch"]:
            p = workspace_dir / candidate_name
            if p.exists() and p.is_file():
                content = p.read_text(encoding="utf-8", errors="replace").strip()
                if content:
                    return content

        # Check git diff in workspace
        try:
            diff_proc = subprocess.run(
                ["git", "diff", "HEAD"],
                cwd=str(workspace_dir),
                capture_output=True,
                text=True,
                timeout=15,
                shell=False,
            )
            if diff_proc.returncode == 0 and diff_proc.stdout.strip():
                return diff_proc.stdout.strip()
        except Exception:
            pass

        # Check stdout for diff markers
        if "--- " in stdout and "+++ " in stdout and "@@ " in stdout:
            # Extract diff portion
            lines = stdout.splitlines()
            diff_lines: list[str] = []
            capturing = False
            for line in lines:
                if line.startswith("--- "):
                    capturing = True
                if capturing:
                    diff_lines.append(line)
            if diff_lines:
                return "\n".join(diff_lines)

        return None
