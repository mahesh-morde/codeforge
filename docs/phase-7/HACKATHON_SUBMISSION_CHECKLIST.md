# CodeForge — Innodata AI Hackathon 2026
## Challenge 01: Coding Task Factory — Submission Verification Checklist

This document verifies that **CodeForge** satisfies all requirements and evaluation criteria for **Challenge 01: Coding Task Factory** (`Working Implementation 25%`, `Accuracy & Validation 25%`, `Meaningful Variation 20%`, `Originality & Engineering 15%`, `Practical Impact & Clarity 15%`).

---

## 1. Compliance Matrix

| # | Challenge Requirement | Status | Module | Verification |
| :-: | :--- | :---: | :--- | :--- |
| **1** | **Public URL & Local Repo Ingestion** | **VERIFIED** | `src/codeforge/repository.py`, `src/codeforge/analysis/ingestion.py` | Clones public `https://` Git repos (`codeforge clone`) and inspects AST, test frameworks, and manifests (`codeforge inspect`, `codeforge analyze`). |
| **2** | **Ranked Opportunity Discovery** | **VERIFIED** | `src/codeforge/analysis/` | AST structural analysis discovers untested modules, complexity hotspots, extension points, and edge-case gaps with stable IDs. |
| **3** | **Task Specification Synthesis** | **VERIFIED** | `src/codeforge/generation/task_synthesizer.py` | Generates structured `TaskSpec` with problem statement, requirements, acceptance criteria, constraints, and difficulty (`cohere` `command-a-03-2025`, `openai-compatible`, or `mock`). |
| **4** | **Reference Patch Generation & Repair** | **VERIFIED** | `src/codeforge/generation/patch_generator.py` | Generates unified diffs (`reference.patch`), normalizes LLM hunk counts, computes deterministic SHA-256, and verifies file scope. |
| **5** | **Independent Test Generation** | **VERIFIED** | `src/codeforge/generation/test_generator.py` | Generates feature tests solely from specification/criteria (no reference patch leakage) plus regression tests, with Python AST syntax verification & retry. |
| **6** | **Isolated Git Worktree Execution** | **VERIFIED** | `src/codeforge/worktree.py`, `src/codeforge/execution.py` | Runs validation and agent evaluation inside disposable Git worktrees branched from base commit (zero base-repo mutation, zero Docker required). |
| **7** | **Two-Phase Differential Validation** | **VERIFIED** | `src/codeforge/validation.py` | Phase A proves feature suite FAILS before patch and baseline PASSES; Phase B proves patch applies cleanly and baseline, feature, and regression suites PASS. |
| **8** | **Qualification Gates Q1–Q9** | **VERIFIED** | `src/codeforge/qualification/` | Audits package integrity, spec completeness, patch safety, syntax, differential execution, and provenance (`QUALIFIED` / `PROVISIONAL` / `REJECTED`). |
| **9** | **Quality Scoring & AST Mutation Testing** | **VERIFIED** | `src/codeforge/quality/` | 0–100 multidimensional quality scoring, AST mutation testing (kill ratio), duplicate detection, and dataset diversity metrics (HHI & Shannon entropy). |
| **10** | **Signed Datasets & Interchange Exports** | **VERIFIED** | `src/codeforge/dataset/` | Assembles versioned datasets with canonical `manifest.json` + `manifest.sha256` and exports `canonical-jsonl` and `swebench-inspired` formats. |
| **11** | **Zero-Leakage Agent Evaluation** | **VERIFIED** | `src/codeforge/evaluation/` | `TaskPresenter` strips patches and hidden tests; computes `Pass@1`, unbiased `Pass@k`, and seals bundles (`evaluation.sha256`). |
| **12** | **Interactive Web UI & Reports Hub** | **VERIFIED** | `src/codeforge/ui/` | Guided 4-Step Studio (`codeforge ui --open`), Light/Dark theme, live Challenge 01 Readiness table, unified **Reports Hub** (`Print / Save PDF`, `.md` export), and integrated workspace-safe terminal. |

---

## 2. Security & Integrity Controls

- [x] **No Reference or Test Leakage**: Agents receive sanitized packages excluding reference patches and hidden tests.
- [x] **Secret Safety**: Prompt context builders redact credentials/tokens; UI API keys are passed in memory only (`extra_env`) and never logged or written to disk.
- [x] **Path Traversal & Symlink Checks**: Workspaces, diffs, test staging, and UI endpoints validate safe relative paths and reject `..` escapes.
- [x] **Cryptographic Tamper-Evidence**: Dataset manifests (`manifest.sha256`) and evaluation bundles (`evaluation.sha256`) are verifiable on demand.
- [x] **Zero Docker / Microservice Bloat**: Self-contained Python + Git CLI & FastAPI studio with isolated Git worktrees.

---

## 3. Quick Verification Commands

```bash
# Run full automated unit & integration test suite
.venv/bin/pytest -q

# Run complete 5-second end-to-end pipeline demo
python examples/phase-7-demo/run_demo.py

# Launch Web UI & Reports Hub (with Cohere Command A)
export COHERE_API_KEY="your-cohere-key"
.venv/bin/codeforge ui --open
```
