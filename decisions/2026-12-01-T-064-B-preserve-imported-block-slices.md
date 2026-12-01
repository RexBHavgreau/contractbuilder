---
date: 2026-12-01
task: T-064-B
author: GPT-6
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/117
---

- **2026-12-01 — Keep document pieces as slices of the imported blocks.**
  Splitting is defined by boundaries between `DocxBlock` records, not by
  reparsing Markdown. Each piece retains its original block objects; its
  Markdown, paragraph styles and warnings are derived from those blocks.
  Moving, merging or adding a cut therefore changes only the boundary list.
  Flattening the pieces always restores the original block order and wording,
  and paragraph-style associations cannot drift away from their paragraphs.
