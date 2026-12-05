"""
Prepares the controlled sample Git repository for Phase 7 Demo.
"""

from pathlib import Path
import subprocess
import shutil

DEMO_DIR = Path(__file__).parent.resolve()
REPO_DIR = DEMO_DIR / "sample_repo"


def setup_sample_repo():
    """Initializes a clean, reproducible sample git repository."""
    if REPO_DIR.exists():
        shutil.rmtree(REPO_DIR, ignore_errors=True)

    REPO_DIR.mkdir(parents=True, exist_ok=True)
    src_dir = REPO_DIR / "src"
    tests_dir = REPO_DIR / "tests"
    src_dir.mkdir(parents=True, exist_ok=True)
    tests_dir.mkdir(parents=True, exist_ok=True)

    # 1. Source code with calculate_discount
    (src_dir / "discount.py").write_text(
        "def calculate_discount(amount: float, percentage: float) -> float:\n"
        "    return amount\n",
        encoding="utf-8",
    )

    # 2. Baseline test in test_pricing.py (stem does not match discount, so discount is detected as untested module)
    (tests_dir / "test_pricing.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))\n"
        "from discount import calculate_discount\n\n"
        "def test_pricing_baseline():\n"
        "    assert calculate_discount(100.0, 0.0) == 100.0\n",
        encoding="utf-8",
    )

    # 3. Project manifest with pytest pythonpath configured
    (REPO_DIR / "pyproject.toml").write_text(
        '[project]\nname = "sample-pricing"\nversion = "0.1.0"\n\n'
        '[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        encoding="utf-8",
    )

    # 4. Initialize Git
    subprocess.run(["git", "init"], cwd=str(REPO_DIR), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "CodeForge Demo"], cwd=str(REPO_DIR), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "demo@codeforge.local"], cwd=str(REPO_DIR), capture_output=True, check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(REPO_DIR), capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit of sample calculator repository"], cwd=str(REPO_DIR), capture_output=True, check=True)

    print(f"Sample Git repository successfully prepared at: {REPO_DIR}")


if __name__ == "__main__":
    setup_sample_repo()
