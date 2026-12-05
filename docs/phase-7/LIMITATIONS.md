# CodeForge — Phase 7: Limitations, Security Caveats & Operational Scope

## 1. Executive Summary

CodeForge establishes a robust, reproducible, and leak-free foundation for generating coding benchmarks and evaluating autonomous coding agents. However, engineering high-assurance benchmarking environments requires explicit acknowledgment of architectural trade-offs, isolation boundaries, and technical constraints.

This document details the operational scope, known constraints, security boundaries, and technical limitations of the CodeForge Phase 7 platform.

---

## 2. Sandbox & Execution Isolation Boundaries

### 2.1 Docker Container Security Limits
While CodeForge employs Docker containers with non-root user execution, memory bounds (`--memory=2g`), CPU limits (`--cpus=2.0`), disabled networking (`--network=none`), and read-only host mounts where possible:
- **Shared Kernel Architecture**: Docker containers share the host Linux (or macOS hypervisor) kernel. Containers do not provide hardware-isolated virtualization (unlike microVMs such as Firecracker or AWS Nitro Enclaves). A zero-day Linux kernel vulnerability could theoretically enable container escape.
- **Rootless vs. Root Daemon**: On typical developer machines, the Docker daemon runs as root unless Rootless Docker is specifically configured. An uncontained container breakout could grant root privileges on the host system.
- **In-Memory Attack Vectors**: Malicious candidate code can allocate CPU cycles up to the configured limit or attempt side-channel attacks (e.g., Spectre/Meltdown variants) across sibling cores.

### 2.2 Host Execution (`--allow-local-exec`) Caveats
- CodeForge provides a `--allow-local-exec` flag for offline testing, local unit testing, or systems lacking Docker daemon access.
- **No Hermetic Isolation**: When `--allow-local-exec` is active, candidate agent code, test runners, and patches execute directly on the developer's workstation within the host Python environment.
- **Audit Requirement**: CodeForge marks all evaluations executed via local host as `UNSAFE_LOCAL` or `PROVISIONAL`. These runs are explicitly disqualified from official benchmark dataset certification (Gate Q7).

---

## 3. Git Worktree Isolation Boundaries

### 3.1 Filesystem Scope
- `GitWorktreeManager` isolates working trees by pointing to a clean revision (`base_commit_sha`).
- **Shared `.git` Directory**: All Git worktrees share the primary repository's underlying `.git/objects` and reference metadata database.
- **Protection Measures**: CodeForge validates candidate patches to forbid paths containing `.git/`. However, if candidate code or sub-processes execute arbitrary raw shell commands directly in the worktree, they could attempt to read or modify `.git/` administrative files if write permissions allow.
- **Path Length and Inode Limits**: Creating many concurrent worktrees on systems with tight inode limits or deep file paths can cause filesystem exhaustion. Worktrees must be routinely pruned via `codeforge worktree cleanup`.

### 3.2 Symlink Vulnerabilities
- CodeForge conducts recursive symlink verification before patch execution (`CandidateWorkspaceManager.ensure_clean_workspace`).
- Any symlink resolving to a target outside the workspace boundary triggers an immediate isolation failure (`WorkspaceIsolationError`).
- However, highly dynamic scripts that create out-of-boundary symlinks *at runtime* during test execution could bypass pre-run static checks if running outside container containment.

---

## 4. Multi-Language & Framework Coverage Scope

### 4.1 Tier-1 Language Support: Python
- **Full Capabilities**: Complete AST analysis, dependency resolution (`pyproject.toml`, `setup.cfg`, `requirements.txt`), test execution (`pytest`), mutation testing (`mutmut`), and automated fixture generation.
- **Qualification & Verification**: Fully automated and qualified against Qualification Gates Q1–Q9.

### 4.2 Tier-2 Language Support: JavaScript / TypeScript
- **Current Support**: Syntax tree heuristics, dependency manifest parsing (`package.json`), framework identification (Jest, Mocha, Vitest, React, Next.js).
- **Execution Caveat**: Full containerized execution requires Node.js/npm/pnpm container images. Test generation in Phase 3 is currently optimized for Python unit and integration suites.

### 4.3 Other Languages (Go, Rust, Java, C++)
- Supported only for repository language distribution detection and metadata ingestion. Full benchmark task generation and mutation analysis for compiled languages are planned for future major releases.

---

## 5. Non-Determinism in External Agent Evaluation

### 5.1 LLM Generation Stochasticity
- When evaluating external coding agents (via `GenericCommandAgent` or API-driven agents), stochastic model parameters (`temperature > 0`) produce variable responses across identical runs.
- CodeForge mitigates variance by:
  - Recording the exact patch SHA-256 for every attempt.
  - Supporting multi-attempt evaluation ($n \ge 5$) with the unbiased Pass@k estimator.
  - Logging standard output, standard error, duration, and exit codes for every invocation.

### 5.2 External Network Dependencies
- Benchmark tasks that inadvertently depend on remote network services, third-party APIs, or live CDNs will fail when executed inside the secure sandbox (`--network=none`).
- Tasks must be hermetic and self-contained; external HTTP calls in test fixtures must use mocks (e.g., `pytest-mock`, `responses`, `httpx-mock`).

---

## 6. Performance & Scale Limits

### 6.1 Throughput Constraints
- Sequential evaluation of 100 benchmark tasks with $n=5$ attempts per task yields 500 execution cycles.
- At an average container startup and test execution latency of 4 seconds per attempt, sequential evaluation requires ~33 minutes.
- Concurrent execution requires multi-worker worktrees and Docker daemon concurrency, bounded by host CPU cores and memory limits.

### 6.2 Patch Size & Output Ceilings
- To prevent denial-of-service via memory exhaustion:
  - Maximum patch size: 1 MB (`MAX_PATCH_SIZE_BYTES = 1,048,576`).
  - Maximum output log capture: 1 MB (`MAX_LOG_SIZE_BYTES = 1,048,576`).
  - Tasks exceeding these bounds are marked `INVALID_PATCH` or `AGENT_ERROR`.
