from abc import ABC, abstractmethod
from pathlib import Path

from codeforge.analysis.models import FileStructuralAnalysis


class CodeAnalyzer(ABC):
    """Abstract interface for language-specific structural code analyzers."""

    @abstractmethod
    def can_analyze(self, file_path: str) -> bool:
        """Determines if this analyzer can process the given file."""
        pass

    @abstractmethod
    def analyze_file(self, full_path: Path, rel_path: str) -> FileStructuralAnalysis:
        """Parses and extracts structural metadata from a source file."""
        pass
