"""
Deterministic Python AST mutation operators for benchmark test evaluation.
Applies single-point mutations to comparison operators, boolean logic, constants,
return values, and boundary conditions.
"""

import ast
import difflib
import hashlib
from typing import Any

from codeforge.quality.models import MutationOperatorType, MutationRecord


class MutationCandidate:
    """Represents a potential mutation location discovered in an AST."""

    def __init__(
        self,
        operator: MutationOperatorType,
        node: ast.AST,
        parent: ast.AST | None,
        field_name: str | None,
        index: int | None,
        line_number: int,
        description: str,
        mutator: Any,
    ) -> None:
        self.operator = operator
        self.node = node
        self.parent = parent
        self.field_name = field_name
        self.index = index
        self.line_number = line_number
        self.description = description
        self.mutator = mutator


def discover_mutation_candidates(source_code: str) -> list[MutationCandidate]:
    """
    Parses Python source code and returns a deterministic list of mutation candidates.
    Sorted by line number and column offset.
    """
    try:
        tree = ast.parse(source_code)
    except SyntaxError:
        return []

    candidates: list[MutationCandidate] = []

    for node in ast.walk(tree):
        line_no = getattr(node, "lineno", 1)

        # 1. Comparison Operator Mutations
        if isinstance(node, ast.Compare) and node.ops:
            for i, op in enumerate(node.ops):
                # Eq <-> NotEq
                if isinstance(op, ast.Eq):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.COMPARISON,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '==' with '!='",
                        mutator=lambda: ast.NotEq(),
                    ))
                elif isinstance(op, ast.NotEq):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.COMPARISON,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '!=' with '=='",
                        mutator=lambda: ast.Eq(),
                    ))
                # Boundary / Inequality
                elif isinstance(op, ast.Lt):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.BOUNDARY,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '<' with '<='",
                        mutator=lambda: ast.LtE(),
                    ))
                elif isinstance(op, ast.LtE):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.BOUNDARY,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '<=' with '<'",
                        mutator=lambda: ast.Lt(),
                    ))
                elif isinstance(op, ast.Gt):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.BOUNDARY,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '>' with '>='",
                        mutator=lambda: ast.GtE(),
                    ))
                elif isinstance(op, ast.GtE):
                    candidates.append(MutationCandidate(
                        operator=MutationOperatorType.BOUNDARY,
                        node=node,
                        parent=None,
                        field_name="ops",
                        index=i,
                        line_number=line_no,
                        description="Replace '>=' with '>'",
                        mutator=lambda: ast.Gt(),
                    ))

        # 2. Boolean Operator Mutations
        elif isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                candidates.append(MutationCandidate(
                    operator=MutationOperatorType.BOOLEAN_OPERATOR,
                    node=node,
                    parent=None,
                    field_name="op",
                    index=None,
                    line_number=line_no,
                    description="Replace 'and' with 'or'",
                    mutator=lambda: ast.Or(),
                ))
            elif isinstance(node.op, ast.Or):
                candidates.append(MutationCandidate(
                    operator=MutationOperatorType.BOOLEAN_OPERATOR,
                    node=node,
                    parent=None,
                    field_name="op",
                    index=None,
                    line_number=line_no,
                    description="Replace 'or' with 'and'",
                    mutator=lambda: ast.And(),
                ))

        # 3. Constant Mutations (Boolean & Small Ints)
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                val = not node.value
                candidates.append(MutationCandidate(
                    operator=MutationOperatorType.CONSTANT,
                    node=node,
                    parent=None,
                    field_name="value",
                    index=None,
                    line_number=line_no,
                    description=f"Invert boolean constant to {val}",
                    mutator=lambda v=val: v,
                ))
            elif isinstance(node.value, int) and node.value in (0, 1):
                val = 1 if node.value == 0 else 0
                candidates.append(MutationCandidate(
                    operator=MutationOperatorType.CONSTANT,
                    node=node,
                    parent=None,
                    field_name="value",
                    index=None,
                    line_number=line_no,
                    description=f"Invert integer constant {node.value} to {val}",
                    mutator=lambda v=val: v,
                ))

        # 4. Return Value Mutation
        elif isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                candidates.append(MutationCandidate(
                    operator=MutationOperatorType.RETURN_VALUE,
                    node=node,
                    parent=None,
                    field_name="value",
                    index=None,
                    line_number=line_no,
                    description="Replace return value with None",
                    mutator=lambda: ast.Constant(value=None),
                ))

    # Sort deterministically by line number and operator value
    candidates.sort(key=lambda c: (c.line_number, c.operator.value, c.description))
    return candidates


def apply_single_mutation(
    source_code: str,
    candidate_index: int,
) -> tuple[str, MutationCandidate] | None:
    """
    Applies the mutation candidate at `candidate_index` to a fresh AST parse of source_code.
    Returns (mutated_source_code, candidate) or None if application fails.
    """
    candidates = discover_mutation_candidates(source_code)
    if candidate_index < 0 or candidate_index >= len(candidates):
        return None

    target = candidates[candidate_index]
    tree = ast.parse(source_code)

    # Re-locate the exact matching node by line and type
    matched_node = None
    for node in ast.walk(tree):
        if (
            getattr(node, "lineno", None) == target.line_number
            and type(node) is type(target.node)
        ):
            matched_node = node
            break

    if not matched_node:
        return None

    try:
        new_val = target.mutator()
        if target.field_name == "ops" and target.index is not None:
            matched_node.ops[target.index] = new_val
        elif target.field_name == "op":
            matched_node.op = new_val
        elif target.field_name == "value":
            if isinstance(matched_node, ast.Constant):
                matched_node.value = new_val
            elif isinstance(matched_node, ast.Return):
                matched_node.value = new_val

        ast.fix_missing_locations(tree)
        mutated_code = ast.unparse(tree)
        return mutated_code, target
    except Exception:
        return None


def generate_mutation_diff(original: str, mutated: str, file_path: str) -> str:
    """Generates unified diff between original and mutated source code."""
    orig_lines = original.splitlines(keepends=True)
    mut_lines = mutated.splitlines(keepends=True)
    diff = difflib.unified_diff(
        orig_lines,
        mut_lines,
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
    )
    return "".join(diff)
