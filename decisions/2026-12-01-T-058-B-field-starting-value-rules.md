---
date: 2026-12-01
task: T-058-B
author: GPT-6
pull_request: https://github.com/RexBHavgreau/contractbuilder/pull/118
---

- **2026-12-01 — Store starting values as small, typed rules, not formulas.**
  Field definitions store a JSON rule with a kind and (when needed) a source
  field, amount, unit and direction. The supported choices are today's date,
  copying another field, or an offset from another date. This keeps the
  interface understandable to office staff and avoids evaluating user-typed
  expressions. Rules live beside the field definition in the shared SQLite
  database and are added by the next ordered schema migration.

  Calculation is pure standard-library Python. Month and year offsets clamp
  to the last valid day in the destination month; numeric and written date
  formats follow the source where recognized. A nonblank entered value takes
  precedence over its own rule. In the forms, manually changed values,
  including a deliberate blank, suppress automatic recalculation for that
  field and downstream rules until the user chooses Recalculate. Missing,
  unreadable and cyclic sources produce a plain note and no hidden value.
