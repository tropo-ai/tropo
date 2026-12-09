"""Files in a project's folder that are not filed yet: the unfiled-files warning.

A person drops a file into a project's folder (its `01-inbox/` or anywhere else in it) and, until someone continues
the project, nothing files it. An unfiled file has no record, so no check can ever mark it and nothing says it was
missed. This module notices, in code, which files those are, and says in one instruction what files them. It is
read-only and it refuses nothing: the status report prints `advisory_lines` (a section named `unfiled files`), and
`tropo-project.py continue` prints `warning_lines` for any file it leaves waiting.

What counts. A file is unfiled when it is a regular file in the project's folder, intake would try to file it, and it
has no companion record (`.tropo-studio/<name>.tropo.md`, the test intake itself uses for "filed before"). A file
intake leaves alone on purpose (a link, a `~` or `.tmp` draft, an `.tropoignore` match, a hidden name, the project
board) is not unfiled: no command files it, so `continue` names it, with why, and this module does not.

What it says. One command: `tropo-project.py --as <actor> continue "<project folder>"`. `bring` is for a file that is
outside the project (it refuses one already in the folder), and `continue` files every unfiled file in the folder, the
named ones among them.

`walk_home` is the one walk of a project folder; `project_continue.skipped` reads the same walk, so what continue
calls "left alone" and what this calls "not unfiled" cannot differ. Intake's own walk (`pair_move.user_files`) is a
third copy of these rules: it also prunes a nested project and skips a path an open operation holds. The nested
project is pruned here too (its files are its own project's); a held path is not, so `continue` may explain a file
with a `still pending:` line that this module counts as unfiled (the closing check never repeats it).

Known edges, filed as follow-ups rather than built (the brief's smallest version): the status applies no visibility
rule (a project the actor may not see is still listed), a folder copied in with another project's hidden records reads
as filed, and a file the move pass will not file (ambiguous, drifted, held) is still told "run continue", which
explains it instead.
"""
from __future__ import annotations

import os
from pathlib import Path
import shlex

LINK = "a link; intake never follows a link. Put the file itself here instead, then continue again"
TEMP = ("intake never files a name that begins with ~ or ends in .tmp (a draft or lock file); rename it if it is "
        "meant to be filed, then continue again")
IGNORED = "this Studio's ignore rules (.tropoignore) exclude it, so nothing files it"
IGNORED_FOLDER = ("this Studio's ignore rules (.tropoignore) exclude this folder, so nothing in it is filed; remove "
                  "the rule or move the files out of it, then continue again")

#: Files visited in one project folder before the walk stops and says the count is a lower bound. A folder of
#: thousands of files (a mounted archive) must not slow every boot; the stop is said, never silent.
SCAN_LIMIT = 5000
#: What one line or section names before it says "and N more".
NAMES_SHOWN = 5
PROJECTS_SHOWN = 5


def _front(path):
    from lib import project_inbox
    return project_inbox._front(path)


def continue_command(actor, project):
    """The exact command that continues `project` (a folder name under projects/, or a uid) as `actor`, from the
    Studio root."""
    words = ["python3", "vault/tools/tropo-project.py"]
    if actor:
        words += ["--as", actor]
    words += ["continue"]
    if project.startswith("-"):
        words += ["--"]  # a folder named like a flag is still a name, never an option
    return " ".join(shlex.quote(word) for word in [*words, project])


def walk_home(root, home, walker, patterns, *, limit=None, strict=False):
    """Walk one project folder by the walker's own rules. Returns (candidates, left, truncated):

    - candidates: every regular file intake would try to file (Paths, sorted within each folder);
    - left: [(path relative to the Studio root, why)] for each file or folder intake leaves alone on purpose by those
      rules: a link, a `~` or `.tmp` name, a name the ignore rules exclude, and a folder they exclude (named once, with
      a trailing `/`, its contents neither walked nor listed). Hidden files and folders, the project board and the
      legacy sidecar folder are in neither list: nobody dropped those to be filed;
    - truncated: True when `limit` files were visited and the walk stopped there.

    A folder that cannot be read is skipped by `os.walk` without a word; with `strict` it raises instead, so a caller
    that reports on the folder can say "could not check" and never read the silence as "nothing unfiled".

    A project's intake applies the explicit rules only (`kernel=False`: the walker scans a selected batch), so a
    kernel-named folder is filed there, and an explicitly ignored one is named once and never walked."""
    from lib import legacy_home, pair_move
    root, home = Path(root), Path(home)
    candidates, left, visited = [], [], 0

    def unreadable(exc):
        raise exc
    for directory, dirs, files in os.walk(home, followlinks=False, onerror=unreadable if strict else None):
        here = Path(directory)
        keep = []
        for name in sorted(dirs):
            if name.startswith(".") or name == legacy_home.LEGACY_SIDECARS:
                continue  # hidden: quiet, as the walker leaves it
            if (here / name).is_symlink():
                left.append(((here / name).relative_to(root).as_posix(), LINK))
            elif walker.matches_ignore(name, True, patterns, kernel=False):
                left.append(((here / name).relative_to(root).as_posix() + "/", IGNORED_FOLDER))
            elif pair_move.nested_project(root, here / name):
                continue  # a project of its own: intake never walks into it, and its files are its own project's
            else:
                keep.append(name)
        dirs[:] = keep
        for name in sorted(files):
            path = here / name
            if name.startswith(".") or name.endswith(".tropo.md") or walker.is_project_board(path, root):
                continue
            visited += 1
            if limit is not None and visited > limit:
                return candidates, left, True
            why = (LINK if path.is_symlink() else TEMP if name.startswith("~") or name.endswith(".tmp")
                   else IGNORED if walker.matches_ignore(name, False, patterns, kernel=False) else None)
            if why:
                left.append((path.relative_to(root).as_posix(), why))
            elif path.is_file():
                candidates.append(path)
    return candidates, left, False


