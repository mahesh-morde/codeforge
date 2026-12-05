import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

logger = logging.getLogger(__name__)

class WorktreeError(Exception):
    """Base exception for worktree operations."""
    pass

class InvalidRepositoryError(WorktreeError):
    """Raised when the target directory is not a valid git repository."""
    pass

class WorktreeCreationError(WorktreeError):
    """Raised when creating a git worktree fails."""
    pass

class WorktreeCleanupError(WorktreeError):
    """Raised when removing or cleaning up a worktree fails."""
    pass


class GitWorktreeManager:
    """
    Manages disposable, isolated Git worktrees for differential test execution.
    
    Guarantees:
    - Never mutates, checks out, resets, or cleans files in the original repository.
    - All worktrees are created in an isolated workspace base path.
    - All worktree paths are verified against path traversal escaping workspace base.
    - Supports multiple independent worktrees simultaneously.
    - Guarantees cleanup even when execution fails.
    """

    def __init__(
        self,
        repo_path: str | Path,
        workspace_base: str | Path | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self._owns_workspace_base = False

        if workspace_base is not None:
            self.workspace_base = Path(workspace_base).resolve()
            self.workspace_base.mkdir(parents=True, exist_ok=True)
        else:
            self.workspace_base = Path(
                tempfile.mkdtemp(prefix="codeforge-worktrees-")
            ).resolve()
            self._owns_workspace_base = True

        self._active_worktrees: dict[str, Path] = {}

    def _run_git(
        self,
        args: list[str],
        cwd: Path | None = None,
        timeout: int = 30,
    ) -> subprocess.CompletedProcess[str]:
        """Executes a git command using argument arrays (no shell string execution)."""
        cmd = ["git"] + args
        working_dir = cwd or self.repo_path
        try:
            return subprocess.run(
                cmd,
                cwd=str(working_dir),
                capture_output=True,
                text=True,
                check=True,
                timeout=timeout,
                shell=False,
            )
        except subprocess.CalledProcessError as exc:
            msg = exc.stderr.strip() or exc.stdout.strip() or f"Git command failed with exit code {exc.returncode}"
            logger.debug(f"Git command failed: {' '.join(cmd)}: {msg}")
            raise WorktreeError(f"Git error ({' '.join(args)}): {msg}") from exc
        except FileNotFoundError as exc:
            raise WorktreeError("Git executable not found in system PATH") from exc

    def verify_repository(self) -> str:
        """
        Verifies that repo_path is an active Git repository.
        Returns the HEAD commit SHA.
        """
        if not self.repo_path.exists() or not self.repo_path.is_dir():
            raise InvalidRepositoryError(f"Repository directory does not exist: {self.repo_path}")

        try:
            res = self._run_git(["-C", str(self.repo_path), "rev-parse", "--is-inside-work-tree"])
            if res.stdout.strip().lower() != "true":
                raise InvalidRepositoryError(f"Directory is not inside a git work tree: {self.repo_path}")
        except WorktreeError as exc:
            raise InvalidRepositoryError(f"Not a valid Git repository: {self.repo_path}") from exc

        return self.get_head_commit()

    def get_head_commit(self) -> str:
        """Returns the current HEAD commit SHA of the repository."""
        try:
            res = self._run_git(["-C", str(self.repo_path), "rev-parse", "HEAD"])
            commit = res.stdout.strip()
            if not commit or len(commit) < 7:
                raise InvalidRepositoryError("Repository has no valid HEAD commit (empty repository?)")
            return commit
        except WorktreeError as exc:
            raise InvalidRepositoryError(f"Failed to resolve HEAD commit: {exc}") from exc

    def create_worktree(
        self,
        commit: str | None = None,
        prefix: str = "wt-",
    ) -> Path:
        """
        Creates an isolated disposable worktree detached at the given commit SHA.
        Guarantees the target directory is within the configured workspace_base.
        """
        self.verify_repository()
        target_commit = commit or self.get_head_commit()

        # Sanitize prefix and generate unique directory name
        safe_prefix = "".join(c for c in prefix if c.isalnum() or c in ("-", "_")) or "wt-"
        unique_name = f"{safe_prefix}{uuid.uuid4().hex[:10]}"
        target_path = (self.workspace_base / unique_name).resolve()

        # Prevent path traversal
        try:
            target_path.relative_to(self.workspace_base)
        except ValueError as exc:
            raise WorktreeCreationError(
                f"Generated worktree path {target_path} escapes workspace base {self.workspace_base}"
            ) from exc

        if target_path.exists():
            raise WorktreeCreationError(f"Target worktree path already exists: {target_path}")

        try:
            # Use --detach to avoid locking or switching branches in the main repo
            self._run_git(
                ["-C", str(self.repo_path), "worktree", "add", "--detach", str(target_path), target_commit]
            )
        except WorktreeError as exc:
            # Ensure failed partial directory is removed
            if target_path.exists():
                shutil.rmtree(target_path, ignore_errors=True)
            raise WorktreeCreationError(f"Failed to create worktree at {target_path}: {exc}") from exc

        self._active_worktrees[str(target_path)] = target_path
        logger.info(f"Created worktree at {target_path} for commit {target_commit[:8]}")
        return target_path

    def remove_worktree(self, worktree_path: str | Path, force: bool = True) -> None:
        """
        Safely removes a worktree and prunes git worktree metadata.
        """
        target = Path(worktree_path).resolve()

        # Ensure the worktree is within workspace base
        try:
            target.relative_to(self.workspace_base)
        except ValueError as exc:
            raise WorktreeCleanupError(
                f"Refusing to remove worktree outside workspace base: {target}"
            ) from exc

        cmd = ["-C", str(self.repo_path), "worktree", "remove"]
        if force:
            cmd.append("--force")
        cmd.append(str(target))

        try:
            self._run_git(cmd)
        except WorktreeError:
            # Git versions prior to 2.17 do not have 'worktree remove'; fallback to rmtree + prune
            pass

        # Ensure directory is gone from filesystem
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)

        # Prune stale worktree entries
        try:
            self._run_git(["-C", str(self.repo_path), "worktree", "prune"])
        except Exception:
            pass

        self._active_worktrees.pop(str(target), None)
        logger.info(f"Removed worktree at {target}")

    def cleanup_all(self) -> None:
        """Removes all managed worktrees and cleans up temporary workspace directory if owned."""
        active_paths = list(self._active_worktrees.values())
        for path in active_paths:
            try:
                self.remove_worktree(path, force=True)
            except Exception as exc:
                logger.error(f"Error removing worktree {path}: {exc}")

        if self._owns_workspace_base and self.workspace_base.exists():
            try:
                shutil.rmtree(self.workspace_base, ignore_errors=True)
            except Exception as exc:
                logger.error(f"Error cleaning workspace base {self.workspace_base}: {exc}")

    @contextmanager
    def temporary_worktree(
        self,
        commit: str | None = None,
        prefix: str = "wt-",
    ) -> Generator[Path, None, None]:
        """Context manager yielding a temporary worktree, guaranteeing cleanup."""
        wt = self.create_worktree(commit=commit, prefix=prefix)
        try:
            yield wt
        finally:
            self.remove_worktree(wt, force=True)

    def __enter__(self) -> "GitWorktreeManager":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.cleanup_all()
