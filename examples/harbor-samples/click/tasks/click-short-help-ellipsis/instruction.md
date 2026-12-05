# Add format_short_help helper with custom ellipsis and multi-sentence options

## Problem Statement

Click's internal `_make_default_short_help` hardcodes `'...'` truncation and stops at the first period-delimited sentence. Extend `_make_default_short_help` and expose a public `format_short_help` helper in `click.utils` supporting configurable `ellipsis` and `first_sentence_only` parameters.

## Expected Behavior

`format_short_help(help, max_length=45, ellipsis='...', first_sentence_only=True)` returns condensed help text truncated with `ellipsis`. If `max_length < len(ellipsis)`, it returns `ellipsis`. When `first_sentence_only=False`, sentences in the first paragraph remain joined before width shortening.

## Requirements

- [REQ-001] (must) Support `ellipsis: str = '...'` and `first_sentence_only: bool = True` parameters in `_make_default_short_help`.
- [REQ-002] (must) Expose public `format_short_help` in `click.utils` delegating to `_make_default_short_help` without touching deprecated aliases.
- [REQ-003] (must) Return `ellipsis` directly when `text` exceeds `max_length` and `max_length < len(ellipsis)`.
- [REQ-004] (must) Include multiple sentences from paragraph 1 when `first_sentence_only=False`.

## Acceptance Criteria

- [AC-001] format_short_help('Long help description here', max_length=15, ellipsis='…') ends with '…' and has length <= 15.
- [AC-002] format_short_help('First sentence. Second sentence.', max_length=60, first_sentence_only=False) returns 'First sentence. Second sentence.'.
- [AC-003] format_short_help('Hello world', max_length=2, ellipsis='...') returns '...'.
- [AC-004] Default arguments match legacy `_make_default_short_help(help, max_length)` identically.

## Constraints

- Keep `_make_default_short_help(help, max_length=45)` and deprecated `make_default_short_help` behavior backward compatible.
- Do not split hyphenated words during shortening.

## Out of Scope

- Multi-paragraph concatenation beyond first paragraph
