"""Paths no step may file or adopt while an operation holds them (f015d8ac0dc6 AC10 as amended; task f015dffae733;
the bring journal's open batches, f0153d07e8cd repair round 3).

`held_paths(project_home, studio)` is {studio-relative path: reason}: every path an operation of that project holds.
Each step that files or adopts a new file in a project asks it before it decides, skips a held path and names it, with
its reason, in its own receipt. The key is the whole studio-relative path: a file of the same name elsewhere is not
held.

THE SOURCES are registered in `_sources()`, the one place to add one: a source reads its own record under the
project's `.tropo-studio/` and returns the paths it holds. There are two:
- the milestone journal (`project_milestones.open_targets`): an operation with no closing line holds its target and its
  staging files until the same `milestone` command finishes it or `--abandon` closes it;
- the bring journal (`project_bring.open_holds`, f0153d07e8cd): a batch with no closing line holds the source of every
  file it has not yet moved (a new file at a moved file's old path is not its) and every destination it has not
  released, until the same `bring` command finishes it. Its sources lie outside the project, so asked of the Studio
  root it holds the open batches' sources of every project.
A closed line, or no journal, holds nothing.

A record a source cannot read raises `Unreadable`, whose text is the warning the caller prints. The caller files
nothing in THAT project this time (never the whole Studio), because it cannot tell which of its paths are held.

THE OPERATION'S OWN PATHS. The step finishing an operation moves and files the very paths its line holds from every
other step. While it does, it says so with `own(<its line id>)`, and a source leaves that line's paths out of what it
returns, in this process and only inside the block: every other line's holds, the milestone's among them, still apply.
"""
from __future__ import annotations

import contextlib
import contextvars
from pathlib import Path


class Unreadable(ValueError):
    """A hold record that cannot be read. Its text names the project, the record, the reason, what the caller did (it
    filed nothing in that project) and how to file anyway."""


_OWN = contextvars.ContextVar("held_paths_own", default=frozenset())


@contextlib.contextmanager
def own(*operations):
    """Inside the block, the operations named (by journal line id) are the caller's own: their holds do not hold it."""
    token = _OWN.set(_OWN.get() | frozenset(operations))
    try:
        yield
    finally:
        _OWN.reset(token)


def owned():
    """The operations whose holds the running step is finishing itself (`own`)."""
    return _OWN.get()


def _sources():
    from lib import project_bring, project_milestones, project_revisions
    return (project_milestones.open_targets, project_bring.open_holds, project_revisions.open_targets)


def held_paths(project_home, studio, actor=None) -> dict:
    """{studio-relative path: reason} for every path an operation of the project at `project_home` holds. `actor` is the
    slug of whoever asks, when the step knows it: a reason that names a command to clear the hold then names it with
    `--as <actor>`, so it runs as printed (f0159a1ef4a2); without one the command is the same without `--as`."""
    held = {}
    for source in _sources():
        held.update(source(Path(project_home), Path(studio), actor))
    return held


def _notice_sources():
    from lib import project_milestones
    return (project_milestones.open_notices,)


def held_notices(project_home, studio, actor=None) -> dict:
    """{studio-relative path: reason} for the holds an activation's receipt names even when nothing is on disk at the
    path: one per open operation, by its target, never its staging files (the amended AC10 evidence: when an ordinary
    activation intervenes, its receipt names the hold). The sources are registered beside `_sources`."""
    notices = {}
    for source in _notice_sources():
        notices.update(source(Path(project_home), Path(studio), actor))
    return notices


class Holds:
    """`held_paths` for a walk over any root: a file is asked of every folder between the Studio and the file, each
    folder read once per walk."""

    def __init__(self, studio, actor=None):
        self.studio = Path(studio).resolve()
        self.actor = actor
        self.folders = {}

    def of(self, path):
        """(studio-relative path, reason) for `path`, the reason None when nothing holds it. Raises `Unreadable` when a
        folder above it keeps a hold record that cannot be read."""
        path = Path(path)
        path = (path if path.is_absolute() else self.studio / path).parent.resolve() / path.name
        try:
            relative = path.relative_to(self.studio).as_posix()
        except ValueError:
            return None, None  # outside the Studio tree: no project of this Studio holds it
        folder, chain = path.parent, []
        while True:
            chain.append(folder)
            if folder == self.studio or folder.parent == folder:
                break
            folder = folder.parent
        for folder in reversed(chain):
            if folder not in self.folders:
                try:
                    self.folders[folder] = held_paths(folder, self.studio, self.actor)
                except Unreadable as exc:
                    self.folders[folder] = exc
            found = self.folders[folder]
            if isinstance(found, Unreadable):
                raise found
            if relative in found:
                return relative, found[relative]
        return relative, None
