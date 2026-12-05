# CodeForge — End-to-End System Architecture
**Innodata Frontier AI Hackathon 2026 — Challenge 01: Coding Task Factory**  
**Subsystems:** Phases 1–7  

---

## 1. System Mission & Architectural Vision

CodeForge is an autonomous, reproducible repository-to-benchmark generation and evaluation factory. Rather than relying on static, hand-curated coding problems (which suffer from dataset contamination, manual authoring costs, and rapid obsolescence), CodeForge derives realistic benchmark tasks directly from real codebases:
1. Ingests and analyzes real local Git repositories.
2. Identifies structural opportunities (untested modules, error-handling gaps, boundary conditions, extension points, TODO markers).
3. Synthesizes formal task specifications, reference patches, and independent feature/regression test suites.
4. Enforces two-phase differential validation (proving task non-triviality and solution correctness).
5. Qualifies tasks through 9 deterministic qualification gates (Q1–Q9).
6. Assesses task quality across 6 dimensions, executes AST mutation testing, detects duplicates, and analyzes dataset diversity.
7. Assembles standalone, cryptographically sealed evaluation datasets.
8. Evaluates external autonomous coding agents under strict security isolation with public package sanitization.
9. Computes transparent benchmark metrics (Pass@1, Pass@k, error rates, duration breakdowns).
10. Validates evaluation reproducibility through cryptographic anti-tampering audits.

---

## 2. Complete End-to-End Pipeline

```mermaid
flowchart TD
    Repo[1. Local Target Git Repository] --> Phase2[2. Repository Intelligence & AST Analysis]
    
    subgraph RepoIntel [Phase 2: Repository Intelligence]
        Phase2 --> DepScan[Dependency & Framework Detector]
        Phase2 --> ASTScan[Multi-Language AST Structural Parser]
        Phase2 --> OppFinder[Deterministic Opportunity Discovery Engine]
        OppFinder --> OppsJSON[opportunities.json: Ranked Candidates]
    end

    OppsJSON --> GenPipeline[3. Generation Pipeline]

    subgraph GenEngine [Phase 3: Generation Engine]
        GenPipeline --> ContextBuild[Context Builder: Relevance Ranking & Secret Scrubbing]
        ContextBuild --> TaskSynth[Task Synthesizer: Pydantic Contract & Criteria]
        TaskSynth --> PatchGen[Patch Generator: Unified Git Diff]
        PatchGen --> TestGen[Independent Test Generator: Feature & Regression]
        TestGen --> PkgBundle[Generated Benchmark Package]
    end

    PkgBundle --> DiffValEngine[4. Differential Validation Engine]

    subgraph DiffValidation [Phase 1 & Phase 4: Differential Sandbox Validation]
        DiffValEngine --> PrePatch[Pre-Patch Worktree Gate: Baseline PASS, Feature FAIL]
        PrePatch --> PostPatch[Post-Patch Worktree Gate: Patch APPLIED, Baseline PASS, Feature PASS, Regression PASS]
        PostPatch --> ValReport[validation.json: Execution Evidence]
    end

    ValReport --> QualEngine[5. Benchmark Qualification Engine]

    subgraph QualificationPhase [Phase 5: Qualification & Dataset Assembly]
        QualEngine --> Gates[Gates Q1-Q9: Structural, Syntax, Differential & Sandbox Provenance]
        Gates --> QualStatus{Qualification Status}
        QualStatus -- "Live Docker Pass" --> StatusQual[QUALIFIED]
        QualStatus -- "Local Opt-in Pass" --> StatusProv[PROVISIONAL]
        QualStatus -- "Failed Gate" --> StatusRej[REJECTED]
        
        StatusQual & StatusProv --> DatasetBuilder[Dataset Builder]
        DatasetBuilder --> DatasetBundle[Versioned Dataset Bundle: manifest.json + sha256]
        DatasetBundle --> DatasetVerifier[Cryptographic Dataset Verifier]
    end

    DatasetBundle --> QualityEngine[6. Benchmark Quality Assurance Layer]

    subgraph QualityLayer [Phase 6: Quality, Mutation & Diversity]
        QualityEngine --> Scoring6D[Task Quality Scoring: 6 Dimensions / 100 Points]
        QualityEngine --> ASTMutation[AST Mutation Testing: Comparison, Boundary, Boolean, Constant, Return]
        QualityEngine --> DupDetector[Duplicate Detection: Jaccard Shingling + Diff Distance]
        QualityEngine --> DiversityAnalyzer[Diversity Analyzer: HHI & Shannon Entropy]
        QualityEngine --> QualityReport[Dataset Quality Report & Selection Recommendations]
    end

    DatasetBundle & QualityReport --> EvalEngine[7. Coding Agent Evaluation Subsystem]

    subgraph EvaluationSubsystem [Phase 7: Coding Agent Evaluation Engine]
        EvalEngine --> TaskPresenter[Task Presenter: Public Package Sanitization]
        TaskPresenter --> PublicPkg["Public Candidate Package (NO Reference Patch, NO Hidden Tests)"]
        PublicPkg --> AgentRunner[Agent Adapter: MockAgent / GenericCommandAgent]
        AgentRunner --> CandidatePatch[Candidate Solution Patch]
        CandidatePatch --> PatchCollector[Patch Collector: Syntax, Traversal & Scope Validation]
        PatchCollector --> ValWorkspace[Isolated Execution Workspace: Container Sandbox / Opt-in Host]
        ValWorkspace --> HiddenTests[Hidden Feature & Regression Test Execution]
        HiddenTests --> MetricsEngine[Metrics Engine: Pass@1, Pass@k, Duration Breakdowns]
        MetricsEngine --> ArtifactManager[Artifact Manager: evaluation.json + evaluation.sha256]
        ArtifactManager --> EvalVerifier[Evaluation Anti-Tampering Verifier]
    end
```

---

## 3. Subsystem Breakdown & Responsibilities

| Subsystem | Package Path | Primary Architectural Responsibility |
| :--- | :--- | :--- |
| **Validation Foundation** | `codeforge.worktree`, `codeforge.staging`, `codeforge.validation` | Disposable Git worktree creation, path traversal defense, pre/post differential execution matrix. |
| **Repository Intelligence** | `codeforge.analysis` | Multi-language AST parsing (Python, TS/JS, Java, Go, Rust), dependency manifest analysis, rule-based opportunity discovery. |
| **Generation Engine** | `codeforge.generation` | Pluggable LLM provider abstraction, context window budgeting, prompt injection neutralization, unified diff synthesis, independent test creation. |
| **Sandbox Execution** | `codeforge.sandbox` | Docker OCI container backend (`--network none`, `--cap-drop ALL`, read-only root, non-root user, resource ceilings, fail-closed semantics). |
| **Qualification & Dataset** | `codeforge.qualification`, `codeforge.dataset` | Deterministic gates Q1–Q9, provisional vs qualified status tracking, bit-for-bit reproducible dataset packaging, anti-tampering verification. |
| **Quality Assurance** | `codeforge.quality` | 6-dimension scoring, AST mutation testing engine, token-shingle Jaccard duplicate detection, HHI concentration, normalized Shannon entropy. |
| **Agent Evaluation** | `codeforge.evaluation` | Public task presentation (zero leakage of hidden artifacts), candidate patch collection and scope audit, sandboxed test execution, Pass@1 and Pass@k metrics, cryptographic evaluation manifests. |
