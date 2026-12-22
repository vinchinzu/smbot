---
name: gut-package
description: "Gut one package: merge a file into the Composer or delete it. Use when the user says gut, fold, prune, coding standards, delete unused, or runs /gut-package."
disable-model-invocation: true
---

# Gut a package

Read [CODING_STANDARDS.md](../../../CODING_STANDARDS.md) first. Language:
[docs/GLOSSARY.md](../../../docs/GLOSSARY.md). This sitting is **Gut**, not
a **Tip** / rung. Session skills (`sm-session`, `harvest-session`) stay
product work.

## Loop

1. Name the **campaign package** (one directory). Name the **Composer** for
   this game from the standards table. If the package already has two ticks,
   the sitting is “merge onto one,” not “add a third.”
2. Take **one source file** or one named cluster (`crop_*`, one probe CLI).
   Campaign is the package; the agent is the file.
3. Classify: **A/B loop** interface (load pin / Composer play / compare) →
   fold and prune to keep it single-purpose. Live **Skill** on the tip/rung →
   grep callers (including spec tables and JSON), then merge into the owner.
   Anything else → delete.
4. Apply [CODING_STANDARDS.md](../../../CODING_STANDARDS.md) (every rule).
   Judge by cohesion and single ownership, not a line-count cap: prune dead
   code or fold into the owner. A fake sibling file is a failed sitting.
5. Run the narrowest tests for the touched **Skill**. `compileall` on the
   package if there is no test.
6. Overwrite one residual if the package has one. Do not mint `_vN`.
7. Stop. Do not start the next file in this sitting.

## Done

Dead code is gone, and live code has one cohesive owner. No fake sibling, no
new **Composer**. Tests pass. `STATUS.md` untouched.

## Non-claims

Did not STATUS-promote. Did not change the living **Tip** / rung. Did not
rewrite the **A/B loop**. Did not golf code or extract `foo_2.py` to beat a
line count. Did not claim product progress from a delete.
