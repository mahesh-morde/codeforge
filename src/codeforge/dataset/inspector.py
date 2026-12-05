"""
Dataset inspection utility for CodeForge.
Computes and visualizes summaries, task distributions, and verification statuses.
"""

import json
import logging
from collections import Counter
from pathlib import Path

from codeforge.dataset.models import DatasetManifest, DatasetSummary

logger = logging.getLogger(__name__)


class DatasetInspector:
    """
    Inspects an assembled benchmark dataset and produces aggregated breakdowns.
    """

    def __init__(self, dataset_path: str | Path) -> None:
        self.dataset_dir = Path(dataset_path).resolve()

    def inspect(self) -> DatasetSummary:
        """Inspects the dataset and returns a structured summary."""
        manifest_file = self.dataset_dir / "manifest.json"
        if not manifest_file.exists():
            raise FileNotFoundError(f"Dataset manifest not found at: {manifest_file}")

        manifest = DatasetManifest.model_validate_json(manifest_file.read_text(encoding="utf-8"))

        langs: Counter[str] = Counter()
        runtimes: Counter[str] = Counter()
        difficulties: Counter[str] = Counter()
        repos: Counter[str] = Counter()

        for t in manifest.tasks:
            langs[t.language or "python"] += 1
            runtimes[t.runtime or "python:3.11-slim"] += 1
            difficulties[t.difficulty or "unspecified"] += 1
            repos[t.repository or "unknown"] += 1

        # Check existing verification report if present
        ver_file = self.dataset_dir / "reports" / "verification.json"
        ver_status = "unverified"
        if ver_file.exists():
            try:
                ver_data = json.loads(ver_file.read_text(encoding="utf-8"))
                ver_status = "valid" if ver_data.get("is_valid") else "corrupted"
            except Exception:
                ver_status = "error"

        return DatasetSummary(
            dataset_name=manifest.dataset_name,
            dataset_version=manifest.dataset_version,
            dataset_id=manifest.dataset_id,
            description=manifest.description,
            created_at=manifest.created_at,
            dataset_hash=manifest.dataset_hash,
            task_count=manifest.task_count,
            qualified_count=manifest.qualified_count,
            provisional_count=manifest.provisional_count,
            language_distribution=dict(langs),
            runtime_distribution=dict(runtimes),
            difficulty_distribution=dict(difficulties),
            repository_distribution=dict(repos),
            verification_status=ver_status,
        )
