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

TODO_PATTERN = re.compile(r"(?://|/\*)\s*(TODO|FIXME)[\s:]*(.*?)(?:\*/|$)", re.IGNORECASE)

IMPORT_PATTERN = re.compile(r"""(?:import\s+(?:\{[^}]*\}|[\w*]+(?:\s*,\s*\{[^}]*\})?)\s+from\s+['"]([^'"]+)['"]|require\(['"]([^'"]+)['"]\))""")
EXPORT_PATTERN = re.compile(r"""export\s+(?:default\s+)?(?:async\s+)?(?:function|class|interface|type|const|let|var)\s+([A-Za-z0-9_$]+)""")

CLASS_INTERFACE_PATTERN = re.compile(
    r"""(?:export\s+)?(?:abstract\s+)?(class|interface)\s+([A-Za-z0-9_$]+)(?:\s+extends\s+([A-Za-z0-9_$,\s]+))?(?:\s+implements\s+([A-Za-z0-9_$,\s]+))?"""
)

FUNCTION_PATTERN = re.compile(
    r"""(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(([^)]*)\)(?:\s*:\s*([^{;]+))?"""
)

ARROW_FN_PATTERN = re.compile(
    r"""(?:export\s+)?(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?\(([^)]*)\)(?:\s*:\s*([^{=]+))?\s*=>"""
)

METHOD_PATTERN = re.compile(
    r"""^\s*(?:public|private|protected|static|async|\*)*\s*([A-Za-z0-9_$]+)\s*\(([^)]*)\)(?:\s*:\s*([^{;]+))?\s*\{"""
)

DECISION_KEYWORDS = re.compile(r"\b(if|else if|for|while|catch|switch|case)\b|\?|&&|\|\|")


def estimate_js_complexity(body_text: str) -> int:
    """Estimates cyclomatic complexity of a JS/TS code block by counting control flow operators."""
    matches = DECISION_KEYWORDS.findall(body_text)
    return 1 + len(matches)


class TypeScriptJavaScriptAnalyzer(CodeAnalyzer):
    """
    Structural analyzer for TypeScript and JavaScript source files.
    
    NOTE:
    Uses a resilient structural parser. Clearly labeled as parser_type='structural_parser'
    and is_partial=True to distinguish from a full compiler AST.
    """

    def can_analyze(self, file_path: str) -> bool:
        return file_path.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"))

    def analyze_file(self, full_path: Path, rel_path: str) -> FileStructuralAnalysis:
        if not full_path.exists():
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="TypeScript" if rel_path.endswith((".ts", ".tsx")) else "JavaScript",
                parser_type="structural_parser",
                is_partial=True,
                error_message=f"File not found: {full_path}",
            )

        try:
            content = full_path.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return FileStructuralAnalysis(
                file_path=rel_path,
                language="TypeScript" if rel_path.endswith((".ts", ".tsx")) else "JavaScript",
                parser_type="structural_parser",
                is_partial=True,
                error_message=f"Read error: {exc}",
            )

        lines = content.splitlines()
        total_lines = len(lines)
        lang = "TypeScript" if rel_path.endswith((".ts", ".tsx")) else "JavaScript"

        # 1. TODO/FIXME markers
        todos: list[TodoMarker] = []
        for idx, line in enumerate(lines, start=1):
            match = TODO_PATTERN.search(line)
            if match:
                marker_type = "FIXME" if match.group(1).upper() == "FIXME" else "TODO"
                text = match.group(2).strip()
                todos.append(TodoMarker(marker_type=marker_type, text=text, lineno=idx))

        # 2. Imports and Exports
        imports: list[str] = []
        for match in IMPORT_PATTERN.finditer(content):
            imp = match.group(1) or match.group(2)
            if imp:
                imports.append(imp)

        exports: list[str] = []
        for match in EXPORT_PATTERN.finditer(content):
            exp = match.group(1)
            if exp:
                exports.append(exp)

        # 3. Classes and Interfaces
        classes: list[ClassModel] = []
        for idx, line in enumerate(lines, start=1):
            match = CLASS_INTERFACE_PATTERN.search(line)
            if match:
                kind, name, ext, imp = match.groups()
                bases = []
                if ext:
                    bases.extend([b.strip() for b in ext.split(",") if b.strip()])
                if imp:
                    bases.extend([i.strip() for i in imp.split(",") if i.strip()])
                is_abstract = (kind == "interface") or ("abstract class" in line)
                classes.append(
                    ClassModel(
                        name=name,
                        lineno=idx,
                        end_lineno=idx,  # Approximated
                        bases=bases,
                        is_abstract_or_interface=is_abstract,
                    )
                )

        # 4. Functions & Methods
        functions: list[FunctionModel] = []

        def parse_params(param_str: str) -> list[ParameterModel]:
            params = []
            if not param_str.strip():
                return params
            for p in param_str.split(","):
                p = p.strip()
                if not p:
                    continue
                type_ann = None
                if ":" in p:
                    p_name, type_ann = p.split(":", 1)
                    p_name = p_name.strip()
                    type_ann = type_ann.strip()
                else:
                    p_name = p
                params.append(ParameterModel(name=p_name, type_annotation=type_ann))
            return params

        # Top-level and exported functions
        for idx, line in enumerate(lines, start=1):
            fn_match = FUNCTION_PATTERN.search(line) or ARROW_FN_PATTERN.search(line)
            if fn_match:
                fn_name, param_str, ret_type = fn_match.groups()
                # Estimate block length: sample next 40 lines
                sample_block = "\n".join(lines[idx - 1 : min(idx + 40, total_lines)])
                comp = estimate_js_complexity(sample_block)
                has_br = bool(re.search(r"\b(if|switch)\b", sample_block))
                has_lp = bool(re.search(r"\b(for|while)\b", sample_block))
                has_try = "try" in sample_block and "catch" in sample_block

                # Call references
                calls = [c for c in re.findall(r"\b([A-Za-z0-9_$]+)\s*\(", sample_block) if c != fn_name]

                functions.append(
                    FunctionModel(
                        name=fn_name,
                        lineno=idx,
                        end_lineno=min(idx + 15, total_lines),
                        line_count=15,  # Heuristic estimation
                        parameters=parse_params(param_str or ""),
                        return_type=ret_type.strip() if ret_type else None,
                        complexity=comp,
                        has_branches=has_br,
                        has_loops=has_lp,
                        has_try_except=has_try,
                        calls=sorted(set(calls[:10])),
                        is_public=not fn_name.startswith("_"),
                    )
                )

        max_comp = max((f.complexity for f in functions), default=1)

        return FileStructuralAnalysis(
            file_path=rel_path,
            language=lang,
            parser_type="structural_parser",
            is_partial=True,  # Clearly labeled partial analysis
            classes=classes,
            functions=functions,
            imports=sorted(set(imports)),
            exports=sorted(set(exports)),
            todo_markers=todos,
            total_lines=total_lines,
            max_complexity=max_comp,
        )
