# Composer required

Every game has one production tick (**Composer**) that dispatches **Skills**
from a table of rows. New behavior is a row or a **Tactic**. Organize by
cohesion and single ownership rather than a hard LOC cap: merge into the owner
or delete; a sibling extract to beat a line count is a violation. This is how
TMNT IV shipped M8 at 12k LOC cleanly, and how Super Metroid retired
`start_to_*.py` via `TipSpec`.

**Considered:** nest-vs-flat as the standard (Harvest packages vs Super
Metroid folders) — rejected; folders are cheap, the tick is the interface.
Split-before-500 and hard LOC caps — rejected; they produced Harvest’s mixin
clusters and artificial line-trimming.
Per-game line bars — rejected; one review file (`CODING_STANDARDS.md`).
