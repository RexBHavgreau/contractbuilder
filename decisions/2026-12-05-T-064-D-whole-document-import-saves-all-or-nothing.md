---
date: 2026-12-05
task: T-064-D
author: Claude
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/120
---

- **2026-12-05 — A whole-document import saves all its components and the assembly in one transaction; left-out pieces are not saved; identical sections reuse the existing component.** `library.create_components_and_assembly` creates each component (version 1, note "Imported from Word") and the assembly's first revision inside one `BEGIN IMMEDIATE` transaction, so a failure leaves nothing behind. It shares `_insert_revision` and `_check_versions_active` with `save_assembly_revision`. A piece the user leaves out is not saved at all, rather than saved as an excluded component, so an import never adds clutter the user said they did not want. A piece is "identical" when an active component's *latest* version has exactly the same Markdown and paragraph styles (`find_identical_component`). It is reused by default, since that is what avoids duplicates, and the user can untick to keep a new one. The page layout file defaults to the imported Word file itself; it is checked like any other layout file and never written to. In the review, cutting follows the Word document's order while the assembly order is a separate list: Merge with next joins only document neighbours, and when pieces are re-cut, names, ticks and order are kept for every piece whose first block did not change (`import_split_review.SplitPlan`). Consequence: moving pieces and then merging needs them back in document order first, and the window says so.
