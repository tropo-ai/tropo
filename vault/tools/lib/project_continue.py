"""`tropo-project.py --as <actor> continue <project>`: the explicit continuation of one selected project (f015fd5ec9ab).

A file a person drops into a project's `01-inbox/` was filed only by the activation of the agent whose bound home is
that project, so a project a person made was nobody's and its drops were never filed. This verb files the selected
project's drops, whoever continues it, by the rules `bring` already keeps:

- the project and the acting identity resolve as bring resolves them (`project_bring.bound_project`, `actor_of`);
- the actor must see the project, the index must be there, and the project's holds, pending moves and owner must
  allow intake (`Bring.project_reason`, bring's access rule for writing a home);
- in a shared checkout an agent syncs first and a person's call files nothing (`project_bring.sync_reason`);
- the drops are filed by the one filing function, `project_inbox.file_project`, over that one home and no other. As at
  activation, that is every loose file in the project's folder, its `01-inbox/` and anywhere else in it.

Then it renders and names the project board. Each refusal and each drop still pending is said, with a command to run
again that can work; each file intake leaves alone on purpose (a link, a `~` draft) is named with why. Nothing here
files any other project, and `board` stays a read.
"""
from __future__ import annotations

import contextlib
import re
import sys
from pathlib import Path

from lib import index_surfaces, project_bring, project_inbox, unfiled_files
from lib.project_inbox import _tool
from lib.unfiled_files import IGNORED, IGNORED_FOLDER, LINK, TEMP  # the walk lives there; these names stay here

RECEIPT = re.compile(r"^(?P<home>.+): filed (?P<filed>\d+), already governed (?P<already>\d+), "
                     r"refreshed (?P<refreshed>\d+)$")
UNRESOLVED = ("the acting identity {actor!r} does not resolve ({exc}). Name one this Studio has: an agent's name, or a "
              "person's uid or alias. If this is the concierge in a Studio set up before Po had a record, "
              "`python3 vault/tools/tropo-genesis-companions.py --studio . --po` gives Po one")
UNSEEN = ("no project you can see is named {project!r}. Name it by its folder under projects/ (list projects/ to "
          "find it), its title or its uid")


def visible_to(root, actor_uid, uid):
    """bring's visibility rule (`Bring.visible`), asked before anything about the project is said."""
    from lib import pair_move
    try:
        return pair_move.visible(root, actor_uid, [{"uid": uid}])
    except ValueError:
        return set()


def retry_command(actor, project_uid):
    """The exact command that runs this continuation again, from the Studio root."""
    return unfiled_files.continue_command(actor, project_uid)


def said(receipt, home_rel, *, more=False):
    """The lines to print for `file_project`'s receipt: as it comes, or one line when there was nothing to file and
    there is nothing `more` to say (no file left alone, none pending). None when the receipt is not a filing receipt
    (the reason the home could not be filed this time)."""
    lines = receipt.splitlines()
    first = RECEIPT.match(lines[0]) if lines else None
    if first is None:
        return None
    if not more and len(lines) == 1 and first["filed"] == "0" and first["refreshed"] == "0":
        before = int(first["already"])
        return ["no new drops: nothing is waiting to be filed in " + home_rel
                + (f" ({before} filed before)" if before else "")]
    return lines


def skipped(run):
    """[(path, why)] for each file in the home that intake leaves alone on purpose, by the walker's own rules: a link,
    a `~` or `.tmp` name, a name the Studio's ignore rules exclude, and a folder they exclude (named once, with a
    trailing `/`, its contents neither walked nor listed). Hidden files and folders and the project board are not
    named: nobody dropped those to be filed. The walk is `unfiled_files.walk_home`, which the unfiled-files warning
    reads too."""
    return unfiled_files.walk_home(run.root, run.home, run.walker, run.patterns)[1]


def failure_line(path, why):
    """One drop that could not be filed, for a person: the file, what stopped it and what to fix (Vela V92: the pass
    printed its list of failures as the program holds it)."""
    why = str(why)
    if "[Errno 13]" in why:
        return f"{path}: permission denied. Check this account can read the file and write its folder, then continue again"
    return f"{path}: it could not be filed ({why}). Fix that, then continue again"


