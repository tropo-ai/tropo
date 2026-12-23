"""Read the text of the files a filing run just filed, once the index lock is released (f015a2ba031c, slice 2).

Filing gives a Word, PowerPoint, PDF, Excel or RTF file the state `text-unreadable`, because nothing has read its
text yet: the text cache is keyed by uid, and the uid is minted by the filing itself. Before this, a second command
(`tropo-extract-text.py sync`) had to be run, and the person was never told. Now every filing route (`continue`,
`bring`, a drop found at activation) calls `after_filing` once its outermost index lock is released:

1. the run's `Tally` names each source it filed whose type the extractor reads and whose text is not read yet:
   one born `text-unreadable`, and, in a project that names no decision list, one born with no state at all (its
   text is read and cached; no state is invented for it: Argus A230, 4297);
2. each is read, one at a time, by the extractor's one cache writer, `extract_and_cache` (the same as `sync`), with
   NO index lock held (Spotlight's importer may take up to 60 seconds a file: Argus A230, 4289). A failure is that
   file's alone: it never stops the others and never undoes the filing;
3. the text read is STAGED, and before the cache record is published it is checked again (4297): its pair still
   carries that uid and the state it was born with, the actor may still see it, and the file's bytes still hash to
   what was read. Any of those failing leaves the cache exactly as it was (a file changed during the read is said
   `changed`);
4. the survivors born `text-unreadable` move to `unchecked` through `project_check.refresh_unreadable`, the one pair
   writer;
5. the run's receipt lines are rebuilt from the states as they are after that: a source now `unchecked` gets the
   line its pass would have printed for `unchecked`; one left `text-unreadable` says why, with the retry. A checked
   decision is never touched: only a `text-unreadable` source can move.

A reading known to be partial (a workbook's cell values, a text cut at 4 MiB) is `incomplete` and never ready.
"""
from __future__ import annotations

import os
import shutil
import stat
import time
from pathlib import Path

READY, READ, INCOMPLETE, UNREAD, FAILED, CHANGED, GONE = (
    "ready", "read", "incomplete", "unread", "failed", "changed", "gone")
OUTCOMES = (READY, READ, INCOMPLETE, UNREAD, FAILED, CHANGED, GONE)
#: How the receipt's summary line names each outcome. `read`: its text is cached, and its project names no decision
#: list, so no check is due.
WORDS = {READY: "ready to check", READ: "read, no check due (no decision list)", INCOMPLETE: "incomplete",
         UNREAD: "not read", FAILED: "failed", CHANGED: "changed while read", GONE: "no longer to read"}
SUMMARY_PREFIX = "  Read after filing:"
#: The most time one read after filing spends on its files, in seconds. Spotlight's importer may take up to 60 seconds
#: a file and the files are read one at a time, so a drop of many slow ones would hold one command for as long as they
#: take; the files past the budget are left filed and unread, and `sync` reads them (independent read 2, finding 10).
BUDGET_SECONDS = 180


class LockHeld(RuntimeError):
    """The read after filing was asked for while this thread holds the Studio's index write lock: it would hold every
    other writer for as long as the reads take. Nothing is read."""


class Read:
    """What the read after filing made of one source."""

    __slots__ = ("uid", "path", "outcome", "detail", "seconds")

    def __init__(self, uid, path, outcome, detail="", seconds=0.0):
        self.uid, self.path, self.outcome, self.detail, self.seconds = uid, Path(path), outcome, detail, seconds

    def as_dict(self):
        return {"uid": self.uid, "file": self.path.name, "outcome": self.outcome, "detail": self.detail,
                "seconds": round(self.seconds, 3)}

    def __repr__(self):
        return f"Read({self.uid!r}, {self.path.name!r}, {self.outcome!r}, {self.detail!r})"


def _said(exc):
    return f"{type(exc).__name__}: {exc}".rstrip(": ")


def _extractor():
    """The extractor module the check reader uses (one instance: a test that replaces its Spotlight call replaces it
    for both)."""
    from lib.orient_stage_c import _extractor_module
    module = _extractor_module()
    if module is None or not hasattr(module, "extract_and_cache"):
        raise RuntimeError("the shipped text extractor (vault/tools/tropo-extract-text.py) could not be loaded")
    return module


def holds_index_lock(root):
    """True when this thread holds the Studio's index write lock (`index_surfaces.index_write_lock` counts its owner's
    re-entries per lock file)."""
    from lib import index_surfaces
    try:
        lock = index_surfaces._resolved(Path(root)) / index_surfaces.INDEX_LOCK_RELATIVE_PATH
        local = index_surfaces._LOCK_LOCAL
    except Exception as exc:  # noqa: BLE001 - FAIL CLOSED: a guard that cannot tell must not say "not held"
        raise RuntimeError("the read after filing could not tell whether the index lock is held here "
                           f"({_said(exc)}), so it did not run") from exc
    return bool((getattr(local, "depths", None) or {}).get(lock, 0))


