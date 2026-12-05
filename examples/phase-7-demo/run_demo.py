"""
Automated End-to-End Demonstration Script for CodeForge.
Executes the full 7-phase benchmark generation, quality assurance, dataset assembly,
and coding agent evaluation pipeline.
"""

from pathlib import Path
import shutil
import subprocess
import sys
import time

DEMO_ROOT = Path(__file__).parent.resolve()
REPO_DIR = DEMO_ROOT / "sample_repo"
WORK_DIR = DEMO_ROOT / "demo_workspace"
CODEFORGE_BIN = shutil.which("codeforge") or str(Path(sys.prefix) / "bin" / "codeforge")


def print_step(phase_num: int, title: str):
    """Prints formatted section header."""
    border = "=" * 80
    print(f"\n{border}")
    print(f"  PHASE {phase_num}: {title.upper()}")
    print(f"{border}\n")


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    """Runs a shell command and prints its output cleanly."""
    cmd_str = " ".join(cmd)
    print(f"[CMD] {cmd_str}")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
    )
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr.strip() and proc.returncode != 0:
        print(f"[STDERR]\n{proc.stderr.strip()}")
    if check and proc.returncode != 0:
        print(f"[FATAL] Command exited with return code {proc.returncode}")
        sys.exit(proc.returncode)
    return proc


def main():
    start_time = time.monotonic()
    print("=" * 80)
    print("  CODEFORGE — INNODATA FRONTIER AI HACKATHON 2026 (CHALLENGE 01)")
    print("  END-TO-END DEMO: REPOSITORY -> BENCHMARK -> CODING AGENT EVALUATION")
    print("=" * 80)

    # 0. Clean workspace
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Setup sample repository
    print_step(1, "Ingest & Initialize Target Git Repository")
    run_cmd([sys.executable, str(DEMO_ROOT / "setup_sample_repo.py")])

    # 2. Analyze repository and discover task opportunities
    print_step(2, "Repository Intelligence & Opportunity Discovery")
    analysis_dir = WORK_DIR / "analysis"
    run_cmd([CODEFORGE_BIN, "analyze", str(REPO_DIR), "--output", str(analysis_dir)])

    # 3. Generate benchmark task package
    print_step(3, "Task Specification, Reference Patch & Independent Test Generation")
    pkg_dir = WORK_DIR / "tasks"
    run_cmd([
        CODEFORGE_BIN, "generate", str(REPO_DIR),
        "--provider", "mock",
        "--output", str(pkg_dir),
    ])

    # Discover generated task package
    if (pkg_dir / "package.json").exists() or (pkg_dir / "task-package.json").exists() or (pkg_dir / "generation-package.json").exists():
        target_task = pkg_dir
    else:
        task_dirs = [d for d in pkg_dir.iterdir() if d.is_dir()]
        if not task_dirs:
            print("[ERROR] No task packages were generated.")
            sys.exit(1)
        target_task = task_dirs[0]
    print(f"Generated Benchmark Task Package: {target_task.name}")

    # 4. Two-Phase Differential Validation
    print_step(4, "Two-Phase Differential Validation (Pre/Post Gates)")
    val_file = target_task / "validation.json"
    run_cmd([
        CODEFORGE_BIN, "validate", str(REPO_DIR), str(target_task),
        "--allow-local-exec",
        "--out", str(val_file),
    ])

    # 5. Assess task quality across 6 dimensions
    print_step(5, "Task Quality Scoring (6 Dimensions / 100 Points)")
    run_cmd([CODEFORGE_BIN, "quality", "assess", str(target_task)])

    # 6. AST Mutation Testing
    print_step(6, "AST Mutation Testing & Test Suite Effectiveness")
    run_cmd([CODEFORGE_BIN, "quality", "mutate", str(target_task), "--max-mutants", "3", "--allow-local-exec"])

    # 7. Qualify candidate task
    print_step(7, "Benchmark Qualification Gates (Q1–Q9)")
    run_cmd([CODEFORGE_BIN, "qualify", str(target_task), "--save"])

    # 8. Assemble portable benchmark dataset
    print_step(8, "Dataset Assembly & Packaging")
    datasets_base = WORK_DIR / "datasets"
    run_cmd([
        CODEFORGE_BIN, "dataset", "build",
        "--name", "calculator-bench",
        "--version", "1.0.0",
        "--input", str(WORK_DIR),
        "--output", str(datasets_base),
        "--include-provisional",
    ])
    dataset_dir = datasets_base / "calculator-bench" / "1.0.0"

    # 9. Cryptographically audit dataset integrity
    print_step(9, "Dataset Verification & Anti-Tampering Audit")
    run_cmd([CODEFORGE_BIN, "dataset", "verify", str(dataset_dir)])

    # 10. Evaluate candidate coding agent
    print_step(10, "Coding Agent Evaluation (Public Package Isolation)")
    eval_dir = WORK_DIR / "evaluation-results" / "run-demo-001"
    run_cmd([
        CODEFORGE_BIN, "evaluate", "run", str(dataset_dir),
        "--agent", "mock",
        "--allow-local-exec",
        "--out", str(eval_dir),
    ])

    # 11. Inspect evaluation benchmark metrics
    print_step(11, "Evaluation Metrics Inspection (Pass@1, Duration)")
    run_cmd([CODEFORGE_BIN, "evaluate", "inspect", str(eval_dir)])

    # 12. Verify cryptographic seal of evaluation results
    print_step(12, "Evaluation Reproducibility & Tamper Audit")
    run_cmd([CODEFORGE_BIN, "evaluate", "verify", str(eval_dir)])

    # 13. Render human-readable Markdown evaluation report
    print_step(13, "Render Evaluation Benchmark Report")
    report_file = eval_dir / "summary.md"
    run_cmd([CODEFORGE_BIN, "evaluate", "report", str(eval_dir), "--out", str(report_file)])

    total_duration = time.monotonic() - start_time
    print("\n" + "=" * 80)
    print(f"  DEMO SUCCESSFULLY COMPLETED IN {total_duration:.2f}s")
    print(f"  Benchmark Dataset: {dataset_dir}")
    print(f"  Evaluation Results: {eval_dir}")
    print(f"  Markdown Report: {report_file}")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    main()
