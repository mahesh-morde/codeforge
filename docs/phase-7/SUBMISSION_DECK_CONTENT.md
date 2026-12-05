# CodeForge — Innodata AI Hackathon 2026 Submission Deck Content
*Ready-to-paste copy tailored to every slide of the official Innodata AI Hackathon Submission Deck Template.*

---

## Slide 1 — Title & Team Overview
- **Team Name:** Mahesh Shashikant Morde *(update with your registered team name if different)*
- **Problem Statement:** **Track 1 (Challenge 01) — Coding Task Factory:** Build an automated task factory pipeline that reads a designated Git repository at a verified commit and continuously produces realistic, varied, Harbor v0.25.x containerized feature-development tasks complete with specifications, reference implementations, and independent tests.
- **Team Leader Name:** Mahesh Shashikant Morde
- **Repository:** https://github.com/mahesh-morde/codeforge

---

## Slide 2 — Brief About the Idea
**CodeForge** is an automated Repository-to-Benchmark Task Factory & Evaluation Studio engineered for **Harbor v0.25.x**. Rather than hand-crafting brittle tasks, CodeForge ingests a clean baseline commit of `pallets/click` (or `colinhacks/zod` / `open-source-parsers/jsoncpp`), statically analyzes AST modules and complexity hotspots, synthesizes **5 substantively distinct feature-development specifications**, generates unified `reference.patch` solutions alongside independent feature & regression test suites, proves every task via differential validation + AST mutation testing, and exports directly into Harbor v0.25.x containerized packages (`instruction.md`, `task.toml`, `environment/Dockerfile`, `solution/solve.sh`, `tests/test.sh`, `fail_to_pass.json`, `pass_to_pass.json`).

---

## Slide 3 — Differentiation & USP
- **How CodeForge differs from existing benchmark scripts:**
  1. **Zero-Leakage Test Synthesis:** Feature test generation prompts strictly exclude the `reference.patch`, generating tests solely from `TaskSpec` and acceptance criteria.
  2. **Structural Multi-Module Variation Engine:** `select_diverse_candidates` selects across distinct modules (`types.py`, `formatting.py`, `exceptions.py`, `utils.py`, `testing.py`) and categories so tasks differ in actual runtime behavior and rules—never simple rewording.
  3. **Automated Quality & Mutation Proof:** Every task passes two-phase differential validation (Phase A feature FAIL → Phase B feature + regression PASS), **AST Mutation Testing** (proving generated tests kill deliberately injected code mutants), **Q1–Q9 Qualification Gates**, and **SHA-256 dataset seals**.
  4. **Native Harbor v0.25.x Export & Linting:** Emits lint-clean Harbor v1.4 `task.toml` packages with pinned 40-char `base_commit`, separate verifier artifact transfer (`artifacts = ["/app"]`), and fractional/binary SWE-bench reward grading (`pass_to_pass.json` + `fail_to_pass.json`).

---

## Slide 4 — List of Features
- Multi-language repository ingestion & AST opportunity discovery (`pallets/click`, `colinhacks/zod`, `open-source-parsers/jsoncpp`)
- Automated 5-Task Feature Factory (`codeforge factory`) enforcing clean commits and banning bug-fix tasks
- LLM Synthesis supporting Cohere Command A (`command-a-03-2025`), OpenAI-compatible APIs, and deterministic offline `mock` mode with credential redaction
- Unified diff auto-normalization & Python AST syntax retry for generated tests
- Isolated Git worktree two-phase differential validation (`validate`)
- 6-Dimension Quality Scoring (0–100), AST Mutation Testing, Duplicate Similarity Detection, and Diversity Analytics (HHI & normalized Shannon entropy)
- One-click **Harbor v0.25.x Container Exporter** (`codeforge harbor-export` & `codeforge dataset export --format harbor`)
- Interactive Light/Dark **Web UI Studio + Reports Hub + Integrated Terminal** (`codeforge ui`) with per-repo isolation

---

## Slide 5 — Process Flow Diagram
```mermaid
flowchart LR
    A["1. Clean Repo @ base_commit (pallets/click)"] --> B["2. AST Analysis & Diverse Feature Selection"]
    B --> C["3. Synthesize TaskSpec -> Unified Patch -> Independent Tests"]
    C --> D["4. Git Worktree Differential Validation (FAIL -> PASS)"]
    D --> E["5. AST Mutation Testing + Quality Score + Q1-Q9 Gates"]
    E --> F["6. Export Harbor v0.25.x Package (Dockerfile, solve.sh, test.sh)"]
    F --> G["7. Harbor Matrix Verification: nop (0.0) vs oracle (1.0)"]
```

---

## Slide 6 — Architecture Diagram & Interface
- **CLI Layer (`codeforge`):** `clone`, `analyze`, `generate`, `factory`, `validate`, `quality assess|mutate`, `qualify`, `dataset build|verify|diversity|export --format harbor`, `harbor-export`, `evaluate run|verify`, `ui`.
- **Web UI Studio (`codeforge ui`):** FastAPI + Single-page studio with Mission Control, 4-Step Factory Flow, **Reports Hub** (live Challenge 01 scorecard & `.md`/PDF export), global repository filter, and safe Delete/Reset controls.

---

## Slide 7 — Technologies Used, Execution Stack & Validation Evidence
- **Core Stack:** Python 3.11+, Git worktrees, Typer, Pydantic, FastAPI/Uvicorn, `harbor==0.25.0`, Docker (`python:3.12-slim`), pytest + `pytest-json-ctrf`.
- **LLM Models / Tools Declared:** Cohere `command-a-03-2025` (`COHERE_API_KEY`), OpenAI-compatible HTTP endpoints, offline deterministic `mock` provider.
- **Verified Evidence (`pallets/click` @ `08b803cf32ceb2ae6a772c62d5da42757a897d44`):**
  - 5/5 distinct feature tasks **QUALIFIED (Q1–Q9)** with **91–96/100** quality scores, **100% AST mutation kill ratio** across generated mutants, **SHA-256 dataset integrity verified**, and **`harbor lint` passing cleanly** on all 5 exported Harbor directories.
  - Full CodeForge unit & integration test suite passing (`pytest`).