def _sync_can_read(path):
    """Whether `tropo-extract-text.py sync` can read a file of this name here: not a `.pdf` or `.rtf` on a machine
    with no Spotlight."""
    from lib import project_check
    return not (Path(path).suffix.lower() in project_check.SPOTLIGHT_ONLY_SUFFIXES and shutil.which("mdimport") is None)


def _plain_file(path):
    """True for a plain file, or for nothing there at all (the extractor says `missing`); False for a link, a folder or
    anything else standing where the file was filed. `lstat`, never `stat`: a link is not followed."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return True


def _unread_detail(extractor, status, record):
    """Why a file the extractor could not read was not read, said as it is (independent read 2, finding 7): no reader
    here, a reader that did not answer, or a file no reader found any text in. Never the promise that `sync` will read
    one it cannot."""
    from lib import project_check
    if status == "empty":
        # Spotlight gave nothing AND the plain reader found no text: say both, and offer the retry only where a
        # reader that did not answer may answer later.
        if shutil.which("mdimport") is None:
            return "was not read: no text was found in it (it may be empty, or not the kind of file its name says)"
        return (f"was not read: {extractor.unread_why()}, and the plain reader found no text in it (it may be empty, "
                f"or not the kind of file its name says); {project_check.EXTRACT_TOOL} tries again")
    why = extractor.unread_why()
    if shutil.which("mdimport") is None:
        return f"was not read: {why}; a Mac reads it"
    return f"was not read: {why}; {project_check.remedy(record)}"


def _pair_now(root, uid, path, actor, due=True):
    """(record, why-not): the pair as it is now, and why it is not one to read or publish (None when it is). `due`:
    the state it must still carry is `text-unreadable`; otherwise none (a project with no decision list)."""
    from lib import pair_move, project_check
    try:
        _sidecar, _entry, record, _companion = project_check._pair(root, uid)
    except ValueError as exc:
        return None, f"it is no longer a filed source here ({exc})"
    name = record.get("source_path") or record.get("original_path")
    here = Path(str(name)) if name else None
    if here is None or (here if here.is_absolute() else Path(root) / here).resolve() != Path(path).resolve():
        return None, "its pair now names another file"
    state = record.get(project_check.STATE_KEY)
    if due and state != project_check.UNREADABLE:
        return None, f"it is {state or 'not marked'} now, not text-unreadable"
    if not due and state:
        return None, f"it is {state} now"
    try:
        # The rule filing itself applied to this actor (`pair_move.visible`): who may file a source may have it read.
        seen = uid in pair_move.visible(root, actor, [record])
    except Exception:  # noqa: BLE001 - fail closed
        seen = False
    if not seen:
        return None, "the actor may not see it now"
    return record, None


def read(root, unread, actor, executive):
    """Read each of `unread` (`project_check.Unread`, or (uid, path) pairs, which are taken as born `text-unreadable`)
    and publish what can be published. With no index lock held: LockHeld otherwise. Returns one `Read` per source, in
    order."""
    from lib import project_check
    root = Path(root)
    if holds_index_lock(root):
        raise LockHeld("the read after filing runs only once the index write lock is released")
    extractor = _extractor()
    results, survivors = [], []
    budget_ends = time.monotonic() + BUDGET_SECONDS
    for item in unread:
        if hasattr(item, "uid"):
            uid, path, due = item.uid, item.path, getattr(item, "due", True)
        else:
            uid, path, due = str(item[0]), Path(item[1]), True
        started = time.monotonic()
        if started > budget_ends:
            then = (f"{project_check.EXTRACT_TOOL} reads it" if _sync_can_read(path) else "a Mac reads it")
            results.append(Read(uid, path, UNREAD, f"was not read: the time allowed for this read ({BUDGET_SECONDS} s) "
                                                   f"was used up; {then}", 0.0))
            continue
        try:
            record, why = _pair_now(root, uid, path, actor, due)
        except Exception as exc:  # noqa: BLE001 - this file's failure alone (Metis G166, 3146)
            results.append(Read(uid, path, FAILED, _said(exc), time.monotonic() - started))
            continue
        if record is None:
            results.append(Read(uid, path, GONE, why))
            continue
        if not _plain_file(path):  # a link or folder where the file was filed: never follow it to read someone's file
            results.append(Read(uid, path, UNREAD, "was not read: it is not a plain file now (something else stands "
                                                   "where it was filed)", time.monotonic() - started))
            continue
        recorded_now = project_check._recorded_fingerprint(record)
        here = extractor.sha256_of(path) if recorded_now else None
        if here and here != recorded_now:  # not the bytes that were filed: never handed to the reader at all
            results.append(Read(uid, path, CHANGED, "changed since it was filed, so it was not read",
                                time.monotonic() - started))
            continue
        refused = {}

        def before_write(staged, uid=uid, path=path, due=due, refused=refused):
            """Before the staged text is published: the pair, its state, the actor, and the bytes it was read from."""
            now_record, gone = _pair_now(root, uid, path, actor, due)
            if gone:
                refused.update(outcome=GONE, why=gone)
                return gone
            if not os.path.lexists(path):
                refused.update(outcome=GONE, why="its file is not there now")
                return refused["why"]
            if not _plain_file(path):  # checked BEFORE anything opens it: a pipe or a device would never answer
                refused.update(outcome=CHANGED, why="changed while its text was being read, so that text was not "
                                                    "used")
                return refused["why"]
            try:
                now = extractor.sha256_of(path)
            except OSError:
                now = None
            # The bytes now, the bytes the read began on, AND the bytes the pair recorded when the file was filed are
            # one version, and the file is still a plain file (independent read 2, finding 3).
            recorded = project_check._recorded_fingerprint(now_record)
            if not now or now != staged.get("content_sha256") or (recorded and recorded != now):
                refused.update(outcome=CHANGED, why="changed while its text was being read, so that text was not "
                                                    "used")
                return refused["why"]
            return None
        try:
            outcome, status, _text = extractor.extract_and_cache(root, uid, path, executive,
                                                                 before_write=before_write)
        except Exception as exc:  # noqa: BLE001 - this file's failure alone: filing stands, the others are read
            results.append(Read(uid, path, FAILED, f"{type(exc).__name__}: {exc}".rstrip(": "),
                                time.monotonic() - started))
            continue
        seconds = time.monotonic() - started
        if outcome == "withheld":
            results.append(Read(uid, path, refused.get("outcome", GONE), refused.get("why", "not published"), seconds))
            continue
        if outcome == "missing":
            results.append(Read(uid, path, GONE, "its file is not there now", seconds))
            continue
        if outcome == "dataless":
            results.append(Read(uid, path, UNREAD, "is a cloud placeholder, not downloaded to read it", seconds))
            continue
        if outcome == "unread":
            results.append(Read(uid, path, UNREAD, _unread_detail(extractor, status, record), seconds))
            continue
        if outcome == "unreadable":
            results.append(Read(uid, path, UNREAD, "was not read: the file cannot be opened", seconds))
            continue
        if outcome in ("cached", "newer", "kept"):  # the cache already holds a current record; nothing was written
            # Nothing was read or written: the record was already current. Its pair is asked again before any move.
            try:
                record, why = _pair_now(root, uid, path, actor, due)
            except Exception as exc:  # noqa: BLE001 - this file's failure alone
                results.append(Read(uid, path, FAILED, _said(exc), seconds))
                continue
            if record is None:
                results.append(Read(uid, path, GONE, why, seconds))
                continue
        if status == extractor.INCOMPLETE:
            cached = extractor.cache_read(root, uid) or {}
            results.append(Read(uid, path, INCOMPLETE, str(cached.get("incomplete_reason") or "incomplete"), seconds))
            continue
        if status == "empty":
            results.append(Read(uid, path, UNREAD, "was read after filing and no text was found in it", seconds))
            continue
        if not due:
            results.append(Read(uid, path, READ, "its text is cached; its project names no decision list", seconds))
            continue
        results.append(Read(uid, path, READY, "", seconds))
        survivors.append(len(results) - 1)
    pending, moved, isolated = {}, set(), set()
    for index in survivors:  # one source at a time: the writer failing for one never leaves the others unmoved
        done = results[index]
        try:
            moved.update(project_check.refresh_unreadable(root, [done.uid], pending=pending))
        except Exception as exc:  # noqa: BLE001 - this file's failure alone
            done.outcome, done.detail = FAILED, f"its state could not be moved after the read ({_said(exc)})"
            isolated.add(done.uid)
    for index in survivors:
        done = results[index]
        if done.uid in isolated:
            continue
        if done.uid in moved:
            if done.uid in pending:
                done.detail = "its index row could not be refreshed and is pending; the next board render refreshes it"
            continue
        try:
            record, why = _pair_now(root, done.uid, done.path, actor)
            reason = project_check.incomplete_reason(root, done.uid, record) if record is not None else None
        except Exception as exc:  # noqa: BLE001 - this file's failure alone
            done.outcome, done.detail = FAILED, _said(exc)
            continue
        if reason:
            done.outcome, done.detail = INCOMPLETE, reason
        elif record is None:
            done.outcome, done.detail = GONE, why
        else:
            done.outcome, done.detail = FAILED, "its text was read but could not be taken as the file's text"
    return results


def _line_for(item, done, root):
    """The check line a source gets once its text was tried: None to keep the line it was born with."""
    from lib import project_check
    filing = item.filing
    retry = f"retry with: {project_check.EXTRACT_TOOL}, then {project_check.check_command(filing.project, item.uid, filing.actor)}"
    name = item.path.name
    if done.outcome == READY:
        return filing.text_for(item.uid, project_check.UNCHECKED)
    if done.outcome == INCOMPLETE:
        return filing.unreadable_text(item.uid, project_check.incomplete_text({"source_path": name}, done.detail))
    if done.outcome == FAILED:
        return filing.unreadable_text(item.uid, f"{name} could not be read after filing ({done.detail}); it stays "
                                                f"filed; {retry}")
    if done.outcome == CHANGED:
        return filing.unreadable_text(item.uid, f"{name} {done.detail}; it stays filed; {retry}")
    if done.outcome == UNREAD:
        return filing.unreadable_text(item.uid, f"its text cannot be read yet: {name} {done.detail}")
    if done.outcome == GONE:  # the state it was born with may no longer be its state: say what happened instead
        return (f"{project_check.LINE_PREFIX} {item.uid} was not read after filing: {name}: {done.detail}; list the "
                f"project's sources with: {_listing(item)}")
    return None


def summary(results, seconds):
    """The receipt's one line naming what was read after filing and how long it took."""
    groups = {}
    for done in results:
        groups.setdefault(done.outcome, []).append(done.path.name)
    parts = []
    for outcome in OUTCOMES:
        names = groups.get(outcome)
        if names:
            shown = ", ".join(names[:5]) + (" …" if len(names) > 5 else "")
            parts.append(f"{len(names)} {WORDS[outcome]} ({shown})")
    noun = "file" if len(results) == 1 else "files"
    return f"{SUMMARY_PREFIX} {len(results)} {noun} in {seconds:.1f}s: " + "; ".join(parts)