def agent_retry(root, actor, kind):
    """Who a retry should run as: the same actor, except a person in a shared checkout, who cannot sync; then the
    concierge, an agent whose sync confirms the checkout, when this Studio has one."""
    if kind == "agent":
        return actor
    try:
        with contextlib.redirect_stdout(sys.stderr):
            _uid, slug, found = project_bring.actor_of(root, "po")
    except Exception:  # noqa: BLE001 - no concierge record: the retry names the placeholder
        return "<an agent>"
    return slug if found == "agent" else "<an agent>"


def read_after_filing(root, checks, actor_uid, slug, receipt):
    """(the receipt rebuilt, the lines to say after it): the read after filing (lib/read_after_filing), with no index
    lock held. A read that cannot run at all is said, and the filing stands."""
    from lib import read_after_filing as reading
    try:
        with contextlib.redirect_stdout(sys.stderr):
            done = reading.after_filing(root, checks, actor_uid, slug, receipt=receipt or None)
    except Exception as exc:  # noqa: BLE001 - the filing above stands either way; say it, with the retry
        return receipt, [f"{reading.SUMMARY_PREFIX} not run ({exc}); every file stays filed. Read them with: "
                         "python3 vault/tools/tropo-extract-text.py sync"]
    return (done.text if receipt else receipt), done.lines()


