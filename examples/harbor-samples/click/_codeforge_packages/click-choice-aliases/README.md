# Task Benchmark: Add canonical choice aliases support to click.Choice

**Task ID:** `click-choice-aliases`  
**Candidate ID:** `OPP-COMPLEX-0b1dcb`  
**Repository:** `click` (`08b803cf32ceb2ae6a772c62d5da42757a897d44`)  
**Difficulty:** `medium` | **Category:** `feature_development`  
**Canonical Hash:** `9e8a5af5bea3fafb3b5a9f60356f0eb662017701a0b147184f523911454ecf8f`  
**Quality Score:** `100/100` (high)  
**Validation Status:** `not_run`  

---

## Problem Statement

CLI options configured with click.Choice currently require users to supply an exact member from `choices` (modulo case sensitivity). Add an optional `aliases` mapping parameter to `click.Choice` so developers can register alternative input tokens (for example `{'yml': 'yaml', 'js': 'json'}`) that resolve transparently to a canonical entry in `choices`.

### Background Context
Target module `src/click/types.py` in pallets/click at commit 08b803cf32ceb2ae6a772c62d5da42757a897d44.

### Expected Behavior
Passing an alias returns the canonical target choice value. If `case_sensitive=False`, alias matching and `ctx.token_normalize_func` apply to alias keys just like primary choices. Invalid alias targets (values not in `choices`) raise ValueError during Choice initialization.

---

## Requirements
- **REQ-001** (must): Accept optional `aliases: cabc.Mapping[str, _ValueT_co] | None = None` in `Choice.__init__`.
- **REQ-002** (must): Validate at initialization that every alias value exists in `self.choices`, raising `ValueError` otherwise.
- **REQ-003** (must): Resolve normalized alias keys to canonical choice values inside `Choice.convert`, honoring `case_sensitive` and `ctx.token_normalize_func`.
- **REQ-004** (should): Include serialized `aliases` metadata in `Choice.to_info_dict()` without altering `get_metavar` output.

## Acceptance Criteria
- [AC-001] Choice(['json', 'yaml'], aliases={'yml': 'yaml'}).convert('yml', None, None) returns 'yaml'. (Testable: True)
- [AC-002] With case_sensitive=False, Choice(['json', 'yaml'], case_sensitive=False, aliases={'YML': 'yaml'}).convert('yml', None, None) returns 'yaml'. (Testable: True)
- [AC-003] Constructing Choice(['json', 'yaml'], aliases={'bad': 'toml'}) raises ValueError. (Testable: True)
- [AC-004] Passing an unknown value still fails with click.BadParameter. (Testable: True)

## Constraints
- Preserve existing positional/keyword defaults of Choice.__init__(choices, case_sensitive=True).
- Do not alter get_metavar() output format for existing choices.

## Out of Scope
- Shell completion alias expansion
- Fuzzy typo suggestions

---

## Reference Implementation
- **Patch Additions:** +26 lines
- **Patch Deletions:** -13 lines
- **Files Modified:**
- `src/click/types.py`

---

## Validation Instructions

Validate this benchmark candidate using CodeForge differential validation:

```bash
codeforge validate <path-to-repo> click-choice-aliases/package.json --allow-local-exec
```
