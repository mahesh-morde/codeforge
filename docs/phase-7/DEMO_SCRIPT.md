# CodeForge — End-to-End Demo Script for Judges
**Innodata Frontier AI Hackathon 2026 — Challenge 01: Coding Task Factory**  
**Phase:** 7 — Coding Agent Evaluation & Verification  

---

## Overview

This document provides exact, reproducible command sequences for evaluating CodeForge from scratch. Every step can be run either via the automated script or manually using the Typer CLI.

---

## 1. Automated Execution (1 Command, ~5 seconds)

```bash
# Activate environment
source .venv/bin/activate

# Execute complete end-to-end demo script
python examples/phase-7-demo/run_demo.py
```

This single command executes:
1. Sample repository preparation.
2. Architecture, dependency, and AST structural analysis (`codeforge analyze`).
3. Candidate task opportunity discovery.
4. Specification, reference patch, and independent test synthesis (`codeforge generate`).
5. Two-phase differential validation (`codeforge validate`).
6. Multidimensional quality assessment (`codeforge quality assess`).
7. AST mutation testing (`codeforge quality mutate`).
8. Qualification gates Q1–Q9 (`codeforge qualify`).
9. Standalone dataset assembly (`codeforge dataset build`).
10. Cryptographic dataset verification (`codeforge dataset verify`).
11. Coding agent evaluation under public package isolation (`codeforge evaluate run`).
12. Benchmark metric inspection (`codeforge evaluate inspect`).
13. Evaluation anti-tampering verification (`codeforge evaluate verify`).
14. Final Markdown report generation (`codeforge evaluate report`).

---

## 2. Step-by-Step Manual Command Sequence

### Step 1: Initialize Controlled Repository
```bash
python examples/phase-7-demo/setup_sample_repo.py
```

### Step 2: Repository Intelligence
```bash
codeforge analyze examples/phase-7-demo/sample_repo --output demo_workspace/analysis
```
*Expected:* Discovers `src/discount.py` as an `UNTESTED_MODULE` opportunity.

### Step 3: Benchmark Task Generation
```bash
codeforge generate examples/phase-7-demo/sample_repo --provider mock --output demo_workspace/tasks
```
*Expected:* Synthesizes task specification, reference patch, and independent feature/regression tests.

### Step 4: Differential Validation
```bash
codeforge validate examples/phase-7-demo/sample_repo demo_workspace/tasks \
  --backend local --allow-local-exec --out demo_workspace/tasks/validation.json
```
*Expected:* Baseline test passes pre-patch; feature test fails pre-patch; reference patch applies; baseline, feature, and regression tests pass post-patch.

### Step 5: Task Quality Assessment
```bash
codeforge quality assess demo_workspace/tasks
```
*Expected:* Evaluates task clarity, scope feasibility, test effectiveness, repository relevance, difficulty calibration, and task uniqueness.

### Step 6: AST Mutation Testing
```bash
codeforge quality mutate demo_workspace/tasks --max-mutants 3 --allow-local-exec
```
*Expected:* Synthesizes AST mutations (comparison, boundary, boolean, constant, return value) and measures kill ratio.

### Step 7: Benchmark Qualification
```bash
codeforge qualify demo_workspace/tasks --save
```
*Expected:* Passes gates Q1–Q6, Q8–Q9; marks Gate Q7 as `PROVISIONAL` due to host execution opt-in.

### Step 8: Dataset Assembly
```bash
codeforge dataset build \
  --name calculator-bench \
  --version 1.0.0 \
  --input demo_workspace \
  --output demo_workspace/datasets \
  --include-provisional
```
*Expected:* Generates `manifest.json`, `manifest.sha256`, and standalone `tasks/` directory.

### Step 9: Dataset Anti-Tampering Verification
```bash
codeforge dataset verify demo_workspace/datasets/calculator-bench/1.0.0
```
*Expected:* Cryptographic audit confirms `manifest.sha256` and file checksums match.

### Step 10: Coding Agent Evaluation
```bash
codeforge evaluate run demo_workspace/datasets/calculator-bench/1.0.0 \
  --agent mock \
  --allow-local-exec \
  --out demo_workspace/evaluation-results/run-demo-001
```
*Expected:* Coding agent receives sanitized public specification; hidden tests and reference patch remain withheld; candidate patch is collected and evaluated in isolation.

### Step 11: Evaluation Inspection & Tamper Audit
```bash
codeforge evaluate inspect demo_workspace/evaluation-results/run-demo-001
codeforge evaluate verify demo_workspace/evaluation-results/run-demo-001
```

### Step 12: Render Evaluation Report
```bash
codeforge evaluate report demo_workspace/evaluation-results/run-demo-001
```
