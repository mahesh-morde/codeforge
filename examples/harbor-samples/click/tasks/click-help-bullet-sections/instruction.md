# Add write_bullets and write_kv_list helpers to HelpFormatter

## Problem Statement

Click's HelpFormatter provides `write_text` and `write_dl`, but CLI plugins often need cleanly wrapped bulleted lists and aligned key-value summary sections inside `--help` output. Extend `HelpFormatter` with `write_bullets` and `write_kv_list` methods.

## Expected Behavior

`write_bullets(items, bullet='- ')` wraps each item to `self.width` using `self.current_indent` plus hanging indentation matching the bullet prefix width. `write_kv_list(pairs, sep=': ')` writes key/value pairs honoring `self.current_indent` and wraps long values cleanly across lines.

## Requirements

- [REQ-001] (must) Implement `HelpFormatter.write_bullets(self, items: cabc.Iterable[str], bullet: str = '- ') -> None`.
- [REQ-002] (must) Preserve hanging indentation equal to `len(' ' * self.current_indent + bullet)` on wrapped bullet lines.
- [REQ-003] (must) Implement `HelpFormatter.write_kv_list(self, pairs: cabc.Iterable[tuple[str, str]], sep: str = ': ') -> None`.
- [REQ-004] (must) Skip empty iterables cleanly without raising errors.

## Acceptance Criteria

- [AC-001] write_bullets wraps a long bullet item within formatter width with aligned continuation lines.
- [AC-002] write_bullets respects current_indent inside `formatter.section(...)`.
- [AC-003] write_kv_list aligns keys with the separator and wraps long values cleanly.
- [AC-004] Empty iterables leave formatter buffer unchanged.

## Constraints

- Reuse wrap_text and term_len helpers already in click.formatting.
- Preserve existing HelpFormatter.write_dl and write_text signatures and outputs.

## Out of Scope

- Markdown table parsing
- ANSI color theme injection
