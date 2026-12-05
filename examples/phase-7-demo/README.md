# CodeForge — End-to-End Benchmark Factory & Evaluation Demo
**Innodata AI Hackathon 2026 — Challenge 01: Coding Task Factory**

This directory demonstrates the complete CodeForge workflow: turning a Git repository into verified coding tasks, running differential validation and AST mutation testing in isolated Git worktrees, assembling a SHA-256 signed dataset, and evaluating autonomous coding agents with zero test leakage.

---

## 1. Demo Overview

```mermaid
flowchart LR
    Repo[1. Target Repository] --> Analyze[2. Repository Intelligence]
    Analyze --> Gen[3. Task & Test Generation]
    Gen --> DiffVal[4. Differential Validation]
    DiffVal --> Quality[5. Quality & Mutation Testing]
    Quality --> Qual[6. Qualification Q1–Q9]
    Qual --> Dataset[7. Dataset Assembly & SHA-256]
    Dataset --> Eval[8. Coding Agent Evaluation]
    Eval --> Report[9. Final Reports & Web UI]
```

### Key Capabilities Demonstrated
1. **Repository Ingestion & Intelligence**: AST structural parsing, framework detection, and ranked opportunity discovery.
2. **Benchmark Generation Engine**: Structured requirements, unified reference patches, and independent feature/regression tests (using **Cohere Command A** or offline **Mock** mode).
3. **Differential Validation (`Phase A -> Phase B`)**: Isolated Git worktrees prove feature tests FAIL before patch and PASS after patch, with no Docker daemon required.
4. **Qualification Gates (`Q1–Q9`) & AST Mutation Testing**: Validates task readiness, scores 6 quality dimensions (`0–100`), and injects synthetic AST bugs to measure test kill rate.
5. **SHA-256 Datasets & Sealed Agent Evaluation**: Bundles versioned datasets (`manifest.sha256`), presents sanitized packages with zero test/patch leakage, and computes `Pass@1` / unbiased `Pass@k`.

---

## 2. Quickstart: Run in 5 Seconds

### Option A: Automated End-to-End Demo Script (Offline)
```bash
source .venv/bin/activate
python examples/phase-7-demo/run_demo.py
```

Outputs are generated under `examples/phase-7-demo/demo_workspace/`, including:
- Analysis report (`demo_workspace/analysis/analysis-report.md`)
- Task package & verification (`demo_workspace/tasks/`)
- Signed dataset (`demo_workspace/datasets/calculator-bench/1.0.0/manifest.sha256`)
- Evaluation summary (`demo_workspace/evaluation-results/run-demo-001/summary.md`)

### Option B: Launch the Interactive Web UI
```bash
export COHERE_API_KEY="your-cohere-api-key"
.venv/bin/codeforge ui --open
```
Then click **Run 5s Demo** in Mission Control and open **Reports Hub** to inspect every generated report directly inside the browser.

### Option C: Step-by-Step CLI Walkthrough
```bash
# 1. Setup sample Python repo
python examples/phase-7-demo/setup_sample_repo.py

# 2. Analyze repository architecture & discover task opportunities
codeforge analyze examples/phase-7-demo/sample_repo --output output/analysis/sample_repo

# 3. Generate benchmark task package (use --provider cohere or --provider mock)
codeforge generate examples/phase-7-demo/sample_repo --provider cohere --output output/tasks/task-sample

# 4. Run two-phase differential validation in isolated Git worktrees
codeforge validate examples/phase-7-demo/sample_repo output/tasks/task-sample --allow-local-exec --out output/tasks/task-sample/validation.json

# 5. Assess quality (0–100) and run AST mutation testing
codeforge quality assess output/tasks/task-sample --save
codeforge quality mutate output/tasks/task-sample --max-mutants 3 --allow-local-exec --save

# 6. Evaluate Qualification Gates Q1–Q9
codeforge qualify output/tasks/task-sample --save

# 7. Build & verify SHA-256 benchmark dataset
codeforge dataset build --name demo-bench --version 1.0.0 --input output/tasks --output datasets --include-provisional
codeforge dataset verify datasets/demo-bench/1.0.0

# 8. Evaluate agent, verify tamper seal, and render Markdown report
codeforge evaluate run datasets/demo-bench/1.0.0 --agent mock --allow-local-exec --out evaluations/run-001
codeforge evaluate verify evaluations/run-001
codeforge evaluate report evaluations/run-001 --out evaluations/run-001/summary.md
```
