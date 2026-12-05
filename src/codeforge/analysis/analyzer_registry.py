import logging
from pathlib import Path

from codeforge.analysis.base_analyzer import CodeAnalyzer
from codeforge.analysis.models import (
    FileStructuralAnalysis,
    StructuralSummary,
)
from codeforge.analysis.python_analyzer import PythonASTAnalyzer
from codeforge.analysis.ts_js_analyzer import TypeScriptJavaScriptAnalyzer

logger = logging.getLogger(__name__)


class AnalyzerRegistry:
    """Coordinates language-specific code analyzers and builds an aggregated StructuralSummary."""

    def __init__(self, analyzers: list[CodeAnalyzer] | None = None) -> None:
        self.analyzers: list[CodeAnalyzer] = analyzers or [
            PythonASTAnalyzer(),
            TypeScriptJavaScriptAnalyzer(),
        ]

    def get_analyzer(self, file_path: str) -> CodeAnalyzer | None:
        for a in self.analyzers:
            if a.can_analyze(file_path):
                return a
        return None

    def analyze_repository_files(
        self, repo_root: Path, file_paths: list[str]
    ) -> tuple[StructuralSummary, list[str]]:
        """
        Executes structural code analysis over all matching source files in the repository.
        Collects file-level models, complexity metrics, and TODO/FIXME markers.
        """
        summary = StructuralSummary()
        warnings: list[str] = []

        total_complexity_sum = 0
        total_functions_counted = 0
        high_complexity_list: list[str] = []

        for rel_path in file_paths:
            analyzer = self.get_analyzer(rel_path)
            if not analyzer:
                continue

            full_path = repo_root / rel_path
            try:
                analysis = analyzer.analyze_file(full_path, rel_path)
                summary.files[rel_path] = analysis

                if analysis.error_message:
                    warnings.append(f"Analysis warning for {rel_path}: {analysis.error_message}")

                summary.total_classes += len(analysis.classes)
                summary.total_todos += len(analysis.todo_markers)

                for fn in analysis.functions:
                    if fn.is_method:
                        summary.total_methods += 1
                    else:
                        summary.total_functions += 1

                    total_complexity_sum += fn.complexity
                    total_functions_counted += 1

                    if fn.complexity >= 8:
                        fn_label = f"{rel_path}:{fn.name} (complexity {fn.complexity})"
                        high_complexity_list.append(fn_label)

            except Exception as exc:
                warnings.append(f"Unexpected error analyzing {rel_path}: {exc}")
                logger.debug(f"Error in {rel_path}: {exc}")

        if total_functions_counted > 0:
            summary.average_complexity = round(total_complexity_sum / total_functions_counted, 2)
        summary.high_complexity_functions = sorted(high_complexity_list)

        return summary, warnings
