"""
Reproducibility, Manifest Generation, and Anti-Tampering for CodeForge Evaluation.
Persists evaluation manifests, attempt logs, candidate patches, and cryptographic checksums.
Provides an immutable verification auditor to detect file tampering.
"""

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any

from codeforge.evaluation.exceptions import EvaluationTamperError
from codeforge.evaluation.models import (
    AttemptRecord,
    EvaluationManifest,
    EvaluationMetrics,
    EvaluationRunConfig,
    TaskEvaluationSummary,
)


@dataclass
class EvaluationVerificationResult:
    """Audit report produced by EvaluationVerifier."""
    is_valid: bool
    run_id: str
    manifest_sha256_match: bool
    checked_files: int
    corrupted_files: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    unexpected_files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class EvaluationArtifactManager:
    """Persists evaluation runs to structured, reproducible directory layouts."""

    def __init__(self, base_output_dir: Path | None = None):
        self.base_output_dir = base_output_dir or Path("evaluation-results")

    def save_run(
        self,
        manifest: EvaluationManifest,
        output_dir: Path | None = None,
    ) -> Path:
        """
        Persists an evaluation run into standard filesystem layout:
        evaluation-results/<run_id>/
        ├── evaluation.json
        ├── evaluation.sha256
        ├── summary.json
        ├── attempts/
        └── patches/
        """
        run_dir = output_dir or (self.base_output_dir / manifest.run_id)
        run_dir.mkdir(parents=True, exist_ok=True)

        attempts_dir = run_dir / "attempts"
        patches_dir = run_dir / "patches"
        attempts_dir.mkdir(exist_ok=True)
        patches_dir.mkdir(exist_ok=True)

        artifact_hashes: dict[str, str] = {}

        # 1. Save individual attempts and candidate patches
        for summary in manifest.task_summaries:
            for att in summary.attempts:
                # Save attempt record JSON
                att_file = attempts_dir / f"{att.attempt_id}.json"
                att_json = att.model_dump_json(indent=2)
                att_file.write_text(att_json, encoding="utf-8")
                artifact_hashes[f"attempts/{att.attempt_id}.json"] = hashlib.sha256(
                    att_json.encode("utf-8")
                ).hexdigest()

                # Save candidate patch diff if present
                if att.candidate_patch_diff:
                    patch_file = patches_dir / f"{att.attempt_id}.diff"
                    patch_file.write_text(att.candidate_patch_diff, encoding="utf-8")
                    artifact_hashes[f"patches/{att.attempt_id}.diff"] = hashlib.sha256(
                        att.candidate_patch_diff.encode("utf-8")
                    ).hexdigest()

        # 2. Save summary.json
        summary_file = run_dir / "summary.json"
        summary_data = {
            "run_id": manifest.run_id,
            "evaluated_at": manifest.evaluated_at,
            "dataset_id": manifest.dataset_id,
            "dataset_version": manifest.dataset_version,
            "agent_id": manifest.agent_id,
            "agent_version": manifest.agent_version,
            "is_mock": manifest.is_mock,
            "metrics": manifest.metrics.model_dump(),
        }
        summary_json = json.dumps(summary_data, indent=2, sort_keys=True)
        summary_file.write_text(summary_json, encoding="utf-8")
        artifact_hashes["summary.json"] = hashlib.sha256(summary_json.encode("utf-8")).hexdigest()

        # 3. Update manifest artifact hashes and write evaluation.json
        manifest.artifact_hashes = artifact_hashes
        eval_file = run_dir / "evaluation.json"
        eval_json = manifest.model_dump_json(indent=2)
        eval_file.write_text(eval_json, encoding="utf-8")

        # 4. Write evaluation.sha256 cryptographic seal
        eval_sha256 = hashlib.sha256(eval_json.encode("utf-8")).hexdigest()
        (run_dir / "evaluation.sha256").write_text(f"{eval_sha256}  evaluation.json\n", encoding="utf-8")

        return run_dir


