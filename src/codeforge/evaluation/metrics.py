"""
Benchmark Metrics Engine for CodeForge Evaluation.
Calculates mathematically sound benchmark metrics:
- Task success rate (passed / valid evaluated tasks)
- Pass@1
- Pass@k unbiased estimator (1 - C(n-c, k) / C(n, k))
- Agent error rate, timeout rate, invalid patch rate
- Duration decompositions (agent vs sandbox vs total)
- Breakdown distributions across language, difficulty, and categories
"""

from collections import defaultdict
import math
from typing import Any

from codeforge.evaluation.models import (
    AttemptRecord,
    EvaluationMetrics,
    EvaluationStatus,
    TaskEvaluationSummary,
)


def compute_pass_at_k(n: int, c: int, k: int) -> float:
    """
    Computes unbiased Pass@k metric:
    Pass@k = 1 - C(n - c, k) / C(n, k)
    Where:
      n = total independent attempts
      c = successful attempts
      k = target attempt count (k <= n)
    """
    if n < 1 or k < 1 or k > n:
        raise ValueError(f"Invalid inputs for pass@k: n={n}, k={k}. Requires 1 <= k <= n.")
    if n - c < k:
        return 1.0

    # Unbiased product: prod((n - c - i) / (n - i) for i in range(k))
    ratio = 1.0
    for i in range(k):
        ratio *= (n - c - i) / (n - i)
    return round(1.0 - ratio, 4)


class MetricsEngine:
    """
    Computes transparent, reproducible benchmark evaluation metrics.
    All metrics are directly traceable to underlying attempt records.
    """

    def compute_metrics(
        self,
        task_summaries: list[TaskEvaluationSummary],
        k_values: list[int] | None = None,
        task_metadata_map: dict[str, dict[str, Any]] | None = None,
    ) -> EvaluationMetrics:
        """
        Synthesizes aggregate metrics from individual task summaries.
        """
        task_meta = task_metadata_map or {}
        total_tasks = len(task_summaries)

        # 1. Separate valid evaluated tasks from blocked / invalid infrastructure tasks
        infrastructure_statuses = (
            EvaluationStatus.TASK_INVALID,
            EvaluationStatus.BLOCKED,
            EvaluationStatus.SANDBOX_ERROR,
        )
        valid_summaries = [
            s for s in task_summaries
            if s.status not in infrastructure_statuses
        ]
        evaluated_tasks = len(valid_summaries)

        passed_tasks = sum(1 for s in valid_summaries if s.is_passed)
        task_success_rate = (
            round(passed_tasks / evaluated_tasks, 4) if evaluated_tasks > 0 else 0.0
        )

        infra_failures = sum(1 for s in task_summaries if s.status in infrastructure_statuses)
        infra_failure_rate = (
            round(infra_failures / total_tasks, 4) if total_tasks > 0 else 0.0
        )

        # 2. Collect all attempts
        all_attempts: list[AttemptRecord] = []
        for s in task_summaries:
            all_attempts.extend(s.attempts)

        total_attempts = len(all_attempts)

        # 3. Pass@1 and Pass@k
        # Pass@1: proportion of tasks whose first attempt passed
        first_attempts_passed = 0
        for s in valid_summaries:
            if s.attempts and s.attempts[0].status in (
                EvaluationStatus.PASSED,
                EvaluationStatus.UNSAFE_LOCAL,
            ):
                first_attempts_passed += 1

        pass_at_1 = (
            round(first_attempts_passed / evaluated_tasks, 4) if evaluated_tasks > 0 else 0.0
        )

        # Pass@k for requested k values where attempts_count >= k across tasks
        pass_at_k_dict: dict[str, float] = {"pass@1": pass_at_1}
        target_ks = k_values or [1, 3, 5]

        for k in target_ks:
            if k == 1:
                continue
            # Check tasks with at least k attempts
            k_eligible = [s for s in valid_summaries if len(s.attempts) >= k]
            if k_eligible:
                scores = [
                    compute_pass_at_k(len(s.attempts), s.passed_count, k)
                    for s in k_eligible
                ]
                pass_at_k_dict[f"pass@{k}"] = round(sum(scores) / len(scores), 4)

        # 4. Agent failure rates across all attempts
        agent_errors = sum(
            1 for a in all_attempts if a.status == EvaluationStatus.AGENT_ERROR
        )
        timeouts = sum(
            1 for a in all_attempts if a.status == EvaluationStatus.AGENT_TIMEOUT
        )
        invalid_patches = sum(
            1 for a in all_attempts if a.status == EvaluationStatus.INVALID_PATCH
        )

        agent_error_rate = (
            round(agent_errors / total_attempts, 4) if total_attempts > 0 else 0.0
        )
        timeout_rate = (
            round(timeouts / total_attempts, 4) if total_attempts > 0 else 0.0
        )
        invalid_patch_rate = (
            round(invalid_patches / total_attempts, 4) if total_attempts > 0 else 0.0
        )

        # 5. Timing averages
        if all_attempts:
            mean_agent_dur = round(
                sum(a.agent_duration_seconds for a in all_attempts) / total_attempts, 3
            )
            mean_val_dur = round(
                sum(a.validation_duration_seconds for a in all_attempts) / total_attempts, 3
            )
            mean_tot_dur = round(
                sum(a.duration_seconds for a in all_attempts) / total_attempts, 3
            )
        else:
            mean_agent_dur = 0.0
            mean_val_dur = 0.0
            mean_tot_dur = 0.0

        # 6. Breakdown metrics (by language, difficulty, category)
        breakdowns: dict[str, dict[str, Any]] = {
            "by_difficulty": self._compute_group_breakdown(valid_summaries, task_meta, "difficulty"),
            "by_language": self._compute_group_breakdown(valid_summaries, task_meta, "language"),
            "by_category": self._compute_group_breakdown(valid_summaries, task_meta, "category"),
        }

        return EvaluationMetrics(
            total_tasks=total_tasks,
            evaluated_tasks=evaluated_tasks,
            passed_tasks=passed_tasks,
            task_success_rate=task_success_rate,
            pass_at_1=pass_at_1,
            pass_at_k=pass_at_k_dict,
            agent_error_rate=agent_error_rate,
            timeout_rate=timeout_rate,
            invalid_patch_rate=invalid_patch_rate,
            infrastructure_failure_rate=infra_failure_rate,
            mean_agent_duration_seconds=mean_agent_dur,
            mean_validation_duration_seconds=mean_val_dur,
            mean_total_duration_seconds=mean_tot_dur,
            breakdowns=breakdowns,
        )

    def _compute_group_breakdown(
        self,
        summaries: list[TaskEvaluationSummary],
        metadata_map: dict[str, dict[str, Any]],
        group_key: str,
    ) -> dict[str, Any]:
        """Calculates success rates grouped by metadata attribute."""
        groups: dict[str, list[TaskEvaluationSummary]] = defaultdict(list)
        for s in summaries:
            meta = metadata_map.get(s.task_id, {})
            val = str(meta.get(group_key, "unknown"))
            groups[val].append(s)

        res: dict[str, Any] = {}
        for group_val, items in sorted(groups.items()):
            n_tasks = len(items)
            n_passed = sum(1 for it in items if it.is_passed)
            rate = round(n_passed / n_tasks, 4) if n_tasks > 0 else 0.0
            res[group_val] = {
                "total": n_tasks,
                "passed": n_passed,
                "success_rate": rate,
            }
        return res
