import fnmatch
import logging
import os
import subprocess
from pathlib import Path
from typing import NamedTuple

logger = logging.getLogger(__name__)

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "vendor",
    "dist",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".coverage",
    "htmlcov",
    ".tox",
    "target",
    ".gradle",
    ".idea",
    ".vscode",
    "coverage",
    ".turbo",
    ".next",
    ".nuxt",
}

IGNORED_FILES = {
    ".DS_Store",
    "Thumbs.db",
    ".directory",
}

BINARY_SUFFIXES = {
    ".pyc", ".pyo", ".pyd", ".class", ".o", ".so", ".dylib", ".dll", ".exe",
    ".bin", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".7z",
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".svg",
    ".pdf", ".mp4", ".mov", ".db", ".sqlite", ".sqlite3",
    ".woff", ".woff2", ".ttf", ".eot",
}

SOURCE_SUFFIXES = {
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".java", ".kt", ".kts", ".go", ".rs", ".cs", ".c", ".cpp",
    ".cc", ".cxx", ".h", ".hpp", ".rb", ".php", ".html", ".css",
    ".scss", ".sass", ".less", ".sql",
}


class GitMetadata(NamedTuple):
    commit_sha: str
    branch: str | None
    is_dirty: bool


class IngestionResult(NamedTuple):
    repository_root: Path
    repository_name: str
    git_meta: GitMetadata
    all_files: list[str]
    source_files: list[str]
    test_files: list[str]
    configuration_files: list[str]
    documentation_files: list[str]
    ci_files: list[str]
    source_to_test_mapping: dict[str, list[str]]
    total_files_discovered: int
    analyzed_files_count: int
    skipped_files_count: int
    warnings: list[str]


def parse_gitignore(repo_root: Path) -> list[str]:
    """Parses .gitignore file patterns from the repository root."""
    gitignore_file = repo_root / ".gitignore"
    if not gitignore_file.exists() or not gitignore_file.is_file():
        return []

    patterns: list[str] = []
    try:
        content = gitignore_file.read_text(encoding="utf-8", errors="replace")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            patterns.append(line)
    except Exception as exc:
        logger.warning(f"Error reading .gitignore: {exc}")
    return patterns


def is_ignored_by_patterns(rel_posix: str, patterns: list[str]) -> bool:
    """Checks whether a relative posix path matches any parsed .gitignore pattern."""
    for pat in patterns:
        clean_pat = pat.rstrip("/")
        if fnmatch.fnmatch(rel_posix, clean_pat) or fnmatch.fnmatch(os.path.basename(rel_posix), clean_pat):
            return True
        if pat.endswith("/") and (rel_posix.startswith(clean_pat + "/") or ("/" + clean_pat + "/") in ("/" + rel_posix)):
            return True
    return False


def get_git_metadata(repo_root: Path) -> GitMetadata:
    """Extracts git commit SHA, branch name, and dirty status via git commands."""
    commit_sha = "unavailable"
    branch_name = None
    is_dirty = False

    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True, timeout=10
        )
        commit_sha = res.stdout.strip()
    except Exception:
        pass

    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, check=True, timeout=10
        )
        b = res.stdout.strip()
        if b and b != "HEAD":
            branch_name = b
    except Exception:
        pass

    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "status", "--porcelain"],
            capture_output=True, text=True, check=True, timeout=10
        )
        is_dirty = bool(res.stdout.strip())
    except Exception:
        pass

    return GitMetadata(commit_sha=commit_sha, branch=branch_name, is_dirty=is_dirty)


def is_test_file(rel_path_posix: str) -> bool:
    """Determines if a file is a test or spec file based on directory structure and name."""
    low = rel_path_posix.lower()
    parts = low.split("/")
    filename = parts[-1]

    # Directories indicating tests
    if any(p in {"tests", "test", "__tests__", "spec", "specs"} for p in parts[:-1]):
        return True

    # Naming conventions
    if filename.startswith("test_") or filename.endswith("_test.py") or filename.endswith("-test.py"):
        return True
    if ".test." in filename or ".spec." in filename:
        return True
    if filename.endswith("test.go") or filename.endswith("spec.rb"):
        return True

    return False


