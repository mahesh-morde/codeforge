"""
Deterministic Mutation Generator for benchmark task packages.
Generates bounded candidate MutationRecords across target files modified by reference patches.
Ensures zero mutation of original package artifacts and enforces syntax safety.
"""

import ast
import hashlib
import logging
from pathlib import Path
from typing import Any

from codeforge.quality.models import (
    MutationOperatorType,
    MutationOutcome,
    MutationRecord,
    MutationSummary,
)
from codeforge.quality.mutation_operators import (
    apply_single_mutation,
    discover_mutation_candidates,
    generate_mutation_diff,
)
from codeforge.quality.policy import QualityPolicy

logger = logging.getLogger(__name__)


class MutationGenerator:
    """
    Generates deterministic AST mutations for Python benchmark tasks.
    """

    def __init__(self, policy: QualityPolicy | None = None) -> None:
        self.policy = policy or QualityPolicy()

    def generate_mutants_for_source(
        self,
        source_code: str,
        file_path: str,
        max_mutants: int | None = None,
    ) -> list[MutationRecord]:
        """
        Generates valid, syntax-checked MutationRecords for a single source file.
        """
        limit = max_mutants or self.policy.max_mutants_per_task
        candidates = discover_mutation_candidates(source_code)
        records: list[MutationRecord] = []

        for idx, cand in enumerate(candidates):
            if len(records) >= limit:
                break

            result = apply_single_mutation(source_code, idx)
            if not result:
                continue

            mutated_code, target_cand = result

            # Verify syntax
            try:
                ast.parse(mutated_code)
            except SyntaxError:
                # Discard invalid mutant
                continue

            diff = generate_mutation_diff(source_code, mutated_code, file_path)
            mutant_hash = hashlib.sha256(mutated_code.encode("utf-8")).hexdigest()
            mutant_id = f"MUT-{idx+1:03d}-{mutant_hash[:8]}"

            # Extract original and mutated line snippets
            orig_lines = source_code.splitlines()
            mut_lines = mutated_code.splitlines()
            line_idx = max(0, target_cand.line_number - 1)
            orig_snippet = orig_lines[line_idx] if line_idx < len(orig_lines) else ""
            mut_snippet = mut_lines[line_idx] if line_idx < len(mut_lines) else ""

            records.append(
                MutationRecord(
                    mutant_id=mutant_id,
                    operator=target_cand.operator,
                    target_file=file_path,
                    line_number=target_cand.line_number,
                    original_snippet=orig_snippet.strip(),
                    mutated_snippet=mut_snippet.strip(),
                    diff=diff,
                    mutant_hash=mutant_hash,
                    outcome=MutationOutcome.NOT_RUN,
                )
            )

        return records

    def plan_mutations_for_package(
        self,
        target_files_content: dict[str, str],
        max_mutants: int | None = None,
    ) -> list[MutationRecord]:
        """
        Generates deterministic mutations across multiple target files up to policy ceilings.
        """
        limit = max_mutants or self.policy.max_mutants_per_task
        max_files = self.policy.max_files_mutated

        all_records: list[MutationRecord] = []
        eligible_files = [f for f in sorted(target_files_content.keys()) if f.endswith(".py")]

        for fpath in eligible_files[:max_files]:
            remaining = limit - len(all_records)
            if remaining <= 0:
                break
            code = target_files_content[fpath]
            file_mutants = self.generate_mutants_for_source(code, fpath, max_mutants=remaining)
            all_records.extend(file_mutants)

        return all_records
