"""Windows path budget for everything a Studio ships or regenerates.

Windows' traditional path limit is 260 UTF-16 code units INCLUDING the
terminating NUL, counted on the whole destination path, not on the path inside
the archive. A zip whose every entry looks short can still be refused by the
built-in Extract All once the folder it extracts into is prepended. A directory
has a tighter limit: CreateDirectory must leave room for an 8.3 file name, so a
directory path stops 12 units sooner.

This module declares the destinations a Tropo box is extracted into and checks
paths against them. Two readers use it:

  * vault/tools/tropo-rehydrate.py sizes the navigation tree it generates (on
    the build machine AND on a customer's machine at every rebuild) so that
    every generated path fits the tightest declared destination;
  * lib/build_guards.windows_path_problems refuses a release box that holds a
    path over the budget, naming every such path.

Standard library only, and no `import lib`: the release tools load this file by
path.
"""
from __future__ import annotations

import os
from typing import Callable, Iterable, List, NamedTuple, Optional, Tuple

#: MAX_PATH, in UTF-16 code units, including the terminating NUL.
MAX_PATH_UNITS = 260
TERMINATOR_UNITS = 1
#: CreateDirectory refuses a directory path that leaves no room for an 8.3 name.
DIRECTORY_RESERVE_UNITS = 12

#: A Windows account name is at most 20 characters; the declared destinations
#: assume the longest, so a real user's profile folder is never longer.
DECLARED_USER = "U" * 20
#: The release zip is named tropo-os-v<version>.zip and Extract All proposes a
#: folder of the same name. Declared with room for a longer version string.
DECLARED_BOX_FOLDER = "tropo-os-v99.999.99"
#: The Update Walk downloads and unzips into a fresh temporary folder
#: (mktemp tropo-update-XXXXXX) and extracts into its image/ subfolder.
DECLARED_STAGING_FOLDER = "tropo-update-XXXXXX"
#: The applier backs up each file it replaces under
#: vault/updates/backups/<apply stamp>/ (a UTC stamp, YYYYMMDDTHHMMSS).
DECLARED_APPLY_STAMP = "YYYYMMDDTHHMMSS"

FIRST_INSTALL_PREFIX = "C:\\Users\\%s\\Downloads\\%s\\" % (DECLARED_USER, DECLARED_BOX_FOLDER)
UPGRADE_STAGING_PREFIX = "C:\\Users\\%s\\AppData\\Local\\Temp\\%s\\image\\" % (
    DECLARED_USER, DECLARED_STAGING_FOLDER)
UPGRADE_BACKUP_PREFIX = FIRST_INSTALL_PREFIX + "vault\\updates\\backups\\%s\\" % DECLARED_APPLY_STAMP


class Destination(NamedTuple):
    name: str
    prefix: str
    #: True when every entry of the box lands under this prefix; False when only
    #: the files an upgrade actually replaces do (the applier's backup copies).
    every_entry: bool


DESTINATIONS: Tuple[Destination, ...] = (
    Destination("first install (Extract All into Downloads)", FIRST_INSTALL_PREFIX, True),
    Destination("upgrade image (unzipped into the update staging folder)", UPGRADE_STAGING_PREFIX, True),
    Destination("upgrade backup (each replaced file, inside the Studio)", UPGRADE_BACKUP_PREFIX, False),
)


def utf16_units(text: str) -> int:
    """Length as Windows counts it: UTF-16 code units, not bytes or characters."""
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def _windows_form(relative_path: str) -> str:
    return relative_path.replace("/", "\\").strip("\\")


def visible_limit(is_dir: bool = False) -> int:
    """The longest visible path (NUL excluded) Windows accepts."""
    limit = MAX_PATH_UNITS - TERMINATOR_UNITS
    return limit - DIRECTORY_RESERVE_UNITS if is_dir else limit


def studio_relative_budget(studio_root: Optional[str] = None, is_dir: bool = False) -> int:
    """The longest Studio-relative path, in UTF-16 units, that fits every
    declared destination every entry lands under (a directory: 12 fewer).

    On Windows the Studio's real location is known; when it is deeper than the
    declared destinations, it is the tighter budget.
    """
    prefix_units = max(utf16_units(d.prefix) for d in DESTINATIONS if d.every_entry)
    if studio_root is not None and os.name == "nt":
        actual = utf16_units(os.path.abspath(str(studio_root)).rstrip("\\") + "\\")
        prefix_units = max(prefix_units, actual)
    return visible_limit(is_dir) - prefix_units


def path_problems(
    entries: Iterable[Tuple[str, bool]],
    *,
    replaced: Optional[Callable[[str], bool]] = None,
) -> List[str]:
    """Every (entry, destination) pair over the Windows limit; [] is pass.

    `entries` yields (POSIX path relative to the box root, is_directory).
    `replaced(path)` says whether an upgrade replaces (and so backs up) that
    path; without it the backup destination is checked for every entry.
    """
    problems: List[str] = []
    for relative, is_dir in entries:
        rel = _windows_form(relative)
        if not rel:
            continue
        for destination in DESTINATIONS:
            if not destination.every_entry and replaced is not None and not replaced(relative):
                continue
            units = utf16_units(destination.prefix + rel)
            limit = visible_limit(is_dir)
            if units > limit:
                problems.append(
                    "%s%s: %d UTF-16 units under %s (%s), over the %d-unit limit "
                    "(%d with the terminating NUL%s)"
                    % (relative, "/" if is_dir else "", units, destination.name,
                       destination.prefix, limit, MAX_PATH_UNITS,
                       ", less 12 for a directory" if is_dir else "")
                )
    return problems


def tree_entries(root) -> List[Tuple[str, bool]]:
    """Every file, directory and link under `root`, as the zip will carry it."""
    out: List[Tuple[str, bool]] = []
    root = os.fspath(root)
    for current, dirs, files in os.walk(root):
        dirs.sort()
        for name in dirs:
            full = os.path.join(current, name)
            out.append((os.path.relpath(full, root).replace(os.sep, "/"),
                        not os.path.islink(full)))
        for name in sorted(files):
            full = os.path.join(current, name)
            out.append((os.path.relpath(full, root).replace(os.sep, "/"), False))
    return out
