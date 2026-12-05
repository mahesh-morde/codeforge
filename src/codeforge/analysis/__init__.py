"""CodeForge Repository Intelligence and Opportunity Discovery."""

from codeforge.analysis.analyzer import analyze_repository
from codeforge.analysis.models import (
    CandidateOpportunity,
    DetectedFramework,
    DetectedManifest,
    DetectedTestFramework,
    OpportunityCategory,
    OpportunityPotential,
    OpportunityReport,
    RepositoryManifest,
    manifest_canonical_sha256,
)
from codeforge.analysis.report_generator import (
    generate_manifest_json,
    generate_markdown_report,
    generate_opportunities_json,
    save_analysis_reports,
)

__all__ = [
    "analyze_repository",
    "CandidateOpportunity",
    "DetectedFramework",
    "DetectedManifest",
    "DetectedTestFramework",
    "OpportunityCategory",
    "OpportunityPotential",
    "OpportunityReport",
    "RepositoryManifest",
    "manifest_canonical_sha256",
    "generate_manifest_json",
    "generate_opportunities_json",
    "generate_markdown_report",
    "save_analysis_reports",
]
