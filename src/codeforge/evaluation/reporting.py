"""
Reporting and Run Comparison for CodeForge Evaluation.
Generates human-readable Markdown evaluation summaries and computes delta comparisons
between two evaluation runs.
"""

import json
from pathlib import Path
from typing import Any

from codeforge.evaluation.models import EvaluationManifest, TaskEvaluationSummary


class EvaluationReporter:
    """Renders formatted evaluation summaries in human-readable Markdown."""

    def generate_markdown(self, manifest: EvaluationManifest) -> str:
        """Generates comprehensive Markdown report from EvaluationManifest."""
        m = manifest.metrics
        c = manifest.config

        lines = [
            f"# CodeForge Evaluation Report: `{manifest.run_id}`",
            "",
            "## 1. Run Metadata",
            f"- **Evaluated At:** {manifest.evaluated_at}",
            f"- **CodeForge Version:** {manifest.codeforge_version}",
            f"- **Dataset:** `{manifest.dataset_id}` (version `{manifest.dataset_version}`)",
            f"- **Agent:** `{manifest.agent_id}` (version `{manifest.agent_version}`) [Mock: `{manifest.is_mock}`]",
            f"- **Sandbox Environment:** `{manifest.sandbox_image}` (Provenance: `{manifest.sandbox_provenance}`)",
            f"- **Attempts per Task:** {c.attempts_per_task}",
            "",
            "## 2. Core Benchmark Metrics",
            "",
            "| Metric | Value | Description |",
            "| :--- | :---: | :--- |",
            f"| **Task Success Rate** | **{m.task_success_rate * 100:.1f}%** | Passed tasks / Valid evaluated tasks ({m.passed_tasks}/{m.evaluated_tasks}) |",
            f"| **Pass@1** | **{m.pass_at_1 * 100:.1f}%** | Percentage of tasks solved on initial attempt |",
        ]

        # Pass@k lines
        for k_label, val in sorted(m.pass_at_k.items()):
            if k_label != "pass@1":
                lines.append(f"| **{k_label.upper()}** | **{val * 100:.1f}%** | Unbiased estimator across independent attempts |")

        lines.extend([
            f"| **Agent Error Rate** | {m.agent_error_rate * 100:.1f}% | Percentage of attempts resulting in agent runtime crashes |",
            f"| **Timeout Rate** | {m.timeout_rate * 100:.1f}% | Percentage of attempts exceeding allotted timeout |",
            f"| **Invalid Patch Rate** | {m.invalid_patch_rate * 100:.1f}% | Percentage of attempts with malformed or unsafe diffs |",
            "",
            "## 3. Duration Decomposition",
            f"- **Mean Agent Execution Duration:** {m.mean_agent_duration_seconds:.2f}s",
            f"- **Mean Test Validation Duration:** {m.mean_validation_duration_seconds:.2f}s",
            f"- **Mean Total Attempt Duration:** {m.mean_total_duration_seconds:.2f}s",
            "",
            "## 4. Task Results Breakdown",
            "",
            "| Task ID | Status | Attempts | Passed | Last Duration | Changed Files |",
            "| :--- | :---: | :---: | :---: | :---: | :--- |",
        ])

        for s in manifest.task_summaries:
            last_att = s.attempts[-1] if s.attempts else None
            dur_str = f"{last_att.duration_seconds:.2f}s" if last_att else "N/A"
            files_str = ", ".join(last_att.changed_files) if (last_att and last_att.changed_files) else "None"
            status_badge = f"`{s.status.value}`"
            lines.append(
                f"| `{s.task_id}` | {status_badge} | {s.attempts_count} | {s.passed_count} | {dur_str} | {files_str} |"
            )

        # Breakdowns
        if m.breakdowns:
            lines.extend(["", "## 5. Category Breakdowns", ""])
            for group_name, group_data in m.breakdowns.items():
                clean_title = group_name.replace("by_", "").capitalize()
                lines.extend([
                    f"### By {clean_title}",
                    "",
                    "| Category | Total | Passed | Success Rate |",
                    "| :--- | :---: | :---: | :---: |",
                ])
                for cat, stats in sorted(group_data.items()):
                    lines.append(
                        f"| `{cat}` | {stats['total']} | {stats['passed']} | {stats['success_rate']*100:.1f}% |"
                    )
                lines.append("")

        return "\n".join(lines)


class EvaluationComparator:
    """Compares two evaluation runs to compute metric deltas and detect regressions."""

    def compare(self, run_a_dir: Path, run_b_dir: Path) -> dict[str, Any]:
        """
        Loads evaluation.json from run_a and run_b, returning delta comparisons.
        """
        a_path = Path(run_a_dir) / "evaluation.json"
        b_path = Path(run_b_dir) / "evaluation.json"

        if not a_path.exists():
            raise FileNotFoundError(f"Missing evaluation.json in: {run_a_dir}")
        if not b_path.exists():
            raise FileNotFoundError(f"Missing evaluation.json in: {run_b_dir}")

        manifest_a = EvaluationManifest.model_validate_json(a_path.read_text(encoding="utf-8"))
        manifest_b = EvaluationManifest.model_validate_json(b_path.read_text(encoding="utf-8"))

        ma = manifest_a.metrics
        mb = manifest_b.metrics

        # Compute task deltas
        status_a = {s.task_id: s.is_passed for s in manifest_a.task_summaries}
        status_b = {s.task_id: s.is_passed for s in manifest_b.task_summaries}

        improved: list[str] = []
        regressed: list[str] = []
        common_keys = set(status_a.keys()) & set(status_b.keys())

        for tid in sorted(common_keys):
            passed_a = status_a[tid]
            passed_b = status_b[tid]
            if not passed_a and passed_b:
                improved.append(tid)
            elif passed_a and not passed_b:
                regressed.append(tid)

        return {
            "run_a": {
                "run_id": manifest_a.run_id,
                "agent_id": manifest_a.agent_id,
                "success_rate": ma.task_success_rate,
                "pass_at_1": ma.pass_at_1,
            },
            "run_b": {
                "run_id": manifest_b.run_id,
                "agent_id": manifest_b.agent_id,
                "success_rate": mb.task_success_rate,
                "pass_at_1": mb.pass_at_1,
            },
            "deltas": {
                "success_rate_delta": round(mb.task_success_rate - ma.task_success_rate, 4),
                "pass_at_1_delta": round(mb.pass_at_1 - ma.pass_at_1, 4),
                "mean_duration_delta": round(
                    mb.mean_total_duration_seconds - ma.mean_total_duration_seconds, 3
                ),
            },
            "improved_tasks": improved,
            "regressed_tasks": regressed,
        }
