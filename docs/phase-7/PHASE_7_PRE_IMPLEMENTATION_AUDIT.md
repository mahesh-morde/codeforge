# CodeForge — Phase 7 Pre-Implementation Audit
**Subsystem:** Coding Agent Evaluation Engine, Benchmark Metrics & Reproducibility  
**Date:** 2026-11-29  
**Hackathon:** Innodata Frontier AI Hackathon 2026 — Challenge 01: Coding Task Factory  

---

## 1. Executive Summary & Objective

Phase 7 completes CodeForge's transformation from a repository intelligence and benchmark generation engine into a **complete, end-to-end repository-to-benchmark-to-agent-evaluation platform**.

In this phase, CodeForge evaluates external and mock coding agents against generated benchmarks under strict security boundaries:
1. Candidate agents receive only candidate-facing information (problem statements, acceptance criteria, constraints, base repository snapshots) without leaking reference patches or hidden verification tests.
2. Candidate patches are extracted, syntax-checked, scope-audited, and validated in isolated execution environments (using the Phase 4 Docker sandbox).
3. Evaluation metrics (Pass@1, Pass@k, task success rate, agent error rates, duration breakdowns) are calculated deterministically and transparently.
4. Evaluation runs produce cryptographic manifests and tamper-evident result directories.

---

## 2. Existing Functionality Reusable for Phase 7

| Existing Subsystem | Module | Reusable Capabilities |
| :--- | :--- | :--- |
| **Git Worktrees** | `codeforge.worktree` | `GitWorktreeManager` creates isolated, disposable worktrees from base Git repositories, ensuring candidate changes never touch the host repo. |
| **Container Sandbox** | `codeforge.sandbox.docker_backend` | `DockerExecutionBackend` provides unprivileged, network-isolated (`--network none`), capability-dropped (`--cap-drop ALL`), read-only root OCI execution for running test suites on candidate patches. |
| **Fail-Closed Policy** | `codeforge.sandbox.policy` | Enforces fail-closed execution when Docker is unreachable; rejects silent fallback to host execution. |
| **Local Backend** | `codeforge.execution` | `LocalExecutionBackend` provides opt-in (`--allow-local-exec`) local execution for test environments, explicitly labeled as `UNSAFE_LOCAL`. |
| **Dataset Contracts** | `codeforge.dataset.models` | `DatasetManifest`, `DatasetTaskRecord`, `DatasetMetadata` define the format of assembled benchmark datasets (`tasks/<task_id>/task.json`, `reference.patch`, `tests/`). |
| **Qualification & Quality** | `codeforge.qualification`, `codeforge.quality` | Task qualification status (`qualified`, `provisional`) and selection recommendations (`RECOMMENDED`, `DUPLICATE_CANDIDATE`, `LOW_QUALITY`) serve as task eligibility filters. |
| **Cryptographic Hashing** | `codeforge.dataset.hashing`, `codeforge.quality.reproducibility` | SHA256 utilities, canonical JSON serialization, and directory content hashing for audit verification. |

---

## 3. Existing Interfaces to Extend

1. **CLI Commands (`src/codeforge/cli.py`)**:
   - Register `agent_app` (`codeforge agent list`, `codeforge agent inspect <agent>`).
   - Register `evaluate_app` (`codeforge evaluate run`, `codeforge evaluate task`, `codeforge evaluate inspect`, `codeforge evaluate report`, `codeforge evaluate verify`, `codeforge evaluate compare`).
2. **Provider vs. Agent Abstraction**:
   - Phase 3 introduced `LLMProvider` for raw LLM text completion.
   - Phase 7 requires `AgentAdapter` / `CodingAgentProtocol` designed specifically for autonomous coding agents that interact with repositories, produce file modifications, and return candidate patches.
3. **Task Staging & Packaging**:
   - Extend staging concepts into `TaskPresenter`, which sanitizes task artifacts before exposing them to coding agents.

---

## 4. Potential Compatibility Issues & Mitigations

1. **Dual Package Formats**:
   - *Issue*: Standalone task packages generated in Phase 3 use `package.json` + `reference.patch` + `tests/`. Assembled datasets from Phase 5 use `tasks/<task_id>/task.json` + `reference.patch` + `tests/`.
   - *Mitigation*: `TaskPresenter` and `EvaluationRunner` will inspect and support both formats transparently.
2. **Multi-Language Runtime Commands**:
   - *Issue*: Benchmarks may target Python (`pytest`), JavaScript/TypeScript (`npm test`, `jest`), or other runtimes.
   - *Mitigation*: Test commands and runtime specifications are loaded directly from the task's manifest/specification, rather than hardcoding `pytest`.
3. **Patch Application Divergence**:
   - *Issue*: Agent-generated patches may have differing directory prefixes (`a/b` vs bare paths).
   - *Mitigation*: The patch application routine will validate unified diff headers and attempt robust application (`git apply -p1` with fallback to `git apply -p0`).

---

## 5. Security Risks & Defense-in-Depth Controls

