"""
Candidate Workspace Manager for CodeForge Evaluation.
Provides disposable, isolated execution workspaces for each agent attempt.
Guarantees base repository immutability, symlink containment, and clean teardown.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from codeforge.evaluation.exceptions import (
    InvalidPatchError,
    WorkspaceIsolationError,
)
from codeforge.worktree import GitWorktreeManager, WorktreeError


class CandidateWorkspaceManager:
    """
    Manages isolated attempt workspaces using Git worktrees or isolated snapshots.
    Guarantees no modifications to the host or original repository.
    """

    def __init__(self, workspace_base: Path | None = None):
        self.workspace_base = workspace_base or Path(
            tempfile.mkdtemp(prefix="codeforge-eval-ws-")
        ).resolve()
        self.workspace_base.mkdir(parents=True, exist_ok=True)
        self._worktree_mgrs: dict[str, GitWorktreeManager] = {}

    @contextmanager
    def session(
        self,
        base_repo_path: Path | None,
        commit_sha: str = "HEAD",
        task_id: str = "eval",
    ):
        """Context manager yielding a disposable workspace directory and cleaning up."""
        ws_dir = self.create_workspace(base_repo_path, commit_sha, task_id)
        try:
            yield ws_dir
        finally:
            self.cleanup_workspace(ws_dir)

    def create_workspace(
        self,
        base_repo_path: Path | None,
        commit_sha: str = "HEAD",
        task_id: str = "eval",
    ) -> Path:
        """
        Creates an isolated disposable candidate workspace.
        """
        unique_id = f"{task_id}-{uuid.uuid4().hex[:8]}"

        # 1. If a valid Git repo is provided, create a disposable git worktree
        if base_repo_path and (Path(base_repo_path) / ".git").exists():
            repo_path = Path(base_repo_path).resolve()
            try:
                wt_mgr = GitWorktreeManager(repo_path, workspace_base=self.workspace_base)
                ws_dir = wt_mgr.create_worktree(commit=commit_sha, prefix=f"{task_id}-")
                self._worktree_mgrs[str(ws_dir)] = wt_mgr
                self._audit_symlinks(ws_dir)
                return ws_dir
            except WorktreeError as exc:
                raise WorkspaceIsolationError(f"Failed to create Git worktree: {exc}")

        # 2. Standalone or non-git snapshot fallback
        ws_dir = self.workspace_base / unique_id
        ws_dir.mkdir(parents=True, exist_ok=True)

        if base_repo_path and Path(base_repo_path).is_dir():
            # Clone directory excluding .git administrative directories
            repo_path = Path(base_repo_path).resolve()
            for item in repo_path.iterdir():
                if item.name == ".git":
                    continue
                dest = ws_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, symlinks=True, ignore=shutil.ignore_patterns(".git"))
                else:
                    shutil.copy2(item, dest)

        # Initialize disposable local git repo so git apply and git diff work
        try:
            subprocess.run(["git", "init"], cwd=str(ws_dir), capture_output=True, check=True)
            subprocess.run(["git", "config", "user.name", "CodeForge Evaluator"], cwd=str(ws_dir), capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "evaluator@codeforge.local"], cwd=str(ws_dir), capture_output=True, check=True)
            subprocess.run(["git", "add", "-A"], cwd=str(ws_dir), capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "Initial candidate snapshot", "--allow-empty"], cwd=str(ws_dir), capture_output=True, check=True)
        except Exception as exc:
            raise WorkspaceIsolationError(f"Failed to initialize workspace git repository: {exc}")

        self._audit_symlinks(ws_dir)
        return ws_dir

    def apply_candidate_patch(self, workspace_dir: Path, patch_diff: str) -> None:
        """
        Applies a candidate patch to the disposable workspace.
        Rejects directory escapes and invalid patch formats.
        """
        if not patch_diff or not patch_diff.strip():
            raise InvalidPatchError("Candidate patch diff is empty.")

        ws_path = Path(workspace_dir).resolve()
        patch_file = ws_path / ".codeforge_candidate.patch"
        try:
            diff_text = patch_diff if patch_diff.endswith("\n") else patch_diff + "\n"
            patch_file.write_text(diff_text, encoding="utf-8")

            # Try git apply -p1 first, fallback to git apply -p0
            applied = False
            error_msg = ""
            for p_strip in ["-p1", "-p0"]:
                res = subprocess.run(
                    ["git", "apply", p_strip, "--whitespace=fix", str(patch_file)],
                    cwd=str(ws_path),
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0:
                    applied = True
                    break
                else:
                    error_msg = res.stderr or res.stdout

            if not applied:
                raise InvalidPatchError(
                    f"Failed to apply candidate patch cleanly: {error_msg.strip()}"
                )

            # Audit symlinks after applying patch to guarantee no symlink escapes were created
            self._audit_symlinks(ws_path)

        finally:
            if patch_file.exists():
                try:
                    patch_file.unlink()
                except OSError:
                    pass

    def cleanup_workspace(self, workspace_dir: Path) -> None:
        """Cleans up a candidate workspace and any associated worktrees."""
        ws_path = Path(workspace_dir).resolve()
        ws_str = str(ws_path)

        # 1. Clean via GitWorktreeManager if registered
        if ws_str in self._worktree_mgrs:
            wt_mgr = self._worktree_mgrs.pop(ws_str)
            try:
                wt_mgr.remove_worktree(ws_path, force=True)
            except Exception:
                pass

        # 2. Force remove remaining directory
        if ws_path.exists():
            try:
                shutil.rmtree(ws_path, ignore_errors=True)
            except Exception:
                pass

    def _audit_symlinks(self, root_dir: Path) -> None:
        """
        Scans all symlinks in root_dir to ensure none point outside root_dir.
        Raises WorkspaceIsolationError if an escaping symlink is discovered.
        """
        root_resolved = root_dir.resolve()
        for root, dirs, files in os.walk(root_resolved, followlinks=False):
            for name in dirs + files:
                p = Path(root) / name
                if p.is_symlink():
                    try:
                        target = p.resolve()
                        target.relative_to(root_resolved)
                    except (ValueError, RuntimeError):
                        raise WorkspaceIsolationError(
                            f"Path traversal detected: symlink '{p.name}' targets outside workspace."
                        )
