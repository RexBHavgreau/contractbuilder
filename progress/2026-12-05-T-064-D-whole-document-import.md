---
date: 2026-12-05
task: T-064-D
author: Claude
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/120
ci_run: 494
size: release 18,463,559 bytes (17.61 MiB); component-enabled 18,461,482 bytes (17.61 MiB); headroom 12,993,721 bytes (12.39 MiB), from run 494
---

- **2026-12-05** T-064-D done (Claude): **Import from Word** now offers a third choice, **Split into components and an assembly**. A review window (`import_split_dialog.py`, rules in the Tkinter-free `import_split_review.py`) cuts the document at Heading 1 (or Heading 2 when there is no Heading 1), shows each piece with a tick, its name, a preview and notes, and lets the user change the heading level, move pieces, merge with next, split a piece at a paragraph, rename, and leave pieces out. The page layout file defaults to the imported Word file, is checked like any other layout file, and is never written to. Save calls the new `library.create_components_and_assembly`, which creates every component and the assembly's first revision in one transaction (nothing is kept if any part fails). A piece identical to a component already in the library reuses it unless the user unticks that. The assembly then opens in the Build assembly window. `save_assembly_revision` was split into shared helpers with unchanged behaviour. Tests: 16 rule and save tests, including a round trip that composes the assembly into the original file and re-imports the same Markdown, plus two window tests under xvfb. CI's main test step now runs under `xvfb-run`; before this, 13 window test files were silently skipped on CI. Size growth since the last measured run: about 133 KB. The hand checks are in UT-001 and UT-003.
