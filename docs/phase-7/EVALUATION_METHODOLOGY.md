# CodeForge — Phase 7: Evaluation Methodology & Statistical Framework

## 1. Evaluation Philosophy & Trust Boundary

CodeForge provides an end-to-end framework for evaluating coding agents against repository-grounded benchmark tasks. To provide reliable, scientifically sound, and tamper-resistant benchmarking, the CodeForge evaluation engine enforces strict operational invariants:

1. **Zero Information Leakage**: The candidate agent must operate solely with public task artifacts (problem statement, public metadata, base repository revision, public hint/docstring files). At no point does the agent gain access to the reference patch, hidden acceptance/feature tests, qualification audit logs, or platform secrets.
2. **Hermetic and Disposable Workspaces**: Every evaluation attempt executes in an isolated environment branched from the exact base commit SHA of the repository. No state or side-effects persist between attempts or taint the host repository.
3. **Differential Execution Integrity**: Evaluating an agent's solution requires executing hidden acceptance tests *only after* applying the candidate patch in a clean baseline environment, validating that pre-existing functionality is preserved (regression tests) and specified requirements are satisfied (feature tests).
4. **Transparent Execution Provenance**: Every evaluation artifact is sealed with cryptographic SHA-256 digests and explicit backend labels (`DOCKER` vs. `UNSAFE_LOCAL`). Local host execution is never falsely reported as container-isolated.

---

## 2. Task Presentation Protocol

### 2.1 Public vs. Hidden Artifact Separation

When evaluating a benchmark task $T$, the `TaskPresenter` segregates the benchmark package into two disjoint views:

```mermaid
flowchart TD
    TaskPkg["Benchmark Task Package (task.json, patch.diff, tests)"] --> TP["TaskPresenter"]
    TP --> Public["Public Candidate Task Package\n(CandidateTaskPackage)"]
    TP --> Private["Private Evaluation Secrets\n(HiddenEvaluationArtifacts)"]
    
    Public --> Agent["Candidate Coding Agent\n(MockAgent / CommandAgent)"]
    Private --> Runner["Evaluation Runner\n(Test Harness / Verifier)"]
    
    subgraph Public View
        Public --> P1["Task ID & Title"]
        Public --> P2["Sanitized Description / Prompt"]
        Public --> P3["Base Git Commit SHA"]
        Public --> P4["Allowed Modifiable Files"]
        Public --> P5["Non-leaking Metadata"]
    end
    
    subgraph Private View
        Private --> S1["Reference Patch (solution.diff)"]
        Private --> S2["Hidden Feature Tests (test_feature.py)"]
        Private --> S3["Regression Tests (test_regression.py)"]
        Private --> S4["Validation Manifest (validation.json)"]
        Private --> S5["Qualification Report (qualification.json)"]
    end
```

### 2.2 Leakage Verification Invariants

Prior to dispatching any task to an agent adapter, the system verifies:
- `CandidateTaskPackage.reference_patch` is completely omitted.
- Hidden test file contents and filenames are stripped from the prompt context.
- System environment variables matching secret regex patterns (`.*TOKEN.*`, `.*KEY.*`, `.*SECRET.*`, `.*AUTH.*`, `.*PASSWORD.*`) are pruned.
- Allowed file paths are restricted to the task's affected files.

---

## 3. Workspace Lifecycle & Isolation Architecture

Every evaluation attempt runs in a dedicated workspace managed by `CandidateWorkspaceManager`:

1. **Provisioning**: A fresh Git worktree is spawned from the task's `base_commit_sha` using `GitWorktreeManager`.
2. **Symlink Containment Audit**: The workspace is scanned recursively before any tool or agent execution. Any symbolic link pointing outside the workspace boundary raises a `WorkspaceIsolationError` and aborts the run.
3. **Patch Application**:
   - The agent's proposed patch is parsed and sanitized by `PatchCollector`.
   - The patch is verified to contain no directory traversals (`..`), no modifications to `.git/` or internal CodeForge control files, and to stay within size boundaries ($\le 1\text{ MB}$).
   - The patch is applied via `git apply --check` followed by `git apply` with automatic `-p1` / `-p0` strip fallbacks.
4. **Hidden Test Staging**: Hidden acceptance tests from `HiddenEvaluationArtifacts` are staged into temporary isolated test locations inside the worktree immediately prior to test runner invocation.
5. **Teardown**: On completion (or upon encountering timeouts or fatal errors), worktrees are forcibly pruned and unlinked, preventing disk exhaustion.

---

## 4. Result Classification & Error Taxonomy

Each evaluation attempt terminates in one of seven deterministic terminal statuses:

| Status | Code | Description |
| :--- | :--- | :--- |
| **PASSED** | `PASSED` | Candidate patch applied cleanly; all hidden feature tests and regression tests passed within time and resource budgets. |
| **FAILED_TESTS** | `FAILED_TESTS` | Candidate patch applied cleanly, but one or more feature tests failed, or regression tests failed (breaking pre-existing behavior). |
| **INVALID_PATCH** | `INVALID_PATCH` | Agent returned a malformed patch, failed unified diff syntax checks, attempted directory traversal, touched forbidden files, or `git apply` rejected the diff. |
| **AGENT_ERROR** | `AGENT_ERROR` | Agent process exited with a non-zero exit code or threw an unhandled exception before emitting a valid patch. |
| **AGENT_TIMEOUT** | `AGENT_TIMEOUT` | Agent exceeded the invocation timeout limit ($T_{\text{agent}}$). Process tree was forcibly terminated. |
| **SANDBOX_ERROR** | `SANDBOX_ERROR` | Docker container failure, permission error, container crash, or internal test execution infrastructure crash. |
| **TASK_INVALID** | `TASK_INVALID` | Task package was ineligible, corrupted, or failed baseline pre-patch integrity checks. |

