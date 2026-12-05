# Task Benchmark: Add optional hint rendering and to_dict serialization to ClickException

**Task ID:** `click-exception-hints`  
**Candidate ID:** `OPP-COMPLEX-aa144f`  
**Repository:** `click` (`08b803cf32ceb2ae6a772c62d5da42757a897d44`)  
**Difficulty:** `easy` | **Category:** `feature_development`  
**Canonical Hash:** `297c510ebe65adb5c00d73f2559c358b0c2426ab723054c84427dba68f07ac36`  
**Quality Score:** `100/100` (high)  
**Validation Status:** `not_run`  

---

## Problem Statement

CLI applications raising ClickException often want to present an optional remediation hint alongside the primary error message and serialize structured exception details for telemetry or JSON error modes. Extend `ClickException` with optional `hint` support and a `to_dict()` helper.

### Background Context
Target module `src/click/exceptions.py` in pallets/click at commit 08b803cf32ceb2ae6a772c62d5da42757a897d44.

### Expected Behavior
`ClickException(message, hint='...')` stores `self.hint`. Calling `show()` outputs `Error: <message>` as before and writes a second `Hint: <hint>` line only when `hint` is provided. `to_dict()` returns `{'type': ..., 'exit_code': ..., 'message': ..., 'hint': ...}`.

---

## Requirements
- **REQ-001** (must): Accept optional `hint: str | None = None` in `ClickException.__init__` and store `self.hint`.
- **REQ-002** (must): Print `Hint: {hint}` in `ClickException.show()` when `self.hint` is non-empty, leaving output identical when omitted.
- **REQ-003** (must): Add `ClickException.to_dict(self) -> dict[str, t.Any]` returning type, exit_code, message, and hint.

## Acceptance Criteria
- [AC-001] ClickException('Failed', hint='Check API key').show(buf) outputs both Error and Hint lines. (Testable: True)
- [AC-002] ClickException('Failed').show(buf) outputs only 'Error: Failed\n' with no Hint line. (Testable: True)
- [AC-003] ClickException('Boom', hint='Retry').to_dict() returns {'type': 'ClickException', 'exit_code': 1, 'message': 'Boom', 'hint': 'Retry'}. (Testable: True)

## Constraints
- Subclasses calling super().__init__(message) without `hint` must continue working unchanged.
- Do not alter ClickException.exit_code default or __str__ output.

## Out of Scope
- Automatic localization of custom hints
- Changing UsageError help hint formatting

---

## Reference Implementation
- **Patch Additions:** +17 lines
- **Patch Deletions:** -1 lines
- **Files Modified:**
- `src/click/exceptions.py`

---

## Validation Instructions

Validate this benchmark candidate using CodeForge differential validation:

```bash
codeforge validate <path-to-repo> click-exception-hints/package.json --allow-local-exec
```
