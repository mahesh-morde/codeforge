import logging
from datetime import datetime, timezone
from pathlib import Path

from codeforge.analysis.analyzer_registry import AnalyzerRegistry
from codeforge.analysis.dependencies import analyze_manifests
from codeforge.analysis.detector import detect_frameworks, detect_languages
from codeforge.analysis.ingestion import ingest_repository
from codeforge.analysis.models import (
    OpportunityPotential,
    OpportunityReport,
    RepositoryManifest,
)
from codeforge.analysis.opportunity_finder import OpportunityFinder
from codeforge.analysis.test_discovery import discover_test_frameworks

logger = logging.getLogger(__name__)


def analyze_repository(
    repo_path: str | Path,
    max_files: int = 5000,
    max_file_size_bytes: int = 1_000_000,
) -> tuple[RepositoryManifest, OpportunityReport]:
    """
    Main entry point for repository intelligence and candidate opportunity discovery.
    
    Orchestrates:
    1. Repository ingestion (Git metadata, .gitignore filtering, file categorization).
    2. Language distribution calculation.
    3. Manifest and dependency parsing (Python, JS/TS, Java, Rust, Go).
    4. Framework and technology detection with confidence scoring.
    5. Test runner discovery and suggested command synthesis.
    6. Structural code analysis (AST parsing for Python, structural parser for TS/JS).
    7. Explainable candidate opportunity discovery.
    8. Deterministic opportunity scoring and ranking.
    """
    repo_root = Path(repo_path).resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise ValueError(f"Repository path does not exist or is not a directory: {repo_root}")

    # 1. Ingestion
    ingestion = ingest_repository(
        repo_root,
        max_files=max_files,
        max_file_size_bytes=max_file_size_bytes,
    )
    all_warnings: list[str] = list(ingestion.warnings)

    # 2. Languages
    lang_stats = detect_languages(repo_root, ingestion.all_files)

    # 3. Dependencies & Manifests
    dep_summary, detected_manifests, dep_warnings = analyze_manifests(
        repo_root, ingestion.configuration_files
    )
    all_warnings.extend(dep_warnings)

    # 4. Frameworks
    detected_frameworks = detect_frameworks(ingestion.all_files, dep_summary)

    # 5. Test discovery
    detected_test_frameworks = discover_test_frameworks(
        ingestion.all_files, ingestion.test_files, dep_summary
    )

    # 6. Structural AST Analysis
    registry = AnalyzerRegistry()
    structural_summary, ast_warnings = registry.analyze_repository_files(
        repo_root, ingestion.source_files
    )
    all_warnings.extend(ast_warnings)

    # 7. Opportunity Discovery & Scoring
    finder = OpportunityFinder(
        ingestion=ingestion,
        structural=structural_summary,
        dependencies=dep_summary,
    )
    opportunities = finder.discover_opportunities()

    # 8. Build Opportunity Report
    high_count = sum(1 for o in opportunities if o.potential == OpportunityPotential.HIGH)
    med_count = sum(1 for o in opportunities if o.potential == OpportunityPotential.MEDIUM)
    low_count = sum(1 for o in opportunities if o.potential == OpportunityPotential.LOW)

    opp_report = OpportunityReport(
        schema_version="1.0",
        repository_name=ingestion.repository_name,
        commit_sha=ingestion.git_meta.commit_sha,
        total_opportunities=len(opportunities),
        high_potential_count=high_count,
        medium_potential_count=med_count,
        low_potential_count=low_count,
        opportunities=opportunities,
    )

    # 9. Build Repository Manifest
    manifest = RepositoryManifest(
        schema_version="1.0",
        repository_root=str(repo_root),
        repository_name=ingestion.repository_name,
        commit_sha=ingestion.git_meta.commit_sha,
        branch=ingestion.git_meta.branch,
        is_dirty=ingestion.git_meta.is_dirty,
        analyzed_at=datetime.now(timezone.utc).isoformat(),
        analyzer_version="0.2.0",
        total_files=ingestion.total_files_discovered,
        analyzed_files=ingestion.analyzed_files_count,
        skipped_files=ingestion.skipped_files_count,
        language_statistics=lang_stats,
        detected_frameworks=detected_frameworks,
        detected_manifests=detected_manifests,
        detected_test_frameworks=detected_test_frameworks,
        test_files=ingestion.test_files,
        source_files=ingestion.source_files,
        configuration_files=ingestion.configuration_files,
        documentation_files=ingestion.documentation_files,
        ci_files=ingestion.ci_files,
        source_to_test_mapping=ingestion.source_to_test_mapping,
        dependency_summary=dep_summary,
        structural_analysis=structural_summary,
        analysis_warnings=sorted(set(all_warnings)),
    )

    return manifest, opp_report
