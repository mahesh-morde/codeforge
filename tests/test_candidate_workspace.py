"""
Unit tests for Candidate Workspace Isolation:
Verifies base repo immutability, worktree creation, symlink containment,
safe candidate patch application, and automatic cleanup.
"""

from pathlib import Path
import subprocess
import pytest

from codeforge.evaluation.workspace import CandidateWorkspaceManager
from codeforge.evaluation.exceptions import (
    InvalidPatchError,
    WorkspaceIsolationError,
)


@pytest.fixture
def mock_git_repo(tmp_path: Path) -> Path:
    """Creates a small initialized git repository."""
    repo = tmp_path / "test_repo"
    repo.mkdir()
    (repo / "app.py").write_text("def solve():\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=str(repo), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(repo), capture_output=True, check=True)
    return repo


def test_candidate_workspace_session_immutability(mock_git_repo: Path, tmp_path: Path):
    """Workspace session leaves the original base repository completely untouched."""
    mgr = CandidateWorkspaceManager(workspace_base=tmp_path / "workspaces")

    orig_content = (mock_git_repo / "app.py").read_text(encoding="utf-8")

    with mgr.session(mock_git_repo, commit_sha="HEAD", task_id="t1") as ws_dir:
        assert ws_dir.exists()
        assert (ws_dir / "app.py").exists()

        # Apply candidate patch to workspace
        candidate_patch = (
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def solve():\n"
            "-    return 0\n"
            "+    return 42\n"
        )
        mgr.apply_candidate_patch(ws_dir, candidate_patch)

        # Candidate workspace modified
        assert "return 42" in (ws_dir / "app.py").read_text(encoding="utf-8")

        # Original repo must remain 100% UNTOUCHED
        assert (mock_git_repo / "app.py").read_text(encoding="utf-8") == orig_content

    # Workspace directory must be cleaned up after session exit
    assert not ws_dir.exists()


def test_candidate_workspace_rejects_empty_patch(mock_git_repo: Path, tmp_path: Path):
    """Empty candidate patch raises InvalidPatchError."""
    mgr = CandidateWorkspaceManager(workspace_base=tmp_path / "workspaces")

    with mgr.session(mock_git_repo, commit_sha="HEAD", task_id="t2") as ws_dir:
        with pytest.raises(InvalidPatchError):
            mgr.apply_candidate_patch(ws_dir, "")


def test_candidate_workspace_rejects_symlink_escape(mock_git_repo: Path, tmp_path: Path):
    """Symlink targeting outside workspace directory raises WorkspaceIsolationError."""
    mgr = CandidateWorkspaceManager(workspace_base=tmp_path / "workspaces")

    with mgr.session(mock_git_repo, commit_sha="HEAD", task_id="t3") as ws_dir:
        # Create an escaping symlink pointing to /etc
        escaping_link = ws_dir / "escape_link"
        try:
            escaping_link.symlink_to("/etc")
            with pytest.raises(WorkspaceIsolationError):
                mgr._audit_symlinks(ws_dir)
        finally:
            if escaping_link.is_symlink():
                escaping_link.unlink()


def test_candidate_workspace_from_plain_directory(tmp_path: Path):
    """CandidateWorkspaceManager handles plain non-git directory snapshots cleanly."""
    plain_dir = tmp_path / "plain_dir"
    plain_dir.mkdir()
    (plain_dir / "file.txt").write_text("plain file content\n", encoding="utf-8")
    sub = plain_dir / "sub"
    sub.mkdir()
    (sub / "subfile.txt").write_text("subcontent\n", encoding="utf-8")

    mgr = CandidateWorkspaceManager(workspace_base=tmp_path / "workspaces")
    with mgr.session(plain_dir, commit_sha="HEAD", task_id="plain-task") as ws_dir:
        assert ws_dir.exists()
        assert (ws_dir / "file.txt").exists()
        assert (ws_dir / "sub" / "subfile.txt").exists()
        assert (ws_dir / ".git").exists()  # verified git initialized

