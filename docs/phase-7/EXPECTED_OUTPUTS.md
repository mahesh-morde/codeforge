# CodeForge — Expected Demo Outputs Reference
**Innodata Frontier AI Hackathon 2026 — Challenge 01: Coding Task Factory**  
**Subsystem:** Phase 7 Coding Agent Evaluation  

---

## 1. Repository Intelligence Output (`codeforge analyze`)

```text
╭───────────────────── CodeForge Repository Intelligence ──────────────────────╮
│ Repository: sample_repo                                                      │
│ Root: .../examples/phase-7-demo/sample_repo                                  │
│ Commit SHA: 0218f7c894479eb4eb95d1467ddf50c7cb7d2528 (Branch: master)        │
│ Files Analyzed: 3 (Discovered: 3, Skipped: 0)                                │
│ Canonical Manifest SHA256: b38d7086edcb7111...                               │
╰──────────────────────────────────────────────────────────────────────────────╯
          Language Distribution          
┏━━━━━━━━━━┳━━━━━━━┳━━━━━━━┳━━━━━━━━━━━━┓
┃ Language ┃ Files ┃ Lines ┃ Percentage ┃
┡━━━━━━━━━━╇━━━━━━━╇━━━━━━━╇━━━━━━━━━━━━┩
│ Python   │     2 │     9 │     100.0% │
└──────────┴───────┴───────┴────────────┘
                 Discovered Coding Task Opportunities (1 Total)                 
┏━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━┓
┃ ID                ┃ Category        ┃ Title              ┃ Potential ┃ Score ┃
┡━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━┩
│ OPP-UNTESTED-5a2… │ untested_module │ Untested module    │    MED    │    65 │
│                   │                 │ opportunity in     │           │       │
│                   │                 │ src/discount.py    │           │       │
└───────────────────┴─────────────────┴────────────────────┴───────────┴───────┘
```

---

## 2. Benchmark Task Generation Output (`codeforge generate`)

```text
╭────────────────── CodeForge Task Generation Summary ──────────────────╮
│ Task ID: task-opp-untested-5a2784                                    │
│ Repository: sample_repo @ 0218f7c8                                   │
│ Provider: mock | Model: mock-model                                   │
│ Canonical Package SHA256: e8d4f1073849...                            │
│ Output Package: .../demo_workspace/tasks                              │
╰───────────────────────────────────────────────────────────────────────╯
```

---

## 3. Two-Phase Differential Validation Output (`codeforge validate`)

```text
Validation Summary for task-opp-untested-5a2784:
- Pre-Patch Baseline Check: PASSED (Existing tests pass)
- Pre-Patch Feature Check:  FAILED (Proves task is non-trivial / unsolved)
- Reference Patch Applied:  CLEAN (git apply succeeded)
- Post-Patch Baseline Check: PASSED (Zero regressions introduced)
- Post-Patch Feature Check:  PASSED (Feature requirements satisfied)
- Post-Patch Regression Check: PASSED (Neighboring behaviors preserved)
Overall Differential Status: PASSED (PROVISIONAL via local opt-in)
```

---

## 4. Benchmark Qualification Gates Output (`codeforge qualify`)

```text
Qualification Audit: task-opp-untested-5a2784
┏━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┓
┃ Gate            ┃ Name           ┃ Result      ┃ Severity  ┃ Details         ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━┩
│ Q1_PACKAGE_INT… │ Package        │    PASS     │ mandatory │ Canonical       │
│                 │ Structure      │             │           │ package hash    │
│ Q2_TASK_SPEC_C… │ Task           │    PASS     │ mandatory │ Requirements    │
│                 │ Completeness   │             │           │ & criteria      │
│ Q3_PATCH_SYNTAX │ Reference      │    PASS     │ mandatory │ Unified diff    │
│                 │ Syntax         │             │           │ valid           │
│ Q4_INDEPENDENT… │ Independent    │    PASS     │ mandatory │ Feature test    │
│                 │ Tests          │             │           │ syntax valid    │
│ Q5_BASELINE_VA… │ Baseline       │    PASS     │ mandatory │ Pre-patch gate  │
│                 │ Evidence       │             │           │ verified        │
│ Q6_REFERENCE_V… │ Reference      │    PASS     │ mandatory │ Post-patch gate │
│                 │ Solution       │             │           │ verified        │
│ Q7_SANDBOX_PRO… │ Sandbox        │ PROVISIONAL │ mandatory │ Host execution  │
│                 │ Isolation      │             │           │ (--allow-local) │
│ Q8_ARTIFACT_CO… │ Artifact       │    PASS     │ mandatory │ Artifacts       │
│                 │ Completeness   │             │           │ present         │
│ Q9_PROVENANCE   │ Provenance     │    PASS     │ mandatory │ Provenance      │
│                 │ Integrity      │             │           │ verified        │
└─────────────────┴────────────────┴─────────────┴───────────┴─────────────────┘
Decision: STATUS = PROVISIONAL (Eligible for dataset inclusion via --include-provisional)
```

---

## 5. Dataset Verification Output (`codeforge dataset verify`)

```text
Dataset Verification: 1.0.0
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Integrity Check             ┃ Result ┃ Details                               ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ Manifest Checksum           │ VALID  │ manifest.sha256 matches manifest.json │
│ Task Artifact Integrity     │ VALID  │ Verified 1 tasks without corruption   │
│ Anti-Tampering Content Hash │ VALID  │ Dataset content hash matches manifest │
│ Path Traversal & Security   │ VALID  │ No relative path escapes or absolute  │
│ Export Line Consistency     │ VALID  │ Export line counts match task count   │
└─────────────────────────────┴────────┴───────────────────────────────────────┘
Decision: DATASET INTEGRITY VERIFIED (PASS)
```

---

## 6. Coding Agent Evaluation Output (`codeforge evaluate run`)

```text
Evaluation Results: run-c33650cd74
┏━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━┓
┃ Task ID                  ┃    Status    ┃ Attempts ┃ Passed ┃ Duration ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━┩
│ task-opp-untested-5a2784 │ unsafe_local │    1     │   1    │    0.21s │
└──────────────────────────┴──────────────┴──────────┴────────┴──────────┘

Pass@1: 100.0%
Task Success Rate: 100.0% (1/1)
Agent Error Rate: 0.0%
Mean Agent Duration: 0.05s
Mean Validation Duration: 0.16s
Results Staged at: .../evaluation-results/run-demo-001
```

---

## 7. Anti-Tampering Verification Output (`codeforge evaluate verify`)

```text
Evaluation Tamper Audit: run-c33650cd74
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┓
┃ Verification Step                          ┃ Result ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━┩
│ Manifest Checksum Seal (evaluation.sha256) │ MATCH  │
│ Artifact Files Verified                    │   3    │
│ Corrupted Artifacts                        │   0    │
│ Missing Artifacts                          │   0    │
└────────────────────────────────────────────┴────────┘
EVALUATION VERIFIED UNTAMPERED (PASS)
```