| Security Threat | Severity | Enforcement Mechanism in Phase 7 |
| :--- | :---: | :--- |
| **Reference Patch / Hidden Test Leakage** | Critical | `TaskPresenter` constructs an isolated, sanitised prompt and workspace view. Reference patches, hidden feature tests, and qualification reports are strictly withheld in a separate evaluator directory. Dedicated leak-prevention unit tests enforce this. |
| **Arbitrary Host Execution by Candidate Code** | Critical | Candidate code is executed exclusively inside unprivileged Docker containers (`--network none`, `--cap-drop ALL`, non-root, read-only root). If Docker is unavailable and `--allow-local-exec` is not provided, evaluation fails closed. |
| **Host Compromise by External Agent Executable** | High | `GenericCommandAgent` never uses `shell=True`, uses explicit argument arrays, enforces strict execution timeouts, uses an allowlisted environment variable set, and logs no secret tokens. |
| **Path Traversal via Malicious Patch** | High | `PatchCollector` rejects patches attempting directory traversal (`../`), writing to `.git/`, or modifying evaluator files (`validation.json`, `task.json`). |
| **Falsified Success or Mock Masquerading** | High | Mock agents are strictly labeled (`is_mock=True`); mock evaluations or provisional local runs are visibly flagged and never reported as live Docker benchmark results. |

---

## 6. Missing Capabilities to Implement in Phase 7

1. `CodingAgentProtocol` & `AgentRegistry`: Common interface and registration for coding agents.
2. `MockAgent`: Deterministic adapter supporting offline simulation of correct, incorrect, timeout, error, and malformed patch scenarios.
3. `GenericCommandAgent`: Command-line agent adapter for external tools (e.g. Aider, Claude Code, custom CLI agents).
4. `TaskPresenter`: Prepares public candidate packages while strictly filtering out reference solutions and hidden tests.
5. `CandidateWorkspaceManager`: Prepares and tears down disposable git worktrees for each evaluation attempt.
6. `PatchCollector`: Extracts, parses, and validates candidate patches from workspaces.
7. `EvaluationRunner`: Coordinates task eligibility, agent invocation, patch verification, sandbox test execution, and result classification.
8. `MetricsEngine`: Deterministic calculation of Pass@1, Pass@k, success rates, error rates, and duration metrics.
9. `EvaluationReporter`: Renders machine-readable JSON and human-readable Markdown evaluation summaries.
10. `EvaluationVerifier`: Cryptographic audit verifying run hashes, manifest integrity, and anti-tampering.

---

## 7. Proposed Phase 7 Architecture (`src/codeforge/evaluation/`)

```
src/codeforge/evaluation/
├── __init__.py              # Public interface exports
├── models.py                # Typed Pydantic models for attempts, runs, metrics, configs
├── policy.py                # EvaluationPolicy defining timeouts, retry counts, budgets
├── exceptions.py            # Evaluation-specific error hierarchy
├── agent_protocol.py        # Abstract base class / protocol for coding agents
├── agent_registry.py        # Registry mapping agent identifiers to adapters
├── task_presenter.py        # Sanitizes and isolates candidate-visible information
├── workspace.py             # Disposable candidate workspace management
├── patch_collector.py       # Candidate patch extraction and safety validation
├── evaluation_runner.py     # Main evaluation execution engine
├── metrics.py               # Transparent metrics engine (Pass@1, Pass@k, rates)
├── reporting.py             # Human-readable & JSON report generation
├── reproducibility.py       # Evaluation manifest generation and hash verification
└── adapters/
    ├── __init__.py
    ├── mock_agent.py        # Deterministic offline mock agent
    └── command_agent.py     # External command-line agent adapter
```

---

## 8. Files Expected to be Added or Modified

### New Evaluation Modules
- `src/codeforge/evaluation/__init__.py`
- `src/codeforge/evaluation/models.py`
- `src/codeforge/evaluation/policy.py`
- `src/codeforge/evaluation/exceptions.py`
- `src/codeforge/evaluation/agent_protocol.py`
- `src/codeforge/evaluation/agent_registry.py`
- `src/codeforge/evaluation/task_presenter.py`
- `src/codeforge/evaluation/workspace.py`
- `src/codeforge/evaluation/patch_collector.py`
- `src/codeforge/evaluation/evaluation_runner.py`
- `src/codeforge/evaluation/metrics.py`
- `src/codeforge/evaluation/reporting.py`
- `src/codeforge/evaluation/reproducibility.py`
- `src/codeforge/evaluation/adapters/__init__.py`
- `src/codeforge/evaluation/adapters/mock_agent.py`
- `src/codeforge/evaluation/adapters/command_agent.py`

### Modified Modules
- `src/codeforge/cli.py` (add `agent` and `evaluate` command groups)

### New Test Suites
- `tests/test_evaluation_models_and_policy.py`
- `tests/test_agent_adapters.py`
- `tests/test_task_presentation_and_security.py`
- `tests/test_candidate_workspace.py`
- `tests/test_evaluation_runner.py`
- `tests/test_evaluation_metrics.py`
- `tests/test_evaluation_reproducibility_and_verification.py`
- `tests/test_evaluation_cli.py`

### Demo & Documentation
- `examples/phase-7-demo/README.md`
- `docs/phase-7/DEMO_SCRIPT.md`
- `docs/phase-7/EXPECTED_OUTPUTS.md`
- `docs/phase-7/ARCHITECTURE.md`
- `docs/phase-7/SECURITY.md`
- `docs/phase-7/EVALUATION_METHODOLOGY.md`
- `docs/phase-7/LIMITATIONS.md`
- `docs/phase-7/HACKATHON_SUBMISSION_CHECKLIST.md`
- `README.md` (updated with Phase 7 architecture, CLI, and roadmap)
