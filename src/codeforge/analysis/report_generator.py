import json
from pathlib import Path

from codeforge.analysis.models import (
    OpportunityReport,
    RepositoryManifest,
)


def generate_manifest_json(manifest: RepositoryManifest) -> str:
    """Produces canonical, deterministic JSON for the repository manifest."""
    return manifest.model_dump_json(indent=2)


def generate_opportunities_json(opp_report: OpportunityReport) -> str:
    """Produces canonical, deterministic JSON for candidate opportunities."""
    return opp_report.model_dump_json(indent=2)


def generate_markdown_report(
    manifest: RepositoryManifest, opp_report: OpportunityReport
) -> str:
    """
    Generates a structured human-readable markdown report clearly distinguishing:
    - DETECTED FACTS
    - HEURISTIC SIGNALS
    - ANALYSIS LIMITATIONS
    """
    lines: list[str] = [
        f"# CodeForge Repository Intelligence Report: {manifest.repository_name}",
        "",
        "## 1. Executive Summary",
        f"- **Repository Root**: `{manifest.repository_root}`",
        f"- **Analyzer Version**: `{manifest.analyzer_version}`",
        f"- **Analyzed At**: `{manifest.analyzed_at}`",
        f"- **Commit SHA**: `{manifest.commit_sha}`",
        f"- **Branch**: `{manifest.branch or 'N/A'}` (Dirty: `{manifest.is_dirty}`)",
        f"- **Total Files Discovered**: {manifest.total_files} ({manifest.analyzed_files} analyzed, {manifest.skipped_files} skipped)",
        f"- **Discovered Task Opportunities**: {opp_report.total_opportunities} ({opp_report.high_potential_count} High, {opp_report.medium_potential_count} Medium, {opp_report.low_potential_count} Low)",
        "",
        "---",
        "",
        "## 2. DETECTED FACTS",
        "> [!NOTE]",
        "> These facts are directly verified from the file system, Git metadata, and deterministic parser ASTs.",
        "",
        "### A. Language Distribution",
        "| Language | Files | Lines | Percentage |",
        "| :--- | :---: | :---: | :---: |",
    ]

    for lang_name, stat in sorted(manifest.language_statistics.items(), key=lambda x: x[1].file_count, reverse=True):
        lines.append(f"| {lang_name} | {stat.file_count} | {stat.total_lines:,} | {stat.percentage:.1f}% |")

    lines.extend([
        "",
        "### B. Project Manifests",
    ])
    if manifest.detected_manifests:
        for m in manifest.detected_manifests:
            proj_str = f" (Project: `{m.project_name}`)" if m.project_name else ""
            lines.append(f"- `{m.path}` [{m.ecosystem}]{proj_str}")
    else:
        lines.append("- *No recognized project manifests discovered.*")

    lines.extend([
        "",
        "### C. Declared Dependencies Summary",
        f"- **Total Dependencies**: {len(manifest.dependency_summary.dependencies)}",
    ])
    if manifest.dependency_summary.dependencies:
        lines.append("| Dependency Name | Specifier | Type | Manifest |")
        lines.append("| :--- | :--- | :---: | :--- |")
        for dep in manifest.dependency_summary.dependencies[:20]:
            dep_type = "Dev" if dep.is_dev else "Runtime"
            lines.append(f"| `{dep.name}` | `{dep.specifier or '*'}` | {dep_type} | `{dep.source_manifest}` |")
        if len(manifest.dependency_summary.dependencies) > 20:
            lines.append(f"| *... and {len(manifest.dependency_summary.dependencies) - 20} more* | | | |")

    lines.extend([
        "",
        "### D. Structural Metrics (AST Extracted)",
        f"- **Classes Discovered**: {manifest.structural_analysis.total_classes}",
        f"- **Functions Discovered**: {manifest.structural_analysis.total_functions}",
        f"- **Methods Discovered**: {manifest.structural_analysis.total_methods}",
        f"- **TODO/FIXME Markers**: {manifest.structural_analysis.total_todos}",
        f"- **Average Cyclomatic Complexity**: {manifest.structural_analysis.average_complexity}",
        "",
        "---",
        "",
        "## 3. HEURISTIC SIGNALS",
        "> [!IMPORTANT]",
        "> These signals are inferred from conventions, naming patterns, and dependency declarations.",
        "",
        "### A. Detected Frameworks & Tooling",
    ])

    if manifest.detected_frameworks:
        lines.append("| Framework | Category | Confidence | Evidence |")
        lines.append("| :--- | :--- | :---: | :--- |")
        for fw in manifest.detected_frameworks:
            ev_str = "; ".join(fw.evidence)
            lines.append(f"| **{fw.name}** | {fw.category} | {fw.confidence * 100:.0f}% | {ev_str} |")
    else:
        lines.append("- *No specialized frameworks detected.*")

    lines.extend([
        "",
        "### B. Test Runner Profiles & Suggested Commands",
        "> Note: Discovered commands are suggestions for evaluation environments and are never executed automatically.",
        "",
    ])
    if manifest.detected_test_frameworks:
        for tf in manifest.detected_test_frameworks:
            lines.append(f"#### {tf.framework} (Confidence: {tf.confidence * 100:.0f}%, Tests: {len(tf.test_files)})")
            for cmd in tf.commands:
                cmd_str = " ".join(cmd.argv)
                lines.append(f"- **Suggested Command**: `{cmd_str}` (Working directory: `{cmd.working_directory}`)")
    else:
        lines.append("- *No test runner signatures detected.*")

    lines.extend([
        "",
        "### C. Ranked Coding Task Opportunities",
        "",
    ])

    for idx, opp in enumerate(opp_report.opportunities, start=1):
        lines.extend([
            f"### #{idx} [{opp.candidate_id}] {opp.title}",
            f"- **Category**: `{opp.category.value}`",
            f"- **Potential Band**: `{opp.potential.value.upper()}` (Score: **{opp.score}/100**)",
            f"- **Target Files**: {', '.join(f'`{f}`' for f in opp.target_files)}",
            f"- **Target Symbols**: {', '.join(f'`{s}`' for s in opp.target_symbols) or 'N/A'}",
            f"- **Reasoning**: {opp.ranking_reason}",
            "- **Evidence**:",
        ])
        for ev in opp.evidence:
            lines.append(f"  - {ev}")
        if opp.limitations:
            lines.append("- **Caveats & Limitations**:")
            for lim in opp.limitations:
                lines.append(f"  - {lim}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## 4. ANALYSIS LIMITATIONS & WARNINGS",
        "> [!WARNING]",
        "> The following limitations apply to this automated static analysis:",
        "- **No Runtime Code Execution**: Analysis is entirely static. No package scripts or test suites were executed.",
        "- **Heuristic Test Mapping**: Source-to-test links are based on stem and path conventions, not dynamic coverage.",
        "- **Language Support**: Deep AST analysis is currently active for Python; JavaScript/TypeScript uses resilient structural token parsing.",
        "",
        "### Ingestion & Analysis Warnings:",
    ])
    if manifest.analysis_warnings:
        for w in manifest.analysis_warnings:
            lines.append(f"- ⚠️ {w}")
    else:
        lines.append("- *No analysis warnings recorded.*")

    lines.append("")
    return "\n".join(lines)


def save_analysis_reports(
    output_dir: Path,
    manifest: RepositoryManifest,
    opp_report: OpportunityReport,
    format_choice: str = "both",
) -> dict[str, Path]:
    """Saves manifest JSON, opportunities JSON, and analysis Markdown report to output directory."""
    output_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Path] = {}

    if format_choice in ("json", "both"):
        manifest_path = output_dir / "repository-manifest.json"
        manifest_path.write_text(generate_manifest_json(manifest), encoding="utf-8")
        results["manifest_json"] = manifest_path

        opp_path = output_dir / "opportunities.json"
        opp_path.write_text(generate_opportunities_json(opp_report), encoding="utf-8")
        results["opportunities_json"] = opp_path

    if format_choice in ("markdown", "both"):
        md_path = output_dir / "analysis-report.md"
        md_path.write_text(generate_markdown_report(manifest, opp_report), encoding="utf-8")
        results["report_markdown"] = md_path

    return results