def run_continue(root, project, actor, *, resolve_project, renderer, emit=print):
    """Continue one project: file its home's drops, then render its board. Returns the exit code.

    Until the actor resolves and may see the project, nothing about the project is said beyond what the caller typed
    (`project`): a name that matches nothing and a project the caller may not see read alike, and the retry carries
    what was typed. The header, the uid and every reason from the project's own checks come after that."""
    typed = "  retry: " + retry_command(actor, project)
    spoken, send = [], emit

    def emit(line):  # every line said is kept: the closing check names only files no line above explains
        spoken.append(line)
        send(line)

    def refused(reason, retry=typed):
        emit(f"nothing filed: {reason}")
        emit(retry)
        return 1

    try:
        with contextlib.redirect_stdout(sys.stderr):  # every tool's chatter goes to stderr; stdout is the receipt
            actor_uid, slug, kind = project_bring.actor_of(root, actor)
    except Exception as exc:  # noqa: BLE001 - said on stdout with what to do, never only REFUSED
        return refused(UNRESOLVED.format(actor=actor, exc=exc))
    with contextlib.redirect_stdout(sys.stderr):
        try:
            uid = resolve_project(root, project, renderer, renderer.source_index(root))
        except ValueError:
            uid = None
        seen = uid is not None and uid in visible_to(root, actor_uid, uid)
    if not seen:
        return refused(UNSEEN.format(project=project))
    try:
        with contextlib.redirect_stdout(sys.stderr):
            uid, record = project_bring.bound_project(root, uid, resolve_project, renderer, verb="continue")
            run = project_bring.Bring(root, uid, record, actor_uid, slug, kind)
    except ValueError as exc:  # the caller may see this project: its own reason is theirs to read
        return refused(str(exc))
    emit(f"continue: {record.get('title') or uid} ({uid}) at {run.home_rel}")
    again = "  retry: " + retry_command(actor, uid)

    def check_folder():
        """(found, truncated, error): each file in the project's folder that intake would file and that has no
        companion record, read from the folder itself after whatever this call did. Read once: the receipt's shape
        and the closing lines both use it."""
        try:
            with contextlib.redirect_stdout(sys.stderr):
                found, truncated = unfiled_files.unfiled_in(root, run.home, run.walker, run.patterns,
                                                            limit=unfiled_files.SCAN_LIMIT)
            return found, truncated, None
        except Exception as exc:  # noqa: BLE001 - a check that cannot run is said, never read as an all-clear
            return [], False, exc

    def warn_unfiled(why, checked):
        """THE UNFILED-FILES WARNING (read-only, refuses nothing): the files `check_folder` found that no line above
        names. `why` is "waiting" when a retry line above files them, "silent" when the pass ran and nothing above
        explains them; a check that cannot run, or that stopped at the limit, says so."""
        found, truncated, error = checked
        if error is not None:
            emit(f"unfiled: could not check whether files in {run.home_rel} are still waiting ({error})")
            return
        # Receipts spell a path with the platform's separator (a backslash on Windows); match them as one spelling.
        said_above = "\n".join(spoken).replace("\\", "/")
        # A path is explained only when a line names that whole path: `a.md` is not explained by a line that names
        # `a.md.bak`, so the guess that a file is covered can never hide one.
        waiting = [path for path in found
                   if not re.search(re.escape(path) + r"(?![\w.\-])", said_above)]
        if truncated and not waiting:
            emit(f"unfiled: {run.home_rel} holds more than {unfiled_files.SCAN_LIMIT} files, so the rest were not "
                 "checked")
        for line in (unfiled_files.warning_lines(run.home_rel, uid, actor, waiting, why=why, truncated=truncated)
                     if waiting else []):
            emit(line)

    def refused_waiting(reason, retry):
        code = refused(reason, retry)
        warn_unfiled("waiting", check_folder())
        return code

    with contextlib.redirect_stdout(sys.stderr):
        reason = run.project_reason(moving=False)
    if reason:
        return refused_waiting(reason, again)
    with contextlib.redirect_stdout(sys.stderr):
        if reason is None:
            reason = project_bring.sync_reason(run)  # before the index lock, as bring syncs (AC11)
    if reason:  # a person cannot sync: the retry that can work runs as an agent
        return refused_waiting(reason, "  retry: " + retry_command(agent_retry(root, actor, kind), uid))
    from lib.project_check import Tally
    checks = Tally(pass_closes=True)  # the pass closes it as before; kept here to read what it filed (f015a2ba031c)
    with contextlib.redirect_stdout(sys.stderr), index_surfaces.index_write_lock(root):
        reason = run.project_reason(moving=True)  # after the sync and under the lock, as bring checks again
        pending, receipt = [], ""
        if reason is None:
            try:
                receipt = project_inbox.file_project(root, run.home, actor_uid, slug, None, checks=checks)
            except (Exception, SystemExit) as exc:  # noqa: BLE001 - said, with the retry, never swallowed
                failures = [failure_line(*one) for one in getattr(exc, "failed", ())]
                pending.extend(failures or [str(exc) or type(exc).__name__])
                receipt = getattr(exc, "receipt", "")  # what the pass filed before it failed, with its uid lines
            left = skipped(run)
    if reason:
        return refused_waiting(reason, again)
    # The lock is released: read the text of what this pass filed, then say each source as it is now (slice 2).
    receipt, read_lines = read_after_filing(root, checks, actor_uid, slug, receipt)
    checked = check_folder()
    # `no new drops: nothing is waiting` is said only when the folder agrees; otherwise the full receipt is shown.
    lines = said(receipt, run.home_rel, more=bool(left or pending or checked[0] or checked[1] or checked[2])) \
        if receipt else []
    if lines is None:  # not a filing receipt: the reason this home could not be filed this time
        pending.append(receipt)
        lines = []
    held = [line.strip()[len("Held "):] for line in lines if line.strip().startswith("Held ")]
    lines = [line for line in lines if not line.strip().startswith("Held ")]
    for line in lines:
        emit(line)
    for line in read_lines:
        emit(line)
    for path, why in left:
        emit(f"not filed: {path}: {why}")
    pending = [*held, *pending]
    for reason in pending:
        emit(f"still pending: {reason}")
    retrying = bool(pending or any(line.lstrip().startswith("Deferred:") for line in lines))
    if retrying:
        emit(again)
    warn_unfiled("waiting" if retrying else "silent", checked)
    code = 1 if pending else 0
    try:
        with contextlib.redirect_stdout(sys.stderr):
            board = _tool("81e168d6").render_local_board(root, uid)
        emit(f"board: {board['target']}")
        offer = _older_readings_offer(root, board.get("target"))
        if offer:
            emit(offer)
    except Exception as exc:  # noqa: BLE001 - the board is derived; the filing above stands either way
        emit(f"board: not rendered ({exc})")
    return code


def _older_readings_offer(root, target):
    """The board's one sentence counting older workbook readings and asking before reading again (the architect 4338),
    repeated in the closing note: taken from the board just rendered, so nothing is read again to say it."""
    if not target:
        return None
    path = Path(str(target))
    path = path if path.is_absolute() else Path(root) / path
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    from lib import project_check
    said = [line for line in text.splitlines() if project_check.OFFER_MARKER in line]
    return said[0].strip() if said else None
