# Task Benchmark: Add json(), stdout_lines(), and assert_exit_code() helpers to testing.Result

**Task ID:** `click-runner-result-helpers`  
**Candidate ID:** `OPP-COMPLEX-94be1b`  
**Repository:** `click` (`08b803cf32ceb2ae6a772c62d5da42757a897d44`)  
**Difficulty:** `medium` | **Category:** `feature_development`  
**Canonical Hash:** `ef61335b20d57f8bc71646bbda366e129fb66899ebfe9279bc51869abcdcc0e0`  
**Quality Score:** `100/100` (high)  
**Validation Status:** `not_run`  

---

## Problem Statement

CLI test suites using `CliRunner().invoke(...)` frequently parse JSON stdout payloads, normalize split output lines, and assert exit codes with rich error context. Extend `click.testing.Result` with `json()`, `stdout_lines()`, and `assert_exit_code()` helper methods.

### Background Context
Target module `src/click/testing.py` in pallets/click at commit 08b803cf32ceb2ae6a772c62d5da42757a897d44.

### Expected Behavior
`result.json()` parses `self.stdout` and raises ValueError with exit code and stdout preview on failure. `result.stdout_lines(strip=False, skip_empty=False)` returns lines from `self.stdout`. `result.assert_exit_code(expected=0)` verifies `self.exit_code == expected` or raises AssertionError containing stdout/stderr/exception details, returning `self` on match.

---

## Requirements
- **REQ-001** (must): Add `Result.json(self) -> t.Any` parsing `self.stdout` with `json.loads`.
- **REQ-002** (must): Add `Result.stdout_lines(self, strip: bool = False, skip_empty: bool = False) -> list[str]`.
- **REQ-003** (must): Add `Result.assert_exit_code(self, expected: int = 0) -> Result` raising AssertionError with output details on mismatch.

## Acceptance Criteria
- [AC-001] result.json() returns parsed dict/list for valid JSON stdout and raises ValueError on non-JSON output. (Testable: True)
- [AC-002] result.stdout_lines(strip=True, skip_empty=True) trims whitespace and removes blank lines. (Testable: True)
- [AC-003] result.assert_exit_code(0) returns self on exit code 0 and raises AssertionError on exit code 2. (Testable: True)

## Constraints
- Import stdlib json lazily or cleanly in click.testing without introducing external dependencies.
- Preserve existing Result properties (.output, .stdout, .stderr) unchanged.

## Out of Scope
- YAML or TOML parsing on Result
- Modifying CliRunner.invoke return type

---

## Reference Implementation
- **Patch Additions:** +32 lines
- **Patch Deletions:** -0 lines
- **Files Modified:**
- `src/click/testing.py`

---

## Validation Instructions

Validate this benchmark candidate using CodeForge differential validation:

```bash
codeforge validate <path-to-repo> click-runner-result-helpers/package.json --allow-local-exec
```
