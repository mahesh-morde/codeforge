"""
Unit tests for CodeForge Evaluation Models and Policy.
Verifies contract serializability, status semantics, and security policy clamping.
"""

import pytest
from codeforge.evaluation.models import (
    EvaluationStatus,
    AgentType,
    CandidateTaskPackage,
    AgentInvocationConfig,
    AgentExecutionResult,
    AttemptRecord,
    TaskEvaluationSummary,
    EvaluationMetrics,
    EvaluationRunConfig,
    EvaluationManifest,
)
from codeforge.evaluation.policy import EvaluationPolicy


def test_evaluation_status_enum():
    """Verify explicit status enumeration."""
    assert EvaluationStatus.PASSED.value == "passed"
    assert EvaluationStatus.FAILED_TESTS.value == "failed_tests"
    assert EvaluationStatus.INVALID_PATCH.value == "invalid_patch"
    assert EvaluationStatus.AGENT_ERROR.value == "agent_error"
    assert EvaluationStatus.AGENT_TIMEOUT.value == "agent_timeout"
    assert EvaluationStatus.SANDBOX_ERROR.value == "sandbox_error"
    assert EvaluationStatus.TASK_INVALID.value == "task_invalid"
    assert EvaluationStatus.BLOCKED.value == "blocked"
    assert EvaluationStatus.UNSAFE_LOCAL.value == "unsafe_local"


def test_candidate_task_package_contract():
    """CandidateTaskPackage must hold public spec fields only."""
    pkg = CandidateTaskPackage(
        task_id="eval-task-001",
        problem_statement="Implement LRU cache eviction logic.",
        requirements=["O(1) lookup", "O(1) insertion"],
        acceptance_criteria=["Evicts least recently used item when capacity reached"],
        constraints=["No third party libraries"],
        difficulty="medium",
        runtime="python:3.11-slim",
        repo_commit_sha="abcd1234ef567890",
        build_instructions="pip install -e .",
        files_available=["src/cache.py"],
    )
    assert pkg.task_id == "eval-task-001"
    assert len(pkg.requirements) == 2
    assert "src/cache.py" in pkg.files_available
    # Ensure serialization roundtrips cleanly
    data = pkg.model_dump()
    assert data["task_id"] == "eval-task-001"
    pkg_restored = CandidateTaskPackage.model_validate(data)
    assert pkg_restored.repo_commit_sha == "abcd1234ef567890"


def test_evaluation_policy_clamping_and_bounds():
    """Policy bounds timeouts and attempts safely."""
    policy = EvaluationPolicy()

    # Timeouts
    assert policy.validate_timeout(None) == 300
    assert policy.validate_timeout(2) == 5  # minimum clamp
    assert policy.validate_timeout(99999) == 1800  # maximum clamp
    assert policy.validate_timeout(120) == 120

    # Attempts
    assert policy.validate_attempts(None) == 1
    assert policy.validate_attempts(0) == 1
    assert policy.validate_attempts(-5) == 1
    assert policy.validate_attempts(50) == 10  # maximum clamp
    assert policy.validate_attempts(3) == 3


def test_evaluation_policy_environment_sanitization():
    """Environment sanitization scrubs forbidden secret tokens."""
    policy = EvaluationPolicy()
    base_env = {
        "PATH": "/usr/bin:/bin",
        "USER": "developer",
        "SECRET_ENV_VAR": "secret123",
        "GITHUB_TOKEN": "ghp_xxxxxxxxxxxx",
        "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    }
    extra_env = {
        "MY_SETTING": "value1",
        "OPENAI_API_KEY": "sk-12345678",
        "ANTHROPIC_AUTH_TOKEN": "ant-token-xyz",
    }

    sanitized = policy.sanitize_environment(base_env, extra_env)

    # Allowed base vars retained
    assert sanitized["PATH"] == "/usr/bin:/bin"
    assert sanitized["USER"] == "developer"
    assert sanitized["MY_SETTING"] == "value1"

    # Secrets stripped
    assert "SECRET_ENV_VAR" not in sanitized
    assert "GITHUB_TOKEN" not in sanitized
    assert "AWS_SECRET_ACCESS_KEY" not in sanitized
    assert "OPENAI_API_KEY" not in sanitized
    assert "ANTHROPIC_AUTH_TOKEN" not in sanitized
