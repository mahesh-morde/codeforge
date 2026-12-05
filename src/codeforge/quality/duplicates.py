"""
Duplicate and near-duplicate detection engine for CodeForge tasks and datasets.
Identifies exact package/patch duplicates, computes similarity matrices,
detects duplicate clusters, and generates actionable deduplication reports.
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from codeforge.dataset.hashing import canonical_object_sha256
from codeforge.qualification.batch import discover_task_packages
from codeforge.quality.models import (
    DuplicateClassification,
    DuplicateFinding,
    DuplicateReport,
)
from codeforge.quality.policy import QualityPolicy
from codeforge.quality.similarity import compute_task_pair_similarity

logger = logging.getLogger(__name__)


def extract_task_features(pkg_dir: Path) -> dict[str, Any]:
    """Extracts comparable features and hashes from a task package directory."""
    manifest_file = pkg_dir / "package.json"
    if not manifest_file.exists():
        manifest_file = pkg_dir / "task-package.json"
    if not manifest_file.exists():
        manifest_file = pkg_dir / "generation-package.json"
    if not manifest_file.exists():
        manifest_file = pkg_dir / "task.json"

    if not manifest_file.exists():
        return {}

    data = json.loads(manifest_file.read_text(encoding="utf-8"))
    if "task_spec" in data:
        spec = data["task_spec"]
        task_id = data.get("task_id", pkg_dir.name)
    elif "task" in data:
        spec = data["task"]
        task_id = spec.get("task_id", pkg_dir.name)
    else:
        spec = data
        task_id = data.get("task_id", pkg_dir.name)

    problem_stmt = spec.get("problem_statement") or spec.get("description") or ""
    requirements = spec.get("requirements") or []
    target_symbols = spec.get("target_symbols") or []
    target_files = spec.get("target_files") or []

    # Patch
    patch_file = pkg_dir / "reference.patch"
    patch_text = patch_file.read_text(encoding="utf-8", errors="replace") if patch_file.exists() else ""
    patch_hash = hashlib.sha256(patch_text.encode("utf-8")).hexdigest()

    # Tests
    test_names: list[str] = []
    tests_dir = pkg_dir / (data.get("tests_path") or "tests")
    if not tests_dir.exists():
        tests_dir = pkg_dir / "tests"
    if tests_dir.exists() and tests_dir.is_dir():
        for tf in tests_dir.rglob("*.py"):
            try:
                import ast
                tree = ast.parse(tf.read_text(encoding="utf-8", errors="replace"))
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                        test_names.append(node.name)
            except Exception:
                pass

    spec_hash = hashlib.sha256((problem_stmt + "\n" + "\n".join(requirements)).encode("utf-8")).hexdigest()
    test_hash = hashlib.sha256("\n".join(sorted(test_names)).encode("utf-8")).hexdigest()

    return {
        "task_id": task_id,
        "package_path": str(pkg_dir),
        "problem_statement": problem_stmt,
        "requirements": requirements,
        "target_symbols": target_symbols,
        "target_files": target_files,
        "patch_text": patch_text,
        "patch_hash": patch_hash,
        "spec_hash": spec_hash,
        "test_hash": test_hash,
        "test_names": test_names,
        "repository": data.get("repository_name") or data.get("repository") or "",
    }


class DuplicateDetector:
    """
    Detects duplicate and highly similar benchmark tasks across collections or datasets.
    """

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()

    def analyze_packages(
        self,
        package_paths: list[Path | str],
        exact_only: bool = False,
    ) -> DuplicateReport:
        """
        Analyzes pairwise similarity across a list of task package paths.
        """
        now = datetime.now(timezone.utc).isoformat()
        task_features: list[dict[str, Any]] = []

        for p in package_paths:
            path_obj = Path(p).resolve()
            feat = extract_task_features(path_obj)
            if feat:
                task_features.append(feat)

        # Sort deterministically by task_id
        task_features.sort(key=lambda t: t["task_id"])

        findings: list[DuplicateFinding] = []
        exact_count = 0
        near_count = 0

        # Adjacency for cluster graph
        adj: dict[str, set[str]] = {t["task_id"]: set() for t in task_features}

        # Pairwise comparison
        for i in range(len(task_features)):
            for j in range(i + 1, len(task_features)):
                t1 = task_features[i]
                t2 = task_features[j]

                # Check exact match first
                is_exact = (
                    t1["spec_hash"] == t2["spec_hash"]
                    and t1["patch_hash"] == t2["patch_hash"]
                )

                if is_exact:
                    exact_count += 1
                    adj[t1["task_id"]].add(t2["task_id"])
                    adj[t2["task_id"]].add(t1["task_id"])

                    findings.append(
                        DuplicateFinding(
                            task_id_1=t1["task_id"],
                            task_id_2=t2["task_id"],
                            classification=DuplicateClassification.EXACT_DUPLICATE,
                            overall_similarity=1.0,
                            spec_similarity=1.0,
                            patch_similarity=1.0,
                            test_similarity=1.0,
                            symbol_overlap=t1["target_symbols"],
                            detection_method="exact_content_hash",
                            threshold_applied=self.policy.exact_duplicate_threshold,
                            evidence={"spec_hash": t1["spec_hash"], "patch_hash": t1["patch_hash"]},
                            recommended_action="Exclude duplicate task from dataset assembly.",
                        )
                    )
                    continue

                if exact_only:
                    continue

                # Near-duplicate analysis
                sim_res = compute_task_pair_similarity(t1, t2)
                overall = sim_res["overall_similarity"]

                if overall >= self.policy.near_duplicate_threshold:
                    near_count += 1
                    adj[t1["task_id"]].add(t2["task_id"])
                    adj[t2["task_id"]].add(t1["task_id"])

                    findings.append(
                        DuplicateFinding(
                            task_id_1=t1["task_id"],
                            task_id_2=t2["task_id"],
                            classification=DuplicateClassification.NEAR_DUPLICATE,
                            overall_similarity=overall,
                            spec_similarity=sim_res["spec_similarity"],
                            patch_similarity=sim_res["patch_similarity"],
                            test_similarity=sim_res["test_similarity"],
                            symbol_overlap=sim_res["symbol_overlap"],
                            detection_method="token_shingle_jaccard",
                            threshold_applied=self.policy.near_duplicate_threshold,
                            evidence=sim_res,
                            recommended_action="Review task pair; select the candidate with higher test effectiveness.",
                        )
                    )
                elif overall >= self.policy.related_task_threshold:
                    findings.append(
                        DuplicateFinding(
                            task_id_1=t1["task_id"],
                            task_id_2=t2["task_id"],
                            classification=DuplicateClassification.RELATED_TASK,
                            overall_similarity=overall,
                            spec_similarity=sim_res["spec_similarity"],
                            patch_similarity=sim_res["patch_similarity"],
                            test_similarity=sim_res["test_similarity"],
                            symbol_overlap=sim_res["symbol_overlap"],
                            detection_method="token_shingle_jaccard",
                            threshold_applied=self.policy.related_task_threshold,
                            evidence=sim_res,
                            recommended_action="Acceptable related benchmark variant.",
                        )
                    )

        # Build connected component clusters
        visited: set[str] = set()
        clusters: list[list[str]] = []

        for tid in sorted(adj.keys()):
            if tid not in visited and adj[tid]:
                cluster = []
                queue = [tid]
                visited.add(tid)
                while queue:
                    curr = queue.pop(0)
                    cluster.append(curr)
                    for neighbor in sorted(adj[curr]):
                        if neighbor not in visited:
                            visited.add(neighbor)
                            queue.append(neighbor)
                clusters.append(sorted(cluster))

        return DuplicateReport(
            schema_version="1.0.0",
            policy_version=self.policy.policy_version,
            evaluated_at=now,
            total_tasks_analyzed=len(task_features),
            exact_duplicates_count=exact_count,
            near_duplicates_count=near_count,
            findings=findings,
            clusters=clusters,
        )

    def analyze_directory(
        self,
        input_dir: Path | str,
        exact_only: bool = False,
    ) -> DuplicateReport:
        """Discovers all task packages under input_dir and evaluates duplicate relations."""
        pkg_dirs = discover_task_packages(input_dir)
        return self.analyze_packages(pkg_dirs, exact_only=exact_only)