class EvaluationVerifier:
    """Verifies cryptographic integrity and tamper-resistance of evaluation runs."""

    def verify(self, run_dir: Path) -> EvaluationVerificationResult:
        """
        Audits an evaluation run directory against its manifest and checksum files.
        """
        run_path = Path(run_dir).resolve()
        if not run_path.exists() or not run_path.is_dir():
            raise EvaluationTamperError(f"Evaluation run directory not found: {run_path}")

        eval_file = run_path / "evaluation.json"
        sha_file = run_path / "evaluation.sha256"

        errors: list[str] = []
        if not eval_file.exists():
            errors.append("Missing required manifest file: evaluation.json")
            return EvaluationVerificationResult(
                is_valid=False,
                run_id=run_path.name,
                manifest_sha256_match=False,
                checked_files=0,
                errors=errors,
            )

        if not sha_file.exists():
            errors.append("Missing cryptographic checksum seal: evaluation.sha256")
            return EvaluationVerificationResult(
                is_valid=False,
                run_id=run_path.name,
                manifest_sha256_match=False,
                checked_files=0,
                errors=errors,
            )

        # 1. Verify evaluation.json matches evaluation.sha256
        eval_bytes = eval_file.read_bytes()
        computed_sha = hashlib.sha256(eval_bytes).hexdigest()
        expected_sha = sha_file.read_text(encoding="utf-8").strip().split()[0]

        manifest_match = (computed_sha.lower() == expected_sha.lower())
        if not manifest_match:
            errors.append(
                f"Tamper detected in evaluation.json: expected hash {expected_sha[:12]}, "
                f"computed hash {computed_sha[:12]}."
            )

        # 2. Parse manifest and verify listed artifacts
        try:
            manifest = EvaluationManifest.model_validate_json(eval_bytes)
        except Exception as exc:
            errors.append(f"Corrupt evaluation.json schema: {exc}")
            return EvaluationVerificationResult(
                is_valid=False,
                run_id=run_path.name,
                manifest_sha256_match=manifest_match,
                checked_files=1,
                errors=errors,
            )

        checked_count = 1
        corrupted: list[str] = []
        missing: list[str] = []
        unexpected: list[str] = []

        for rel_path, expected_file_sha in manifest.artifact_hashes.items():
            # Validate against path traversal or absolute paths in manifest
            if rel_path.startswith("/") or rel_path.startswith("\\") or ".." in rel_path.replace("\\", "/").split("/"):
                errors.append(f"Invalid path traversal in manifest: {rel_path}")
                continue

            target_file = run_path / rel_path
            if not target_file.exists():
                missing.append(rel_path)
                errors.append(f"Missing artifact file: {rel_path}")
                continue

            checked_count += 1
            file_sha = hashlib.sha256(target_file.read_bytes()).hexdigest()
            if file_sha != expected_file_sha:
                corrupted.append(rel_path)
                errors.append(
                    f"Checksum mismatch for '{rel_path}': expected {expected_file_sha[:12]}, got {file_sha[:12]}."
                )

        # 3. Detect untracked or unexpected files in attempts/ and patches/
        for sub_dir_name in ["attempts", "patches"]:
            sub_dir = run_path / sub_dir_name
            if sub_dir.exists() and sub_dir.is_dir():
                for item in sub_dir.iterdir():
                    if item.is_file():
                        rel = f"{sub_dir_name}/{item.name}"
                        if rel not in manifest.artifact_hashes:
                            unexpected.append(rel)
                            errors.append(f"Unexpected untracked artifact detected: {rel}")

        is_valid = manifest_match and len(errors) == 0

        return EvaluationVerificationResult(
            is_valid=is_valid,
            run_id=manifest.run_id,
            manifest_sha256_match=manifest_match,
            checked_files=checked_count,
            corrupted_files=corrupted,
            missing_files=missing,
            unexpected_files=unexpected,
            errors=errors,
        )
