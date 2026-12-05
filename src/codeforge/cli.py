from collections import Counter
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any
import uuid
import typer
from rich import print
from rich.panel import Panel
from rich.table import Table

from codeforge.analysis import (
    analyze_repository,
    manifest_canonical_sha256,
    save_analysis_reports,
)
from codeforge.analysis.models import OpportunityReport, RepositoryManifest
from codeforge.generation import (
    GenerationError,
    GenerationPackage,
    get_provider,
    run_generation_pipeline,
)
from codeforge.models import TaskPackage
from codeforge.repository import (
    clone_public_repository,
    derive_repo_slug,
    git_revision,
    inspect_repository,
    is_remote_git_url,
    validate_public_git_url,
)
from codeforge.dataset import (
    DatasetBuildConfig,
    DatasetBuilder,
    DatasetExporter,
    DatasetInspector,
    DatasetVerifier,
)
from codeforge.qualification import (
    BenchmarkQualification,
    QualificationEngine,
    QualificationStatus,
    discover_task_packages,
    run_batch_qualification,
)
from codeforge.quality import (
    BenchmarkReadinessStatus,
    DatasetDiversityAnalyzer,
    DatasetQualityEvaluator,
    DuplicateDetector,
    MutationRunner,
    QualityPolicy,
    ReproducibilityAuditor,
    ReproducibilityStatus,
    TaskQualityAssessor,
)
from codeforge.evaluation import (
    AgentInvocationConfig,
    EvaluationArtifactManager,
    EvaluationComparator,
    EvaluationManifest,
    EvaluationMetrics,
    EvaluationReporter,
    EvaluationRunConfig,
    EvaluationRunner,
    EvaluationStatus,
    EvaluationVerifier,
    MetricsEngine,
    default_registry,
)
from codeforge.validation import validate_package

logger = logging.getLogger(__name__)

app = typer.Typer(help="CodeForge: repository-to-benchmark engine")
package_app = typer.Typer(help="Manage and inspect CodeForge benchmark packages")
provider_app = typer.Typer(help="Inspect and verify LLM providers")
dataset_app = typer.Typer(help="Assemble, verify, inspect, and export benchmark datasets")
quality_app = typer.Typer(help="Assess benchmark quality, mutation testing, and duplicate detection")
agent_app = typer.Typer(help="Manage and inspect coding agent adapters")
evaluate_app = typer.Typer(help="Evaluate coding agents against benchmark tasks and datasets")

app.add_typer(package_app, name="package")
app.add_typer(provider_app, name="provider")
app.add_typer(dataset_app, name="dataset")
app.add_typer(quality_app, name="quality")
app.add_typer(agent_app, name="agent")
app.add_typer(evaluate_app, name="evaluate")


# =============================================================================
# PHASE 1 COMMANDS (PRESERVED)
# =============================================================================

@app.command()
def inspect(
    repo: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to target git repository"),
    out: Path = typer.Option(Path("repo-manifest.json"), "--out", "-o", help="Output path for manifest JSON"),
):
    """Inspects a repository's file structure, git commit, languages, and signals."""
    manifest = inspect_repository(repo)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[green]Inspected {manifest['file_count']} files[/green]")
    print(f"Revision: {manifest['starting_revision']} | Manifest: {out}")