---

## 5. Statistical Framework & Metrics Engine

### 5.1 Pass@1 Metric

For a dataset of $N$ benchmark tasks evaluated with a single attempt ($n=1$):

$$\text{Pass@1} = \frac{1}{N} \sum_{i=1}^{N} \mathbb{I}(\text{status}_i = \text{PASSED})$$

Where $\mathbb{I}(\cdot)$ is the indicator function.

### 5.2 Unbiased Pass@k Estimator

When evaluating agents with $n$ generated samples per task (where $n \ge k$), computing the naive sample fraction underestimates variance and can yield biased estimates when samples are correlated. Following Chen et al. (HumanEval, 2021), CodeForge implements the unbiased estimator for $\text{Pass@}k$:

$$\text{Pass@}k = \mathbb{E}_{\text{tasks}} \left[ 1 - \frac{\binom{n - c}{k}}{\binom{n}{k}} \right]$$

Where:
- $n$ is the total number of attempts generated per task ($n \ge k$).
- $c$ is the number of attempts that passed all verification tests ($0 \le c \le n$).
- $k$ is the evaluation budget parameter (typically $k \in \{1, 5, 10\}$).

#### Mathematical Derivation & Proof of Unbiasedness

Consider drawing a random subset of size $k$ without replacement from the $n$ candidate attempts for a given task. The probability that all $k$ drawn attempts are failures (i.e., chosen entirely from the $n - c$ failing attempts) is given by the hypergeometric distribution:

$$P(\text{all } k \text{ samples fail}) = \frac{\binom{n - c}{k}}{\binom{n}{k}}$$

Therefore, the probability that *at least one* of the $k$ chosen attempts succeeds is:

$$1 - P(\text{all } k \text{ samples fail}) = 1 - \frac{\binom{n - c}{k}}{\binom{n}{k}}$$

#### Edge Cases & Stability
In code implementation (`src/codeforge/evaluation/metrics.py`), numerical edge conditions are handled strictly:
1. **$c = 0$ (Zero successes)**: $\binom{n - 0}{k} = \binom{n}{k} \implies 1 - 1 = 0.0$.
2. **$n - c < k$ (More successes than non-drawn slots)**: It is impossible to draw $k$ failures, so $\binom{n - c}{k} = 0 \implies 1 - 0 = 1.0$.
3. **$k = 1$**: Reduces identically to the empirical success proportion:
   $$1 - \frac{\binom{n-c}{1}}{\binom{n}{1}} = 1 - \frac{n-c}{n} = \frac{c}{n}$$
4. **$k > n$**: Undefined; returns $0.0$ or raises an error.

### 5.3 Auxiliary Metric Formulations

1. **Task Success Rate**:
   $$\text{SuccessRate} = \frac{|\{T \in \text{Tasks} \mid \exists a \in \text{Attempts}(T) : \text{status}(a) = \text{PASSED}\}|}{|\text{Tasks}|}$$

2. **Agent Error Rate**:
   $$\text{ErrorRate} = \frac{\sum \mathbb{I}(\text{status} = \text{AGENT\_ERROR})}{\sum n}$$

3. **Timeout Rate**:
   $$\text{TimeoutRate} = \frac{\sum \mathbb{I}(\text{status} = \text{AGENT\_TIMEOUT})}{\sum n}$$

4. **Invalid Patch Rate**:
   $$\text{InvalidPatchRate} = \frac{\sum \mathbb{I}(\text{status} = \text{INVALID\_PATCH})}{\sum n}$$

5. **Duration Decomposition**:
   $$\bar{D}_{\text{total}} = \bar{D}_{\text{agent\_generation}} + \bar{D}_{\text{patch\_apply}} + \bar{D}_{\text{sandbox\_execution}} + \bar{D}_{\text{cleanup}}$$

---

## 6. Reproducibility & Cryptographic Integrity

### 6.1 Evaluation Artifact Structure
Every evaluation run creates a deterministic filesystem bundle under `evaluations/<run_id>/`:

```
evaluations/<run_id>/
├── evaluation.json          # Complete Pydantic EvaluationManifest (JSON)
├── evaluation.sha256        # SHA-256 seal of evaluation.json
├── summary.json             # High-level evaluation metrics and breakdown
├── attempts/                # Raw attempt execution logs and test outputs
│   ├── attempt_001.log
│   └── attempt_002.log
└── patches/                 # Exact candidate patches produced by agent
    ├── attempt_001.diff
    └── attempt_002.diff
```

### 6.2 Anti-Tamper Verification Protocol

The `EvaluationVerifier` validates runs by computing:
1. $H_{\text{computed}} = \text{SHA256}(\text{evaluation.json})$
2. Reads $H_{\text{recorded}}$ from `evaluation.sha256`.
3. Verifies that $H_{\text{computed}} \equiv H_{\text{recorded}}$.
4. For every attempt $a$, verifies that:
   $$\text{SHA256}(\text{patches}/a.\text{diff}) \equiv a.\text{patch\_sha256}$$
5. Verifies schema compliance and timestamp chronological order.

Any mismatch or file corruption immediately flags the run as **TAMPERED** and refuses ingestion into benchmark leaderboards.
