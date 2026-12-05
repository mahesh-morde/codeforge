# Task Benchmark: Add format_short_help helper with custom ellipsis and multi-sentence options

**Task ID:** `click-short-help-ellipsis`  
**Candidate ID:** `OPP-COMPLEX-09322f`  
**Repository:** `click` (`08b803cf32ceb2ae6a772c62d5da42757a897d44`)  
**Difficulty:** `easy` | **Category:** `feature_development`  
**Canonical Hash:** `7affa40a1bdf0bce7633c39de326f8c7920a10796443df4e1bd0d8f41e865a6b`  
**Quality Score:** `100/100` (high)  
**Validation Status:** `not_run`  

---

## Problem Statement

Click's internal `_make_default_short_help` hardcodes `'...'` truncation and stops at the first period-delimited sentence. Extend `_make_default_short_help` and expose a public `format_short_help` helper in `click.utils` supporting configurable `ellipsis` and `first_sentence_only` parameters.

### Background Context
Target module `src/click/utils.py` in pallets/click at commit 08b803cf32ceb2ae6a772c62d5da42757a897d44.

### Expected Behavior
`format_short_help(help, max_length=45, ellipsis='...', first_sentence_only=True)` returns condensed help text truncated with `ellipsis`. If `max_length < len(ellipsis)`, it returns `ellipsis`. When `first_sentence_only=False`, sentences in the first paragraph remain joined before width shortening.

---

## Requirements
- **REQ-001** (must): Support `ellipsis: str = '...'` and `first_sentence_only: bool = True` parameters in `_make_default_short_help`.
- **REQ-002** (must): Expose public `format_short_help` in `click.utils` delegating to `_make_default_short_help` without touching deprecated aliases.
- **REQ-003** (must): Return `ellipsis` directly when `text` exceeds `max_length` and `max_length < len(ellipsis)`.
- **REQ-004** (must): Include multiple sentences from paragraph 1 when `first_sentence_only=False`.

## Acceptance Criteria
- [AC-001] format_short_help('Long help description here', max_length=15, ellipsis='…') ends with '…' and has length <= 15. (Testable: True)
- [AC-002] format_short_help('First sentence. Second sentence.', max_length=60, first_sentence_only=False) returns 'First sentence. Second sentence.'. (Testable: True)
- [AC-003] format_short_help('Hello world', max_length=2, ellipsis='...') returns '...'. (Testable: True)
- [AC-004] Default arguments match legacy `_make_default_short_help(help, max_length)` identically. (Testable: True)

## Constraints
- Keep `_make_default_short_help(help, max_length=45)` and deprecated `make_default_short_help` behavior backward compatible.
- Do not split hyphenated words during shortening.

## Out of Scope
- Multi-paragraph concatenation beyond first paragraph

---

## Reference Implementation
- **Patch Additions:** +33 lines
- **Patch Deletions:** -12 lines
- **Files Modified:**
- `src/click/utils.py`

---

## Validation Instructions

Validate this benchmark candidate using CodeForge differential validation:

```bash
codeforge validate <path-to-repo> click-short-help-ellipsis/package.json --allow-local-exec
```
