import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlparse

IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", ".pytest_cache"}
IGNORED_FILES = {".DS_Store", "Thumbs.db"}

ALLOWED_PUBLIC_GIT_SCHEMES = {"https", "http", "git"}


def is_remote_git_url(value: str) -> bool:
    """Returns True if value looks like a remote VCS / Git URL."""
    stripped = (value or "").strip().lower()
    return stripped.startswith(("https://", "http://", "git://", "ssh://", "file://", "ext::")) or (
        "@" in stripped and ":" in stripped and not stripped.startswith("/")
    )


def validate_public_git_url(url: str) -> str:
    """
    Validates a public Git repository URL and rejects unsafe schemes or option injection.
    Allows only https://, http://, and git:// URLs.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Repository URL cannot be empty.")
    if cleaned.startswith("-"):
        raise ValueError("Invalid repository URL: cannot start with '-'.")
    if any(ch in cleaned for ch in ("\n", "\r", "\x00")):
        raise ValueError("Invalid repository URL: contains control characters.")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_PUBLIC_GIT_SCHEMES:
        raise ValueError(
            f"Unsupported or unsafe repository URL scheme '{scheme or 'unknown'}'. "
            "Only public https://, http://, or git:// URLs are allowed."
        )
    if not parsed.netloc:
        raise ValueError("Invalid repository URL: missing host name.")
    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in repository URL are not allowed.")

    return cleaned


def derive_repo_slug(url: str) -> str:
    """Derives a safe filesystem directory name from a repository URL."""
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    raw_name = path_parts[-1] if path_parts else parsed.netloc
    if raw_name.endswith(".git"):
        raw_name = raw_name[:-4]
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_name).strip("-.")
    return slug or "cloned-repo"


def clone_public_repository(
    url: str,
    target_dir: Path,
    branch: str | None = None,
    depth: int | None = 1,
    timeout_seconds: int = 180,
) -> Path:
    """
    Clones a public Git repository into target_dir without interactive prompts.
    Uses '--' separator and GIT_TERMINAL_PROMPT=0 to prevent option injection or credential hangs.
    """
    safe_url = validate_public_git_url(url)
    dest = Path(target_dir).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"Target directory already exists and is not empty: {dest}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["git", "clone"]
    if depth is not None and depth > 0:
        cmd.extend(["--depth", str(int(depth))])
    if branch:
        cleaned_branch = branch.strip()
        if cleaned_branch.startswith("-") or not re.match(r"^[A-Za-z0-9._/-]+$", cleaned_branch):
            raise ValueError(f"Invalid branch name: {branch}")
        cmd.extend(["--branch", cleaned_branch])
    cmd.extend(["--", safe_url, str(dest)])

    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        env=env,
        shell=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"git clone failed (exit {proc.returncode}): {err}")

    return dest

def git_revision(repo: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return "unavailable"

def inventory(repo: Path) -> list[str]:
    paths = []
    for path in sorted(repo.rglob("*")):
        if path.is_file():
            if path.name in IGNORED_FILES:
                continue
            rel = path.relative_to(repo)
            if not any(part in IGNORED_DIRS or part.endswith(".egg-info") for part in rel.parts):
                paths.append(rel.as_posix())
    return paths

def detect_signals(paths: list[str]) -> dict:
    signals = {"languages": [], "frameworks": [], "test_files": [], "manifests": []}
    suffix_map = {".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript/React",
                  ".js": "JavaScript", ".jsx": "JavaScript/React", ".java": "Java",
                  ".go": "Go", ".rs": "Rust", ".cs": "C#"}
    seen = set()
    for name in paths:
        suffix = Path(name).suffix.lower()
        if suffix in suffix_map:
            seen.add(suffix_map[suffix])
        low = name.lower()
        if "test" in low or "spec" in low:
            signals["test_files"].append(name)
        if Path(name).name in {"pyproject.toml", "package.json", "pom.xml", "go.mod",
                               "Cargo.toml", "requirements.txt"}:
            signals["manifests"].append(name)
    signals["languages"] = sorted(seen)
    if any(n.endswith("angular.json") for n in paths):
        signals["frameworks"].append("Angular")
    if any("nest-cli.json" in n for n in paths):
        signals["frameworks"].append("NestJS")
    if "package.json" in paths:
        signals["frameworks"].append("Node.js ecosystem")
    if any(n.endswith(("pyproject.toml", "requirements.txt")) for n in paths):
        signals["frameworks"].append("Python ecosystem")
    return signals

def inspect_repository(repo_path: str | Path) -> dict:
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise ValueError(f"Repository directory does not exist: {repo}")
    paths = inventory(repo)
    return {"repository_path": str(repo), "starting_revision": git_revision(repo),
            "file_count": len(paths), "files": paths, "signals": detect_signals(paths)}

def stable_json_sha256(data: dict) -> str:
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()
