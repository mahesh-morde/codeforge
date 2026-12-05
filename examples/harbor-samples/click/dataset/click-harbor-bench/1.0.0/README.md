# Benchmark Dataset: click-harbor-bench (v1.0.0)

**Dataset ID:** `ds-click-harbor-bench-1.0.0`  
**Dataset Hash:** `97989922b80667a402c7267b3a4fc8c3f5e2c815276e84136102aa2aea1d52d0`  
**Created:** 2026-12-05T17:39:19.275026+00:00  
**CodeForge Version:** 1.0.0 | **Policy:** v1.0.0  

## Description
CodeForge benchmark dataset: click-harbor-bench

## Summary Statistics
- **Total Included Tasks:** 5
- **Fully Qualified Tasks:** 5
- **Provisional Tasks:** 0
- **Target Repositories:** unknown
- **Target Runtimes:** python

## Included Benchmark Tasks
| Task ID | Difficulty | Status | Runtime | Path |
| :--- | :--- | :---: | :--- | :--- |
| `click-choice-aliases` | `medium` | `qualified` | `python` | `tasks/click-choice-aliases` |
| `click-exception-hints` | `easy` | `qualified` | `python` | `tasks/click-exception-hints` |
| `click-help-bullet-sections` | `medium` | `qualified` | `python` | `tasks/click-help-bullet-sections` |
| `click-runner-result-helpers` | `medium` | `qualified` | `python` | `tasks/click-runner-result-helpers` |
| `click-short-help-ellipsis` | `easy` | `qualified` | `python` | `tasks/click-short-help-ellipsis` |

## Layout & Exports
- `manifest.json`: Authoritative canonical metadata and task index.
- `manifest.sha256`: Checksum of the manifest.
- `tasks/`: Staged benchmark tasks containing specs, patches, and independent tests.
- `exports/canonical.jsonl`: CodeForge canonical JSON Lines export format.
- `exports/swebench-inspired.jsonl`: SWE-bench-inspired interchange format.
- `reports/assembly.json`: Build provenance and inclusion decision log.