class Outcome:
    """What `after_filing` did for one route: `results` (one `Read` each), the receipt `text` rebuilt (when one was
    given), the `summary` line, and `problems` (each line it could not rebuild, said, never skipped silently)."""

    def __init__(self, results, text, summary_line, problems):
        self.results, self.text, self.summary, self.problems = results, text, summary_line, problems

    def lines(self):
        """The summary and every problem, as receipt lines."""
        return ([self.summary] if self.summary else []) + [f"{SUMMARY_PREFIX} {problem}" for problem in self.problems]


def after_filing(root, tally, actor, executive, *, receipt=None):
    """The one call every filing route makes once its outermost index lock is released. Reads `tally.unread`, then
    rebuilds the check lines from the states as they are now: in `tally.lines` (the bound of ten, the hidden count and
    the closing line kept right) and, when `receipt` (the receipt text the pass returned) is given, in it too.
    Returns an `Outcome`; with nothing to read, an empty one and the receipt unchanged."""
    if tally is None or not tally.unread:
        return Outcome([], receipt, None, [])
    started = time.monotonic()
    items = list(tally.unread)
    results = read(root, items, actor, executive)
    seconds = time.monotonic() - started
    problems, swaps = [], []
    for item, done in zip(items, results):
        new = _line_for(item, done, root)
        if new is None or item.text is None or new == item.text:
            continue  # a hidden source stays hidden: no line to rebuild
        try:
            at = tally.lines.index(item.text)
        except ValueError:
            problems.append(f"the check line of {item.uid} could not be found to say it is {done.outcome}; "
                            f"list the project's sources with: "
                            f"{_listing(item)}")
            continue
        tally.lines[at] = new
        swaps.append((item.text, new))
        item.text = new
    # The closing line, recomputed from the run's counts as they are now (a hidden source stays hidden). Only a
    # tally already closed (a pass that closes its own) has one; an open tally is closed by its caller afterwards.
    if tally.closed and tally.filing is not None and tally.closing_line is not None:
        closing = tally.filing.closing_text()
        if closing and closing != tally.closing_line and tally.closing_line in tally.lines:
            tally.lines[tally.lines.index(tally.closing_line)] = closing
            swaps.append((tally.closing_line, closing))
            tally.closing_line = closing
    text = receipt
    if receipt:
        lines = receipt.split("\n")
        for old, new in swaps:
            found = [i for i, line in enumerate(lines) if line == old]
            if len(found) != 1:
                problems.append(f"the receipt line {old.strip()[:60]!r}… was found {len(found)} times, not once; "
                                "it was not rebuilt")
                continue
            lines[found[0]] = new
        text = "\n".join(lines)
    return Outcome(results, text, summary(results, seconds), problems)


def _listing(item):
    from lib import project_check
    return project_check.listing_command(item.filing.project, item.filing.actor)


__all__ = ["after_filing", "read", "summary", "holds_index_lock", "LockHeld", "Read", "Outcome", "OUTCOMES"]
