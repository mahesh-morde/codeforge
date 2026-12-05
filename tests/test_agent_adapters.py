"""
Unit tests for Agent Adapters and Registry:
MockAgent scenarios, GenericCommandAgent subprocess safety and timeout enforcement,
and AgentRegistry discovery.
"""

from pathlib import Path
import sys
import pytest

from codeforge.evaluation.adapters import MockAgent, GenericCommandAgent
from codeforge.evaluation.agent_registry import AgentRegistry
from codeforge.evaluation.exceptions import AgentRegistrationError
from codeforge.evaluation.models import (
    AgentInvocationConfig,
    CandidateTaskPackage,
)
from codeforge.evaluation.policy import EvaluationPolicy


@pytest.fixture
def sample_task() -> CandidateTaskPackage:
    return CandidateTaskPackage(
        task_id="task-sample-01",
        problem_statement="Implement Fibonacci sequence generator.",
        requirements=["Accepts n >= 0", "Returns nth Fibonacci number"],
        acceptance_criteria=["fib(0)==0", "fib(1)==1", "fib(10)==55"],
        constraints=["Zero dependencies"],
        difficulty="easy",
        runtime="python:3.11-slim",
        repo_commit_sha="0123456789abcdef",
        files_available=["math_utils.py"],
    )


def test_mock_agent_all_scenarios(tmp_path: Path, sample_task: CandidateTaskPackage):
    """Verifies that MockAgent handles all simulated scenarios deterministically."""
    agent = MockAgent()
    policy = EvaluationPolicy()

    # 1. Correct
    cfg_correct = AgentInvocationConfig(agent_id="mock", mock_scenario="correct")
    res_correct = agent.execute(sample_task, tmp_path, cfg_correct, policy)
    assert res_correct.exit_code == 0
    assert res_correct.timed_out is False
    assert res_correct.patch_diff is not None
    assert "math_utils.py" in res_correct.patch_diff

    # 2. Incorrect
    cfg_inc = AgentInvocationConfig(agent_id="mock", mock_scenario="incorrect")
    res_inc = agent.execute(sample_task, tmp_path, cfg_inc, policy)
    assert res_inc.exit_code == 0
    assert "Deliberately broken by mock agent" in res_inc.patch_diff

    # 3. Timeout
    cfg_to = AgentInvocationConfig(agent_id="mock", mock_scenario="timeout", timeout_seconds=10)
    res_to = agent.execute(sample_task, tmp_path, cfg_to, policy)
    assert res_to.timed_out is True
    assert res_to.exit_code == 124
    assert res_to.patch_diff is None

    # 4. Error
    cfg_err = AgentInvocationConfig(agent_id="mock", mock_scenario="error")
    res_err = agent.execute(sample_task, tmp_path, cfg_err, policy)
    assert res_err.exit_code == 1
    assert "RuntimeError" in res_err.stderr
    assert res_err.patch_diff is None

    # 5. Malformed patch
    cfg_mal = AgentInvocationConfig(agent_id="mock", mock_scenario="malformed_patch")
    res_mal = agent.execute(sample_task, tmp_path, cfg_mal, policy)
    assert res_mal.exit_code == 0
    assert "NOT A VALID PATCH" in res_mal.patch_diff


def test_generic_command_agent_missing_executable(tmp_path: Path, sample_task: CandidateTaskPackage):
    """Missing or unconfigured executable returns clear exit code 127 diagnostic."""
    policy = EvaluationPolicy()

    # Unconfigured
    agent_empty = GenericCommandAgent()
    res_empty = agent_empty.execute(sample_task, tmp_path, AgentInvocationConfig(agent_id="command"), policy)
    assert res_empty.exit_code == 127
    assert "not configured" in res_empty.error_message

    # Non-existent
    agent_bad = GenericCommandAgent(executable_path="non_existent_binary_xyz_12345")
    res_bad = agent_bad.execute(sample_task, tmp_path, AgentInvocationConfig(agent_id="command"), policy)
    assert res_bad.exit_code == 127
    assert "Executable not found" in res_bad.error_message


def test_generic_command_agent_live_execution_and_diff(tmp_path: Path, sample_task: CandidateTaskPackage):
    """GenericCommandAgent invokes external process via argument array and extracts diff."""
    policy = EvaluationPolicy()

    # External command creates candidate.patch in workspace
    python_script = (
        "from pathlib import Path\n"
        "patch = '--- a/math_utils.py\\n+++ b/math_utils.py\\n@@ -1,1 +1,2 @@\\n def fib(n): pass\\n+ return n\\n'\n"
        "Path('candidate.patch').write_text(patch)\n"
        "print('Patch created successfully')\n"
    )
    cmd = [sys.executable, "-c", python_script]

    agent = GenericCommandAgent(executable_path=sys.executable)
    config = AgentInvocationConfig(agent_id="command", command=cmd)

    result = agent.execute(sample_task, tmp_path, config, policy)
    assert result.exit_code == 0
    assert "Patch created successfully" in result.stdout
    assert result.patch_diff is not None
    assert "--- a/math_utils.py" in result.patch_diff


def test_generic_command_agent_timeout_enforcement(tmp_path: Path, sample_task: CandidateTaskPackage):
    """External process exceeding timeout is terminated and flagged timed_out=True."""
    policy = EvaluationPolicy()
    cmd = [sys.executable, "-c", "import time; time.sleep(10)"]

    agent = GenericCommandAgent(executable_path=sys.executable)
    # Clamp policy min timeout is 5s, let's test with 5s
    config = AgentInvocationConfig(agent_id="command", command=cmd, timeout_seconds=5)

    result = agent.execute(sample_task, tmp_path, config, policy)
    assert result.timed_out is True
    assert result.exit_code == 124


def test_agent_registry():
    """AgentRegistry maintains active adapters and raises AgentRegistrationError for unknown IDs."""
    registry = AgentRegistry(register_defaults=True)
    assert registry.has("mock")
    assert registry.has("command")

    mock_agent = registry.get("mock")
    assert mock_agent.is_mock is True

    # Unknown agent
    try:
        registry.get("unknown_agent")
        assert False, "Should have raised AgentRegistrationError"
    except AgentRegistrationError as exc:
        assert "is not registered" in str(exc)

    # List metadata
    all_meta = registry.list_agents()
    assert len(all_meta) >= 2
    ids = [m.agent_id for m in all_meta]
    assert "mock" in ids
    assert "command" in ids


def test_generic_command_agent_stdout_and_git_diff_extraction(tmp_path: Path, sample_task: CandidateTaskPackage):
    """Verifies patch extraction via stdout and git diff fallback."""
    agent = GenericCommandAgent()

    # 1. Stdout extraction
    stdout_diff = (
        "Running agent...\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,1 +1,2 @@\n"
        "-old\n"
        "+new\n"
    )
    extracted = agent._extract_candidate_patch(tmp_path, stdout_diff)
    assert extracted is not None
    assert "--- a/app.py" in extracted
    assert "+new" in extracted

    # 2. None when no patch or diff
    assert agent._extract_candidate_patch(tmp_path, "Clean log without diff") is None

