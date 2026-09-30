"""What a waiting working-list row waits on, read from its handle (v1.102 C3, f01507b9f314 AC8).

A row's `item_handle` names the operation it depends on: an sa activation record, or a boot
run. `read(root, path)` says where that operation stands, in one of seven states, and always
returns the whole tuple `{state, format, evidence_line}`:

    finished             the operation's own record says it is done
    failed               its last task-status line is [FAILED]
    closed-without-done  its channel closed ([SHUTDOWN]) without a [DONE]
    open                 no terminal marker yet; whether it still runs is not observable
    absent               the path does not exist
    unreadable           the path exists and reading it raised (the error is named)
    unrecognised         any other path or format: named, never guessed

THE FORMAT IS DECIDED BY THE PATH ALONE, never by the content:
  * an sa activation record is a file at `agents/sa/sa.<class>/activation-log/<name>.md`;
  * a boot run is a folder directly under `playbook-runs/` named
    `agent-activation-<agent>-<gen>-<YYYY-MM-DD>`, or that folder's `run.jsonl`.
The run pattern is RESTATED here, not imported: it is the name `tropo-boot-run.py`'s `open`
writes (`run_folder_name`), and that tool's own `RUN_DIR_RE` has no reader anywhere, so an
import would bind this reader to a constant its owner never exercises. C3's boot-run test
writes its runs through the real tool, which catches a divergence. Every other path, an
agent-retire run included (they come in more than one shape, and tropo-boot-run.py creates
none of them), is `unrecognised`: a waiting row may name one, and it says check before
re-running, never finished.

HOW A RECORD IS READ: whole, by line-anchored markers, the LAST task-status line deciding.
[PENDING], [IN-PROGRESS], [DONE] and [FAILED] are task-status lines; [QUERY], [RESPONSE] and
[SHUTDOWN] are channel lines and are skipped when finding the terminal task state, as are
other tags ([RATIFIED], [FINDING ...]). A marker counts only at the start of a line, so
"[RESPONSE] Terminate on [SHUTDOWN] only." is a [RESPONSE] line and not a shutdown. Real
records put [SHUTDOWN] mid-file, followed by parent dispositions (57 of 517 on 2026-09-28
carry more than 400 bytes after it), so the whole file is read, never a tail.

A run's rows are parsed as JSON, never text-matched: 9 activation runs write the complete
row in compact JSON. A timeout never proves an operation ended (f01582d39305 section 5, case
3), so nothing here reads a modification time.
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

FINISHED = "finished"
FAILED = "failed"
CLOSED_WITHOUT_DONE = "closed-without-done"
OPEN = "open"
ABSENT = "absent"
UNREADABLE = "unreadable"
UNRECOGNISED = "unrecognised"
STATES = (FINISHED, FAILED, CLOSED_WITHOUT_DONE, OPEN, ABSENT, UNREADABLE, UNRECOGNISED)

SA_RECORD = "sa-activation-record"
BOOT_RUN = "boot-run"

#: The folder name tropo-boot-run.py's `open` writes (run_folder_name), restated (see above).
BOOT_RUN_DIR = re.compile(r"^agent-activation-(.+)-([^-]+)-(\d{4}-\d{2}-\d{2})$")

TASK_STATUS_MARKERS = ("[PENDING]", "[IN-PROGRESS]", "[DONE]", "[FAILED]")
SHUTDOWN = "[SHUTDOWN]"

#: What a recovery report says beside every state but `finished`.
CHECK_FIRST = "check before re-running"


def _result(state: str, fmt: str | None, evidence: str) -> dict:
    return {"state": state, "format": fmt, "evidence_line": evidence}


def classify(path) -> str | None:
    """The handle's format from its (root-relative) path alone, or None."""
    parts = PurePosixPath(str(path)).parts
    if (len(parts) == 5 and parts[0] == "agents" and parts[1] == "sa"
            and parts[2].startswith("sa.") and parts[3] == "activation-log"
            and parts[4].endswith(".md")):
        return SA_RECORD
    if len(parts) in (2, 3) and parts[0] == "playbook-runs" and BOOT_RUN_DIR.match(parts[1]):
        if len(parts) == 2 or parts[2] == "run.jsonl":
            return BOOT_RUN
    return None


