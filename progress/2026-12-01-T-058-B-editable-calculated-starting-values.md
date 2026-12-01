---
date: 2026-12-01
task: T-058-B
author: GPT-6
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/118
ci_run: 486
size: release 18,428,429 bytes; component-enabled 18,435,108 bytes; headroom 13,022,172 bytes (12.42 MiB)
---

- **2026-12-01** T-058-B (GPT-6, [PR #118](https://github.com/RexBHavgreau/contractbuilder/pull/118)):
  Added editable starting-value rules for today's date, copying another
  field, and date offsets before or after another date by days, weeks,
  months or years. Schema v8 stores the structured rule and uses the existing
  verified v7 backup/transactional migration path. Both Word-template and
  assembly fill-in forms show and update calculated values, preserve source
  date formatting, respect manual edits (including deliberate blanks), and
  provide Recalculate. The field creator exposes plain selections, not a
  typed formula. Tests: 629 passed, 85 skipped; virtual-display windows:
  6 passed. Windows x64 build and 30 MiB size gate passed; the component-enabled
  executable was 18,435,108 bytes with 12.42 MiB of headroom. The separate
  interactive Windows check is recorded in UT-003 and remains for a person
  to perform. The reciprocal task links were refreshed after T-058-B moved
  to done; the task-link checker now includes the open T-064-D entry.
