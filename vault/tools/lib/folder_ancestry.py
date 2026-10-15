"""The nearest governed ancestor of a folder (L2 f015945ad868).

A folder mirror is parented to the mirror of the nearest folder above it that carries a governed marker
(`<folder>/.tropo-studio/.tropo-folder.md`). The import walker used to read one marker, the grandparent's, so a
container folder with no marker of its own sent a new folder to the hub (or to the mount). This is the climb that
replaces that read. It is a function, not walker code, so importer v2's batch tool calls the same rule.

The reader is injected, as `folder_sidecar` injects its policies: the walker passes its own `parse_frontmatter`, so
the climb and the marker writer cannot disagree about what a marker holds. A reader that raises means the marker
is not usable, never a crash: an unreadable marker is not a governed marker, and the climb goes on past it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from lib.governed_path import is_governed_uid_shape

MARKER_PARTS = (".tropo-studio", ".tropo-folder.md")


def _marker_uid(folder: Path, read_frontmatter: Callable[[Path], Mapping[str, Any]]) -> Optional[str]:
    marker = folder.joinpath(*MARKER_PARTS)
    if not marker.is_file():
        return None
    try:
        uid = read_frontmatter(marker).get("uid")
    except (OSError, UnicodeError, ValueError):
        return None
    return uid if isinstance(uid, str) and is_governed_uid_shape(uid) else None


def nearest_governed_folder_uid(
    folder: Path,
    *,
    boundary: Optional[Path],
    read_frontmatter: Callable[[Path], Mapping[str, Any]],
) -> Optional[str]:
    """The uid on the first governed marker found climbing from `folder`'s parent, or None.

    `folder` is the folder being mirrored; its own marker is not read. The climb ends at `boundary`, whose own
    marker is the last one read. A marker whose uid is not a governed uid is skipped, and the climb goes on.

    With no `boundary`, or one that is not an ancestor-or-self of the first candidate (a mount's own root, whose
    parent lies outside the mount), exactly one marker is read: the parent's, as the walker always did. Nothing
    bounds a longer climb there, and the real directories above a mount are not ours to read.
    """
    start = Path(folder).resolve()
    limit = Path(boundary).resolve() if boundary is not None else None
    candidate = start.parent
    while True:
        uid = _marker_uid(candidate, read_frontmatter)
        if uid:
            return uid
        inside = limit is not None and (candidate == limit or limit in candidate.parents)
        if not inside or candidate == limit:
            return None
        candidate = candidate.parent
