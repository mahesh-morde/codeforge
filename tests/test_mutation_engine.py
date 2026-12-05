"""
Tests for the Mutation Testing Engine:
AST operator discovery, single mutation application, generator budgeting,
sandboxed execution, fail-closed handling, and score computation.
"""

from pathlib import Path
import pytest

from codeforge.quality.models import (
    MutationOperatorType,
    MutationOutcome,
    MutationRecord,
    MutationSummary,
)
from codeforge.quality.mutation import MutationGenerator
from codeforge.quality.mutation_operators import (
    apply_single_mutation,
    discover_mutation_candidates,
    generate_mutation_diff,
)
from codeforge.quality.mutation_runner import MutationRunner
from codeforge.quality.policy import QualityPolicy


SAMPLE_CODE = """
def calculate_discount(price, is_member):
    if is_member and price > 100:
        return price * 0.8
    elif price == 50:
        return 45
    return price
"""


def test_discover_mutation_candidates():
    """Discovers comparison, boundary, boolean, constant, and return operators deterministically."""
    candidates = discover_mutation_candidates(SAMPLE_CODE)
    assert len(candidates) >= 4

    operators = {c.operator for c in candidates}
    assert MutationOperatorType.COMPARISON in operators
    assert MutationOperatorType.BOUNDARY in operators
    assert MutationOperatorType.BOOLEAN_OPERATOR in operators
    assert MutationOperatorType.RETURN_VALUE in operators


def test_apply_single_mutation():
    """Applies candidate mutation and verifies valid syntax and diff."""
    candidates = discover_mutation_candidates(SAMPLE_CODE)
    assert len(candidates) > 0

    res = apply_single_mutation(SAMPLE_CODE, 0)
    assert res is not None
    mutated_code, cand = res
    assert mutated_code != SAMPLE_CODE

    import ast
    # Mutated code must be syntactically valid Python
    tree = ast.parse(mutated_code)
    assert tree is not None

    diff = generate_mutation_diff(SAMPLE_CODE, mutated_code, "app.py")
    assert "--- a/app.py" in diff
    assert "+++ b/app.py" in diff


def test_mutation_generator_planning_and_budgeting():
    """MutationGenerator respects max_mutants and max_files constraints."""
    policy = QualityPolicy(max_mutants_per_task=3, max_files_mutated=2)
    generator = MutationGenerator(policy)

    target_files = {
        "src/a.py": SAMPLE_CODE,
        "src/b.py": SAMPLE_CODE,
        "src/c.py": SAMPLE_CODE,
    }

    records = generator.plan_mutations_for_package(target_files)
    assert len(records) <= 3
    # Check mutant IDs and diffs
    for r in records:
        assert r.mutant_id.startswith("MUT-")
        assert r.diff
        assert r.outcome == MutationOutcome.NOT_RUN


def test_mutation_runner_dry_run():
    """MutationRunner in dry-run mode returns planned records without executing tests."""
    runner = MutationRunner()
    reference_files = {"app.py": SAMPLE_CODE}
    test_files = {"test_app.py": "def test_calc(): assert True\n"}

    summary = runner.run_mutations(
        task_id="dry-task",
        runtime="python:3.11-slim",
        reference_files=reference_files,
        test_files=test_files,
        dry_run=True,
    )
    assert summary.total_generated > 0
    assert summary.not_run_mutants == summary.total_generated
    assert summary.killed_mutants == 0
    assert summary.survived_mutants == 0


def test_mutation_runner_unsupported_runtime():
    """Unsupported runtimes return runtime_supported=False and zero executions."""
    runner = MutationRunner()
    summary = runner.run_mutations(
        task_id="java-task",
        runtime="java:17-jre",
        reference_files={"App.java": "class App {}"},
        test_files={"TestApp.java": "class TestApp {}"},
    )
    assert summary.runtime_supported is False
    assert summary.total_generated == 0
    assert summary.mutation_score is None


def test_mutation_runner_fail_closed_when_local_exec_disabled():
    """When allow_local_exec is False, execution fails closed without running host commands."""
    runner = MutationRunner(allow_local_exec=False, backend_name="local")
    summary = runner.run_mutations(
        task_id="offline-task",
        runtime="python:3.11-slim",
        reference_files={"app.py": SAMPLE_CODE},
        test_files={"test_app.py": "def test_one(): assert True\n"},
    )
    assert summary.not_run_mutants == summary.total_generated
    assert summary.killed_mutants == 0
    for r in summary.records:
        assert r.outcome == MutationOutcome.NOT_RUN
        assert "Blocked" in str(r.diagnostic)


def test_mutation_runner_local_execution_and_kill(tmp_path: Path):
    """
    Executes real mutation testing using local execution backend (`allow_local_exec=True`).
    Tests detect mutant and kill it.
    """
    code = (
        "def check_equality(a, b):\n"
        "    if a == b:\n"
        "        return True\n"
        "    return False\n"
    )
    # Test suite that asserts check_equality(1, 1) is True AND check_equality(1, 2) is False
    tests = (
        "from app import check_equality\n"
        "def test_equal():\n"
        "    assert check_equality(1, 1) is True\n"
        "def test_unequal():\n"
        "    assert check_equality(1, 2) is False\n"
    )

    runner = MutationRunner(allow_local_exec=True, backend_name="local")
    summary = runner.run_mutations(
        task_id="local-mut-task",
        runtime="python:3.11-slim",
        reference_files={"app.py": code},
        test_files={"test_app.py": tests},
        max_mutants=2,
    )

    assert summary.valid_mutants > 0
    # Mutation replacing == with != should fail test_equal, killing the mutant!
    assert summary.killed_mutants >= 1
    assert summary.mutation_score is not None
    assert summary.mutation_score > 0.0


def test_mutation_operators_edge_cases():
    """Tests syntax errors, comparison operators, and out-of-bound indexes."""
    from codeforge.quality.mutation_operators import (
        discover_mutation_candidates,
        apply_single_mutation,
        generate_mutation_diff,
    )

    # 1. Syntax Error Handling
    assert discover_mutation_candidates("def broken(:\n  pass") == []

    # 2. Comprehensive Comparisons (<, <=, >, >=, !=)
    code = (
        "def comparisons(x, y):\n"
        "    a = (x != y)\n"
        "    b = (x < y)\n"
        "    c = (x <= y)\n"
        "    d = (x > y)\n"
        "    e = (x >= y)\n"
        "    return a and b\n"
    )
    candidates = discover_mutation_candidates(code)
    assert len(candidates) >= 5
    descriptions = [c.description for c in candidates]
    assert any("!=" in d and "==" in d for d in descriptions)
    assert any("<" in d and "<=" in d for d in descriptions)
    assert any("<=" in d and "<" in d for d in descriptions)
    assert any(">" in d and ">=" in d for d in descriptions)
    assert any(">=" in d and ">" in d for d in descriptions)

    # 3. Apply bounds checking
    assert apply_single_mutation(code, -1) is None
    assert apply_single_mutation(code, 9999) is None

    # 4. Generate diff
    mutated_code, _ = apply_single_mutation(code, 0)
    diff = generate_mutation_diff(code, mutated_code, "app.py")
    assert "--- a/app.py" in diff
    assert "+++ b/app.py" in diff

