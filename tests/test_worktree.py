import subprocess
import tempfile
from pathlib import Path
import pytest

from codeforge.worktree import (
    GitWorktreeManager,
    InvalidRepositoryError,
    WorktreeCreationError,
    WorktreeCleanupError,
)

@pytest.fixture
def temp_git_repo(tmp_path: Path):
    """Initializes a real git repository with a commit and returns its path."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    
    file_a = repo / "hello.txt"
    file_a.write_text("initial content", encoding="utf-8")
    
    subprocess.run(["git", "add", "hello.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo, check=True)
    
    return repo


def test_invalid_repository_raises_error(tmp_path: Path):
    not_a_repo = tmp_path / "empty_dir"
    not_a_repo.mkdir()
    manager = GitWorktreeManager(not_a_repo)
    with pytest.raises(InvalidRepositoryError):
        manager.verify_repository()


def test_successful_worktree_creation(temp_git_repo: Path):
    with GitWorktreeManager(temp_git_repo) as manager:
        commit_sha = manager.verify_repository()
        assert len(commit_sha) >= 7

        wt_path = manager.create_worktree(prefix="test-wt-")
        assert wt_path.exists()
        assert (wt_path / "hello.txt").exists()
        assert (wt_path / "hello.txt").read_text(encoding="utf-8") == "initial content"


def test_independent_worktrees(temp_git_repo: Path):
    with GitWorktreeManager(temp_git_repo) as manager:
        wt1 = manager.create_worktree(prefix="wt1-")
        wt2 = manager.create_worktree(prefix="wt2-")

        assert wt1 != wt2
        assert wt1.exists() and wt2.exists()

        # Modify file in wt1, verify wt2 and original repo are untouched
        (wt1 / "hello.txt").write_text("wt1 modified", encoding="utf-8")
        assert (wt2 / "hello.txt").read_text(encoding="utf-8") == "initial content"
        assert (temp_git_repo / "hello.txt").read_text(encoding="utf-8") == "initial content"


def test_worktree_cleanup(temp_git_repo: Path):
    manager = GitWorktreeManager(temp_git_repo)
    wt = manager.create_worktree(prefix="cleanup-")
    assert wt.exists()
    
    manager.remove_worktree(wt)
    assert not wt.exists()
    
    # Manager cleanup_all removes the workspace directory if owned
    workspace_base = manager.workspace_base
    manager.cleanup_all()
    assert not workspace_base.exists()


def test_cleanup_after_exception_in_context_manager(temp_git_repo: Path):
    captured_wt = None
    try:
        with GitWorktreeManager(temp_git_repo) as manager:
            captured_wt = manager.create_worktree(prefix="exc-")
            assert captured_wt.exists()
            raise RuntimeError("Simulated failure during execution")
    except RuntimeError:
        pass

    assert captured_wt is not None
    assert not captured_wt.exists()


def test_preservation_of_original_working_tree_state(temp_git_repo: Path):
    # Create uncommitted dirty file in original repo
    dirty_file = temp_git_repo / "dirty.txt"
    dirty_file.write_text("do not touch me", encoding="utf-8")

    with GitWorktreeManager(temp_git_repo) as manager:
        wt = manager.create_worktree(prefix="dirty-test-")
        # wt should only contain committed files
        assert not (wt / "dirty.txt").exists()
        
        # Modify wt
        (wt / "hello.txt").write_text("changed in wt", encoding="utf-8")

    # Original repo should remain strictly untouched
    assert dirty_file.exists()
    assert dirty_file.read_text(encoding="utf-8") == "do not touch me"
    assert (temp_git_repo / "hello.txt").read_text(encoding="utf-8") == "initial content"
