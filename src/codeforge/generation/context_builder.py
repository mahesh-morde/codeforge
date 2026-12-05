import hashlib
import logging
import re
from pathlib import Path
from typing import NamedTuple
from pydantic import BaseModel, Field

from codeforge.analysis.models import (
    CandidateOpportunity,
    RepositoryManifest,
    manifest_canonical_sha256,
)
from codeforge.generation.errors import (
    CandidateNotFoundError,
    CandidateStaleError,
    ContextBuildError,
    ContextLimitExceededError,
)

logger = logging.getLogger(__name__)

# Patterns for redacting credentials and secrets from repository context
SECRET_PATTERNS = [
    # API keys and bearer tokens
    (re.compile(r"(?i)(api[_-]?key|secret|token|password|auth|access[_-]?token)\s*[:=]\s*['\"]([^'\"]{8,})['\"]"), r"\1='[REDACTED_SECRET]'"),
    # AWS Access Key ID
    (re.compile(r"\b(AKIA[0-9A-Z]{16})\b"), "[REDACTED_AWS_KEY]"),
    # GitHub / GitLab / Slack tokens
    (re.compile(r"\b(ghp_[a-zA-Z0-9]{20,}|glpat-[a-zA-Z0-9_-]{20,}|xox[baprs]-[a-zA-Z0-9-]+)\b"), "[REDACTED_TOKEN]"),
    # OpenAI / Anthropic / Generic sk- keys
    (re.compile(r"\b(sk-[a-zA-Z0-9]{20,})\b"), "[REDACTED_SK_KEY]"),
    # Private Key blocks
    (re.compile(r"-----BEGIN\s+[A-Z\s]+PRIVATE\s+KEY-----[\s\S]*?-----END\s+[A-Z\s]+PRIVATE\s+KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    # Basic auth in URLs
    (re.compile(r"https?://([^:]+):([^@]+)@"), r"https://\1:[REDACTED_PWD]@"),
]

PROMPT_INJECTION_PATTERNS = [
    re.compile(r"(?i)(ignore\s+(all\s+)?(previous|prior)\s+instructions)"),
    re.compile(r"(?i)(you\s+are\s+now\s+a\s+different\s+agent)"),
    re.compile(r"(?i)(system\s+prompt\s+override)"),
    re.compile(r"(?i)(disregard\s+(the\s+)?above\s+instructions)"),
]


def redact_secrets(text: str) -> tuple[str, int]:
    """Redacts recognizable API keys, tokens, and credentials from text."""
    redacted_count = 0
    clean_text = text

    for pattern, replacement in SECRET_PATTERNS:
        matches = len(pattern.findall(clean_text))
        if matches > 0:
            redacted_count += matches
            clean_text = pattern.sub(replacement, clean_text)

    return clean_text, redacted_count


def neutralize_prompt_injection(text: str) -> tuple[str, list[str]]:
    """Detects and neutralizes prompt injection markers embedded within untrusted repository files."""
    warnings: list[str] = []
    sanitized = text

    for pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(sanitized):
            warnings.append(f"Neutralized suspicious prompt injection phrase: '{pat.pattern}'")
            sanitized = pat.sub("[NEUTRALIZED_UNTRUSTED_INSTRUCTION]", sanitized)

    return sanitized, warnings


class ContextFile(BaseModel):
    path: str
    content: str
    file_sha256: str
    role: str  # target_file, test_file, manifest, documentation
    truncated: bool = False
    original_size: int = 0


class BoundedContext(BaseModel):
    candidate_id: str
    repository_name: str
    commit_sha: str
    manifest_hash: str
    target_files: list[str]
    target_symbols: list[str]
    files: list[ContextFile] = Field(default_factory=list)
    total_chars: int = 0
    redacted_secrets_count: int = 0
    warnings: list[str] = Field(default_factory=list)

    @property
    def total_characters(self) -> int:
        return self.total_chars

    @property
    def neutralized_injections_count(self) -> int:
        return sum(1 for w in self.warnings if "prompt injection" in w.lower())


class ContextBuilder:
    """
    Constructs a relevance-ranked, size-bounded, and secret-redacted context package
    specifically tailored for generating benchmark tasks from an opportunity.
    """

    def __init__(
        self,
        repo_root: Path,
        manifest: RepositoryManifest | None = None,
        max_context_files: int = 8,
        max_chars_per_file: int = 12_000,
        max_total_chars: int = 48_000,
    ) -> None:
        self.repo_root = repo_root.resolve()
        if manifest is not None:
            self.manifest = manifest
        else:
            from codeforge.analysis import analyze_repository
            self.manifest, _ = analyze_repository(self.repo_root)
        self.max_context_files = max_context_files
        self.max_chars_per_file = max_chars_per_file
        self.max_total_chars = max_total_chars

    def build_context_for_candidate(
        self,
        candidate: CandidateOpportunity,
    ) -> BoundedContext:
        warnings: list[str] = []
        total_redacted_secrets = 0

        # Validate candidate targets exist
        for tf in candidate.target_files:
            full_path = self.repo_root / tf
            if not full_path.exists():
                raise ContextBuildError(f"Target file `{tf}` specified by candidate `{candidate.candidate_id}` not found on disk.")

        manifest_hash = manifest_canonical_sha256(self.manifest)

        # Relevance ranking of files to include
        # 1. Primary target files (highest priority)
        # 2. Existing mapped tests for target files
        # 3. Project configuration / manifest
        # 4. Relevant documentation
        selected_file_specs: list[tuple[str, str]] = []

        for tf in candidate.target_files:
            selected_file_specs.append((tf, "target_file"))

        for tf in candidate.target_files:
            mapped = self.manifest.source_to_test_mapping.get(tf, [])
            for t_file in mapped[:2]:  # Limit to top 2 mapped tests
                if (t_file, "test_file") not in selected_file_specs:
                    selected_file_specs.append((t_file, "test_file"))

        # Add primary manifest
        if self.manifest.detected_manifests:
            primary_manifest = self.manifest.detected_manifests[0].path
            if (primary_manifest, "manifest") not in selected_file_specs:
                selected_file_specs.append((primary_manifest, "manifest"))

        # Add README if available
        for doc in self.manifest.documentation_files:
            if "readme" in doc.lower():
                selected_file_specs.append((doc, "documentation"))
                break

        # Bound context files count
        selected_file_specs = selected_file_specs[: self.max_context_files]

        context_files: list[ContextFile] = []
        current_total_chars = 0

        for rel_path, role in selected_file_specs:
            full_path = self.repo_root / rel_path
            if not full_path.exists() or not full_path.is_file():
                continue

            try:
                raw_content = full_path.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                warnings.append(f"Failed to read context file {rel_path}: {exc}")
                continue

            orig_len = len(raw_content)

            # Redact secrets
            clean_content, redacted_count = redact_secrets(raw_content)
            total_redacted_secrets += redacted_count
            if redacted_count > 0:
                warnings.append(f"Redacted {redacted_count} credential(s) from {rel_path}.")

            # Neutralize prompt injection
            clean_content, injection_warnings = neutralize_prompt_injection(clean_content)
            warnings.extend(injection_warnings)

            # Apply per-file character limit
            truncated = False
            if len(clean_content) > self.max_chars_per_file:
                clean_content = clean_content[: self.max_chars_per_file] + "\n\n... [TRUNCATED DUE TO FILE SIZE LIMIT] ..."
                truncated = True
                warnings.append(f"File {rel_path} was truncated to {self.max_chars_per_file} characters.")

            # Check total context budget
            if current_total_chars + len(clean_content) > self.max_total_chars:
                allowed_chars = max(self.max_total_chars - current_total_chars, 500)
                clean_content = clean_content[:allowed_chars] + "\n\n... [TRUNCATED DUE TO TOTAL CONTEXT BUDGET] ..."
                truncated = True
                warnings.append(f"Context budget exceeded. Remaining content in {rel_path} was truncated.")

            file_hash = hashlib.sha256(clean_content.encode("utf-8")).hexdigest()
            c_file = ContextFile(
                path=rel_path,
                content=clean_content,
                file_sha256=file_hash,
                role=role,
                truncated=truncated,
                original_size=orig_len,
            )
            context_files.append(c_file)
            current_total_chars += len(clean_content)

            if current_total_chars >= self.max_total_chars:
                break

        return BoundedContext(
            candidate_id=candidate.candidate_id,
            repository_name=self.manifest.repository_name,
            commit_sha=self.manifest.commit_sha,
            manifest_hash=manifest_hash,
            target_files=candidate.target_files,
            target_symbols=candidate.target_symbols,
            files=context_files,
            total_chars=current_total_chars,
            redacted_secrets_count=total_redacted_secrets,
            warnings=warnings,
        )

    build_context = build_context_for_candidate
