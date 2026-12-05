"""
Mutation Test Runner for CodeForge.
Executes test suites against mutated source code inside isolated temporary workspaces.
Computes mutation scores and operator breakdowns while enforcing runtime bounds.
"""

from collections import defaultdict
import logging
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any

from codeforge.execution import LocalExecutionBackend
from codeforge.models import CheckKind, CommandResult, CommandSpec, ExecutionStatus, ValidationPhase
from codeforge.quality.models import (
    MutationOperatorType,
    MutationOutcome,
    MutationRecord,
    MutationSummary,
)
from codeforge.quality.mutation import MutationGenerator
from codeforge.quality.policy import QualityPolicy

logger = logging.getLogger(__name__)


class MutationRunner:
    """
    Executes independent feature tests against deterministic source code mutants.
    Guarantees isolation through disposable temporary workspaces.
    """

    def __init__(
        self,
        policy: QualityPolicy | None = None,
        allow_local_exec: bool = False,
        backend_name: str = "local",
    ) -> None:
        self.policy = policy or QualityPolicy()
        self.allow_local_exec = allow_local_exec
        self.backend_name = backend_name
        self.generator = MutationGenerator(self.policy)

    def run_mutations(
        self,
        task_id: str,
        runtime: str,
        reference_files: dict[str, str],
        test_files: dict[str, str],
        test_command: list[str] | None = None,
        max_mutants: int | None = None,
        dry_run: bool = False,
    ) -> MutationSummary:
        """
        Executes bounded mutation testing across the task's reference implementation.
        """
        # 1. Runtime Support Check
        runtime_norm = runtime.lower()
        is_supported = any(r in runtime_norm for r in self.policy.supported_mutation_runtimes)
        if not is_supported:
            logger.info("Runtime '%s' is not in supported mutation runtimes. Skipping execution.", runtime)
            return MutationSummary(
                total_generated=0,
                valid_mutants=0,
                runtime=runtime,
                runtime_supported=False,
                not_run_mutants=0,
            )

        # 2. Plan Mutation Records
        mutants = self.generator.plan_mutations_for_package(
            reference_files,
            max_mutants=max_mutants or self.policy.max_mutants_per_task,
        )

        if dry_run or not mutants:
            return MutationSummary(
                total_generated=len(mutants),
                valid_mutants=len(mutants),
                not_run_mutants=len(mutants),
                runtime=runtime,
                runtime_supported=True,
                records=mutants,
            )

        # 3. Authorization Check
        if not self.allow_local_exec:
            logger.warning("Local execution is not opted in (--allow-local-exec is False). Mutation tests blocked.")
            for m in mutants:
                m.outcome = MutationOutcome.NOT_RUN
                m.diagnostic = "Blocked: host execution not allowed (pass --allow-local-exec)"
            return MutationSummary(
                total_generated=len(mutants),
                valid_mutants=len(mutants),
                not_run_mutants=len(mutants),
                runtime=runtime,
                runtime_supported=True,
                records=mutants,
            )

        # 4. Prepare Local Execution Backend
        backend = LocalExecutionBackend(allow_local_exec=True)

        cmd = test_command or ["pytest", "-v"]
        cmd_spec = CommandSpec(
            name="mutant-test",
            kind=CheckKind.FEATURE,
            argv=cmd,
            timeout_seconds=int(self.policy.timeout_per_mutant_seconds),
        )

        # 5. Execute Mutants with Total Runtime Budgeting
        start_time = time.time()
        budget = self.policy.total_mutation_runtime_budget_seconds

        for mutant in mutants:
            # Check elapsed budget
            if time.time() - start_time >= budget:
                mutant.outcome = MutationOutcome.TIMEOUT
                mutant.diagnostic = "Exceeded total mutation runtime budget"
                continue

            # Run mutant in disposable workspace
            with tempfile.TemporaryDirectory(prefix="cf_mutant_") as tmp_ws:
                ws_path = Path(tmp_ws)

                # Populate reference workspace files
                for rel_path, content in reference_files.items():
                    target_p = ws_path / rel_path
                    target_p.parent.mkdir(parents=True, exist_ok=True)
                    # Apply mutation if this is the target file
                    if rel_path == mutant.target_file:
                        # Re-apply mutation to original source
                        orig = reference_files[rel_path]
                        from codeforge.quality.mutation_operators import apply_single_mutation
                        cand_idx = int(mutant.mutant_id.split("-")[1]) - 1
                        res = apply_single_mutation(orig, cand_idx)
                        if res:
                            target_p.write_text(res[0], encoding="utf-8")
                        else:
                            target_p.write_text(content, encoding="utf-8")
                    else:
                        target_p.write_text(content, encoding="utf-8")

                # Populate staged test files
                for rel_path, content in test_files.items():
                    test_p = ws_path / rel_path
                    test_p.parent.mkdir(parents=True, exist_ok=True)
                    test_p.write_text(content, encoding="utf-8")

                # Execute test suite against mutant
                t0 = time.time()
                try:
                    result = backend.execute(
                        command=cmd_spec,
                        cwd=ws_path,
                        phase=ValidationPhase.POST_PATCH,
                        expected_outcome="pass",
                    )
                    mutant.execution_time_seconds = round(time.time() - t0, 3)
                    stdout_str = result.stdout or ""
                    stderr_str = result.stderr or ""
                    mutant.test_output = (stdout_str + "\n" + stderr_str).strip()[:1000]

                    if result.timed_out:
                        mutant.outcome = MutationOutcome.TIMEOUT
                    elif result.exit_code != 0:
                        # Tests failed as expected -> mutant killed!
                        mutant.outcome = MutationOutcome.KILLED
                    else:
                        # Tests passed despite mutation -> mutant survived!
                        mutant.outcome = MutationOutcome.SURVIVED

                except Exception as exc:
                    mutant.execution_time_seconds = round(time.time() - t0, 3)
                    mutant.outcome = MutationOutcome.ERROR
                    mutant.diagnostic = str(exc)

        # 6. Aggregate Mutation Metrics
        killed_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.KILLED)
        survived_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.SURVIVED)
        invalid_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.INVALID)
        timeout_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.TIMEOUT)
        resource_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.RESOURCE_LIMIT)
        error_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.ERROR)
        not_run_cnt = sum(1 for m in mutants if m.outcome == MutationOutcome.NOT_RUN)

        valid_cnt = killed_cnt + survived_cnt
        mutation_score = round(killed_cnt / valid_cnt, 4) if valid_cnt > 0 else None
        total_eval = killed_cnt + survived_cnt + timeout_cnt
        effective_score = round(killed_cnt / total_eval, 4) if total_eval > 0 else None

        # Operator breakdown
        breakdown: dict[str, dict[str, int]] = defaultdict(lambda: {"killed": 0, "survived": 0, "other": 0})
        for m in mutants:
            op_key = m.operator.value
            if m.outcome == MutationOutcome.KILLED:
                breakdown[op_key]["killed"] += 1
            elif m.outcome == MutationOutcome.SURVIVED:
                breakdown[op_key]["survived"] += 1
            else:
                breakdown[op_key]["other"] += 1

        return MutationSummary(
            total_generated=len(mutants),
            valid_mutants=valid_cnt,
            killed_mutants=killed_cnt,
            survived_mutants=survived_cnt,
            invalid_mutants=invalid_cnt,
            timeout_mutants=timeout_cnt,
            resource_limit_mutants=resource_cnt,
            error_mutants=error_cnt,
            not_run_mutants=not_run_cnt,
            mutation_score=mutation_score,
            effective_mutation_score=effective_score,
            runtime=runtime,
            runtime_supported=True,
            operator_breakdown=dict(breakdown),
            records=mutants,
        )
