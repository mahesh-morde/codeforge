# Add optional hint rendering and to_dict serialization to ClickException

## Problem Statement

CLI applications raising ClickException often want to present an optional remediation hint alongside the primary error message and serialize structured exception details for telemetry or JSON error modes. Extend `ClickException` with optional `hint` support and a `to_dict()` helper.

## Expected Behavior

`ClickException(message, hint='...')` stores `self.hint`. Calling `show()` outputs `Error: <message>` as before and writes a second `Hint: <hint>` line only when `hint` is provided. `to_dict()` returns `{'type': ..., 'exit_code': ..., 'message': ..., 'hint': ...}`.

## Requirements

- [REQ-001] (must) Accept optional `hint: str | None = None` in `ClickException.__init__` and store `self.hint`.
- [REQ-002] (must) Print `Hint: {hint}` in `ClickException.show()` when `self.hint` is non-empty, leaving output identical when omitted.
- [REQ-003] (must) Add `ClickException.to_dict(self) -> dict[str, t.Any]` returning type, exit_code, message, and hint.

## Acceptance Criteria

- [AC-001] ClickException('Failed', hint='Check API key').show(buf) outputs both Error and Hint lines.
- [AC-002] ClickException('Failed').show(buf) outputs only 'Error: Failed\n' with no Hint line.
- [AC-003] ClickException('Boom', hint='Retry').to_dict() returns {'type': 'ClickException', 'exit_code': 1, 'message': 'Boom', 'hint': 'Retry'}.

## Constraints

- Subclasses calling super().__init__(message) without `hint` must continue working unchanged.
- Do not alter ClickException.exit_code default or __str__ output.

## Out of Scope

- Automatic localization of custom hints
- Changing UsageError help hint formatting
