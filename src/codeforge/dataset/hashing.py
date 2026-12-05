"""
Deterministic hashing and canonical serialization utilities for CodeForge datasets.
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any


def canonical_json_dumps(data: Any) -> str:
    """
    Serializes data to deterministic canonical JSON with sorted keys and tight separators.
    """
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_object_sha256(data: Any, exclude_keys: set[str] | None = None) -> str:
    """
    Computes deterministic SHA256 hash of a serializable object, excluding volatile fields.
    """
    if exclude_keys and isinstance(data, dict):
        clean_data = {k: v for k, v in data.items() if k not in exclude_keys}
    else:
        clean_data = data
    payload = canonical_json_dumps(clean_data).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_file_sha256(file_path: Path) -> str:
    """Computes SHA256 digest of a single file."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


EXCLUDED_FROM_CONTENT_HASH = {"qualification.json", "validation.json"}


def compute_dataset_content_hash(tasks_dir: Path) -> str:
    """
    Computes a deterministic content hash across all task artifacts in the dataset.
    Traverses files in sorted order, updating SHA256 with normalized relative posix paths
    and file contents. Excludes volatile execution/qualification timestamps.
    """
    hasher = hashlib.sha256()
    if not tasks_dir.exists() or not tasks_dir.is_dir():
        return hasher.hexdigest()

    all_files: list[Path] = []
    for dirpath, _, filenames in os.walk(tasks_dir, followlinks=False):
        for f in filenames:
            if f not in EXCLUDED_FROM_CONTENT_HASH:
                all_files.append(Path(dirpath) / f)

    for p in sorted(all_files, key=lambda x: x.relative_to(tasks_dir).as_posix()):
        rel_posix = p.relative_to(tasks_dir).as_posix()
        hasher.update(rel_posix.encode("utf-8"))
        hasher.update(compute_file_sha256(p).encode("utf-8"))

    return hasher.hexdigest()
