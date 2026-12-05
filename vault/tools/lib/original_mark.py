"""lib/original_mark.py: does an imported file's ORIGINAL exist on this machine? (B5, dev-spec f015b9d7b01d, Contract 4; used by tropo-find.)

Nothing a search shows is a claim the disk cannot back. A record for an imported file (type ``external-artifact``) points at its original
by ``source_path`` (then ``original_path``): absolute, or relative to the Studio root. If that path does not exist here the record is shown
with a plain mark, never omitted and never shown as present; if it exists, or the record names no pointer, there is no mark at all. The
check is a ``stat`` of the recorded path: it never opens, hydrates or fetches anything.

``tropo-orient.py`` holds the same rule for its own output (``_original_mark``). The two are pinned equal on a table of cases by
``test_find_f0151dc5ad49.OriginalMarkAgreesWithOrient``; a change to one without the other turns that test red.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional

ORIGINAL_NOT_HERE = "not on this machine"
ORIGINAL_UNCHECKED = "could not be checked on this machine"


def original_mark(rec: Mapping, root: Path) -> Optional[str]:
    """``None`` when there is nothing to say; otherwise :data:`ORIGINAL_NOT_HERE`, or :data:`ORIGINAL_UNCHECKED` when the path cannot
    be stat-ed for a reason other than absence."""
    if (rec.get("type") or "") != "external-artifact":
        return None
    for key in ("source_path", "original_path"):
        value = rec.get(key)
        if isinstance(value, str) and value.strip():
            path = Path(value)
            if not path.is_absolute():
                path = Path(root) / path
            try:
                os.stat(path)
            except (FileNotFoundError, NotADirectoryError):
                return ORIGINAL_NOT_HERE
            except OSError:
                return ORIGINAL_UNCHECKED
            return None
    return None
