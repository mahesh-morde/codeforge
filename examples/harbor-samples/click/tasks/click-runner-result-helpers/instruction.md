# Add json(), stdout_lines(), and assert_exit_code() helpers to testing.Result

## Problem Statement

CLI test suites using `CliRunner().invoke(...)` frequently parse JSON stdout payloads, normalize split output lines, and assert exit codes with rich error context. Extend `click.testing.Result` with `json()`, `stdout_lines()`, and `assert_exit_code()` helper methods.

## Expected Behavior

`result.json()` parses `self.stdout` and raises ValueError with exit code and stdout preview on failure. `result.stdout_lines(strip=False, skip_empty=False)` returns lines from `self.stdout`. `result.assert_exit_code(expected=0)` verifies `self.exit_code == expected` or raises AssertionError containing stdout/stderr/exception details, returning `self` on match.

## Requirements

- [REQ-001] (must) Add `Result.json(self) -> t.Any` parsing `self.stdout` with `json.loads`.
- [REQ-002] (must) Add `Result.stdout_lines(self, strip: bool = False, skip_empty: bool = False) -> list[str]`.
- [REQ-003] (must) Add `Result.assert_exit_code(self, expected: int = 0) -> Result` raising AssertionError with output details on mismatch.

## Acceptance Criteria

- [AC-001] result.json() returns parsed dict/list for valid JSON stdout and raises ValueError on non-JSON output.
- [AC-002] result.stdout_lines(strip=True, skip_empty=True) trims whitespace and removes blank lines.
- [AC-003] result.assert_exit_code(0) returns self on exit code 0 and raises AssertionError on exit code 2.

## Constraints

- Import stdlib json lazily or cleanly in click.testing without introducing external dependencies.
- Preserve existing Result properties (.output, .stdout, .stderr) unchanged.

## Out of Scope

- YAML or TOML parsing on Result
- Modifying CliRunner.invoke return type