@app.command()
def validate(
    repo: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to target git repository"),
    package: Path = typer.Argument(..., exists=True, help="Path to task package file or directory"),
    out: Path = typer.Option(Path("validation-report.json"), "--out", "-o", help="Output path for validation report"),
    allow_local_exec: bool = typer.Option(
        False,
        "--allow-local-exec",
        help="Explicitly authorize running commands on the host machine inside isolated Git worktrees.",
    ),
):
    """
    Executes two-phase differential validation using isolated Git worktrees.
    Verifies that feature tests fail before reference patch and pass after patch.
    """
    # Support specifying either package.json or package directory
    target_package_file = package
    if package.is_dir():
        if (package / "package.json").exists():
            target_package_file = package / "package.json"
        elif (package / "task-package.json").exists():
            target_package_file = package / "task-package.json"
        else:
            print(f"[bold red]No package.json or task-package.json found in directory: {package}[/bold red]")
            raise typer.Exit(code=1)

    from codeforge.execution import LocalExecutionBackend

    if not allow_local_exec:
        print(
            Panel(
                "[bold yellow]SECURITY ADVISORY[/bold yellow]\n\n"
                "Local command execution is disabled by default.\n"
                "Git worktrees provide filesystem isolation, but [bold red]NOT[/bold red] an OS container.\n"
                "To execute validation commands on the host machine, pass:\n"
                "  --allow-local-exec\n",
                title="CodeForge Security Gate",
                border_style="yellow",
            )
        )
        exec_backend = LocalExecutionBackend(allow_local_exec=False)
    else:
        exec_backend = LocalExecutionBackend(allow_local_exec=True)

    report = validate_package(
        repo_path=repo,
        package_path=target_package_file,
        backend=exec_backend,
        allow_local_exec=allow_local_exec,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    # Display detailed gate results table
    table = Table(title=f"Differential Validation: {report.task_id}")
    table.add_column("Phase", style="cyan")
    table.add_column("Gate Kind", style="magenta")
    table.add_column("Command Name")
    table.add_column("Expected", justify="center")
    table.add_column("Actual", justify="center")
    table.add_column("Gate Result", justify="center")

    for result in report.results:
        phase_label = "Phase A (Pre-patch)" if result.phase.value == "pre_patch" else "Phase B (Post-patch)"
        actual_style = "[green]PASS[/green]" if result.actual_outcome == "pass" else "[red]FAIL[/red]"
        if result.actual_outcome in ("error", "timed_out"):
            actual_style = f"[bold red]{result.actual_outcome.upper()}[/bold red]"
        
        expected_label = result.expected_outcome.upper()
        gate_status = "[green]PASS[/green]" if result.gate_passed else "[red]FAIL[/red]"

        table.add_row(
            phase_label,
            result.kind.value,
            result.name,
            expected_label,
            actual_style,
            gate_status,
        )

    print(table)

    # Patch summary
    if report.patch_result:
        patch_status = (
            "[green]APPLIED[/green]" if report.patch_result.applied else "[red]FAILED[/red]"
        )
        print(f"Reference Patch: {patch_status} ({report.patch_result.message})")

    # Failure reasons & limitations
    if report.failure_reasons:
        print("\n[bold red]Failure Reasons:[/bold red]")
        for reason in report.failure_reasons:
            print(f" - [red]{reason}[/red]")

    if report.limitations:
        print("\n[bold yellow]Limitations:[/bold yellow]")
        for lim in report.limitations:
            print(f" - [yellow]{lim}[/yellow]")

    # Overall Summary
    print(f"\nExecution Backend: [bold cyan]{report.backend.upper()}[/bold cyan]")
    print(f"Repository Revision: [cyan]{report.repository_revision}[/cyan]")
    print(f"Package SHA256: [cyan]{report.package_sha256}[/cyan]")
    overall_text = "[bold green]PASS[/bold green]" if report.overall_passed else "[bold red]FAIL (NOT VERIFIED)[/bold red]"
    print(f"Overall Status: {overall_text}")
    print(f"Report: {out}")


# =============================================================================
# PHASE 2 COMMANDS (PRESERVED)
# =============================================================================

@app.command("clone")
def clone_repo(
    repo_url: str = typer.Argument(..., help="Public Git repository URL (https://, http://, or git://)"),
    output: Path = typer.Option(None, "--output", "-o", help="Destination directory (defaults to repos/<repo-name>)"),
    branch: str = typer.Option(None, "--branch", "-b", help="Optional branch or tag to clone"),
    depth: int = typer.Option(1, "--depth", help="Git clone depth (0 for full history)"),
    analyze_after: bool = typer.Option(False, "--analyze", help="Immediately run repository analysis after cloning"),
    analysis_out: Path = typer.Option(None, "--analysis-out", help="Output directory when --analyze is enabled"),
):
    """
    Clones a public Git repository (GitHub, GitLab, Bitbucket, Codeberg, etc.) into the local workspace.
    """
    try:
        safe_url = validate_public_git_url(repo_url)
    except ValueError as exc:
        print(f"[bold red]Invalid Repository URL:[/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    slug = derive_repo_slug(safe_url)
    target_dir = output or (Path("repos") / slug)
    if target_dir.exists() and (target_dir / ".git").exists():
        print(f"[yellow]Repository already cloned at:[/yellow] {target_dir.resolve()}")
        cloned_path = target_dir.resolve()
    else:
        try:
            cloned_path = clone_public_repository(
                safe_url,
                target_dir,
                branch=branch,
                depth=depth if depth > 0 else None,
            )
        except Exception as exc:
            print(f"[bold red]Clone Failed:[/bold red] {exc}")
            raise typer.Exit(code=1) from exc

    rev = git_revision(cloned_path)
    print(Panel(
        f"[bold cyan]Source URL:[/bold cyan] {safe_url}\n"
        f"[bold cyan]Cloned Path:[/bold cyan] {cloned_path}\n"
        f"[bold cyan]Commit SHA:[/bold cyan] {rev}",
        title="Public Git Repository Cloned",
        border_style="green",
    ))

    if analyze_after:
        out_dir = analysis_out or (Path("output") / "analysis" / slug)
        analyze(
            repo=str(cloned_path),
            output=out_dir,
            format="both",
            max_files=5000,
            max_file_size=1_000_000,
            verbose=False,
        )


@app.command()
def analyze(
    repo: str = typer.Argument(..., help="Local path or public Git URL (https://...) to target repository"),
    output: Path = typer.Option(Path("analysis-output"), "--output", "-o", help="Output directory for analysis reports"),
    format: str = typer.Option("both", "--format", "-f", help="Report format: json, markdown, or both"),
    max_files: int = typer.Option(5000, "--max-files", help="Maximum file count threshold"),
    max_file_size: int = typer.Option(1_000_000, "--max-file-size", help="Maximum file size in bytes"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Display verbose discovery details"),
):
    """
    Analyzes repository architecture, dependencies, tests, and AST to discover coding task opportunities.
    Accepts either a local repository path or a public Git URL.
    """
    if is_remote_git_url(repo):
        try:
            safe_url = validate_public_git_url(repo)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="'repo'") from exc

        slug = derive_repo_slug(safe_url)
        repo_path = (Path("repos") / slug).resolve()
        if not (repo_path.exists() and (repo_path / ".git").exists()):
            print(f"[cyan]Cloning public repository into {repo_path}...[/cyan]")
            try:
                repo_path = clone_public_repository(safe_url, repo_path, depth=1)
            except Exception as exc:
                print(f"[bold red]Failed to clone repository:[/bold red] {exc}")
                raise typer.Exit(code=1) from exc
    else:
        repo_path = Path(repo)
        if not repo_path.exists() or not repo_path.is_dir():
            raise typer.BadParameter(f"Directory '{repo}' does not exist.", param_hint="'repo'")

    manifest, opp_report = analyze_repository(
        repo_path,
        max_files=max_files,
        max_file_size_bytes=max_file_size,
    )

    saved_files = save_analysis_reports(output, manifest, opp_report, format_choice=format)
    manifest_hash = manifest_canonical_sha256(manifest)

    # Header summary
    print(Panel(
        f"[bold cyan]Repository:[/bold cyan] {manifest.repository_name}\n"
        f"[bold cyan]Root:[/bold cyan] {manifest.repository_root}\n"
        f"[bold cyan]Commit SHA:[/bold cyan] {manifest.commit_sha} (Branch: {manifest.branch or 'N/A'})\n"
        f"[bold cyan]Files Analyzed:[/bold cyan] {manifest.analyzed_files} (Discovered: {manifest.total_files}, Skipped: {manifest.skipped_files})\n"
        f"[bold cyan]Canonical Manifest SHA256:[/bold cyan] {manifest_hash[:16]}...",
        title="CodeForge Repository Intelligence",
        border_style="cyan"
    ))

    # Languages Table
    lang_table = Table(title="Language Distribution")
    lang_table.add_column("Language", style="green")
    lang_table.add_column("Files", justify="right")
    lang_table.add_column("Lines", justify="right")
    lang_table.add_column("Percentage", justify="right")
    for lang_name, stat in sorted(manifest.language_statistics.items(), key=lambda x: x[1].file_count, reverse=True):
        lang_table.add_row(lang_name, str(stat.file_count), f"{stat.total_lines:,}", f"{stat.percentage:.1f}%")
    print(lang_table)

    # Opportunities Table
    opp_table = Table(title=f"Discovered Coding Task Opportunities ({opp_report.total_opportunities} Total)")
    opp_table.add_column("ID", style="cyan")
    opp_table.add_column("Category", style="magenta")
    opp_table.add_column("Title")
    opp_table.add_column("Potential", justify="center")
    opp_table.add_column("Score", justify="right")

    for opp in opp_report.opportunities[:12]:
        pot_style = "[bold green]HIGH[/bold green]" if opp.potential.value == "high" else (
            "[yellow]MED[/yellow]" if opp.potential.value == "medium" else "[dim]LOW[/dim]"
        )
        opp_table.add_row(
            opp.candidate_id,
            opp.category.value,
            opp.title,
            pot_style,
            str(opp.score),
        )

    print(opp_table)

    if len(opp_report.opportunities) > 12:
        print(f"[dim]... and {len(opp_report.opportunities) - 12} additional candidate opportunities recorded in report.[/dim]")

    # Generated reports info
    print("\n[bold green]Reports Generated:[/bold green]")
    for key, path in saved_files.items():
        print(f" - [cyan]{key}[/cyan]: {path}")


# =============================================================================
# PHASE 3 COMMANDS (NEW)
# =============================================================================

@app.command()
def generate(
    repo: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to target git repository"),
    candidate_id: str = typer.Option(None, "--candidate-id", "-c", help="Candidate opportunity ID to generate task from"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory for generated task package"),
    provider: str = typer.Option("mock", "--provider", "-p", help="LLM Provider: 'mock', 'cohere', or 'openai-compatible'"),
    model: str = typer.Option(None, "--model", "-m", help="LLM model name"),
    task_id: str = typer.Option(None, "--task-id", help="Custom task ID"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Evaluate candidate suitability and context without invoking LLM"),
    force_reanalyze: bool = typer.Option(False, "--force-reanalyze", help="Force re-running repository analysis"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Display verbose generation details"),
):
    """
    Synthesizes a structured coding task, reference patch, and independent test suite.
    """
    # If candidate_id is omitted, select the top-scoring candidate from analysis
    chosen_candidate_id = candidate_id
    if not chosen_candidate_id:
        opp_file = repo / ".codeforge" / "opportunities.json"
        if not force_reanalyze and opp_file.exists():
            opp_report = OpportunityReport.model_validate_json(opp_file.read_text(encoding="utf-8"))
        else:
            print(f"[dim]Running repository intelligence on {repo}...[/dim]")
            _, opp_report = analyze_repository(repo)
        
        if not opp_report.opportunities:
            print("[bold red]No candidate opportunities discovered in repository.[/bold red]")
            raise typer.Exit(code=1)
        
        chosen_candidate_id = opp_report.opportunities[0].candidate_id
        print(f"[dim]No --candidate-id provided. Selected top candidate: [cyan]{chosen_candidate_id}[/cyan][/dim]")

    try:
        result, written_path = run_generation_pipeline(
            repo_path=repo,
            candidate_id=chosen_candidate_id,
            output_dir=output,
            provider_name=provider,
            model=model,
            task_id=task_id,
            dry_run=dry_run,
            force_reanalyze=force_reanalyze,
            verbose=verbose,
        )

        if dry_run:
            data = result if isinstance(result, dict) else {}
            print(Panel(
                f"[bold cyan]Candidate ID:[/bold cyan] {data.get('candidate_id')}\n"
                f"[bold cyan]Title:[/bold cyan] {data.get('title')}\n"
                f"[bold cyan]Category:[/bold cyan] {data.get('category')}\n"
                f"[bold cyan]Suitability Score:[/bold cyan] {data.get('suitability_score')}/100 ({data.get('suitability_band')})\n"
                f"[bold cyan]Context Files:[/bold cyan] {data.get('context_files_count')} files ({data.get('context_char_count')} chars, ~{data.get('estimated_tokens')} tokens)\n"
                f"[bold cyan]Redacted Secrets:[/bold cyan] {data.get('redacted_secrets')} | [bold cyan]Injections Neutralized:[/bold cyan] {data.get('neutralized_injections')}\n"
                f"[bold cyan]Status:[/bold cyan] [green]{data.get('status')}[/green]",
                title="CodeForge Benchmark Generation (Dry Run)",
                border_style="yellow",
            ))

            if data.get("suitability_reasons"):
                print("[bold green]Suitability Reasons:[/bold green]")
                for r in data["suitability_reasons"]:
                    print(f" - [green]{r}[/green]")

            if data.get("suitability_risks"):
                print("[bold yellow]Suitability Risks/Warnings:[/bold yellow]")
                for r in data["suitability_risks"]:
                    print(f" - [yellow]{r}[/yellow]")

            print("\n[dim]Dry run complete. No LLM calls were made and no files were modified.[/dim]")
            return

        # Normal generation run output
        pkg = result
        assert isinstance(pkg, GenerationPackage)

        print(Panel(
            f"[bold cyan]Task ID:[/bold cyan] {pkg.task_id} ([dim]{pkg.task_spec.task_slug}[/dim])\n"
            f"[bold cyan]Candidate ID:[/bold cyan] {pkg.candidate_id}\n"
            f"[bold cyan]Repository:[/bold cyan] {pkg.repository_name} ({pkg.repository_revision})\n"
            f"[bold cyan]Title:[/bold cyan] {pkg.task_spec.task_title}\n"
            f"[bold cyan]Difficulty:[/bold cyan] {pkg.task_spec.difficulty} | [bold cyan]Category:[/bold cyan] {pkg.task_spec.task_category}\n"
            f"[bold cyan]Package SHA256:[/bold cyan] {pkg.package_sha256[:16]}...\n"
            f"[bold cyan]Output Location:[/bold cyan] {written_path}",
            title="CodeForge Benchmark Task Generated",
            border_style="green",
        ))

        # Requirements & Acceptance Criteria Table
        ac_table = Table(title="Acceptance Criteria")
        ac_table.add_column("ID", style="cyan")
        ac_table.add_column("Description")
        ac_table.add_column("Testable", justify="center")
        for ac in pkg.task_spec.acceptance_criteria:
            ac_table.add_row(ac.id, ac.description, "[green]YES[/green]" if ac.testable else "[yellow]NO[/yellow]")
        print(ac_table)

        # Reviews & Artifacts
        print(f"\n[bold green]Quality Review:[/bold green] Score {pkg.task_quality_review.quality_score}/100 ({pkg.task_quality_review.quality_band}) | Status: [green]PASSED[/green]")
        print(f"[bold green]Reference Patch:[/bold green] +{pkg.reference_patch.additions} / -{pkg.reference_patch.deletions} lines across {len(pkg.reference_patch.changed_files)} file(s)")
        for cf in pkg.reference_patch.changed_files:
            print(f" - Modified: `{cf}`")

        print(f"[bold green]Feature Tests:[/bold green] {len(pkg.feature_tests.test_files)} file(s) ({pkg.feature_tests.framework})")
        for tf in pkg.feature_tests.test_files:
            print(f" - Staged: `{tf}`")

        print(f"[bold green]Regression Tests:[/bold green] {len(pkg.regression_tests.test_files)} file(s) ({pkg.regression_tests.framework})")
        for tf in pkg.regression_tests.test_files:
            print(f" - Staged: `{tf}`")

        print(Panel(
            f"Validate this generated benchmark package using Phase 1 differential validation:\n\n"
            f"[bold cyan]codeforge validate {repo} {written_path}/package.json --allow-local-exec[/bold cyan]",
            title="Next Step: Differential Validation",
            border_style="cyan",
        ))

    except GenerationError as exc:
        print(Panel(
            f"[bold red]Generation Pipeline Error:[/bold red]\n{exc}",
            title="CodeForge Generation Failed",
            border_style="red",
        ))
        raise typer.Exit(code=1)
    except Exception as exc:
        logger.exception("Unexpected error during generate")
        print(f"[bold red]Unexpected Error: {exc}[/bold red]")
        raise typer.Exit(code=1)


@package_app.command("inspect")
@app.command("package-inspect", hidden=True)
def package_inspect(
    package_path: Path = typer.Argument(..., exists=True, help="Path to package directory or package JSON file"),
):
    """
    Inspects an assembled benchmark package, displaying specification, patch, tests, and provenance.
    """
    pkg_file = package_path
    if package_path.is_dir():
        if (package_path / "generation-package.json").exists():
            pkg_file = package_path / "generation-package.json"
        elif (package_path / "package.json").exists():
            pkg_file = package_path / "package.json"
        elif (package_path / "task-package.json").exists():
            pkg_file = package_path / "task-package.json"
        else:
            print(f"[bold red]No valid package JSON found in directory: {package_path}[/bold red]")
            raise typer.Exit(code=1)

    try:
        content = pkg_file.read_text(encoding="utf-8")
        data = json.loads(content)

        # Check if rich GenerationPackage
        if "task_spec" in data:
            gen_pkg = GenerationPackage.model_validate(data)
            print(Panel(
                f"[bold cyan]Task ID:[/bold cyan] {gen_pkg.task_id}\n"
                f"[bold cyan]Candidate ID:[/bold cyan] {gen_pkg.candidate_id}\n"
                f"[bold cyan]Title:[/bold cyan] {gen_pkg.task_spec.task_title}\n"
                f"[bold cyan]Difficulty:[/bold cyan] {gen_pkg.task_spec.difficulty} | [bold cyan]Category:[/bold cyan] {gen_pkg.task_spec.task_category}\n"
                f"[bold cyan]Repository:[/bold cyan] {gen_pkg.repository_name} ({gen_pkg.repository_revision})\n"
                f"[bold cyan]Quality Score:[/bold cyan] {gen_pkg.task_quality_review.quality_score}/100 ({gen_pkg.task_quality_review.quality_band})\n"
                f"[bold cyan]Package SHA256:[/bold cyan] {gen_pkg.package_sha256}\n"
                f"[bold cyan]Validation Status:[/bold cyan] {gen_pkg.validation_status}",
                title="CodeForge Generation Package",
                border_style="green",
            ))

            print(f"\n[bold]Problem Statement:[/bold]\n{gen_pkg.task_spec.problem_statement}\n")

            # Acceptance Criteria
            table = Table(title="Acceptance Criteria")
            table.add_column("ID", style="cyan")
            table.add_column("Criterion")
            table.add_column("Testable", justify="center")
            for ac in gen_pkg.task_spec.acceptance_criteria:
                table.add_row(ac.id, ac.description, "[green]YES[/green]" if ac.testable else "[yellow]NO[/yellow]")
            print(table)

            # Patch & Tests
            print(f"\n[bold green]Reference Patch:[/bold green] +{gen_pkg.reference_patch.additions} / -{gen_pkg.reference_patch.deletions} lines")
            for cf in gen_pkg.reference_patch.changed_files:
                print(f" - `{cf}`")

            print(f"\n[bold green]Test Files:[/bold green]")
            for tf in gen_pkg.feature_tests.test_files:
                print(f" - Feature: `{tf}`")
            for tf in gen_pkg.regression_tests.test_files:
                print(f" - Regression: `{tf}`")

        else:
            # Legacy TaskPackage
            task_pkg = TaskPackage.model_validate(data)
            print(Panel(
                f"[bold cyan]Task ID:[/bold cyan] {task_pkg.task.task_id}\n"
                f"[bold cyan]Title:[/bold cyan] {task_pkg.task.title}\n"
                f"[bold cyan]Difficulty:[/bold cyan] {task_pkg.task.difficulty}\n"
                f"[bold cyan]Starting Revision:[/bold cyan] {task_pkg.task.starting_revision}\n"
                f"[bold cyan]Reference Patch:[/bold cyan] {task_pkg.reference_patch}\n"
                f"[bold cyan]Tests Path:[/bold cyan] {task_pkg.tests_path}\n"
                f"[bold cyan]Commands Defined:[/bold cyan] {len(task_pkg.commands)}",
                title="CodeForge Legacy Task Package",
                border_style="cyan",
            ))

            cmd_table = Table(title="Validation Commands")
            cmd_table.add_column("Name", style="cyan")
            cmd_table.add_column("Kind", style="magenta")
            cmd_table.add_column("Command")
            for cmd in task_pkg.commands:
                cmd_table.add_row(cmd.name, cmd.kind.value, " ".join(cmd.argv))
            print(cmd_table)

    except Exception as exc:
        print(f"[bold red]Failed to inspect package: {exc}[/bold red]")
        raise typer.Exit(code=1)


@provider_app.command("status")
@app.command("provider-status", hidden=True)
def provider_status(
    provider_name: str = typer.Option("mock", "--provider", "-p", help="Provider to check ('mock', 'cohere', or 'openai-compatible')"),
    model: str = typer.Option(None, "--model", "-m", help="Model name"),
):
    """
    Inspects LLM provider connectivity, model configuration, and credential presence.
    Guaranteed to never print or expose secret keys.
    """
    try:
        prov = get_provider(provider_name=provider_name, model=model)
        info = prov.get_provider_info()

        table = Table(title="LLM Provider Configuration & Diagnostics")
        table.add_column("Property", style="cyan")
        table.add_column("Value", style="green")

        table.add_row("Provider", str(info.get("provider")))
        table.add_row("Configured Model", str(info.get("model")))

        if info.get("is_mock"):
            table.add_row("Authentication", "Not Required (Deterministic Mock Mode)")
            table.add_row("Status", "[bold green]ONLINE (Mock Mode)[/bold green]")
        else:
            has_key = info.get("has_api_key", False)
            env_hint = "COHERE_API_KEY / CODEFORGE_LLM_API_KEY" if info.get("provider") == "cohere" else "CODEFORGE_LLM_API_KEY"
            key_status = f"[bold green]Found ({env_hint} set)[/bold green]" if has_key else f"[bold yellow]Missing ({env_hint} unset)[/bold yellow]"
            table.add_row("API Key Status", key_status)
            table.add_row("Base URL", str(info.get("base_url")))
            table.add_row("Timeout", f"{info.get('timeout_seconds')}s")

        table.add_row("Secret Exposure", "[bold green]SECURE (Zero keys exposed or logged)[/bold green]")
        print(table)

    except Exception as exc:
        print(f"[bold red]Provider Diagnostic Error: {exc}[/bold red]")
        raise typer.Exit(code=1)


# =============================================================================
# PHASE 5 COMMANDS: QUALIFICATION & DATASET ASSEMBLY
# =============================================================================

@app.command()
def qualify(
    package: Path = typer.Argument(..., exists=True, help="Path to task package directory or package.json"),
    validation: Path = typer.Option(None, "--validation", "-v", help="Path to validation report JSON"),
    save: bool = typer.Option(False, "--save", "-s", help="Save qualification report into package directory"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for qualification report JSON"),
):
    """
    Evaluates benchmark candidate against mandatory qualification gates (Q1 through Q9).
    Synthesizes authoritative qualification status: qualified, provisional, rejected, or blocked.
    """
    engine = QualificationEngine()
    decision = engine.qualify(package, validation_report_path=validation, save_report=save)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(decision.model_dump_json(indent=2), encoding="utf-8")

    # Display qualification results table
    table = Table(title=f"Benchmark Qualification: {decision.task_id}")
    table.add_column("Gate ID", style="cyan")
    table.add_column("Gate Name")
    table.add_column("Status", justify="center")
    table.add_column("Severity", justify="center")
    table.add_column("Reason")

    for g in decision.gates:
        if g.status == "passed":
            status_style = "[bold green]PASS[/bold green]"
        elif g.status == "provisional":
            status_style = "[bold yellow]PROVISIONAL[/bold yellow]"
        elif g.status == "blocked":
            status_style = "[bold magenta]BLOCKED[/bold magenta]"
        else:
            status_style = "[bold red]FAIL[/bold red]"

        table.add_row(g.gate_id.value, g.name, status_style, g.severity.value, g.reason)

    print(table)

    # Status summary panel
    if decision.status == QualificationStatus.QUALIFIED:
        border_style = "green"
        status_text = "[bold green]STATUS: QUALIFIED (Production Benchmark Candidate)[/bold green]\nAll mandatory gates passed with live sandbox execution evidence."
    elif decision.status == QualificationStatus.PROVISIONAL:
        border_style = "yellow"
        status_text = "[bold yellow]STATUS: PROVISIONAL (Requires Live Sandbox Re-Verification)[/bold yellow]\nTask passed available checks, but validation evidence is mock-based or host-only."
    elif decision.status == QualificationStatus.BLOCKED:
        border_style = "magenta"
        status_text = "[bold magenta]STATUS: BLOCKED (Missing Artifacts or Execution Evidence)[/bold magenta]\nTask could not be evaluated because validation reports or backends were unavailable."
    else:
        border_style = "red"
        status_text = "[bold red]STATUS: REJECTED (Failed Mandatory Qualification Gates)[/bold red]\n" + "\n".join(f" - {r}" for r in decision.failure_reasons)

    print(
        Panel(
            status_text,
            title="Qualification Decision",
            border_style=border_style,
        )
    )

    if decision.status == QualificationStatus.REJECTED:
        raise typer.Exit(code=1)


@app.command("qualify-batch")
def qualify_batch(
    input_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Directory containing task packages"),
    output: Path = typer.Option(Path("qualification-results"), "--output", "-o", help="Output directory for reports"),
    max_packages: int = typer.Option(None, "--max-packages", "-m", help="Maximum packages to qualify"),
    filter_id: str = typer.Option(None, "--filter", help="Filter packages by task ID substring"),
):
    """
    Executes batch qualification across all discovered benchmark task packages.
    """
    report = run_batch_qualification(
        input_dir=input_dir,
        output_dir=output,
        max_packages=max_packages,
        task_id_filter=filter_id,
        save_individual_reports=True,
    )

    table = Table(title="Batch Qualification Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Count / Value", justify="center")

    table.add_row("Total Discovered Packages", str(report.total_discovered))
    table.add_row("Fully Qualified (Production)", f"[green]{report.qualified_count}[/green]")
    table.add_row("Provisional (Mock/Host)", f"[yellow]{report.provisional_count}[/yellow]")
    table.add_row("Rejected (Failed Gates)", f"[red]{report.rejected_count}[/red]")
    table.add_row("Blocked (Missing Evidence)", f"[magenta]{report.blocked_count}[/magenta]")
    table.add_row("Processing Failures", f"[bold red]{report.processing_failures}[/bold red]")
    table.add_row("Duration", f"{report.duration_seconds}s")
    table.add_row("Policy Version", report.policy_version)

    print(table)
    print(f"\n[green]Batch results saved to:[/green] {output / 'batch-summary.json'}")


# =============================================================================
# DATASET SUB-APP COMMANDS
# =============================================================================

@dataset_app.command("build")
def dataset_build(
    name: str = typer.Option(..., "--name", "-n", help="Dataset name, e.g. 'angular-maintenance'"),
    version: str = typer.Option("1.0.0", "--version", "-v", help="Dataset semantic version"),
    description: str = typer.Option("", "--description", "-d", help="Dataset description"),
    input_dir: Path = typer.Option(Path("codeforge-output"), "--input", "-i", help="Directory containing task packages"),
    qualification: Path = typer.Option(None, "--qualification", "-q", help="Optional qualification reports directory"),
    output: Path = typer.Option(Path("codeforge-datasets"), "--output", "-o", help="Base datasets output directory"),
    include_provisional: bool = typer.Option(False, "--include-provisional", help="Include provisional tasks (mock/host verified)"),
    allow_dev_override: bool = typer.Option(False, "--allow-development-override", help="DEVELOPMENT ONLY: Include rejected tasks"),
    max_tasks: int = typer.Option(None, "--max-tasks", "-m", help="Maximum tasks to include"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview inclusion decisions without writing files"),
):
    """
    Assembles qualified benchmark tasks into a portable, versioned dataset.
    """
    config = DatasetBuildConfig(
        dataset_name=name,
        dataset_version=version,
        description=description,
        input_directory=str(input_dir),
        qualification_directory=str(qualification) if qualification else None,
        output_directory=str(output),
        include_provisional=include_provisional,
        allow_development_override=allow_dev_override,
        max_tasks=max_tasks,
        dry_run=dry_run,
    )

    builder = DatasetBuilder(config)
    report = builder.build()

    table = Table(title=f"Dataset Assembly: {report.dataset_id} {'(DRY RUN)' if dry_run else ''}")
    table.add_column("Task ID", style="cyan")
    table.add_column("Qualification Status", justify="center")
    table.add_column("Included", justify="center")
    table.add_column("Decision Reason")

    for dec in report.task_decisions:
        status_styled = dec["qualification_status"]
        if dec["qualification_status"] == "qualified":
            status_styled = "[green]qualified[/green]"
        elif dec["qualification_status"] == "provisional":
            status_styled = "[yellow]provisional[/yellow]"
        elif dec["qualification_status"] == "rejected":
            status_styled = "[red]rejected[/red]"

        inc_str = "[bold green]YES[/bold green]" if dec["included"] else "[dim]NO[/dim]"
        table.add_row(dec["task_id"], status_styled, inc_str, dec["decision_reason"])

    print(table)

    summary_panel = (
        f"[bold]Total Discovered:[/bold] {report.total_discovered}\n"
        f"[bold green]Included Tasks:[/bold green] {report.included_tasks} (Qualified: {report.qualified_count}, Provisional: {report.provisional_count})\n"
        f"[bold]Excluded Tasks:[/bold] {report.excluded_tasks}\n"
        f"[bold]Dataset Path:[/bold] {report.dataset_path}\n"
        f"[bold]Dataset Hash:[/bold] {report.dataset_hash[:16]}...\n"
    )
    if report.warnings:
        summary_panel += "\n[bold yellow]Warnings:[/bold yellow]\n" + "\n".join(f" - {w}" for w in report.warnings)

    print(Panel(summary_panel, title="Dataset Assembly Result", border_style="cyan"))


@dataset_app.command("verify")
def dataset_verify(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
    save_report: bool = typer.Option(False, "--save", "-s", help="Persist verification report to reports/verification.json"),
):
    """
    Verifies dataset integrity, manifest hash, task artifact checksums, anti-tampering, and paths.
    """
    verifier = DatasetVerifier(dataset_path)
    report = verifier.verify(save_report=save_report)

    table = Table(title=f"Dataset Verification: {dataset_path.name}")
    table.add_column("Integrity Check", style="cyan")
    table.add_column("Result", justify="center")
    table.add_column("Details")

    table.add_row(
        "Manifest Checksum",
        "[green]VALID[/green]" if report.manifest_hash_valid else "[bold red]FAIL[/bold red]",
        "manifest.sha256 matches manifest.json",
    )
    table.add_row(
        "Task Artifact Integrity",
        "[green]VALID[/green]" if report.tasks_corrupted == 0 else f"[bold red]{report.tasks_corrupted} CORRUPTED[/bold red]",
        f"Verified {report.tasks_verified} tasks without corruption",
    )
    table.add_row(
        "Anti-Tampering Content Hash",
        "[green]VALID[/green]" if not any("tasks/" in str(h.get("file", "")) for h in report.hash_mismatches) else "[bold red]TAMPERED[/bold red]",
        "Dataset content hash matches manifest",
    )
    table.add_row(
        "Path Traversal & Security",
        "[green]VALID[/green]" if not report.path_security_violations else "[bold red]VIOLATIONS[/bold red]",
        "No relative path escapes or absolute links",
    )
    table.add_row(
        "Export Line Consistency",
        "[green]VALID[/green]" if report.export_consistency_valid else "[yellow]MISMATCH[/yellow]",
        "Export line counts match task count",
    )

    print(table)

    if report.is_valid:
        print(
            Panel(
                f"[bold green]DATASET INTEGRITY VERIFIED (PASS)[/bold green]\n"
                f"All {report.task_count} tasks, hashes, manifests, and exports are authentic and uncorrupted.",
                title="Verification Result",
                border_style="green",
            )
        )
    else:
        err_msg = "[bold red]DATASET INTEGRITY AUDIT FAILED[/bold red]\n" + "\n".join(f" - {e}" for e in report.errors)
        print(Panel(err_msg, title="Verification Result", border_style="red"))
        raise typer.Exit(code=1)


@dataset_app.command("inspect")
def dataset_inspect(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
):
    """
    Inspects an assembled dataset, displaying distributions of language, runtime, difficulty, and provenance.
    """
    inspector = DatasetInspector(dataset_path)
    summary = inspector.inspect()

    meta_table = Table(title=f"Dataset Overview: {summary.dataset_name} (v{summary.dataset_version})")
    meta_table.add_column("Property", style="cyan")
    meta_table.add_column("Value")

    meta_table.add_row("Dataset ID", summary.dataset_id)
    meta_table.add_row("Description", summary.description)
    meta_table.add_row("Created At", summary.created_at)
    meta_table.add_row("Dataset Content Hash", summary.dataset_hash)
    meta_table.add_row("Total Tasks", str(summary.task_count))
    meta_table.add_row("Fully Qualified Tasks", f"[green]{summary.qualified_count}[/green]")
    meta_table.add_row("Provisional Tasks", f"[yellow]{summary.provisional_count}[/yellow]")
    meta_table.add_row("Verification Status", summary.verification_status.upper())

    print(meta_table)

    dist_table = Table(title="Dataset Task Distributions")
    dist_table.add_column("Category", style="magenta")
    dist_table.add_column("Distribution Breakdown")

    dist_table.add_row("Languages", ", ".join(f"{k}: {v}" for k, v in summary.language_distribution.items()) or "N/A")
    dist_table.add_row("Runtimes", ", ".join(f"{k}: {v}" for k, v in summary.runtime_distribution.items()) or "N/A")
    dist_table.add_row("Difficulties", ", ".join(f"{k}: {v}" for k, v in summary.difficulty_distribution.items()) or "N/A")
    dist_table.add_row("Repositories", ", ".join(f"{k}: {v}" for k, v in summary.repository_distribution.items()) or "N/A")

    print(dist_table)


@dataset_app.command("export")
def dataset_export(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
    format: str = typer.Option("canonical-jsonl", "--format", "-f", help="Export format: 'canonical-jsonl', 'swebench-inspired', or 'harbor'"),
    out: Path = typer.Option(None, "--out", "-o", help="Target output file or Harbor directory path"),
    repo_url: str = typer.Option(None, "--repo-url", help="Optional public Git URL for Harbor Dockerfile clone"),
):
    """
    Exports dataset to canonical JSONL, SWE-bench-inspired JSONL, or Harbor v0.25.x containerized task packages.
    """
    exporter = DatasetExporter(dataset_path)
    fmt = format.lower()

    if fmt in ("canonical-jsonl", "canonical"):
        target_out = out or (dataset_path / "exports" / "canonical.jsonl")
        exported = exporter.export_canonical_jsonl(target_out)
        print(f"[green]Successfully exported canonical JSONL to:[/green] {exported}")
    elif fmt in ("swebench-inspired", "swebench", "swe-bench"):
        target_out = out or (dataset_path / "exports" / "swebench-inspired.jsonl")
        exported = exporter.export_swebench_inspired(target_out)
        print(f"[green]Successfully exported SWE-bench-inspired format to:[/green] {exported}")
    elif fmt in ("harbor", "harbor-0.25"):
        from codeforge.harbor import HarborExportConfig, export_task_to_harbor, validate_harbor_task_dir

        target_root = out or (dataset_path / "exports" / "harbor")
        target_root.mkdir(parents=True, exist_ok=True)
        exported_count = 0
        for rec in exporter.manifest.tasks:
            src_task_dir = exporter.dataset_dir / rec.relative_path
            dest_task_dir = target_root / rec.task_id
            export_task_to_harbor(
                src_task_dir,
                dest_task_dir,
                config=HarborExportConfig(
                    repository_url=repo_url or rec.repository,
                    repository_slug=rec.repository,
                    base_commit=rec.commit_sha,
                    language=rec.language if rec.language in ("python", "typescript", "cpp") else "python",
                ),
            )
            summary = validate_harbor_task_dir(dest_task_dir)
            if summary.is_valid_structure:
                exported_count += 1
        print(f"[green]Successfully exported {exported_count}/{len(exporter.manifest.tasks)} Harbor v0.25.x tasks to:[/green] {target_root}")
    else:
        print(f"[bold red]Unsupported export format: '{format}'. Choose 'canonical-jsonl', 'swebench-inspired', or 'harbor'.[/bold red]")
        raise typer.Exit(code=1)


# =============================================================================
# PHASE 6 COMMANDS: QUALITY, MUTATION, DIVERSITY & REPRODUCIBILITY
# =============================================================================

@quality_app.command("assess")
def quality_assess(
    package: Path = typer.Argument(..., exists=True, help="Path to task package directory or package.json"),
    policy_file: Path = typer.Option(None, "--policy", "-p", help="Optional custom QualityPolicy JSON file"),
    mutate: bool = typer.Option(False, "--mutate", "-m", help="Run AST mutation testing during assessment"),
    dry_run_mutation: bool = typer.Option(False, "--dry-run-mutation", help="Plan mutants without executing test suite"),
    allow_local_exec: bool = typer.Option(False, "--allow-local-exec", help="Allow running mutations locally on the host"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for quality assessment JSON report"),
):
    """
    Evaluates benchmark task quality across 6 dimensions: clarity, scope, test effectiveness,
    repository relevance, difficulty calibration, and task uniqueness.
    """
    policy = QualityPolicy.from_file(policy_file) if policy_file else QualityPolicy()
    assessor = TaskQualityAssessor(policy)

    # Optional mutation testing execution
    mutation_summary = None
    pkg_dir = package if package.is_dir() else package.parent

    if mutate or dry_run_mutation:
        # Load reference files and tests
        ref_patch_file = pkg_dir / "reference.patch"
        patch_text = ref_patch_file.read_text(encoding="utf-8", errors="replace") if ref_patch_file.exists() else ""
        manifest_file = pkg_dir / "package.json"
        if not manifest_file.exists():
            manifest_file = pkg_dir / "task-package.json"
        
        m_data = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.exists() else {}
        tests_sub = m_data.get("tests_path") or "tests"
        tests_dir = pkg_dir / tests_sub
        if not tests_dir.exists():
            tests_dir = pkg_dir / "tests"

        test_files: dict[str, str] = {}
        if tests_dir.exists():
            for tf in tests_dir.rglob("*.py"):
                test_files[tf.name] = tf.read_text(encoding="utf-8", errors="replace")

        # Extract target modified files from patch
        target_files: dict[str, str] = {}
        # Parse patch to extract modified files
        for line in patch_text.splitlines():
            if line.startswith("+++ b/"):
                fpath = line[6:].strip()
                if fpath.endswith(".py") and (pkg_dir / fpath).exists():
                    target_files[fpath] = (pkg_dir / fpath).read_text(encoding="utf-8", errors="replace")

        runner = MutationRunner(policy=policy, allow_local_exec=allow_local_exec)
        mutation_summary = runner.run_mutations(
            task_id=pkg_dir.name,
            runtime="python:3.11-slim",
            reference_files=target_files,
            test_files=test_files,
            dry_run=dry_run_mutation,
        )

    assessment = assessor.assess(package, mutation_summary=mutation_summary)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(assessment.model_dump_json(indent=2), encoding="utf-8")

    # Display Rich Overview
    overview_table = Table(title=f"Benchmark Quality Assessment: {assessment.task_id}")
    overview_table.add_column("Property", style="cyan")
    overview_table.add_column("Value")

    overview_table.add_row("Task ID", assessment.task_id)
    overview_table.add_row("Overall Quality Score", f"[bold green]{assessment.overall_score}/100[/bold green]")
    overview_table.add_row("Quality Band", assessment.quality_band)

    # Style readiness status
    if assessment.readiness_status == BenchmarkReadinessStatus.READY:
        readiness_str = "[bold green]READY (Recommended for Benchmark Dataset)[/bold green]"
    elif assessment.readiness_status == BenchmarkReadinessStatus.READY_WITH_WARNINGS:
        readiness_str = "[bold yellow]READY WITH WARNINGS[/bold yellow]"
    elif assessment.readiness_status == BenchmarkReadinessStatus.NEEDS_REVIEW:
        readiness_str = "[bold yellow]NEEDS REVIEW[/bold yellow]"
    else:
        readiness_str = f"[bold red]{assessment.readiness_status.value.upper()}[/bold red]"

    overview_table.add_row("Readiness Status", readiness_str)
    print(overview_table)

    # Dimensional Breakdown Table
    dim_table = Table(title="Quality Dimension Breakdown")
    dim_table.add_column("Dimension", style="magenta")
    dim_table.add_column("Score", justify="center")
    dim_table.add_column("Max", justify="center")
    dim_table.add_column("Rating", justify="center")
    dim_table.add_column("Explanation")

    for dim_key, dim in assessment.dimensions.items():
        ratio = dim.normalized_score
        rating_str = "[green]HIGH[/green]" if ratio >= 0.75 else ("[yellow]MODERATE[/yellow]" if ratio >= 0.50 else "[red]LOW[/red]")
        dim_table.add_row(
            dim.dimension.value.replace("_", " ").title(),
            f"{dim.score:.1f}",
            f"{dim.max_score:.1f}",
            rating_str,
            dim.explanation,
        )

    print(dim_table)

    if assessment.mutation_summary and assessment.mutation_summary.total_generated > 0:
        mut = assessment.mutation_summary
        score_display = f"{mut.mutation_score*100:.1f}%" if mut.mutation_score is not None else "N/A"
        print(f"\n[bold cyan]Mutation Testing:[/bold cyan] {mut.killed_mutants}/{mut.valid_mutants} killed ({score_display}) | {mut.survived_mutants} survived | {mut.timeout_mutants} timeouts")

    if assessment.warnings:
        print("\n[bold yellow]Quality Findings & Advisories:[/bold yellow]")
        for w in assessment.warnings:
            print(f" - [yellow]{w}[/yellow]")

    if assessment.recommendations:
        print("\n[bold green]Improvement Recommendations:[/bold green]")
        for r in assessment.recommendations:
            print(f" - [green]{r}[/green]")


@quality_app.command("mutate")
def quality_mutate(
    package: Path = typer.Argument(..., exists=True, help="Path to task package directory"),
    max_mutants: int = typer.Option(20, "--max-mutants", "-m", help="Maximum mutants to generate and evaluate"),
    timeout: float = typer.Option(30.0, "--timeout", "-t", help="Timeout per mutant execution in seconds"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Generate mutant diffs without running tests"),
    allow_local_exec: bool = typer.Option(False, "--allow-local-exec", help="Allow running mutations locally on the host"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for mutation summary JSON"),
):
    """
    Executes AST mutation testing against task reference implementation to evaluate test effectiveness.
    """
    policy = QualityPolicy(
        max_mutants_per_task=max_mutants,
        timeout_per_mutant_seconds=timeout,
    )
    runner = MutationRunner(policy=policy, allow_local_exec=allow_local_exec)

    # Load package files
    pkg_dir = package if package.is_dir() else package.parent
    ref_patch_file = pkg_dir / "reference.patch"
    patch_text = ref_patch_file.read_text(encoding="utf-8", errors="replace") if ref_patch_file.exists() else ""
    manifest_file = pkg_dir / "package.json"
    if not manifest_file.exists():
        manifest_file = pkg_dir / "task-package.json"

    m_data = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.exists() else {}
    tests_sub = m_data.get("tests_path") or "tests"
    tests_dir = pkg_dir / tests_sub
    if not tests_dir.exists():
        tests_dir = pkg_dir / "tests"

    test_files: dict[str, str] = {}
    if tests_dir.exists():
        for tf in tests_dir.rglob("*.py"):
            test_files[tf.name] = tf.read_text(encoding="utf-8", errors="replace")

    target_files: dict[str, str] = {}
    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            fpath = line[6:].strip()
            if fpath.endswith(".py") and (pkg_dir / fpath).exists():
                target_files[fpath] = (pkg_dir / fpath).read_text(encoding="utf-8", errors="replace")

    summary = runner.run_mutations(
        task_id=pkg_dir.name,
        runtime="python:3.11-slim",
        reference_files=target_files,
        test_files=test_files,
        max_mutants=max_mutants,
        dry_run=dry_run,
    )

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(summary.model_dump_json(indent=2), encoding="utf-8")

    # Table summary
    table = Table(title=f"Mutation Testing: {pkg_dir.name} {'(DRY RUN)' if dry_run else ''}")
    table.add_column("Metric", style="cyan")
    table.add_column("Count / Value", justify="center")

    table.add_row("Total Generated Mutants", str(summary.total_generated))
    table.add_row("Valid Mutants", str(summary.valid_mutants))
    table.add_row("Killed Mutants (Tests Failed)", f"[green]{summary.killed_mutants}[/green]")
    table.add_row("Survived Mutants (Tests Passed)", f"[yellow]{summary.survived_mutants}[/yellow]")
    table.add_row("Timeouts / Resource Limits", str(summary.timeout_mutants + summary.resource_limit_mutants))
    table.add_row("Not Run", str(summary.not_run_mutants))

    score_str = f"{summary.mutation_score*100:.1f}%" if summary.mutation_score is not None else "N/A"
    table.add_row("Mutation Score (Killed / Valid)", f"[bold green]{score_str}[/bold green]")
    print(table)

    # Detailed mutants table (up to 10)
    if summary.records:
        rec_table = Table(title="Generated Mutant Records (Sample)")
        rec_table.add_column("Mutant ID", style="cyan")
        rec_table.add_column("Operator")
        rec_table.add_column("Line", justify="center")
        rec_table.add_column("Outcome", justify="center")
        rec_table.add_column("Snippet")

        for r in summary.records[:10]:
            outcome_style = "[green]KILLED[/green]" if r.outcome.value == "killed" else (
                "[yellow]SURVIVED[/yellow]" if r.outcome.value == "survived" else f"[dim]{r.outcome.value.upper()}[/dim]"
            )
            rec_table.add_row(r.mutant_id, r.operator.value, str(r.line_number), outcome_style, r.mutated_snippet[:40])
        print(rec_table)


@quality_app.command("batch")
def quality_batch(
    input_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Directory containing task packages"),
    output: Path = typer.Option(Path("quality-results"), "--output", "-o", help="Output directory for reports"),
    max_tasks: int = typer.Option(None, "--max-tasks", "-m", help="Maximum packages to assess"),
    policy_file: Path = typer.Option(None, "--policy", "-p", help="Optional custom QualityPolicy JSON file"),
):
    """
    Executes batch quality assessment across all discovered benchmark task packages.
    """
    policy = QualityPolicy.from_file(policy_file) if policy_file else QualityPolicy()
    assessor = TaskQualityAssessor(policy)
    pkg_dirs = discover_task_packages(input_dir)

    if max_tasks:
        pkg_dirs = pkg_dirs[:max_tasks]

    output.mkdir(parents=True, exist_ok=True)
    assessments: list[QualityAssessment] = []

    for p in pkg_dirs:
        try:
            ass = assessor.assess(p)
            assessments.append(ass)
            report_file = output / f"{ass.task_id}-quality.json"
            report_file.write_text(ass.model_dump_json(indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed assessing package '%s': %s", p.name, exc)

    scores = [a.overall_score for a in assessments]
    mean_score = sum(scores) / len(scores) if scores else 0.0

    table = Table(title="Batch Benchmark Quality Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value / Count", justify="center")

    table.add_row("Total Packages Assessed", str(len(assessments)))
    table.add_row("Mean Quality Score", f"{mean_score:.1f}/100")
    bands = Counter(a.quality_band for a in assessments)
    for b in ("Excellent", "Strong", "Acceptable", "Weak", "Poor"):
        table.add_row(f"Band: {b}", str(bands.get(b, 0)))

    print(table)
    print(f"\n[green]Individual quality reports saved to:[/green] {output}")


@quality_app.command("duplicates")
def quality_duplicates(
    input_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Directory containing task packages"),
    exact_only: bool = typer.Option(False, "--exact-only", help="Detect only exact content-hash duplicates"),
    threshold: float = typer.Option(0.85, "--threshold", "-t", help="Near-duplicate similarity threshold"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for duplicate report JSON"),
):
    """
    Detects exact and near-duplicate benchmark tasks across a collection of packages.
    """
    policy = QualityPolicy(near_duplicate_threshold=threshold)
    detector = DuplicateDetector(policy)
    report = detector.analyze_directory(input_dir, exact_only=exact_only)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    table = Table(title="Duplicate Benchmark Tasks Analysis")
    table.add_column("Task 1", style="cyan")
    table.add_column("Task 2", style="cyan")
    table.add_column("Classification", justify="center")
    table.add_column("Similarity", justify="center")
    table.add_column("Recommended Action")

    for f in report.findings:
        class_str = (
            "[bold red]EXACT DUPLICATE[/bold red]" if f.classification.value == "exact_duplicate" else (
                "[bold yellow]NEAR DUPLICATE[/bold yellow]" if f.classification.value == "near_duplicate" else "[dim]RELATED[/dim]"
            )
        )
        table.add_row(
            f.task_id_1,
            f.task_id_2,
            class_str,
            f"{f.overall_similarity*100:.1f}%",
            f.recommended_action,
        )

    print(table)
    print(
        f"\n[bold]Total Analyzed:[/bold] {report.total_tasks_analyzed} | "
        f"[bold red]Exact Duplicates:[/bold red] {report.exact_duplicates_count} | "
        f"[bold yellow]Near Duplicates:[/bold yellow] {report.near_duplicates_count}"
    )


# =============================================================================
# DATASET QUALITY & DIVERSITY CLI EXTENSIONS
# =============================================================================

@dataset_app.command("diversity")
def dataset_diversity(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for diversity report JSON"),
):
    """
    Analyzes dataset representation, distribution entropy, and category concentration.
    """
    analyzer = DatasetDiversityAnalyzer()
    report = analyzer.analyze(dataset_path)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    table = Table(title=f"Dataset Diversity & Representation: {report.dataset_id}")
    table.add_column("Dimension", style="magenta")
    table.add_column("Categories", justify="center")
    table.add_column("Dominant Category")
    table.add_column("Dominant Share", justify="center")
    table.add_column("Normalized Entropy", justify="center")
    table.add_column("Concentration (HHI)", justify="center")

    for dim_name, dim in report.dimensions.items():
        dom_cat = dim.dominant_category or "N/A"
        dom_share = f"{dim.dominant_share*100:.1f}%"
        entropy_str = f"{dim.normalized_entropy:.2f}"
        table.add_row(
            dim_name.title(),
            str(dim.unique_categories),
            dom_cat,
            dom_share,
            entropy_str,
            f"{dim.concentration_hhi:.2f}",
        )

    print(table)

    if report.warnings:
        print("\n[bold yellow]Diversity Concentration Warnings:[/bold yellow]")
        for w in report.warnings:
            print(f" - [yellow]{w}[/yellow]")

    if report.recommendations:
        print("\n[bold green]Diversity Recommendations:[/bold green]")
        for r in report.recommendations:
            print(f" - [green]{r}[/green]")


@dataset_app.command("quality")
def dataset_quality(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
    policy_file: Path = typer.Option(None, "--policy", "-p", help="Optional custom QualityPolicy JSON file"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for dataset quality JSON report"),
):
    """
    Produces holistic benchmark dataset quality report with readiness status and task selection recommendations.
    """
    policy = QualityPolicy.from_file(policy_file) if policy_file else QualityPolicy()
    evaluator = DatasetQualityEvaluator(policy)
    report = evaluator.evaluate(dataset_path)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    meta_table = Table(title=f"Dataset Benchmark Quality: {report.dataset_id}")
    meta_table.add_column("Property", style="cyan")
    meta_table.add_column("Value")

    meta_table.add_row("Total Tasks", str(report.total_tasks))
    meta_table.add_row("Fully Qualified (Docker Verified)", f"[green]{report.qualified_count}[/green]")
    meta_table.add_row("Provisional (Mock/Host)", f"[yellow]{report.provisional_count}[/yellow]")
    meta_table.add_row("Mean Quality Score", f"{report.quality_score_mean}/100")
    meta_table.add_row("Median Quality Score", f"{report.quality_score_median}/100")

    # Readiness status
    if report.benchmark_readiness_status == BenchmarkReadinessStatus.READY:
        r_style = "[bold green]READY FOR BENCHMARK SUBMISSION[/bold green]"
    elif report.benchmark_readiness_status == BenchmarkReadinessStatus.READY_WITH_WARNINGS:
        r_style = "[bold yellow]READY WITH WARNINGS[/bold yellow]"
    elif report.benchmark_readiness_status == BenchmarkReadinessStatus.NEEDS_REVIEW:
        r_style = "[bold yellow]NEEDS REVIEW[/bold yellow]"
    else:
        r_style = f"[bold red]{report.benchmark_readiness_status.value.upper()}[/bold red]"

    meta_table.add_row("Benchmark Readiness", r_style)
    print(meta_table)

    # Task Selection Recommendations Table
    sel_table = Table(title="Task Selection Recommendations")
    sel_table.add_column("Task ID", style="cyan")
    sel_table.add_column("Recommendation", justify="center")
    sel_table.add_column("Qualification", justify="center")
    sel_table.add_column("Quality Score", justify="center")
    sel_table.add_column("Primary Reason")

    for rec in report.recommendations:
        if rec.recommendation.value == "recommended":
            rec_str = "[green]RECOMMENDED[/green]"
        elif rec.recommendation.value == "recommended_with_review":
            rec_str = "[yellow]REVIEW[/yellow]"
        elif rec.recommendation.value == "duplicate_candidate":
            rec_str = "[bold magenta]DUPLICATE[/bold magenta]"
        else:
            rec_str = f"[red]{rec.recommendation.value.upper()}[/red]"

        score_str = f"{rec.quality_score:.1f}" if rec.quality_score is not None else "N/A"
        reason_str = rec.reasons[0] if rec.reasons else "N/A"
        sel_table.add_row(rec.task_id, rec_str, rec.qualification_status, score_str, reason_str)

    print(sel_table)

    if report.strengths:
        print("\n[bold green]Benchmark Strengths:[/bold green]")
        for s in report.strengths:
            print(f" - [green]{s}[/green]")

    if report.weaknesses:
        print("\n[bold yellow]Dataset Weaknesses & Advisories:[/bold yellow]")
        for w in report.weaknesses:
            print(f" - [yellow]{w}[/yellow]")

    if report.blockers:
        print("\n[bold red]Submission Blockers:[/bold red]")
        for b in report.blockers:
            print(f" - [red]{b}[/red]")


@dataset_app.command("reproducibility")
def dataset_reproducibility(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to assembled dataset directory"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for reproducibility audit JSON"),
):
    """
    Audits dataset reproducibility, deterministic ordering, and cryptographic content hashes.
    """
    auditor = ReproducibilityAuditor()
    report = auditor.audit_dataset(dataset_path)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    table = Table(title=f"Dataset Reproducibility Audit: {report.target_id}")
    table.add_column("Reproducibility Check", style="cyan")
    table.add_column("Result", justify="center")
    table.add_column("Description")

    for c in report.checks:
        res_str = "[bold green]PASS[/bold green]" if c.get("passed") else "[bold red]FAIL[/bold red]"
        table.add_row(c.get("name", "").replace("_", " ").title(), res_str, c.get("description", ""))

    print(table)

    if report.status == ReproducibilityStatus.REPRODUCIBLE:
        print(
            Panel(
                f"[bold green]DATASET FULLY REPRODUCIBLE (PASS)[/bold green]\n"
                f"Canonical hashes, deterministic ordering, and export records match across repeated builds.",
                title="Reproducibility Decision",
                border_style="green",
            )
        )
    elif report.status == ReproducibilityStatus.REPRODUCIBLE_WITH_WARNINGS:
        print(
            Panel(
                f"[bold yellow]DATASET REPRODUCIBLE WITH WARNINGS[/bold yellow]\n" + "\n".join(f" - {w}" for w in report.warnings),
                title="Reproducibility Decision",
                border_style="yellow",
            )
        )
    else:
        err_msg = "[bold red]REPRODUCIBILITY AUDIT FAILED[/bold red]\n" + "\n".join(f" - {e}" for e in report.errors)
        print(Panel(err_msg, title="Reproducibility Decision", border_style="red"))
        raise typer.Exit(code=1)


# =============================================================================
# PHASE 7 COMMANDS: CODING AGENT EVALUATION & BENCHMARK METRICS
# =============================================================================

@agent_app.command("list")
def agent_list():
    """Lists registered coding agent adapters."""
    agents = default_registry.list_agents()
    table = Table(title="Registered Coding Agent Adapters")
    table.add_column("Agent ID", style="cyan")
    table.add_column("Name")
    table.add_column("Version", justify="center")
    table.add_column("Type", justify="center")
    table.add_column("Mock Adapter", justify="center")

    for a in agents:
        mock_str = "[bold yellow]YES[/bold yellow]" if a.is_mock else "[bold green]NO[/bold green]"
        table.add_row(a.agent_id, a.name, a.version, a.agent_type.value, mock_str)

    print(table)


@agent_app.command("inspect")
def agent_inspect(
    agent_id: str = typer.Argument(..., help="Agent adapter ID to inspect (e.g. 'mock', 'command')"),
):
    """Inspects detailed capabilities and configuration of an agent adapter."""
    try:
        adapter = default_registry.get(agent_id)
    except Exception as exc:
        print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    meta = adapter.get_metadata()
    caps = "\n".join(f" - {c}" for c in meta.capabilities) or " None specified"
    mock_status = "[bold yellow]Synthetic / Mock[/bold yellow]" if meta.is_mock else "[bold green]Real Command/API[/bold green]"

    content = (
        f"[bold]Agent ID:[/bold] {meta.agent_id}\n"
        f"[bold]Name:[/bold] {meta.name}\n"
        f"[bold]Version:[/bold] {meta.version}\n"
        f"[bold]Type:[/bold] {meta.agent_type.value}\n"
        f"[bold]Status:[/bold] {mock_status}\n"
        f"[bold]Description:[/bold] {meta.description}\n\n"
        f"[bold]Capabilities:[/bold]\n{caps}"
    )
    print(Panel(content, title=f"Agent Details: {meta.agent_id}", border_style="cyan"))


@evaluate_app.command("run")
def evaluate_run(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to benchmark dataset or task directory"),
    agent: str = typer.Option("mock", "--agent", "-a", help="Agent adapter ID to evaluate"),
    attempts: int = typer.Option(1, "--attempts", "-n", help="Number of attempts per task"),
    timeout: int = typer.Option(300, "--timeout", "-t", help="Timeout per attempt in seconds"),
    allow_local_exec: bool = typer.Option(False, "--allow-local-exec", help="Opt-in to local host execution (labeled UNSAFE_LOCAL)"),
    out_dir: Path = typer.Option(None, "--out", "-o", help="Custom output directory for evaluation results"),
    filter_tasks: str = typer.Option(None, "--filter", "-f", help="Comma-separated task IDs to evaluate"),
    scenario: str = typer.Option(None, "--scenario", "-s", help="Mock scenario (correct, incorrect, timeout, error, malformed_patch)"),
):
    """
    Evaluates a coding agent against all eligible tasks in a dataset.
    """
    runner = EvaluationRunner()
    task_dirs: list[Path] = []

    # 1. Discover task directories
    tasks_sub = dataset_path / "tasks"
    if tasks_sub.exists() and tasks_sub.is_dir():
        task_dirs = sorted([d for d in tasks_sub.iterdir() if d.is_dir()])
    elif (dataset_path / "task.json").exists() or (dataset_path / "package.json").exists():
        task_dirs = [dataset_path]
    else:
        task_dirs = sorted([
            d for d in dataset_path.iterdir()
            if d.is_dir() and ((d / "task.json").exists() or (d / "package.json").exists())
        ])

    if filter_tasks:
        filter_set = {t.strip() for t in filter_tasks.split(",") if t.strip()}
        task_dirs = [d for d in task_dirs if d.name in filter_set]

    if not task_dirs:
        print(f"[bold red]No valid tasks found to evaluate in: {dataset_path}[/bold red]")
        raise typer.Exit(code=1)

    print(Panel(
        f"Evaluating Agent: [bold cyan]{agent}[/bold cyan]\n"
        f"Target Dataset: {dataset_path}\n"
        f"Discovered Tasks: {len(task_dirs)} | Attempts per task: {attempts}\n"
        f"Local Exec Opt-In: {allow_local_exec}",
        title="Benchmark Evaluation Run Initialized",
        border_style="cyan",
    ))

    config = AgentInvocationConfig(
        agent_id=agent,
        timeout_seconds=timeout,
        mock_scenario=scenario,
    )

    summaries: list[TaskEvaluationSummary] = []
    task_meta_map: dict[str, dict[str, Any]] = {}

    for td in task_dirs:
        summary = runner.evaluate_task(
            task_dir=td,
            base_repo_path=None,
            agent_id=agent,
            attempts_count=attempts,
            config=config,
            allow_local_exec=allow_local_exec,
        )
        summaries.append(summary)
        # Load metadata if manifest exists
        meta_file = td / "task.json" if (td / "task.json").exists() else (td / "package.json")
        if meta_file.exists():
            try:
                mdata = json.loads(meta_file.read_text(encoding="utf-8"))
                ts = mdata.get("task_spec", mdata.get("task", mdata))
                task_meta_map[td.name] = {
                    "difficulty": ts.get("difficulty", "medium"),
                    "language": ts.get("language", "python"),
                    "category": ts.get("category", "feature"),
                }
            except Exception:
                pass

    # 2. Compute metrics
    metrics = MetricsEngine().compute_metrics(
        task_summaries=summaries,
        k_values=[1, 3, 5],
        task_metadata_map=task_meta_map,
    )

    # 3. Create run manifest
    run_id = f"run-{uuid.uuid4().hex[:10]}"
    manifest_file = dataset_path / "manifest.json"
    ds_id = dataset_path.name
    ds_version = "1.0.0"
    ds_hash = "local_unmanifested"
    if manifest_file.exists():
        try:
            m_json = json.loads(manifest_file.read_text(encoding="utf-8"))
            ds_id = m_json.get("dataset_id", ds_id)
            ds_version = m_json.get("version", ds_version)
            ds_hash = m_json.get("content_hash", ds_hash)
        except Exception:
            pass

    eval_config = EvaluationRunConfig(
        run_id=run_id,
        dataset_path=str(dataset_path),
        dataset_id=ds_id,
        dataset_version=ds_version,
        agent_id=agent,
        attempts_per_task=attempts,
        timeout_seconds=timeout,
        allow_local_exec=allow_local_exec,
    )

    eval_manifest = EvaluationManifest(
        run_id=run_id,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        dataset_id=ds_id,
        dataset_version=ds_version,
        dataset_manifest_hash=ds_hash,
        dataset_content_hash=ds_hash,
        agent_id=agent,
        agent_version="1.0.0",
        agent_config_hash=uuid.uuid4().hex[:12],
        is_mock=(agent == "mock"),
        sandbox_image="local-python",
        sandbox_provenance="local_worktree" if allow_local_exec else "blocked",
        config=eval_config,
        metrics=metrics,
        task_summaries=summaries,
    )

    # 4. Save results
    art_mgr = EvaluationArtifactManager()
    saved_dir = art_mgr.save_run(eval_manifest, output_dir=out_dir)

    # 5. Display table
    table = Table(title=f"Evaluation Results: {run_id}")
    table.add_column("Task ID", style="cyan")
    table.add_column("Status", justify="center")
    table.add_column("Attempts", justify="center")
    table.add_column("Passed", justify="center")
    table.add_column("Duration", justify="right")

    for s in summaries:
        st_color = "green" if s.is_passed else "red"
        last_dur = f"{s.attempts[-1].duration_seconds:.2f}s" if s.attempts else "0.00s"
        table.add_row(
            s.task_id,
            f"[{st_color}]{s.status.value}[/{st_color}]",
            str(s.attempts_count),
            str(s.passed_count),
            last_dur,
        )

    print(table)

    summary_text = (
        f"[bold]Pass@1:[/bold] {metrics.pass_at_1 * 100:.1f}%\n"
        f"[bold]Task Success Rate:[/bold] {metrics.task_success_rate * 100:.1f}% ({metrics.passed_tasks}/{metrics.evaluated_tasks})\n"
        f"[bold]Agent Error Rate:[/bold] {metrics.agent_error_rate * 100:.1f}%\n"
        f"[bold]Mean Agent Duration:[/bold] {metrics.mean_agent_duration_seconds:.2f}s\n"
        f"[bold]Mean Validation Duration:[/bold] {metrics.mean_validation_duration_seconds:.2f}s\n"
        f"[bold]Results Staged at:[/bold] {saved_dir}"
    )
    print(Panel(summary_text, title="Evaluation Benchmark Summary", border_style="green" if metrics.pass_at_1 > 0 else "yellow"))


@evaluate_app.command("task")
def evaluate_task_cmd(
    dataset_path: Path = typer.Argument(..., exists=True, file_okay=False, help="Path to benchmark dataset or task directory"),
    task_id: str = typer.Option(..., "--task", "-t", help="Specific task ID to evaluate"),
    agent: str = typer.Option("mock", "--agent", "-a", help="Agent adapter ID"),
    attempts: int = typer.Option(1, "--attempts", "-n", help="Number of attempts"),
    allow_local_exec: bool = typer.Option(False, "--allow-local-exec", help="Opt-in to local host execution"),
):
    """Evaluates a single task package against a coding agent."""
    runner = EvaluationRunner()
    # Locate task dir
    task_dir = dataset_path / "tasks" / task_id if (dataset_path / "tasks" / task_id).exists() else (dataset_path / task_id)
    if not task_dir.exists():
        task_dir = dataset_path  # standalone package

    config = AgentInvocationConfig(agent_id=agent)
    summary = runner.evaluate_task(
        task_dir=task_dir,
        agent_id=agent,
        attempts_count=attempts,
        config=config,
        allow_local_exec=allow_local_exec,
    )

    print(Panel(
        f"Task ID: [bold]{summary.task_id}[/bold]\n"
        f"Status: {summary.status.value}\n"
        f"Attempts: {summary.attempts_count} | Passed: {summary.passed_count}",
        title=f"Task Evaluation: {task_id}",
        border_style="green" if summary.is_passed else "red",
    ))


@evaluate_app.command("inspect")
def evaluate_inspect(
    run_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Evaluation run directory"),
):
    """Inspects metrics and task attempts for a completed evaluation run."""
    eval_file = run_dir / "evaluation.json"
    if not eval_file.exists():
        print(f"[bold red]Missing evaluation.json in {run_dir}[/bold red]")
        raise typer.Exit(code=1)

    manifest = EvaluationManifest.model_validate_json(eval_file.read_text(encoding="utf-8"))
    m = manifest.metrics

    table = Table(title=f"Evaluation Run Inspection: {manifest.run_id}")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    table.add_row("Dataset ID", manifest.dataset_id)
    table.add_row("Agent ID", f"{manifest.agent_id} (mock={manifest.is_mock})")
    table.add_row("Total Tasks", str(m.total_tasks))
    table.add_row("Evaluated Tasks", str(m.evaluated_tasks))
    table.add_row("Passed Tasks", str(m.passed_tasks))
    table.add_row("Task Success Rate", f"{m.task_success_rate * 100:.1f}%")
    table.add_row("Pass@1", f"{m.pass_at_1 * 100:.1f}%")
    for k, v in sorted(m.pass_at_k.items()):
        if k != "pass@1":
            table.add_row(k.upper(), f"{v * 100:.1f}%")
    table.add_row("Agent Error Rate", f"{m.agent_error_rate * 100:.1f}%")
    table.add_row("Timeout Rate", f"{m.timeout_rate * 100:.1f}%")
    table.add_row("Mean Agent Duration", f"{m.mean_agent_duration_seconds:.2f}s")
    table.add_row("Mean Validation Duration", f"{m.mean_validation_duration_seconds:.2f}s")

    print(table)


@evaluate_app.command("report")
def evaluate_report(
    run_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Evaluation run directory"),
    out: Path = typer.Option(None, "--out", "-o", help="Optional output path for Markdown report"),
):
    """Renders formatted Markdown evaluation report."""
    eval_file = run_dir / "evaluation.json"
    if not eval_file.exists():
        print(f"[bold red]Missing evaluation.json in {run_dir}[/bold red]")
        raise typer.Exit(code=1)

    manifest = EvaluationManifest.model_validate_json(eval_file.read_text(encoding="utf-8"))
    reporter = EvaluationReporter()
    md = reporter.generate_markdown(manifest)

    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"[green]Report saved to: {out}[/green]")
    else:
        print(md)


@evaluate_app.command("verify")
def evaluate_verify(
    run_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="Evaluation run directory"),
):
    """Verifies cryptographic checksums and anti-tampering seals of an evaluation run."""
    verifier = EvaluationVerifier()
    res = verifier.verify(run_dir)

    table = Table(title=f"Evaluation Tamper Audit: {res.run_id}")
    table.add_column("Verification Step", style="cyan")
    table.add_column("Result", justify="center")

    seal_str = "[bold green]MATCH[/bold green]" if res.manifest_sha256_match else "[bold red]FAIL[/bold red]"
    table.add_row("Manifest Checksum Seal (evaluation.sha256)", seal_str)
    table.add_row("Artifact Files Verified", str(res.checked_files))
    table.add_row("Corrupted Artifacts", str(len(res.corrupted_files)))
    table.add_row("Missing Artifacts", str(len(res.missing_files)))

    print(table)

    if res.is_valid:
        print(Panel("[bold green]EVALUATION VERIFIED UNTAMPERED (PASS)[/bold green]", border_style="green"))
    else:
        err_msg = "[bold red]EVALUATION TAMPER AUDIT FAILED[/bold red]\n" + "\n".join(f" - {e}" for e in res.errors)
        print(Panel(err_msg, border_style="red"))
        raise typer.Exit(code=1)


@evaluate_app.command("compare")
def evaluate_compare(
    run_a: Path = typer.Argument(..., exists=True, file_okay=False, help="First evaluation run directory"),
    run_b: Path = typer.Argument(..., exists=True, file_okay=False, help="Second evaluation run directory"),
):
    """Compares two evaluation runs to compute metric deltas and detect regressions."""
    comparator = EvaluationComparator()
    diff = comparator.compare(run_a, run_b)

    table = Table(title="Evaluation Run Comparison")
    table.add_column("Metric", style="cyan")
    table.add_column(f"Run A ({diff['run_a']['run_id']})", justify="right")
    table.add_column(f"Run B ({diff['run_b']['run_id']})", justify="right")
    table.add_column("Delta (B - A)", justify="right")

    p1_a = diff["run_a"]["pass_at_1"] * 100
    p1_b = diff["run_b"]["pass_at_1"] * 100
    d_p1 = diff["deltas"]["pass_at_1_delta"] * 100
    p1_color = "green" if d_p1 >= 0 else "red"

    table.add_row("Pass@1", f"{p1_a:.1f}%", f"{p1_b:.1f}%", f"[{p1_color}]{d_p1:+.1f}%[/{p1_color}]")

    sr_a = diff["run_a"]["success_rate"] * 100
    sr_b = diff["run_b"]["success_rate"] * 100
    d_sr = diff["deltas"]["success_rate_delta"] * 100
    sr_color = "green" if d_sr >= 0 else "red"

    table.add_row("Task Success Rate", f"{sr_a:.1f}%", f"{sr_b:.1f}%", f"[{sr_color}]{d_sr:+.1f}%[/{sr_color}]")
    table.add_row("Mean Total Duration", "-", "-", f"{diff['deltas']['mean_duration_delta']:+.2f}s")

    print(table)

    if diff["improved_tasks"]:
        print(f"[bold green]Improved Tasks (Failed in A, Passed in B):[/bold green] {', '.join(diff['improved_tasks'])}")
    if diff["regressed_tasks"]:
        print(f"[bold red]Regressed Tasks (Passed in A, Failed in B):[/bold red] {', '.join(diff['regressed_tasks'])}")


@app.command("harbor-export")
def harbor_export(
    task_dir: Path = typer.Argument(..., exists=True, file_okay=False, help="CodeForge task directory to export"),
    out: Path = typer.Option(None, "--out", "-o", help="Destination Harbor task directory"),
    repo_url: str = typer.Option(None, "--repo-url", help="Public repository URL (e.g. https://github.com/pallets/click.git)"),
    base_commit: str = typer.Option(None, "--base-commit", help="40-character base commit SHA override"),
    org: str = typer.Option("codeforge", "--org", help="Harbor package org prefix"),
    verifier_mode: str = typer.Option("separate", "--verifier-mode", help="Harbor verifier mode: 'separate' or 'shared'"),
    lint: bool = typer.Option(True, "--lint/--no-lint", help="Validate Harbor v0.25.x layout and run harbor lint if available"),
):
    """Exports a CodeForge task package into Harbor v0.25.x containerized task structure."""
    from codeforge.harbor import HarborExportConfig, export_task_to_harbor, run_harbor_cli_lint, validate_harbor_task_dir

    dest = out or (task_dir.parent / f"{task_dir.name}-harbor")
    written = export_task_to_harbor(
        task_dir,
        dest,
        config=HarborExportConfig(
            org=org,
            repository_url=repo_url,
            base_commit=base_commit,
            verifier_mode="shared" if verifier_mode == "shared" else "separate",
        ),
    )
    print(f"[green]Exported Harbor v0.25.x task package to:[/green] {written}")

    if lint:
        summary = validate_harbor_task_dir(written)
        if not summary.is_valid_structure:
            for issue in summary.issues:
                print(f"[red]- [{issue.rule}] {issue.message}[/red]")
            raise typer.Exit(code=1)
        cli_lint = run_harbor_cli_lint(written)
        if cli_lint.get("available"):
            if cli_lint.get("passed"):
                print("[bold green]harbor lint passed with zero findings.[/bold green]")
            else:
                print(f"[bold red]harbor lint failed:[/bold red]\n{cli_lint.get('output')}")
                raise typer.Exit(code=1)


@app.command("factory")
def factory_command(
    repo: Path = typer.Argument(..., exists=True, file_okay=False, help="Target clean Git repository"),
    count: int = typer.Option(5, "--count", "-n", min=1, max=20, help="Number of substantively diverse feature tasks to generate"),
    out: Path = typer.Option(None, "--out", "-o", help="Output root directory for generated tasks and Harbor exports"),
    provider: str = typer.Option("mock", "--provider", "-p", help="LLM provider ('cohere', 'openai-compatible', or 'mock')"),
    model: str = typer.Option(None, "--model", "-m", help="Optional LLM model override"),
    repo_url: str = typer.Option(None, "--repo-url", help="Public repository Git URL recorded in Harbor Dockerfile/task.toml"),
    harbor: bool = typer.Option(True, "--harbor/--no-harbor", help="Also emit Harbor v0.25.x task packages"),
    validate: bool = typer.Option(False, "--validate", help="Run isolated Git worktree differential validation on generated tasks"),
    allow_local_exec: bool = typer.Option(False, "--allow-local-exec", help="Allow running local pytest validation in Git worktrees"),
    allow_dirty: bool = typer.Option(False, "--allow-dirty", help="Allow running on a repository with uncommitted changes"),
):
    """Generates N substantively varied feature-development tasks + Harbor v0.25.x packages from one clean commit."""
    from codeforge.generation import run_feature_factory

    dest = out or (Path("output") / "factory" / repo.name)
    summary = run_feature_factory(
        repo_path=repo,
        output_dir=dest,
        count=count,
        provider_name=provider,
        model=model,
        repository_url=repo_url,
        export_harbor=harbor,
        validate=validate,
        allow_local_exec=allow_local_exec,
        allow_dirty=allow_dirty,
    )
    print(
        f"[bold green]Factory generated {summary.generated_count}/{summary.requested_count} feature tasks "
        f"across {len(summary.distinct_categories)} categories and {len(summary.distinct_target_files)} target modules[/bold green]"
    )
    print(f"Base commit: {summary.base_commit} | Report: {dest / 'factory-report.md'}")


@app.command("ui")
def launch_ui(
    workspace: Path = typer.Option(Path("."), "--workspace", "-w", exists=True, file_okay=False, help="Workspace root directory to browse and operate on"),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host address"),
    port: int = typer.Option(8000, "--port", "-p", help="Bind port number"),
    open_browser: bool = typer.Option(False, "--open", help="Open web browser automatically on startup"),
):
    """Launches the CodeForge interactive Web UI dashboard."""
    try:
        import uvicorn
        from codeforge.ui.app import create_app
    except ImportError as exc:
        print(
            "[bold red]UI dependencies not installed.[/bold red] "
            'Install them with: [cyan]pip install -e ".[ui]"[/cyan]'
        )
        raise typer.Exit(code=1) from exc

    resolved_ws = workspace.resolve()
    url = f"http://{host}:{port}"
    print(Panel(
        f"[bold cyan]CodeForge UI Dashboard[/bold cyan]\n"
        f"URL: [bold green]{url}[/bold green]\n"
        f"Workspace: {resolved_ws}\n"
        f"Press Ctrl+C to stop the server.",
        title="CodeForge Studio",
        border_style="cyan",
    ))

    if open_browser:
        import threading
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    fastapi_app = create_app(workspace_root=resolved_ws)
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
