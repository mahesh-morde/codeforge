"""
Deterministic Mock Coding Agent Adapter for CodeForge.
Used for offline testing, verification, and reproducible evaluation demonstrations.
NEVER presented as real AI coding agent performance.
"""

from pathlib import Path
import time

from codeforge.evaluation.agent_protocol import BaseAgentAdapter
from codeforge.evaluation.models import (
    AgentExecutionResult,
    AgentInvocationConfig,
    AgentType,
    CandidateTaskPackage,
)
from codeforge.evaluation.policy import EvaluationPolicy


class MockAgent(BaseAgentAdapter):
    """
    Offline deterministic agent for testing and verification.
    Simulates various agent behaviors and edge cases without network calls or API keys.
    """

    def __init__(
        self,
        agent_id: str = "mock",
        name: str = "CodeForge Deterministic Mock Agent",
        version: str = "1.0.0",
        description: str = "Synthetic mock adapter for offline testing and verification.",
        predefined_patch: str | None = None,
    ):
        self._agent_id = agent_id
        self._name = name
        self._version = version
        self.description = description
        self.predefined_patch = predefined_patch
        self.capabilities = [
            "offline_simulation",
            "deterministic_patch_injection",
            "scenario_testing",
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
        return AgentType.MOCK

    @property
    def is_mock(self) -> bool:
        return True

    def execute(
        self,
        task: CandidateTaskPackage,
        workspace_dir: Path,
        config: AgentInvocationConfig,
        policy: EvaluationPolicy,
    ) -> AgentExecutionResult:
        """
        Executes mock simulation based on config.mock_scenario or default scenario.
        Supported scenarios:
        - 'correct': returns a working candidate patch (or predefined_patch).
        - 'incorrect': returns a syntactically valid patch that fails tests.
        - 'timeout': simulates an execution timeout.
        - 'error': simulates agent crash / non-zero exit code.
        - 'malformed_patch': returns invalid diff text.
        """
        start_time = time.monotonic()
        scenario = config.mock_scenario or "correct"

        # 1. Timeout Scenario
        if scenario == "timeout":
            duration = min(0.1, float(config.timeout_seconds))
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=124,
                stdout="Simulated agent timeout exceeded.",
                stderr="Agent timed out.",
                duration_seconds=duration,
                timed_out=True,
                error_message=f"Agent exceeded timeout of {config.timeout_seconds}s.",
                patch_diff=None,
                metadata={"scenario": "timeout", "is_mock": True},
            )

        # 2. Error Scenario
        if scenario == "error":
            duration = 0.05
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=1,
                stdout="Initializing agent...\nUnexpected internal failure.",
                stderr="RuntimeError: Failed to generate patch.",
                duration_seconds=duration,
                timed_out=False,
                error_message="Agent process exited with return code 1.",
                patch_diff=None,
                metadata={"scenario": "error", "is_mock": True},
            )

        # 3. Malformed Patch Scenario
        if scenario == "malformed_patch":
            duration = 0.05
            garbage_patch = "+++ NOT A VALID PATCH +++\nINVALID HEADER\n<<< ERROR >>>\n"
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=0,
                stdout="Agent produced candidate patch.",
                stderr="",
                duration_seconds=duration,
                timed_out=False,
                patch_diff=garbage_patch,
                metadata={"scenario": "malformed_patch", "is_mock": True},
            )

        # 4. Incorrect Patch Scenario
        if scenario == "incorrect":
            duration = 0.05
            target_file = task.files_available[0] if task.files_available else "app.py"
            incorrect_patch = (
                f"--- a/{target_file}\n"
                f"+++ b/{target_file}\n"
                "@@ -1,2 +1,3 @@\n"
                " # Modified by mock agent (deliberate bug)\n"
                "+raise RuntimeError('Deliberately broken by mock agent')\n"
            )
            return AgentExecutionResult(
                agent_id=self.agent_id,
                exit_code=0,
                stdout=f"Applied incorrect change to {target_file}.",
                stderr="",
                duration_seconds=duration,
                timed_out=False,
                patch_diff=incorrect_patch,
                metadata={"scenario": "incorrect", "is_mock": True},
            )

        # 5. Correct Patch Scenario (Default)
        duration = 0.05
        patch_text = self.predefined_patch
        if not patch_text and "patch" in config.sampling_params:
            patch_text = config.sampling_params["patch"]

        if not patch_text:
            # Fallback synthetic patch: create or append candidate file cleanly
            target_file = task.files_available[0] if task.files_available else "app.py"
            patch_text = (
                f"--- /dev/null\n"
                f"+++ b/{target_file}\n"
                "@@ -0,0 +1,2 @@\n"
                "+# Solved candidate change\n"
                "+def solution(): return True\n"
            )

        return AgentExecutionResult(
            agent_id=self.agent_id,
            exit_code=0,
            stdout=f"Agent successfully produced candidate patch for task {task.task_id}.",
            stderr="",
            duration_seconds=duration,
            timed_out=False,
            patch_diff=patch_text,
            metadata={"scenario": "correct", "is_mock": True},
        )