def read(root, path) -> dict:
    """Where the operation named by `path` stands. Never raises."""
    handle = str(path or "").strip()
    pure = PurePosixPath(handle)
    if not handle:
        return _result(UNRECOGNISED, None, "no handle given")
    if pure.is_absolute() or ".." in pure.parts or handle.startswith("~"):
        return _result(UNRECOGNISED, None,
                       f"{handle}: a handle is a path under the Studio root; this one leaves "
                       f"it, so it was not opened")
    fmt = classify(pure)
    if fmt is None:
        return _result(UNRECOGNISED, None,
                       f"{handle}: not an sa activation record or an activation boot run; "
                       f"its state is not read from here")
    target = Path(root) / pure
    try:
        if fmt == SA_RECORD:
            return _read_record(target, handle)
        return _read_boot_run(target if pure.name == "run.jsonl" else target / "run.jsonl",
                              handle)
    except OSError as exc:  # a stat that raises (EACCES) is a read that raised
        return _result(UNREADABLE, fmt, f"{handle}: {type(exc).__name__}: {exc}"[:300])


def _read_record(target: Path, handle: str) -> dict:
    if not target.exists():
        return _result(ABSENT, SA_RECORD, f"{handle}: no such record")
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _result(UNREADABLE, SA_RECORD, f"{handle}: {type(exc).__name__}: {exc}"[:300])
    last_status = last_shutdown = None
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith(TASK_STATUS_MARKERS):
            last_status = (number, line)
        elif line.startswith(SHUTDOWN):
            last_shutdown = (number, line)
    if last_status and last_status[1].startswith("[DONE]"):
        return _result(FINISHED, SA_RECORD, _cite(handle, last_status))
    if last_status and last_status[1].startswith("[FAILED]"):
        return _result(FAILED, SA_RECORD, _cite(handle, last_status))
    if last_shutdown:
        return _result(CLOSED_WITHOUT_DONE, SA_RECORD, _cite(handle, last_shutdown))
    return _result(OPEN, SA_RECORD, _cite(handle, last_status) if last_status
                   else f"{handle}: no task-status line and no [SHUTDOWN] yet")


def _read_boot_run(journal: Path, handle: str) -> dict:
    if not journal.exists():
        return _result(ABSENT, BOOT_RUN, f"{handle}: no run.jsonl")
    try:
        text = journal.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _result(UNREADABLE, BOOT_RUN, f"{handle}: {type(exc).__name__}: {exc}"[:300])
    last = None
    for number, line in enumerate(text.splitlines(), 1):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            last = (number, line)
            if row.get("run_status") == "complete":
                return _result(FINISHED, BOOT_RUN, _cite(handle, (number, line)))
    return _result(OPEN, BOOT_RUN, _cite(handle, last) if last
                   else f"{handle}: no parseable row yet")


def _cite(handle: str, found: tuple) -> str:
    number, line = found
    return f"{handle}:{number}: {line.strip()[:200]}"


def sentence(result: dict) -> str:
    """One line for a recovery report. Every state but finished says check before re-running."""
    state = result.get("state")
    evidence = result.get("evidence_line") or ""
    if state == FINISHED:
        return f"handle finished ({evidence})"
    words = {
        FAILED: "handle FAILED",
        CLOSED_WITHOUT_DONE: "handle closed without a [DONE]",
        OPEN: "handle open, no terminal marker yet",
        ABSENT: "handle ABSENT",
        UNREADABLE: "handle UNREADABLE",
        UNRECOGNISED: "handle unrecognised",
    }.get(state, f"handle state {state!r}")
    return f"{words} ({evidence}): {CHECK_FIRST}"


#: A waiting row that names no handle: the shape of every live waiting row on 2026-09-28.
NO_HANDLE = f"waiting, no handle recorded: {CHECK_FIRST}"
