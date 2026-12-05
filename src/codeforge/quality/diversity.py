"""
Dataset diversity and representation analyzer for CodeForge.
Computes distribution metrics, Herfindahl-Hirschman concentration (HHI),
normalized Shannon entropy, and diversity health findings across dataset dimensions.
"""

from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any

from codeforge.dataset.models import DatasetManifest
from codeforge.quality.models import DiversityDimension, DiversityReport
from codeforge.quality.policy import QualityPolicy


def compute_diversity_dimension(
    name: str,
    items: list[str],
    policy: QualityPolicy,
) -> DiversityDimension:
    """
    Computes statistical distribution, Herfindahl-Hirschman Index (HHI),
    and normalized Shannon entropy for a categorical attribute.
    """
    total = len(items)
    if total == 0:
        return DiversityDimension(
            dimension_name=name,
            total_items=0,
            unique_categories=0,
            counts={},
            percentages={},
            dominant_category=None,
            dominant_share=0.0,
            concentration_hhi=0.0,
            normalized_entropy=0.0,
            warnings=["No items present to evaluate diversity."],
        )

    # Clean empty values
    cleaned = [str(x).strip() if x and str(x).strip() else "unspecified" for x in items]
    counts = Counter(cleaned)
    unique_count = len(counts)

    percentages: dict[str, float] = {
        k: round((v / total) * 100.0, 2) for k, v in sorted(counts.items(), key=lambda x: -x[1])
    }

    # Dominant category
    top_item, top_count = counts.most_common(1)[0]
    dominant_share = round(top_count / total, 4)

    # 1. Herfindahl-Hirschman Index (HHI): sum of squared probabilities (0.0 to 1.0)
    hhi = round(sum((c / total) ** 2 for c in counts.values()), 4)

    # 2. Normalized Shannon Entropy: H / log2(N) where N is number of unique categories
    if unique_count > 1:
        shannon_entropy = -sum((c / total) * math.log2(c / total) for c in counts.values() if c > 0)
        max_entropy = math.log2(unique_count)
        normalized_entropy = round(shannon_entropy / max_entropy, 4)
    else:
        normalized_entropy = 0.0

    warnings: list[str] = []
    if dominant_share >= policy.max_dominant_category_share and unique_count > 1:
        warnings.append(
            f"High concentration in '{name}': '{top_item}' represents {dominant_share*100:.1f}% of all tasks."
        )
    elif unique_count == 1:
        warnings.append(f"Monolithic '{name}': 100% of tasks belong to single category '{top_item}'.")

    if unique_count > 1 and normalized_entropy < policy.min_normalized_entropy_warning:
        warnings.append(
            f"Low diversity entropy ({normalized_entropy:.2f}) for '{name}'."
        )

    return DiversityDimension(
        dimension_name=name,
        total_items=total,
        unique_categories=unique_count,
        counts=dict(counts),
        percentages=percentages,
        dominant_category=top_item,
        dominant_share=dominant_share,
        concentration_hhi=hhi,
        normalized_entropy=normalized_entropy,
        warnings=warnings,
    )


class DatasetDiversityAnalyzer:
    """
    Evaluates dataset diversity across language, repository, runtime, difficulty, and task type.
    """

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()

    def analyze(self, dataset_path: str | Path) -> DiversityReport:
        """
        Loads dataset manifest and individual task packages to compute multi-dimensional diversity.
        """
        dset_dir = Path(dataset_path).resolve()
        manifest_file = dset_dir / "manifest.json"
        if not manifest_file.exists():
            raise FileNotFoundError(f"Dataset manifest not found at: {manifest_file}")

        manifest = DatasetManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc).isoformat()

        # Collect categorical lists across tasks
        languages: list[str] = []
        repositories: list[str] = []
        runtimes: list[str] = []
        difficulties: list[str] = []
        task_categories: list[str] = []
        task_types: list[str] = []

        for task_rec in manifest.tasks:
            languages.append(task_rec.language or "unspecified")
            repositories.append(task_rec.repository or "unspecified")
            runtimes.append(task_rec.runtime or "unspecified")
            difficulties.append(task_rec.difficulty or "unspecified")

            # Try to read richer task.json inside tasks/
            task_json = dset_dir / task_rec.relative_path / "task.json"
            if task_json.exists():
                try:
                    t_data = json.loads(task_json.read_text(encoding="utf-8"))
                    spec = t_data.get("task_spec") or t_data.get("task") or t_data
                    task_categories.append(spec.get("task_category") or spec.get("category") or "feature")
                    task_types.append(spec.get("task_type") or "unspecified")
                except Exception:
                    task_categories.append("feature")
                    task_types.append("unspecified")
            else:
                task_categories.append("feature")
                task_types.append("unspecified")

        dimensions: dict[str, DiversityDimension] = {
            "languages": compute_diversity_dimension("languages", languages, self.policy),
            "repositories": compute_diversity_dimension("repositories", repositories, self.policy),
            "runtimes": compute_diversity_dimension("runtimes", runtimes, self.policy),
            "difficulties": compute_diversity_dimension("difficulties", difficulties, self.policy),
            "task_categories": compute_diversity_dimension("task_categories", task_categories, self.policy),
            "task_types": compute_diversity_dimension("task_types", task_types, self.policy),
        }

        # Synthesize findings and recommendations
        findings: list[str] = []
        warnings: list[str] = []
        recommendations: list[str] = []

        total_tasks = len(manifest.tasks)
        findings.append(f"Analyzed {total_tasks} benchmark tasks across 6 diversity dimensions.")

        for dim_name, dim in dimensions.items():
            warnings.extend(dim.warnings)
            if dim.unique_categories > 1 and dim.dominant_share <= 0.60:
                findings.append(
                    f"Healthy balance in '{dim_name}': {dim.unique_categories} categories with {dim.normalized_entropy:.2f} entropy."
                )

        if dimensions["repositories"].unique_categories == 1 and total_tasks >= 5:
            recommendations.append("Consider ingesting additional source repositories to reduce repository bias.")
        if dimensions["difficulties"].unique_categories == 1:
            recommendations.append("Calibrate task opportunities to balance easy, medium, and hard benchmark tiers.")
        if dimensions["languages"].dominant_share >= 0.90 and dimensions["languages"].unique_categories > 1:
            recommendations.append("Expand task generation across under-represented programming languages.")

        return DiversityReport(
            schema_version="1.0.0",
            dataset_id=manifest.dataset_id,
            dataset_path=str(dset_dir),
            evaluated_at=now,
            total_tasks=total_tasks,
            dimensions=dimensions,
            findings=findings,
            warnings=warnings,
            recommendations=recommendations,
        )
