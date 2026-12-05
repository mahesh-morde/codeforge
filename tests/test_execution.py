import sys
from pathlib import Path
import pytest

from codeforge.execution import (
    LocalExecutionBackend,
    SecurityError,
)
from codeforge.models import (
    CheckKind,
    CommandSpec,
    ExecutionStatus,
    ValidationPhase,
)

def test_local_execution_rejected_without_opt_in(tmp_path: Path):
    backend = LocalExecutionBackend(allow_local_exec=False)
    cmd = CommandSpec(name="test", kind=CheckKind.BASELINE, argv=["echo", "1"])
    with pytest.raises(SecurityError) as exc_info:
        backend.execute(cmd, tmp_path)
    assert "--allow-local-exec" in str(exc_info.value)


def test_local_execution_scrubs_secrets(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("SECRET_API_KEY", "super-secret-token")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")
    monkeypatch.setenv("SAFE_TEST_VAR", "visible-safe-value")

    backend = LocalExecutionBackend(allow_local_exec=True)
    clean_env = backend._build_clean_environment()

    assert "SECRET_API_KEY" not in clean_env
    assert "AWS_SECRET_ACCESS_KEY" not in clean_env
    assert "PATH" in clean_env


def test_successful_command_execution(tmp_path: Path):
    backend = LocalExecutionBackend(allow_local_exec=True)
    cmd = CommandSpec(name="echo", kind=CheckKind.BASELINE, argv=[sys.executable, "-c", "print('hello world')"])
    result = backend.execute(cmd, tmp_path, phase=ValidationPhase.PRE_PATCH, expected_outcome="pass")

    assert result.exit_code == 0
    assert result.passed is True
    assert result.gate_passed is True
    assert result.actual_outcome == "pass"
    assert "hello world" in result.stdout


def test_command_expected_fail(tmp_path: Path):
    backend = LocalExecutionBackend(allow_local_exec=True)
    cmd = CommandSpec(name="fail", kind=CheckKind.FEATURE, argv=[sys.executable, "-c", "import sys; sys.exit(2)"])
    # Expected outcome is 'fail'
    result = backend.execute(cmd, tmp_path, phase=ValidationPhase.PRE_PATCH, expected_outcome="fail")

    assert result.exit_code == 2
    assert result.actual_outcome == "fail"
    # Even though exit_code != 0, gate_passed is True because expected_outcome was 'fail'
    assert result.gate_passed is True


def test_command_not_found_handled_safely(tmp_path: Path):
    backend = LocalExecutionBackend(allow_local_exec=True)
    cmd = CommandSpec(name="ghost", kind=CheckKind.BASELINE, argv=["nonexistent_command_xyz_123"])
    result = backend.execute(cmd, tmp_path)

    assert result.exit_code is None
    assert result.status == ExecutionStatus.ERROR
    assert result.actual_outcome == "error"
    assert result.gate_passed is False
    assert "Executable not found" in result.stderr


def test_command_timeout_handled_safely(tmp_path: Path):
    backend = LocalExecutionBackend(allow_local_exec=True)
    cmd = CommandSpec(
        name="sleep",
        kind=CheckKind.BASELINE,
        argv=[sys.executable, "-c", "import time; time.sleep(5)"],
        timeout_seconds=1,
    )
    result = backend.execute(cmd, tmp_path)

    assert result.timed_out is True
    assert result.status == ExecutionStatus.TIMED_OUT
    assert result.actual_outcome == "timed_out"
    assert result.gate_passed is False
