---
date: 2026-12-01
task: T-064-B
author: GPT-6
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/117
ci_run: 471
size: release 18,409,734 bytes; component-enabled 18,414,550 bytes; headroom 13,042,730 bytes (12.44 MiB)
---

- **2026-12-01** T-064-B (GPT-6, [PR #117](https://github.com/RexBHavgreau/contractbuilder/pull/117)):
  Added Tk-free rules for cutting imported Word blocks at a selected heading
  level, with unique names, Markdown, paragraph styles and warnings carried
  with each piece. Cuts can move, adjacent pieces can merge, and one piece can
  split at a block boundary. The operations retain the original ordered block
  sequence, so joined Markdown is unchanged. The full suite passed
  (602 passed, 81 skipped); the separate virtual-display window suite passed
  (4 passed); Windows x64 build and the 30 MiB executable check passed.