def ingest_repository(
    repo_path: str | Path,
    max_files: int = 5000,
    max_file_size_bytes: int = 1_000_000,
) -> IngestionResult:
    """
    Ingests a repository with safety limits, .gitignore filtering, symlink validation,
    and automatic categorization of source, test, configuration, and documentation files.
    """
    root = Path(repo_path).resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Repository directory does not exist or is not a directory: {root}")

    warnings: list[str] = []
    git_meta = get_git_metadata(root)
    gitignore_patterns = parse_gitignore(root)

    all_files: list[str] = []
    source_files: list[str] = []
    test_files: list[str] = []
    configuration_files: list[str] = []
    documentation_files: list[str] = []
    ci_files: list[str] = []

    total_discovered = 0
    skipped_count = 0

    # Walk repository safely
    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
        # Filter directories in-place to avoid traversing into excluded trees
        dirnames[:] = [
            d for d in dirnames
            if d not in IGNORED_DIRS
            and not d.endswith(".egg-info")
            and not d.endswith(".dist-info")
            and not is_ignored_by_patterns(
                Path(os.path.join(dirpath, d)).resolve().relative_to(root).as_posix() + "/",
                gitignore_patterns
            )
        ]

        for fname in sorted(filenames):
            total_discovered += 1
            if fname in IGNORED_FILES:
                skipped_count += 1
                continue

            full_path = Path(os.path.join(dirpath, fname))

            # Symlink safety: do NOT follow symlinks pointing outside the repository root
            if full_path.is_symlink():
                try:
                    resolved_target = full_path.resolve()
                    if not resolved_target.is_relative_to(root):
                        warnings.append(f"Skipped symlink escaping repository root: {full_path.relative_to(root)}")
                        skipped_count += 1
                        continue
                except Exception:
                    skipped_count += 1
                    continue

            # Check binary suffix
            suffix = full_path.suffix.lower()
            if suffix in BINARY_SUFFIXES:
                skipped_count += 1
                continue

            try:
                rel_posix = full_path.relative_to(root).as_posix()
            except ValueError:
                skipped_count += 1
                continue

            # Check .gitignore
            if is_ignored_by_patterns(rel_posix, gitignore_patterns):
                skipped_count += 1
                continue

            # Check file size limit
            try:
                file_size = full_path.stat().st_size
                if file_size > max_file_size_bytes:
                    warnings.append(f"File {rel_posix} exceeded size limit ({file_size} bytes > {max_file_size_bytes} bytes).")
                    skipped_count += 1
                    continue
            except Exception:
                skipped_count += 1
                continue

            # Enforce max file count threshold
            if len(all_files) >= max_files:
                warnings.append(f"Repository file limit reached ({max_files} files). Remaining files skipped.")
                break

            all_files.append(rel_posix)

            # Categorize file
            if is_test_file(rel_posix):
                test_files.append(rel_posix)
            elif suffix in SOURCE_SUFFIXES:
                source_files.append(rel_posix)

            # Documentation files
            low_name = fname.lower()
            if low_name.startswith("readme") or low_name.startswith("contributing") or rel_posix.startswith("docs/") or suffix in {".md", ".rst", ".adoc"}:
                documentation_files.append(rel_posix)

            # CI files
            if rel_posix.startswith(".github/") or rel_posix.startswith(".gitlab-ci") or "jenkinsfile" in low_name or rel_posix.startswith(".circleci/"):
                ci_files.append(rel_posix)

            # Configuration / manifest files
            if fname in {
                "pyproject.toml", "package.json", "pom.xml", "build.gradle", "build.gradle.kts",
                "Cargo.toml", "go.mod", "requirements.txt", "setup.py", "setup.cfg", "tsconfig.json",
                "angular.json", "nest-cli.json", "vite.config.js", "vite.config.ts", "webpack.config.js",
                "Makefile", "Dockerfile", "docker-compose.yml", "docker-compose.yaml"
            } or suffix in {".toml", ".yaml", ".yml", ".json", ".xml"}:
                configuration_files.append(rel_posix)

        if len(all_files) >= max_files:
            break

    # Build source to test mapping heuristics
    source_to_test_mapping: dict[str, list[str]] = {}
    for src in source_files:
        src_stem = Path(src).stem.lower()
        matched_tests: list[str] = []
        for tst in test_files:
            tst_stem = Path(tst).stem.lower()
            if src_stem in tst_stem or tst_stem in src_stem:
                matched_tests.append(tst)
        if matched_tests:
            source_to_test_mapping[src] = sorted(matched_tests)

    return IngestionResult(
        repository_root=root,
        repository_name=root.name,
        git_meta=git_meta,
        all_files=sorted(all_files),
        source_files=sorted(source_files),
        test_files=sorted(test_files),
        configuration_files=sorted(configuration_files),
        documentation_files=sorted(documentation_files),
        ci_files=sorted(ci_files),
        source_to_test_mapping=source_to_test_mapping,
        total_files_discovered=total_discovered,
        analyzed_files_count=len(all_files),
        skipped_files_count=skipped_count,
        warnings=warnings,
    )
