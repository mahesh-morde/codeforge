# CodeForge Sample Harbor v0.25.x Tasks (`pallets/click`)

This folder contains **5 substantively different, verified feature-development benchmark tasks** generated from a single verified clean baseline commit of **`https://github.com/pallets/click`**:

- **Verified Baseline Commit (`base_commit`):** `08b803cf32ceb2ae6a772c62d5da42757a897d44` (Tag `8.5.1` / `main`)
- **Baseline Suite Check:** `2627 passed, 25 skipped, 1 xfailed` (`pytest` on unmodified `base_commit`)
- **Harbor Spec:** `schema_version = "1.4"` (`harbor==0.25.*`, `harbor lint` passing cleanly on all 5 tasks)

## 5 Substantively Distinct Feature Tasks

| # | Harbor Task Package | Target Module | Behavior / Variation Dimension | Differential Validation | Quality Score | AST Mutation Kill | Qualification | Harbor Lint |
| :-: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **1** | [`tasks/click-choice-aliases`](tasks/click-choice-aliases/) | `src/click/types.py` | Parameter type canonical alias normalization & validation (`Choice(..., aliases=...)`) | **PASS** (Phase A FAIL → Phase B PASS) | **96 / 100** | **100%** (3/3) | **QUALIFIED** (Q1–Q9) | **PASS** |
| **2** | [`tasks/click-help-bullet-sections`](tasks/click-help-bullet-sections/) | `src/click/formatting.py` | Help rendering hanging-indent bullets & aligned key-value tables (`write_bullets`, `write_kv_list`) | **PASS** (Phase A FAIL → Phase B PASS) | **96 / 100** | **100%** (3/3) | **QUALIFIED** (Q1–Q9) | **PASS** |
| **3** | [`tasks/click-exception-hints`](tasks/click-exception-hints/) | `src/click/exceptions.py` | Actionable remediation hints & structured JSON payload export (`ClickException(..., hint=...)`, `to_dict()`) | **PASS** (Phase A FAIL → Phase B PASS) | **91 / 100** | **100%** (3/3) | **QUALIFIED** (Q1–Q9) | **PASS** |
| **4** | [`tasks/click-short-help-ellipsis`](tasks/click-short-help-ellipsis/) | `src/click/utils.py` | Configurable help condensation ellipsis & multi-sentence support (`format_short_help`) | **PASS** (Phase A FAIL → Phase B PASS) | **91 / 100** | **100%** (3/3) | **QUALIFIED** (Q1–Q9) | **PASS** |
| **5** | [`tasks/click-runner-result-helpers`](tasks/click-runner-result-helpers/) | `src/click/testing.py` | Test-runner result inspection (`Result.json()`, `stdout_lines()`, `assert_exit_code()`) | **PASS** (Phase A FAIL → Phase B PASS) | **93 / 100** | **100%** (3/3) | **QUALIFIED** (Q1–Q9) | **PASS** |

Full validation & signed dataset evidence is recorded in [`validation-evidence.json`](validation-evidence.json).

## Verify With Harbor CLI (Requires Docker + `harbor==0.25.*`)

```bash
# 1. Static schema & lint verification
harbor lint examples/harbor-samples/click/tasks/click-choice-aliases

# 2. Baseline (nop) check — expected reward: 0.0
harbor run -p examples/harbor-samples/click/tasks/click-choice-aliases -a nop -k 1 -o /tmp/harbor-nop --no-delete -y

# 3. Oracle (reference solution) check — expected reward: 1.0
harbor run -p examples/harbor-samples/click/tasks/click-choice-aliases -a oracle -k 1 -o /tmp/harbor-oracle --no-delete -y
```
