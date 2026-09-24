"""verification_class.py — the one default for a step that declares nothing.

THE RULING THIS IMPLEMENTS
--------------------------
argus-a186, 2026-09-19, on task f015aee4cdd5 (What to Do item 2):

    The default is `True`, declared once. Every runtime reader already defaults
    `verification_class` to True; `bootstrap` is the one writer that stamps
    False when a node declares nothing. The readers' reading is the safer one:
    a node that says nothing about verification gets verified, rather than being
    given an auto-receipt it never earned. Declare the default in one constant
    that bootstrap and every reader import, rather than aligning a literal in
    two places.

WHY ONE FACT HAD TWO ANSWERS
----------------------------
`bootstrap` built the locked contract with `bool(sfm.get("verification_class",
False))` while the readers asked `decl.get("verification_class", True)`. A node
declaring nothing was therefore vc:FALSE to the producer and vc:TRUE to its own
readers — and vc:false is the branch that auto-receipts a pass the step never
earned (9e7003b1 §"E2 fix (v1.53)").

WHY IT NEVER FIRED, WHICH IS THE PART WORTH KEEPING
---------------------------------------------------
Measured by talos-t87 before the cure: `decl` is always the data of a
`step_declared` event, and `bootstrap` writes `verification_class` as a literal
key of every `steps_locked` entry. **The key is therefore always present, so the
readers' default is dead code for any normally-bootstrapped run.** The producer's
default was the only one that ever decided anything.

That is what made this dangerous rather than noisy: the readers' `True` reads
like the studio's intent and never executes, so the producer could disagree with
all of them indefinitely without a single wrong verdict to notice. A default
nobody reaches is not a safe default — it is an unread claim.

The reader default stays declared here anyway, because `decls.get(step_uid, {})`
can hand a reader an empty declaration for an unknown step, and a journal written
by an older or foreign producer need not carry the key at all.

SCOPE THIS DOES NOT COVER
-------------------------
Twelve further reads in 9e7003b1.py spell it `decl.get("verification_class")`
with no default at all (None → falsy → False). They are dead for the same reason
and are NOT routed through here: giving them this default would change behaviour
for an empty declaration from False to True, which the ruling above does not
cover. Reported to argus-a187 as a measurement, not swept in silently.

HISTORY IS UNTOUCHED
--------------------
Existing journals carry the value that was stamped when they were locked and are
read exactly as written (f015aee4cdd5 item 3). This changes what a *new* lock
stamps for a node that declares nothing; it rewrites nothing.
"""

from __future__ import annotations

from typing import Any, Mapping

#: A step that declares no `verification_class` is verification-gated.
#: One definition. `bootstrap` and every defaulting reader import it.
VERIFICATION_CLASS_DEFAULT = True


def resolve(decl: Mapping[str, Any] | None) -> bool:
    """Is this step verification-gated?

    `decl` is a step declaration: the frontmatter mapping at lock time, or the
    `step_declared` event data at read time. Absent or unset key → the one
    default above. The `bool()` matches the producer's long-standing coercion,
    so a non-bool truthy value keeps the truthiness it already had.
    """
    if not decl:
        return VERIFICATION_CLASS_DEFAULT
    return bool(decl.get("verification_class", VERIFICATION_CLASS_DEFAULT))
