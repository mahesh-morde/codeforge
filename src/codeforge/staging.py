import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


class StagingError(Exception):
    """Base exception for staging operations."""
    pass


class PathTraversalError(StagingError):
    """Raised when a path escapes its permitted root."""
    pass


class MissingArtifactError(StagingError):
    """Raised when a required patch or test directory is missing."""
    pass


class PatchApplicationError(StagingError):
    """Raised when a patch cannot be cleanly applied to a worktree."""
    pass


def safe_resolve_relative_path(
    package_file_or_dir: Path,
    relative_str: str,
    must_exist: bool = True,
) -> Path:
    """
    Safely resolves a path relative to the task package location.
    Rejects any path that escapes the package directory root (traversal attacks).
    """
    package_dir = (
        package_file_or_dir.parent
        if package_file_or_dir.is_file()
        else package_file_or_dir
    ).resolve()

    target = (package_dir / relative_str).resolve()

    try:
        target.relative_to(package_dir)
    except ValueError as exc:
        raise PathTraversalError(
            f"Access denied: path '{relative_str}' escapes permitted package directory '{package_dir}'"
        ) from exc

    if must_exist and not target.exists():
        raise MissingArtifactError(
            f"Required artifact '{relative_str}' not found at resolved location: {target}"
        )

    return target


def stage_tests_into_worktree(
    source_tests: Path,
    worktree: Path,
    destination_subpath: str | None = None,
) -> Path:
    """
    Stages generated test files or directories into a target worktree.
    Ensures safe copying without escaping the worktree root.
    """
    worktree_root = worktree.resolve()
    
    if destination_subpath:
        dest_target = (worktree_root / destination_subpath).resolve()
    else:
        # If source is tests/, stage to worktree/tests/
        dest_target = (worktree_root / source_tests.name).resolve()

    try:
        dest_target.relative_to(worktree_root)
    except ValueError as exc:
        raise PathTraversalError(
            f"Destination path {dest_target} escapes worktree root {worktree_root}"
        ) from exc

    if source_tests.is_dir():
        dest_target.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source_tests, dest_target, dirs_exist_ok=True)
    elif source_tests.is_file():
        dest_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_tests, dest_target)
    else:
        raise MissingArtifactError(f"Source tests path does not exist: {source_tests}")

    logger.debug(f"Staged tests from {source_tests} to {dest_target}")
    return dest_target


def check_patch_applicability(worktree: Path, patch_path: Path) -> tuple[bool, str]:
    """
    Verifies whether a patch applies cleanly to the worktree using `git apply --check`.
    Never mutates the worktree.
    """
    cmd = ["git", "-C", str(worktree), "apply", "--check", str(patch_path.resolve())]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            shell=False,
            timeout=30,
        )
        return True, res.stdout.strip()
    except subprocess.CalledProcessError as exc:
        err_msg = exc.stderr.strip() or exc.stdout.strip() or f"git apply --check failed with code {exc.returncode}"
        return False, err_msg
    except Exception as exc:
        return False, f"Failed to check patch applicability: {exc}"


def apply_patch_to_worktree(worktree: Path, patch_path: Path) -> tuple[bool, str]:
    """
    Applies a reference patch ONLY inside the disposable reference worktree.
    Never touches the original repository.
    """
    applicable, check_msg = check_patch_applicability(worktree, patch_path)
    if not applicable:
        return False, f"Patch cannot be applied cleanly: {check_msg}"

    cmd = ["git", "-C", str(worktree), "apply", str(patch_path.resolve())]
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
            shell=False,
            timeout=30,
        )
        msg = res.stdout.strip() or "Patch applied cleanly"
        logger.info(f"Successfully applied patch {patch_path.name} to {worktree.name}")
        return True, msg
    except subprocess.CalledProcessError as exc:
        err = exc.stderr.strip() or exc.stdout.strip() or f"git apply failed with code {exc.returncode}"
        return False, f"Failed applying patch: {err}"
    except Exception as exc:
        return False, f"Unexpected error applying patch: {exc}"
