# CodeForge — Security Architecture & Threat Model
**Innodata Frontier AI Hackathon 2026 — Challenge 01: Coding Task Factory**  
**Subsystems:** Phases 1–7  

---

## 1. Security Philosophy & Defense-in-Depth

Executing arbitrary code, third-party repositories, AI-generated patches, and autonomous coding agents presents critical security risks. CodeForge is architected around the principle of **defense-in-depth**, operating under the assumption that repository contents, candidate patches, and external agent scripts are potentially hostile.

```
+-------------------------------------------------------------------------------+
|  LAYER 5: Task Presentation Boundary (Zero-Leakage Sanitization)              |
|  - Strictly withholds reference patches, hidden tests, and API tokens.        |
+-------------------------------------------------------------------------------+
|  LAYER 4: Agent Subprocess Isolation                                          |
|  - No shell=True, argument arrays, timeout bounding, env-var scrubbing.       |
+-------------------------------------------------------------------------------+
|  LAYER 3: Workspace & Filesystem Boundary                                     |
|  - Disposable Git worktrees, recursive symlink audits, path traversal reject. |
+-------------------------------------------------------------------------------+
|  LAYER 2: Container Sandbox Isolation (OCI / Docker)                          |
|  - Network disabled (--network none), read-only root, tmpfs mounts.           |
|  - All Linux capabilities dropped (--cap-drop ALL), non-root execution.       |
|  - Strict resource ceilings (1 GB RAM, 1.0 CPU, 128 PIDs, 1 MB output).       |
+-------------------------------------------------------------------------------+
|  LAYER 1: Fail-Closed Enforcement                                             |
|  - Hard failure if Docker daemon is unreachable. Zero silent fallback to host.|
+-------------------------------------------------------------------------------+
```

---

## 2. Threat Analysis & Mitigations

| Threat Scenario | Risk Level | CodeForge Enforcement & Mitigation |
| :--- | :---: | :--- |
| **Reference Patch & Hidden Test Leakage** | Critical | `TaskPresenter` constructs sanitized candidate packages containing only public specifications and criteria. Reference patches, hidden feature tests, and qualification reports are stored exclusively in trusted evaluator memory/directories. |
| **Arbitrary Code Execution on Host** | Critical | Candidate test execution runs inside unprivileged Docker containers. The host root filesystem is never mounted. If Docker is offline and `--allow-local-exec` is not provided, evaluation **fails closed**. |
| **Network Data Exfiltration / Reverse Shells** | Critical | Candidate containers run with `--network none`. Outbound sockets, DNS requests, and network access are physically impossible inside the container. |
| **Host Credential & Secret Theft** | High | `EvaluationPolicy.sanitize_environment()` and `ContextBuilder` scrub all environment variables and code snippets matching AWS, GitHub, OpenAI, Anthropic, or API tokens before child process execution or prompt assembly. |
| **Path Traversal via Malicious Diff** | High | `PatchCollector` rejects unified diffs containing relative traversal (`..`), absolute paths (`/`), `.git/` administrative paths, or modifications to evaluator files (`validation.json`, `task.json`). |
| **Symlink Breakout Attacks** | High | `CandidateWorkspaceManager._audit_symlinks()` recursively traverses the workspace before and after patch application, verifying that every symlink resolves strictly within the workspace directory. Escaping symlinks trigger immediate `WorkspaceIsolationError`. |
| **Subprocess Shell Injection** | High | `GenericCommandAgent` and execution backends **never use `shell=True`**. All commands are invoked using explicit argument arrays (`list[str]`), precluding command substitution or shell metacharacter injection. |
| **Fork Bombs & Resource Exhaustion** | Medium | Containers are bounded by `--pids-limit 128`, `--memory 1g`, `--cpus 1.0`, and execution timeouts (default 300s, max 1800s). Runaway threads cannot exhaust host memory or process tables. |
| **Terminal Escape Injection** | Medium | Process output streams are capped at 1 MB per stream and stripped of screen-clearing or cursor-manipulating ANSI control sequences. |

---

## 3. The Task Presentation Trust Boundary

Benchmark evaluation integrity depends entirely on ensuring that candidate coding agents cannot access the solution or hidden evaluation tests.

### What the Agent Receives (Public Candidate Package):
- Unique task ID.
- Problem statement and background context.
- Explicit functional requirements.
- Testable acceptance criteria.
- Technical constraints and out-of-scope boundaries.
- Repository base snapshot (checked out at base commit SHA).
- Public repository metadata.

### What the Agent NEVER Receives:
- Reference implementation patch (`reference.patch`).
- Hidden feature tests (`tests/test_*_feature.py`).
- Hidden regression tests (`tests/test_*_regression.py`).
- Qualification gate evidence or validation reports (`validation.json`).
- AST mutation kill reports (which would reveal specific test weaknesses).
- Internal answer keys or evaluator configurations.
- Host credentials or CodeForge API keys.

---

## 4. Documented Limitations of Container Isolation

> [!WARNING]
> While Docker containers provide strong operational isolation, **containers share the host operating system kernel and do not represent a mathematical guarantee of invulnerability**.

1. **Kernel Sharing**: A Linux kernel privilege escalation or container escape zero-day vulnerability could theoretically allow a compromised container to breach the host. For multi-tenant hostile evaluation, CodeForge recommends pairing this architecture with virtualization-based microVMs (e.g. AWS Firecracker or gVisor).
2. **Local Execution Mode Warning**: When `--allow-local-exec` is specified, commands execute directly on the host machine. While environment variables are scrubbed, **Git worktrees are not security sandboxes**. Local execution results are permanently labeled as `UNSAFE_LOCAL` and must never be represented as secure benchmark evaluation evidence.
3. **External LLM Prompt Non-Determinism**: External commercial LLM providers cannot guarantee bit-for-bit reproducible completions across repeated runs due to floating-point nondeterminism, mixture-of-experts routing, and model version deprecations.