def unfiled_in(root, home, walker, patterns, *, limit=None):
    """([path relative to the Studio root of each unfiled file], truncated) for one project folder."""
    from lib import pair_move
    candidates, _, truncated = walk_home(root, home, walker, patterns, limit=limit, strict=True)
    root = Path(root)
    found = [path.relative_to(root).as_posix() for path in candidates
             if not os.path.lexists(pair_move.sidecar(path))]
    return found, truncated


def project_folders(root):
    """[Path] of each folder directly under projects/ that carries a folder marker. Whether the marker says it is a
    project is read by the caller, one folder at a time (`project_marker`), so one unreadable marker cannot hide the
    rest. A symlinked folder or marker is not followed."""
    projects = Path(root) / "projects"
    found = []
    if not projects.is_dir() or projects.is_symlink():
        return found
    for folder in sorted(projects.iterdir()):
        marker = folder / ".tropo-studio/.tropo-folder.md"
        if not folder.is_symlink() and folder.is_dir() and marker.is_file() and not marker.is_symlink():
            found.append(folder)
    return found


def project_marker(folder):
    """The folder marker's front matter when it says the folder is a project (the shape
    `project_inbox._project_home` binds), else None. Raises when the marker cannot be read."""
    marker = _front(Path(folder) / ".tropo-studio/.tropo-folder.md")
    return marker if marker.get("type") == "project" else None


def _names(paths, home_rel=None):
    """The paths a line names: relative to the project folder when given, five at most, then 'and N more'."""
    shown = [path[len(home_rel) + 1:] if home_rel and path.startswith(home_rel + "/") else path
             for path in paths[:NAMES_SHOWN]]
    more = len(paths) - len(shown)
    return ", ".join(shown) + (f", and {more} more" if more > 0 else "")


def _count(n, truncated=False):
    return f"{'at least ' if truncated else ''}{n} file{'s' if n != 1 else ''}"


def token_for(folder, marker):
    """What a printed command names the project by: its uid when the marker holds one (a folder name can match two
    projects, or none yet, and can look like a flag), else the folder name."""
    from lib import governed_path
    uid = str(marker.get("uid") or "")
    return uid if governed_path.is_governed_uid_shape(uid) else Path(folder).name


def scan(root):
    """([(folder name, home_rel, [unfiled paths], truncated, token)], [what could not be read]) over the project
    folders. A project whose walk stopped at SCAN_LIMIT is returned even with no unfiled file found so far (a partial
    check is never an all-clear). One project that cannot be read, its marker included, is named in the second list
    and the rest are still checked."""
    from lib import project_inbox
    root = Path(root)
    walker = project_inbox._tool("tropo-import-walker")
    patterns = walker.parse_tropoignore(root)
    found, unreadable = [], []
    for folder in project_folders(root):
        try:
            marker = project_marker(folder)
            if marker is None:
                continue
            paths, truncated = unfiled_in(root, folder, walker, patterns, limit=SCAN_LIMIT)
        except Exception as exc:  # noqa: BLE001 - this project is named, the others are still checked
            unreadable.append(f"{folder.name} ({type(exc).__name__}: {exc})")
            continue
        if paths or truncated:
            found.append((folder.name, folder.relative_to(root).as_posix(), paths, truncated,
                          token_for(folder, marker)))
    return found, unreadable


def advisory_lines(root, actor=None):
    """The status report's `unfiled files` section: one entry per project that has unfiled files, each naming a few
    of them and the one command that files them; nothing when there are none. Never raises for a project it cannot
    read: that project is named on its own line, so the silence is not mistaken for an all-clear."""
    found, unreadable = scan(root)
    lines = []
    for name, home_rel, paths, truncated, token in found[:PROJECTS_SHOWN]:
        if not paths:
            lines.append(f"  {home_rel}: more than {SCAN_LIMIT} files, so only the first were checked and none of "
                         "those is unfiled; the rest were not looked at.")
            continue
        more = f"; more than {SCAN_LIMIT} files, so the rest were not looked at" if truncated else ""
        lines.append(f"  {home_rel}: {_count(len(paths), truncated)} not filed yet ({_names(paths, home_rel)}{more}).")
        lines.append(f"    To file {'it' if len(paths) == 1 else 'them'}, run: {continue_command(actor or 'po', token)}")
    if len(found) > PROJECTS_SHOWN:
        lines.append(f"  and {len(found) - PROJECTS_SHOWN} more project(s) with files not filed yet.")
    for what in unreadable:
        lines.append(f"  [WARN] could not check {what}; this project is NOT an all-clear.")
    return lines


def warning_lines(home_rel, project, actor, waiting, *, why, truncated=False):
    """The lines `continue` prints for files it left unfiled. `waiting` is the unfiled paths (relative to the Studio
    root); `why` is "waiting" (a reason above stopped the pass or left a drop pending: the retry line above files
    them once it is fixed) or "silent" (the pass ran and no line above explains them). `truncated`: the walk stopped
    at SCAN_LIMIT, so the count is a lower bound."""
    count = _count(len(waiting), truncated)
    names = _names(waiting, home_rel)
    plural = len(waiting) != 1 or truncated
    if why == "waiting":
        return [f"unfiled: {count} in {home_rel} {'wait' if plural else 'waits'} to be filed: {names}. "
                "The retry above files them once its reason is fixed."]
    return [f"unfiled: {count} in {home_rel} {'are' if plural else 'is'} still not filed, and no line "
            f"above says why: {names}.",
            f"  Run it again: {continue_command(actor, project)}. If they are listed again, tell whoever looks "
            "after this Studio."]
