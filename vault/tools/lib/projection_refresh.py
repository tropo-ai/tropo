"""projection_refresh.py — one home for "refresh the projection after a source write".

THE RULE THIS IMPLEMENTS
------------------------
Graph contract `f015053eb8c7` §322 (AC6): *a producer that never refreshes cannot
report freshness truthfully.* Every producer that writes governed source must
refresh the affected UIDs, and must say so honestly when it cannot.

WHY IT MOVED HERE
-----------------
`tropo-close-dev.py` grew this as `_freshen_index_best_effort` and is the only
producer that had it. The runtime closer (`9e7003b1.py`) carried **no index
reference of any spelling** — AC6's red said exactly that — so the two close
producers disagreed about whether a close refreshes anything.

The obvious fix is to copy the function into the runtime. That is the defect this
Studio names most often: one fact, two readers, one updated. `close_receipt`,
`tested_tree`, `verification_class` and `terminal_events` all live in `lib/` for
this reason, and this joins them rather than becoming a fifth copy of the same
warn text.

**Source success is never undone by a refresh failure.** A failure is a WARN
naming `source-committed / index-stale` plus the exact bounded repair command.
Returns warn lines rather than printing, so it composes with whatever `warn`
channel the caller already has instead of opening a second one.

THE STUDIO ROOT IS A PARAMETER, DELIBERATELY
--------------------------------------------
It would be tidier to resolve the root here. It is passed in because AC6's
behaviour tests drive this by pointing a producer at a scratch Studio — a missing
rebuild tool, then a planted failing one — and a root resolved internally would
make those two cases unreachable. A primitive that cannot be pointed at a
different world cannot be tested against one.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

__all__ = ["freshen", "REPAIR_COMMAND"]

#: The bounded repair a warn must name, so the reader is never left to guess it.
REPAIR_COMMAND = "python3 vault/tools/tropo-rebuild-index.py --only {uid}"


def freshen(uids, *, studio_root: Path) -> list[str]:
    """Refresh the projection for `uids`. Returns warn lines; never raises.

    Empty or all-falsy `uids` is silent: nothing was written, so there is nothing
    to say, and a warn on every close trains readers to ignore warns.
    """
    warn: list[str] = []
    rebuild = Path(studio_root) / "vault" / "tools" / "tropo-rebuild-index.py"
    targets = [u for u in (uids or []) if u]
    if not targets:
        return warn
    if not rebuild.is_file():
        warn.append(
            f"index NOT refreshed for {', '.join(targets)} — "
            f"vault/tools/tropo-rebuild-index.py is missing from this Studio. "
            f"The close succeeded and the source is committed; the index is stale. "
            f"Restore that tool, then run "
            f"'python3 vault/tools/tropo-rebuild-index.py --only <uid>' for each."
        )
        return warn
    for uid in targets:
        try:
            result = subprocess.run(
                [sys.executable, str(rebuild), "--only", uid],
                cwd=str(studio_root), capture_output=True, text=True, timeout=60,
            )
            if result.returncode != 0:
                warn.append(
                    f"{uid}: source-committed / index-stale — index freshen failed "
                    f"(exit {result.returncode}): {(result.stderr or '').strip()}. "
                    f"The close is done and stands; repair with "
                    f"'{REPAIR_COMMAND.format(uid=uid)}'."
                )
        except Exception as exc:
            warn.append(
                f"{uid}: source-committed / index-stale — index freshen crashed "
                f"({type(exc).__name__}: {exc}). The close is done and stands; "
                f"repair with '{REPAIR_COMMAND.format(uid=uid)}'."
            )
    return warn
