# CodeForge — Coding Task Factory & Evaluation Studio
**Innodata AI Hackathon 2026 — Challenge 01: Coding Task Factory**

CodeForge turns any public or local Git repository into **realistic, validated, varied, and reproducible coding benchmarks** complete with structured requirements, unified reference implementations, independent feature/regression tests, differential worktree verification, AST mutation testing, SHA-256 signed datasets, and zero-leakage agent evaluation.

---

## Alignment With Challenge 01 Evaluation Criteria

| Criterion | Weight | How CodeForge Delivers |
| :--- | :---: | :--- |
| **Working Implementation** | **25%** | Complete end-to-end CLI & FastAPI Web UI (`codeforge ui`), public Git URL cloning (`codeforge clone`), Cohere Command A + offline Mock synthesis, Harbor v0.25.x task exports (`harbor-export`, `factory`), isolated Git worktree validation, and a passing test suite (`235 passed`). |
| **Accuracy & Validation** | **25%** | Two-phase differential validation proves feature tests **FAIL** on unmodified base code (Phase A) and **PASS** after applying the reference patch alongside regression suites (Phase B), backed by Q1–Q9 qualification gates and AST mutation kill scores. |
| **Meaningful Variation** | **20%** | Discovers diverse candidate types (`untested_module`, `complexity_hotspot`, `todo_fixme`, `extension_point`, `boundary_condition`, `error_handling_gap`, etc.) across repositories, difficulties, HHI concentration, and normalized Shannon entropy. |
| **Originality & Engineering** | **15%** | Zero-Docker architecture using disposable Git worktrees, LLM diff hunk auto-normalization, 1-retry test syntax validation, SHA-256 dataset & evaluation tamper seals, and a built-in **Reports Hub** + integrated terminal in the Web UI. |
| **Practical Impact & Clarity** | **15%** | Guided 4-step Light/Dark Web UI (`1 · Repos & Discover → 2 · Tasks & Validate → 3 · Datasets → 4 · Agent Eval`), live Challenge 01 Readiness scorecards, and 1-click Markdown / printable PDF evidence export. |

---

## Architecture Overview

```mermaid
flowchart TD
    Repo[Public Git URL or Local Repo] --> CloneAnalyze[Step 1: Clone & Repository Intelligence]
    CloneAnalyze --> Opps[AST Symbols + Ranked Candidate Opportunities]

    Opps --> Context[Context Builder + Credential Redaction]
    Context --> Synth[Step 2: Task Synthesis - Cohere Command A / Mock]
    Synth --> Patch[Reference Unified Patch + Diff Hunk Normalization]
    Synth --> Tests[Independent Feature & Regression Tests]

    Patch & Tests --> Worktree[Step 3: Isolated Git Worktree Validation]
    Worktree --> PhaseA[Phase A Pre-Patch: Baseline PASS / Feature FAIL]
    Worktree --> PhaseB[Phase B Post-Patch: Baseline + Feature + Regression PASS]

    PhaseA & PhaseB --> QA[Quality Scoring 0-100 + AST Mutation Testing + Q1-Q9 Gates]
    QA --> Dataset[Step 4: Versioned SHA-256 Dataset + JSONL Exports]
    Dataset --> Eval[Zero-Leakage Agent Evaluation: Pass@1 & Unbiased Pass@k]
    Eval & QA & CloneAnalyze --> UI[Web UI Studio + Unified Reports Hub]
```

---

## Setup & Installation

Requires **Python 3.11+** and **Git** (no Docker required).

```bash
# 1. Create & activate virtual environment
python3.11 -m venv .venv
source .venv/bin/activate

# 2. Install CodeForge with Web UI and test dependencies
pip install -e ".[dev,ui]"

# 3. Verify installation
.venv/bin/pytest -q
.venv/bin/codeforge --help
```

### Configure Cohere (Recommended Live LLM Provider)

Set your Cohere API key in your environment (or paste it in-memory inside Step 2 of the Web UI):

```bash
export COHERE_API_KEY="your-cohere-api-key"
.venv/bin/codeforge provider status --provider cohere
```

---

## Quickstart: Web UI Studio (Recommended)

Launch the interactive dashboard (Light Theme default, Dark Theme toggle, guided 4-step workflow, unified **Reports Hub**, and integrated workspace terminal):

```bash
export COHERE_API_KEY="your-cohere-api-key"
.venv/bin/codeforge ui --open
```

Inside the browser (`http://127.0.0.1:8000`):
1. **Mission Control**: Click **Run 5s Demo** to execute the complete pipeline on the sample repo in ~5 seconds, track live Challenge 01 Readiness, or export evidence.
2. **1 · Repos & Discover**: Clone any public GitHub/GitLab/Bitbucket URL (`https://...`) or analyze a local repo, with live search & vendor-asset filtering.
3. **2 · Tasks & Validate**: Synthesize tasks with **Cohere Command A** (`command-a-03-2025`) or `mock`, inspect unified diffs, and run **1. Validate → 2. Quality Score → 3. Mutate → 4. Qualify Q1–Q9**.
4. **3 · Datasets**: Package tasks into SHA-256 verified datasets (`manifest.sha256`).
5. **4 · Agent Eval**: Run coding agent benchmarks (`mock` or external CLI `command` agent), measure `Pass@1`, and verify anti-tamper seals.
6. **Reports Hub**: View every analysis, task validation, quality breakdown, dataset checksum, evaluation summary, and Hackathon Evidence report directly in the UI (with **Print / Save PDF** and **Download .md**).

