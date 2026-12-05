"""
Patch Collector and Validator for CodeForge Evaluation Engine.
Validates candidate patch syntax, checks directory scope, rejects path escapes,
and calculates cryptographic checksums.
"""

from dataclasses import dataclass
import hashlib
import re

from codeforge.evaluation.exceptions import InvalidPatchError
from codeforge.evaluation.policy import EvaluationPolicy


@dataclass
class CandidatePatchInfo:
    """Validated metadata and content for a candidate patch."""
    patch_diff: str
    sha256: str
    changed_files: list[str]
    added_lines: int
    deleted_lines: int
    size_bytes: int


class PatchCollector:
    """Validates candidate patches before application to execution workspaces."""

    def __init__(self, policy: EvaluationPolicy | None = None):
        self.policy = policy or EvaluationPolicy()

    def validate_and_parse(self, patch_diff: str | None) -> CandidatePatchInfo:
        """
        Validates unified diff format and security invariants.
        Raises InvalidPatchError on syntax errors, empty diffs, or traversal attempts.
        """
        if not patch_diff or not patch_diff.strip():
            raise InvalidPatchError("Candidate patch diff is empty or missing.")

        clean_diff = patch_diff.strip()
        if not clean_diff.endswith("\n"):
            clean_diff += "\n"
        size_bytes = len(clean_diff.encode("utf-8"))

        if size_bytes > self.policy.max_patch_size_bytes:
            raise InvalidPatchError(
                f"Candidate patch size ({size_bytes} bytes) exceeds policy maximum "
                f"({self.policy.max_patch_size_bytes} bytes)."
            )

        # Parse diff lines
        lines = clean_diff.splitlines()
        changed_files_set: set[str] = set()
        added_lines = 0
        deleted_lines = 0
        has_hunk = False

        for line in lines:
            if line.startswith("--- ") or line.startswith("+++ "):
                # Extract file path
                parts = line.split(maxsplit=1)
                if len(parts) > 1:
                    raw_path = parts[1].strip()
                    # Strip prefixes like a/ or b/
                    clean_path = re.sub(r"^[ab]/", "", raw_path)
                    # Ignore /dev/null for creations/deletions
                    if clean_path != "/dev/null":
                        self._validate_file_path(clean_path)
                        changed_files_set.add(clean_path)
            elif line.startswith("@@"):
                has_hunk = True
            elif line.startswith("+") and not line.startswith("+++"):
                added_lines += 1
            elif line.startswith("-") and not line.startswith("---"):
                deleted_lines += 1

        if not has_hunk and not changed_files_set:
            raise InvalidPatchError(
                "Candidate patch lacks valid unified diff headers (no '--- / +++' or '@@' markers)."
            )

        sha256_hash = hashlib.sha256(clean_diff.encode("utf-8")).hexdigest()

        return CandidatePatchInfo(
            patch_diff=clean_diff,
            sha256=sha256_hash,
            changed_files=sorted(changed_files_set),
            added_lines=added_lines,
            deleted_lines=deleted_lines,
            size_bytes=size_bytes,
        )

    def _validate_file_path(self, path_str: str) -> None:
        """
        Enforces path safety invariants:
        - No absolute paths
        - No relative directory traversal ('..')
        - No writing to .git/ administrative files
        - No writing to evaluator configuration files
        """
        if path_str.startswith("/") or path_str.startswith("\\"):
            raise InvalidPatchError(f"Security violation: absolute path in candidate patch: {path_str}")

        parts = path_str.replace("\\", "/").split("/")
        if ".." in parts:
            raise InvalidPatchError(f"Security violation: path traversal ('..') in patch: {path_str}")

        if parts[0] == ".git":
            raise InvalidPatchError(f"Security violation: attempt to modify .git internal directory: {path_str}")

        forbidden_files = {
            "validation.json",
            "task.json",
            "package.json",
            "manifest.json",
            "manifest.sha256",
        }
        if parts[-1].lower() in forbidden_files:
            raise InvalidPatchError(
                f"Security violation: candidate patch attempts to overwrite evaluator artifact: {parts[-1]}"
            )
