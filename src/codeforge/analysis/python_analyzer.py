import ast
import logging
import re
from pathlib import Path

from codeforge.analysis.base_analyzer import CodeAnalyzer
from codeforge.analysis.models import (
    ClassModel,
    FileStructuralAnalysis,
    FunctionModel,
    ParameterModel,
    TodoMarker,
)

logger = logging.getLogger(__name__)

TODO_PATTERN = re.compile(r"#\s*(TODO|FIXME)[\s:]*(.*)", re.IGNORECASE)


def calculate_cyclomatic_complexity(node: ast.AST) -> int:
    """
    Computes approximate cyclomatic complexity (McCabe) of a function or method AST node.
    Complexity = 1 + count of decision points (if, for, while, except, with, assert, boolean ops, comprehensions).
    """
    complexity = 1
    for child in ast.walk(node):
        if isinstance(child, (ast.If, ast.IfExp)):
            complexity += 1
        elif isinstance(child, (ast.For, ast.AsyncFor, ast.While)):
            complexity += 1
        elif isinstance(child, ast.ExceptHandler):
            complexity += 1
        elif isinstance(child, (ast.With, ast.AsyncWith)):
            complexity += 1
        elif isinstance(child, ast.Assert):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += max(len(child.values) - 1, 1)
        elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for generator in child.generators:
                complexity += 1 + len(generator.ifs)
    return complexity


class PythonASTVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.imports: list[str] = []
        self.classes: list[ClassModel] = []
        self.functions: list[FunctionModel] = []
        self._current_class: ClassModel | None = None

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module or ""
        for alias in node.names:
            self.imports.append(f"{mod}.{alias.name}" if mod else alias.name)
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases: list[str] = []
        is_abstract = False
        for b in node.bases:
            b_str = ast.unparse(b) if hasattr(ast, "unparse") else getattr(b, "id", "")
            bases.append(b_str)
            if b_str in {"ABC", "Protocol"} or "Abstract" in b_str:
                is_abstract = True

        for decorator in node.decorator_list:
            dec_str = ast.unparse(decorator) if hasattr(ast, "unparse") else ""
            if "abstract" in dec_str.lower():
                is_abstract = True

        # Count methods inside this class
        method_count = sum(1 for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))

        cls_model = ClassModel(
            name=node.name,
            lineno=node.lineno,
            end_lineno=getattr(node, "end_lineno", node.lineno),
            docstring=ast.get_docstring(node),
            bases=bases,
            method_count=method_count,
            is_abstract_or_interface=is_abstract,
        )
        self.classes.append(cls_model)

        # Visit class body while tracking current class context
        prev_class = self._current_class
        self._current_class = cls_model
        self.generic_visit(node)
        self._current_class = prev_class

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._handle_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._handle_function(node)

    def _handle_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        is_method = self._current_class is not None
        class_name = self._current_class.name if self._current_class else None

        end_lineno = getattr(node, "end_lineno", node.lineno)
        line_count = max(end_lineno - node.lineno + 1, 1)

        # Extract parameters
        params: list[ParameterModel] = []
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            if is_method and arg.arg in {"self", "cls"}:
                continue
            type_ann = ast.unparse(arg.annotation) if (hasattr(ast, "unparse") and arg.annotation) else None
            params.append(ParameterModel(name=arg.arg, type_annotation=type_ann))

        if node.args.vararg:
            params.append(ParameterModel(name=f"*{node.args.vararg.arg}"))
        if node.args.kwarg:
            params.append(ParameterModel(name=f"**{node.args.kwarg.arg}"))

        # Return annotation
        return_type = ast.unparse(node.returns) if (hasattr(ast, "unparse") and node.returns) else None

        # Complexity and control flow signals
        complexity = calculate_cyclomatic_complexity(node)
        has_branches = any(isinstance(n, (ast.If, ast.IfExp, ast.BoolOp)) for n in ast.walk(node))
        has_loops = any(isinstance(n, (ast.For, ast.AsyncFor, ast.While)) for n in ast.walk(node))
        has_try = any(isinstance(n, (ast.Try, ast.TryStar if hasattr(ast, "TryStar") else ast.Try)) for n in ast.walk(node))

        # Static call references
        calls: list[str] = []
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)

        is_public = not node.name.startswith("_") or node.name in {"__init__", "__call__", "__enter__", "__exit__"}

        fn_model = FunctionModel(
            name=node.name,
            lineno=node.lineno,
            end_lineno=end_lineno,
            line_count=line_count,
            is_method=is_method,
            class_name=class_name,
            parameters=params,
            return_type=return_type,
            docstring=ast.get_docstring(node),
            complexity=complexity,
            has_branches=has_branches,
            has_loops=has_loops,
            has_try_except=has_try,
            calls=sorted(set(calls)),
            is_public=is_public,
        )
        self.functions.append(fn_model)
        # Note: Do not generic_visit inner statements here to avoid double-visiting nested defs outside context
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.visit(item)


class PythonASTAnalyzer(CodeAnalyzer):
    """Structural code analyzer for Python using the standard library `ast` module."""

    def can_analyze(self, file_path: str) -> bool:
        return file_path.endswith((".py", ".pyi"))

    def analyze_file(self, full_path: Path, rel_path: str) -> FileStructuralAnalysis:
        if not full_path.exists():
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="Python",
                parser_type="ast",
                is_partial=True,
                error_message=f"File not found: {full_path}",
            )

        try:
            content = full_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="Python",
                parser_type="ast",
                is_partial=True,
                error_message=f"Read error: {exc}",
            )

        lines = content.splitlines()
        total_lines = len(lines)

        # Extract TODO/FIXME markers from comments
        todos: list[TodoMarker] = []
        for idx, line in enumerate(lines, start=1):
            match = TODO_PATTERN.search(line)
            if match:
                marker_type = "FIXME" if match.group(1).upper() == "FIXME" else "TODO"
                text = match.group(2).strip()
                todos.append(TodoMarker(marker_type=marker_type, text=text, lineno=idx))

        # Parse AST
        try:
            tree = ast.parse(content, filename=rel_path)
            visitor = PythonASTVisitor()
            visitor.visit(tree)

            max_comp = max((f.complexity for f in visitor.functions), default=1)

            return FileStructuralAnalysis(
                file_path=rel_path,
                language="Python",
                parser_type="ast",
                is_partial=False,
                classes=visitor.classes,
                functions=visitor.functions,
                imports=sorted(set(visitor.imports)),
                exports=[],
                todo_markers=todos,
                total_lines=total_lines,
                max_complexity=max_comp,
            )

        except SyntaxError as exc:
            logger.debug(f"Syntax error parsing {rel_path}: {exc}")
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="Python",
                parser_type="ast",
                is_partial=True,
                todo_markers=todos,
                total_lines=total_lines,
                error_message=f"SyntaxError at line {exc.lineno}: {exc.msg}",
            )
        except Exception as exc:
            logger.debug(f"AST parse error in {rel_path}: {exc}")
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="Python",
                parser_type="ast",
                is_partial=True,
                todo_markers=todos,
                total_lines=total_lines,
                error_message=f"AST parse failure: {exc}",
            )