---

## CLI Quick Reference

### 1. Run Complete 5-Second Offline Demo
```bash
python examples/phase-7-demo/run_demo.py
```

### 2. Run Automated 5-Task Feature Factory & Harbor v0.25.x Export (`pallets/click` / `zod` / `jsoncpp`)
```bash
# Clone one of the designated Challenge 01 starter repositories
codeforge clone https://github.com/pallets/click.git --analyze --analysis-out output/analysis/click

# Generate 5 substantively distinct feature tasks + Harbor v0.25.x directories
codeforge factory repos/click --count 5 --provider cohere --repo-url https://github.com/pallets/click.git --validate --allow-local-exec --out output/factory/click

# Export any single task or assembled dataset to Harbor v0.25.x format
codeforge harbor-export output/tasks/click/task-001 --repo-url https://github.com/pallets/click.git --out output/harbor/task-001
codeforge dataset export datasets/my-bench/1.0.0 --format harbor --out exports/harbor
```

5 pre-verified `pallets/click` Harbor v0.25.x sample tasks (baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`, `harbor lint` passing, 100% AST mutation kill score, Q1–Q9 `QUALIFIED`) are included in [`examples/harbor-samples/click/`](examples/harbor-samples/click/README.md). Submission deck copy is available in [`docs/phase-7/SUBMISSION_DECK_CONTENT.md`](docs/phase-7/SUBMISSION_DECK_CONTENT.md).

### 3. Clone & Analyze Any Public Git Repository
```bash
codeforge clone https://github.com/owner/repo.git --analyze --analysis-out output/analysis/repo
# Or inspect/analyze directly:
codeforge analyze /path/to/repo --output output/analysis/repo
```

### 3. Generate Tasks (Cohere Command A or Offline Mock)
```bash
# Live generation with Cohere (reads $COHERE_API_KEY)
codeforge generate /path/to/repo --provider cohere --output output/tasks/task-001

# Offline deterministic generation (no API key needed)
codeforge generate /path/to/repo --provider mock --output output/tasks/task-001
```

### 4. Differential Validation, Quality, AST Mutation & Q1–Q9 Qualification
```bash
# Validate in isolated Git worktrees (Phase A FAIL -> Phase B PASS)
codeforge validate /path/to/repo output/tasks/task-001 --allow-local-exec --out output/tasks/task-001/validation.json

# Assess 0-100 quality dimensions & run AST mutation testing
codeforge quality assess output/tasks/task-001 --save
codeforge quality mutate output/tasks/task-001 --max-mutants 3 --allow-local-exec --save

# Run Qualification Gates Q1-Q9
codeforge qualify output/tasks/task-001 --save
```

### 5. Versioned Datasets & Exports
```bash
codeforge dataset build --name my-bench --version 1.0.0 --input output/tasks --output datasets --include-provisional
codeforge dataset verify datasets/my-bench/1.0.0
codeforge dataset diversity datasets/my-bench/1.0.0
codeforge dataset export datasets/my-bench/1.0.0 --format swebench-inspired --out exports/swebench.jsonl
```

### 6. Coding Agent Evaluation & Anti-Tampering Verification
```bash
codeforge evaluate run datasets/my-bench/1.0.0 --agent mock --allow-local-exec --out evaluations/run-001
codeforge evaluate inspect evaluations/run-001
codeforge evaluate verify evaluations/run-001
codeforge evaluate report evaluations/run-001 --out evaluations/run-001/summary.md
```

---

## LLM Providers & Security Controls

| Provider | Model Default | Environment Variable | Mode |
| :--- | :--- | :--- | :--- |
| `cohere` | `command-a-03-2025` | `COHERE_API_KEY` (or `CODEFORGE_LLM_API_KEY`) | Live Cohere Compatibility API (`https://api.cohere.com/compatibility/v1`) |
| `openai-compatible` | `gpt-4o-mini` | `CODEFORGE_LLM_API_KEY`, optional `CODEFORGE_LLM_BASE_URL`, `CODEFORGE_LLM_MODEL` | Any OpenAI-compatible HTTP endpoint |
| `mock` | `mock-deterministic-v1` | None | Offline deterministic testing & demo |

- **Secret Protection**: Prompts scrub credentials/tokens before leaving the machine; UI API keys stay strictly in process memory (`extra_env`) and are never logged or saved to disk.
- **Prompt Injection Boundary**: Repository source files are enclosed as untrusted data with explicit neutralization rules.
- **Zero-Leakage Evaluation**: `TaskPresenter` strips reference patches, hidden feature/regression tests, and qualification metadata before presenting tasks to candidate agents.
- **Path & Worktree Safety**: Every patch diff, staged test file, git clone URL, and UI path endpoint enforces relative path containment and symlink audits inside isolated Git worktrees.

---

## Output Package Structure

```text
output/tasks/<task_id>/
├── package.json                # Phase 1 validation-compatible contract
├── task-spec.json              # Structured requirements, criteria, difficulty & constraints
├── reference.patch             # Unified Git diff (normalized hunks & deterministic SHA-256)
├── tests/                      # Independent feature & regression tests
├── metadata/                   # Generation, suitability, quality & patch review provenance
├── validation.json             # Phase A / Phase B differential worktree report
├── quality-report.json         # 0-100 multidimensional quality breakdown
├── mutation-report.json        # AST mutation kill ratio & mutant outcomes
├── qualification.json          # Q1-Q9 gate audit verdict
└── README.md                   # Human-readable task overview
```
