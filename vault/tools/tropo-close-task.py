#!/usr/bin/env python3
"""
---
uid: f0154d58c2ec
title: tropo-close-task — close a task by its capsule's move, in one write, with its own clock
name: tropo-close-task
type: tool
status: active
owner: talos
domain: "Close a governed task by the task capsule's own lifecycle move: one front-matter write stamping closed_at from the tool's clock, closed_by, evidence and a fresh close_change_id, an index refresh, then one tropo.task.closed event naming the task as its work."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-close-task.py <uid> --resolution done|rejected|cancelled --as <agent> [--verifier V] [--approver A] [--evidence REF]... [--note TEXT] [--verdicts FILE] | <uid> --show-criteria | <uid> --record-verdicts FILE --as <checker> [--to AGENT]"
script_path: vault/tools/tropo-close-task.py
destructive: false
governance_category: work-management
created: 2026-09-28
created_by: talos-t99
governed_by: 8dd772a0
extraction_scope: ship
---

Dev-spec `f0153c38450b` (v1.102 spec B), test-spec `f0151c8939a0`, run `f0159214359b`.

WHY THIS TOOL EXISTS: closers typed `closed_at` themselves, and got it wrong (on 2026-09-28,
223 of 421 closed tasks carried none, and two Argus generations typed it wrong in two days).
Here the close is the capsule's move, executed: the move is read from the task capsule's
lifecycle_machine, never from a private list; `closed_at` comes from this tool's clock and no
flag takes a time; the whole record is written once, by one `os.replace`; the index follows
the write; then exactly one `tropo.task.closed` carries the task as its work.

WHAT IT NEVER DOES: it writes no event for a close it did not make. A task closed by hand is
reported and nothing is back-filled, because the bus never edits or deletes an event and a
back-fill would put a close nobody made on it under the re-runner's name and this tool's
clock. A lost event of a close it DID make is re-sent only by that close's maker, from what
the close stored in its generated section, never from the front matter as it now reads.

A DONE CLOSE FROM new OR accepted (task f0158ee57013, option 2): the machine declares close-done
only from active, and the crew builds, verifies and lands most tasks while they read new. So a
done close from an earlier state executes the moves the machine requires on the way, in the same
one write: the one shortest chain of forward, resolution-free moves to a state that declares the
close (from new: accept, start; from accepted: start). The closer is the acceptor: accept's
acceptance-record gate appends one accepted_by record for the closer (its principal uid, else
its party uid), with date_accepted and date_completed both the close's own UTC date; an implied start with no
live record to be its processor appends the same record. The moves are named in the generated
section and the event (implied_moves), never silently. Being the accept move, the implied accept
sets owner to the closer's slug when the task has none, and never overwrites one. A cancel or a
reject implies nothing, and a move whose gate this tool cannot record, or that the machine keeps
for a principal, refuses the close. At any done close every live acceptance record is completed
in the same write, because closed done is all processors completed (capsule Check 21): the
closer's own, by whatever spelling names it, simply; another agent's with a note that the close
ended it, and a warning line per record. Both rulings are Argus A204's, 2026-09-29. The
rewritten front matter must read back exactly as the close meant it, or nothing is written.

WHO CLOSES: an agent, never a person by name (Mike's ruling on RB7, 2026-09-28). The tool runs
in an agent's session and cannot tell who typed --as, so a person's name there would put a
close they never ran on the append-only bus, filed as an agent's. A close made at a person's
word is the agent's close, and names them: --as <agent> --approver <their principal uid>
--note "<their words>". A person closing by their own hand uses the cockpit.

Exit codes: 0 done, or nothing to do (a retry of a close that is recorded, or a hand close);
2 refused, nothing written; 3 the record is written and its event is not. Exit 3 prints the
re-run: the same command, by the same agent, sends the lost event and exits 0. The same re-run
by any other agent writes nothing, names the maker and exits 3 again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO / "vault" / "tools"))
# The shared identity resolver, imported at module level and never inside try/except, as the
# validator imports it (tropo-validate.py:153; d996b941 AC-L0c-fail): a Studio where it cannot
# be imported stops this tool before it reads or writes anything (Argus A202's ruling RB8).
sys.path.insert(0, str(STUDIO / ".tropo" / "scripts"))
from lib._identity import _get_principal_class, _resolve_principal_uid  # noqa: E402
from lib._identity import _is_active_principal, _load_fm  # noqa: E402
from lib import event_identity, event_types, governed_path, release_pages_signal  # noqa: E402
from lib import task_checks  # noqa: E402
from lib.lifecycle_machine import parse_capsule_lifecycle_machine  # noqa: E402

import yaml  # noqa: E402

TASK_CLOSED = "tropo.task.closed"
REFUSED_EXIT = 2
#: The record is written and its event is not, or a re-send this caller may not make.
EVENT_NOT_RECORDED_EXIT = 3
TASK_CAPSULE = STUDIO / "vault" / "capsules" / "tropo-task.capsule.md"
SECTION_HEADING = "## Closed by tropo-close-task.py — "
#: Every data key of tropo.task.closed, each present on every event (item 2). implied_moves is
#: the eleventh (f0158ee57013), a list, empty when the close implied none.
EVENT_KEYS = ("work", "resolution", "closed_at", "closed_by", "verifier", "approver", "evidence",
              "note", "headline", "close_change_id", "implied_moves")
#: What the generated section stores, one JSON-encoded value per line (item 1).
SECTION_KEYS = ("close_change_id", "move", "implied_moves", "resolution", "closed_at", "closed_by",
                "verifier", "approver", "evidence", "note", "headline",
                # v1.106 item 9 (f01596a5e382): the criteria as read, what checked them, one
                # recorded verdict per criterion, and one sentence per gap. The record only: the
                # event carries none of it but the counts and the checker, in its headline.
                "checks", "criteria", "verdicts", "check_gaps")
#: The gates of the moves a done close may imply, and what each records (f0158ee57013 option 2):
#: acceptance-record appends the closer's accepted_by record; processor-start needs a live record
#: as its processor, and where none is live the closer's record is appended as that processor.
#: A move behind any other gate, or kept for a principal, cannot be implied.
IMPLIED_GATES = ("acceptance-record", "processor-start")
#: The one resolution that implies taking the work on: a reject or a cancel never does.
IMPLYING_RESOLUTION = "done"
#: The capsule's own skip clause for a close without a verifier (tropo-task.capsule.md :323).
VERIFIER_SKIP_CLAUSE = ("Verification may be skipped if capsule-rule or work-item class doesn't "
                        "mandate it")


class Refusal(Exception):
    """Refused before anything was written: the message says why, and the exit is 2."""


def warn(text: str) -> None:
    print(f"WARN: {text}", file=sys.stderr)


# ── the record ──────────────────────────────────────────────────────────────

def resolve_record(uid: str) -> Path:
    try:
        path = governed_path.resolve_governed_path(uid, STUDIO)
    except Exception as exc:  # noqa: BLE001 - every lookup failure is a refusal with its reason
        raise Refusal(f"{uid} does not resolve to a governed record ({type(exc).__name__}: {exc})")
    if path is None:
        raise Refusal(f"{uid} resolves to no governed record in this Studio")
    return path


def split_record(text: str) -> tuple[list[str], str]:
    """(front-matter lines, the rest from the closing fence on)."""
    if not text.startswith("---\n"):
        raise Refusal("the record has no front matter")
    end = text.find("\n---\n", 3)
    if end < 0:
        end = text.find("\n---", 3)
        if end < 0 or text[end + 4:].strip():
            raise Refusal("the record's front matter never closes")
    return text[4:end].split("\n"), text[end:]


def parse_front_matter(lines: list[str]) -> dict:
    try:
        data = yaml.safe_load("\n".join(lines)) or {}
    except yaml.YAMLError as exc:
        raise Refusal(f"the record's front matter is not YAML ({exc})")
    if not isinstance(data, dict):
        raise Refusal("the record's front matter is not a mapping")
    return data


def _entries(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    """Top-level entries: (key, its lines), a key line plus every line after it up to the next
    top-level key: its indented or list lines, a flow value's closing bracket, and any comment
    or blank line inside or after it. (None, [line]) only before the first key. A column-0
    comment inside a block list used to split the entry and orphan the rows after it, and a
    rewrite then wrote those rows twice (review of f0158ee57013, sa.skeptic 232)."""
    out: list[tuple[str | None, list[str]]] = []
    for line in lines:
        match = _KEY_LINE.match(line)
        if match:
            out.append((match.group("q") or match.group("k"), [line]))
        elif out and out[-1][0] is not None:
            out[-1][1].append(line)
        else:
            out.append((None, [line]))
    return out


#: A top-level key line: any column-0 key a YAML mapping allows, dotted, quoted, digit-led and
#: the merge key included, followed by ':' and a space or the line's end (review round 2, n1:
#: a narrower pattern folded `tropo.version: 2` into the entry above it). A line that opens with
#: a comment, a list dash or a flow bracket is never a key.
_KEY_LINE = re.compile(r"""^(?:(['"])(?P<q>.+?)\1|(?P<k>[^\s#\-\[\]{},&*!|>'"%@`][^:]*?))\s*:(?:\s|$)""")


def rewrite_front_matter(lines: list[str], fields: dict, rows_verbatim: bool = True) -> list[str]:
    """The front matter with each of `fields` set, its old entry replaced in place and a key the
    record lacks appended. The old entry's full-line comments and blank lines are carried after
    the new value. Values are written as JSON, which YAML reads as the same value, so a note
    with a newline or a colon survives a strict parse. accepted_by keeps each row the close did
    not change as it was written (rows_verbatim); close() checks that the result reads back."""
    remaining = dict(fields)
    out: list[str] = []
    for key, entry in _entries(lines):
        if key in remaining:
            out.extend(_replacement(key, remaining.pop(key), entry, rows_verbatim))
        else:
            out.extend(entry)
    while out and not out[-1].strip():
        out.pop()
    for key, value in remaining.items():
        out.extend(_field_lines(key, value))
    return out


def _carried(lines: list[str]) -> list[str]:
    """The column-0 comments and blank lines among `lines`, in their order. An indented '#'
    line belongs to the value being replaced (a block scalar's text, say) and goes with it."""
    return [line for line in lines if not line.strip() or line.startswith("#")]


def _replacement(key: str, value, entry: list[str], rows_verbatim: bool) -> list[str]:
    if key == "accepted_by" and rows_verbatim:
        kept = _accepted_by_lines(value, entry)
        if kept is not None:
            return kept
    return _field_lines(key, value) + _carried(entry[1:])


def _field_lines(key: str, value) -> list[str]:
    """One front-matter entry. accepted_by, a list of records, is written as a block list, the
    shape the records take by hand (capsule Check 10), a scalar row as one list item; every
    other value on one line."""
    if key == "accepted_by" and isinstance(value, list) and any(isinstance(row, dict) for row in value):
        out = [f"{key}:"]
        for row in value:
            out.extend(_row_lines(row))
        return out
    return [f"{key}: {_yaml_value(key, value)}"]


def _row_lines(row, indent: str = "  ") -> list[str]:
    if not isinstance(row, dict) or not row:
        return [f"{indent}- {_record_value('', row)}"]
    return [(f"{indent}- " if index == 0 else f"{indent}  ") + f"{name}: {_record_value(name, item)}"
            for index, (name, item) in enumerate(row.items())]


_ROW_START = re.compile(r"^(\s*)-(\s|$)")


def _accepted_by_lines(rows, entry: list[str]):
    """accepted_by rewritten row by row. A row the close left unchanged keeps its lines as
    written, hand comments included; a row the close completed gets its new lines inserted
    beside the old ones; a new row is rendered. None when the old entry is not a block list
    whose rows can be told apart, and the caller then renders the whole entry."""
    if not isinstance(rows, list) or not re.match(r"^accepted_by\s*:\s*(#.*)?$", entry[0]):
        return None
    try:
        old = (yaml.safe_load("\n".join(entry)) or {}).get("accepted_by")
    except (yaml.YAMLError, AttributeError):
        return None
    starts = [i for i, line in enumerate(entry) if i and _ROW_START.match(line)]
    if not isinstance(old, list) or not starts:
        return None
    indent = _ROW_START.match(entry[starts[0]]).group(1)
    starts = [i for i in starts if _ROW_START.match(entry[i]).group(1) == indent]
    if len(starts) != len(old) or len(rows) < len(old):
        return None
    # Blank lines and column-0 comments after the last row head the next key: a new row goes
    # before them, not under them (review round 2, n4).
    last = len(entry)
    while last > starts[-1] + 1 and (not entry[last - 1].strip() or entry[last - 1].startswith("#")):
        last -= 1
    out = entry[:starts[0]]
    for number, (begin, end) in enumerate(zip(starts, starts[1:] + [last])):
        chunk, before, after = entry[begin:end], old[number], rows[number]
        edited = _completed_row_lines(chunk, before, after, indent)
        out.extend(edited if edited is not None else _row_lines(after, indent) + _carried(chunk[1:]))
    for row in rows[len(old):]:
        out.extend(_row_lines(row, indent))
    return out + entry[last:]


def _completed_row_lines(chunk: list[str], before, after, indent: str):
    """A row's lines as written: unchanged as they stand; completed, with a date_completed line
    and a new or replaced one-line notes line inserted after its last value line. None for any
    other change, or a notes value that is not written on one line."""
    if after == before:
        return list(chunk)
    if not (isinstance(before, dict) and isinstance(after, dict)) or set(before) - set(after):
        return None
    changed = {key for key in after if key not in before or after[key] != before[key]}
    if not changed <= {"date_completed", "notes"}:
        return None
    lines = list(chunk)
    content = [i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")]
    inner = indent + "  "
    if "notes" in changed and "notes" in before:
        at = [i for i in content if re.match(rf"^{re.escape(inner)}notes\s*:", lines[i])]
        following = [i for i in content if at and i > at[0]]
        if len(at) != 1 or (following and not re.match(rf"^{re.escape(inner)}[A-Za-z_][\w-]*\s*:",
                                                        lines[following[0]])):
            return None      # the notes value runs past its own line, or sits on the row's first line
        lines[at[0]] = f"{inner}notes: {_record_value('notes', after['notes'])}"
    added = [f"{inner}{key}: {_record_value(key, after[key])}"
             for key in ("date_completed", "notes") if key in changed and key not in before]
    position = content[-1] + 1
    return lines[:position] + added + lines[position:]


_RECORD_DATES = ("date_accepted", "date_completed", "date_rejected")


def _json_default(value):
    """A date or datetime YAML read unquoted, as its ISO text; anything else as its text."""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _record_value(name: str, value) -> str:
    """An acceptance record's value: its dates quoted as the capsule writes them, a date YAML
    read unquoted kept as that date, and every other value JSON (a bare hex uid is a number)."""
    if hasattr(value, "isoformat"):
        value = value.isoformat()
    if name in _RECORD_DATES and isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _norm(value):
    """A value as a strict YAML read compares it: dates as ISO text, containers element-wise."""
    if isinstance(value, dict):
        return {str(key): _norm(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_norm(item) for item in value]
    if isinstance(value, float) and value != value:
        return "nan"          # .nan never equals itself; an untouched one must still read back
    return value.isoformat() if hasattr(value, "isoformat") else value


def checked_rewrite(lines: list[str], new_lines: list[str], front: dict, fields: dict) -> list[str]:
    """The rewritten front matter, only once it reads back exactly. A row-preserving
    accepted_by that does not read back is rendered whole and checked again. A rewrite that
    still does not read back refuses, nothing written: its harm is a governed record that no
    longer says what the close meant, or does not parse (review of f0158ee57013: a multi-line
    flow list, a comment inside the block and a bare date each once wrote such a record)."""
    written = [key for key, _entry in _entries(lines) if key in fields]
    doubled = sorted({key for key in written if written.count(key) > 1})
    if doubled:
        raise Refusal(f"the record carries {', '.join(doubled)} more than once at the top level, "
                      f"so no rewrite can say which one the close sets (YAML reads the last); "
                      f"remove the extra line by hand first")
    wrong = read_back(new_lines, front, fields)
    if wrong and "accepted_by" in fields:
        new_lines = rewrite_front_matter(lines, fields, rows_verbatim=False)
        wrong = read_back(new_lines, front, fields)
    if wrong:
        raise Refusal(f"the rewritten front matter does not read back as the close meant it: "
                      f"{wrong}")
    return new_lines


def _doubled_keys(lines: list[str]) -> set:
    """The top-level keys that appear more than once, read from YAML's composed tree."""
    try:
        node = yaml.compose("\n".join(lines))
    except yaml.YAMLError:
        return set()
    if not isinstance(node, yaml.MappingNode):
        return set()
    names = [key.value for key, _value in node.value if isinstance(key, yaml.ScalarNode)]
    return {name for name in names if names.count(name) > 1}


def read_back(new_lines: list[str], front: dict, fields: dict):
    """None when the rewritten front matter parses and reads back exactly: every field as the
    close meant it and every other key as it was. Otherwise the first difference, in words."""
    try:
        data = yaml.safe_load("\n".join(new_lines))
    except yaml.YAMLError as exc:
        return f"it does not parse ({type(exc).__name__}: {exc})"
    if not isinstance(data, dict):
        return "it is not a mapping"
    # YAML keeps the last of two equal keys without a word, so a written key twice would read
    # back as meant and still leave a stale copy on the record (review round 3). Counted from
    # YAML's own tree, not this tool's key pattern, so a fault in that pattern cannot hide it.
    doubled = sorted(_doubled_keys(new_lines) & set(fields))
    if doubled:
        return f"{', '.join(doubled)} would be written more than once"
    for key in sorted(set(front) | set(data) | set(fields), key=str):
        want = fields[key] if key in fields else front.get(key)
        if key not in data or (key not in fields and key not in front) or _norm(data[key]) != _norm(want):
            return f"{key} reads back as {data.get(key)!r}, not {want!r}"
    return None


#: Keys whose values are words (a machine state, a resolution, an agent name), written bare as a
#: hand-written task writes them: this Studio's regex readers take `^status:\s*(\S+)`
#: (tropo-render-backlog-board.py), so a quoted "closed" would read with its quotes. Every other
#: value (an id, a value as typed, a list) is JSON, because a bare hex id such as 12e45678 reads
#: as a number under YAML 1.2.
_BARE_KEYS = ("status", "resolution", "closed_by", "modified_by", "owner")
_BARE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")


def _yaml_value(key: str, value) -> str:
    if key in ("closed_at", "modified") and isinstance(value, str):
        return f"'{value}'"   # the quoted form the capsule declares for closed_at
    if (key in _BARE_KEYS and isinstance(value, str) and _BARE.fullmatch(value)
            and yaml.safe_load(value) == value):
        return value
    return json.dumps(value, ensure_ascii=False, default=_json_default)


# ── the door's identity: the emit tool's own resolver, loaded by path ────────

_DOOR = None


def _door():
    """tropo-emit-event.py, loaded by path for `_resolve_identity_by_name`: the door's own
    rule, never a second copy of it (item 1)."""
    global _DOOR
    if _DOOR is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_close_task_emit_door", STUDIO / "vault" / "tools" / "tropo-emit-event.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _DOOR = module
    return _DOOR


def door_party(name: str | None) -> str | None:
    """The party uid the emit door resolves `name` to, or None where the door exits 1."""
    if not name:
        return None
    import contextlib
    import io
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return _door()._resolve_identity_by_name(name)
    except SystemExit:
        return None


def door_names() -> list[str]:
    """The `agent:` slugs of vault/agents/*.md: the names the door resolves as an agent."""
    names = []
    for path in sorted((STUDIO / "vault" / "agents").glob("*.md")):
        match = re.search(r"^agent:\s*(.+)$", path.read_text(encoding="utf-8", errors="replace"), re.M)
        if match:
            names.append(match.group(1).strip().strip("'\""))
    return sorted(set(names))


def check_actor(actor: str | None) -> str:
    """The actor's party uid at the emit door, checked before anything is written, or a
    Refusal: a close whose event the door cannot send, now or on any re-run, could never be
    recorded; and a human principal would be filed as an agent's emitter."""
    names = ", ".join(door_names()) or "(none)"
    if not actor:
        raise Refusal(f"no actor: pass --as <agent> or set TROPO_AGENT. The emit door resolves "
                      f"these agents: {names}")
    party = door_party(actor)
    if party is None:
        raise Refusal(f"--as {actor!r} does not resolve at the emit door, so this close's event "
                      f"could never be sent, now or on a re-run. A generation slug does not "
                      f"resolve; its base slug does. The door resolves these agents: {names}")
    # refusal: priced/outward-publication-and-egress — the door would send this close's event filing a human principal as the emitter of an /agents/ source, on a bus that never edits or deletes an event (events capsule Rules 1 and 2)
    if _get_principal_class(party, STUDIO) == "human":
        raise Refusal(f"--as {actor!r} resolves to {party}, a human principal. This tool sends "
                      f"its event as an /agents/ source, and the bus never edits or deletes an "
                      f"event, so it would file a human as an agent's emitter for good. A human "
                      f"closes a task in the cockpit (tropo-app's close route). If {actor} "
                      f"told you to close it, close it as yourself and name them: --as <agent> "
                      f"--approver {party} --note \"<their words>\" (Mike's ruling on RB7).")
    return party


# ── the machine ─────────────────────────────────────────────────────────────

def task_machine():
    machine = parse_capsule_lifecycle_machine(TASK_CAPSULE)
    if machine is None:
        raise Refusal(f"{TASK_CAPSULE.relative_to(STUDIO)} declares no lifecycle_machine")
    return machine


def closed_state(machine) -> str:
    terminal = [s.value for s in machine.states if s.terminal]
    if len(terminal) != 1:
        raise Refusal(f"the task machine declares {len(terminal)} terminal states, not one")
    return terminal[0]


def find_move(machine, status: str, resolution: str):
    """The one close move from `status` with `resolution`, by the machine alone."""
    closed = closed_state(machine)
    moves = [m for m in machine.moves
             if m.to_state == closed and m.from_state == status and m.resolution == resolution]
    if len(moves) == 1:
        return moves[0]
    if len(moves) > 1:
        raise Refusal(f"the task machine declares {len(moves)} moves from {status!r} to closed with "
                      f"resolution {resolution!r} ({', '.join(m.move_id for m in moves)}); this tool "
                      f"closes only where it declares one")
    states = [s.value for s in machine.states]
    if status not in states:
        raise Refusal(f"status {status!r} is not a state of the task machine ({', '.join(states)}), "
                      f"so the machine declares no such move from it; this tool closes only by "
                      f"a declared move")
    declared = sorted({m.resolution for m in machine.moves
                       if m.to_state == closed and m.from_state == status and m.resolution})
    raise Refusal(f"the task machine declares no move from {status!r} to closed with resolution "
                  f"{resolution!r} (from {status!r} it declares: {', '.join(declared) or 'none'})")


def implied_moves(machine, status: str, resolution: str) -> list:
    """The moves a done close from `status` implies (f0158ee57013 option 2), by the machine
    alone: the one shortest chain of forward, resolution-free moves from `status` to a state
    that declares the close. [] when `status` declares the close itself, when the resolution is
    not done, or when no chain exists (find_move then refuses as before). Two shortest chains,
    or a chain through a gate this tool cannot record, refuse: the tool would have to choose,
    or write a move it could not honour."""
    closed = closed_state(machine)

    def closes_from(state: str) -> bool:
        return any(m.to_state == closed and m.from_state == state and m.resolution == resolution
                   for m in machine.moves)

    if resolution != IMPLYING_RESOLUTION or closes_from(status):
        return []
    seen, frontier = {status}, [(status, [])]
    while frontier:
        arrived, onward = [], []
        for state, chain in frontier:
            for move in machine.moves:
                if (move.from_state != state or move.direction != "forward" or move.resolution
                        or move.to_state == closed or move.to_state in seen):
                    continue
                (arrived if closes_from(move.to_state) else onward).append(
                    (move.to_state, chain + [move]))
        if arrived:
            if len(arrived) != 1:
                named = "; ".join(" -> ".join(m.move_id for m in chain) for _, chain in arrived)
                raise Refusal(f"the task machine declares {len(arrived)} shortest ways from "
                              f"{status!r} to a {resolution} close ({named}); this tool implies "
                              f"moves only where the machine leaves one")
            chain = arrived[0][1]
            for move in chain:
                if move.gate not in IMPLIED_GATES:
                    raise Refusal(f"a {resolution} close from {status!r} implies the move "
                                  f"{move.move_id!r}, whose gate {move.gate!r} this tool cannot "
                                  f"record (it records {', '.join(IMPLIED_GATES)})")
                if move.principal_only:
                    raise Refusal(f"a {resolution} close from {status!r} implies the move "
                                  f"{move.move_id!r}, which the machine keeps for a principal "
                                  f"(principal_only), and this tool closes as an agent")
            return chain
        seen.update(state for state, _ in onward)
        frontier = onward
    return []


# ── the acceptance records ──────────────────────────────────────────────────

def _live(row) -> bool:
    return (isinstance(row, dict) and bool(row.get("date_accepted"))
            and not row.get("date_completed") and not row.get("date_rejected"))


def closer_identities(actor: str, party: str, principal) -> set:
    """Every spelling of the closer an acceptance record may carry, lower-cased: the slug, the
    door's party uid, the principal uid, and the uid and agent-root uid of the closer's agent
    entry. Real records name agents by agent-root uid (argus 76f0219f, metis 9fc001c3), and an
    agent such as po has a party but no principal (review of f0158ee57013, findings c8, c20)."""
    ids = {actor, party, principal}
    for path in sorted((STUDIO / "vault" / "agents").glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        end = text.find("\n---", 3)
        text = text[:end] if text.startswith("---") and end > 0 else text   # the front matter, whole
        # The door resolves a slug case-insensitively, so --as Metis is metis (review round 2).
        if not re.search(rf"^agent:\s*['\"]?{re.escape(actor)}['\"]?\s*$", text, re.M | re.I):
            continue
        for key in ("uid", "party_uid", "agent_root_uid"):
            match = re.search(rf"^{key}:\s*['\"]?([0-9A-Fa-f]{{8,12}})['\"]?\s*(#.*)?$", text, re.M)
            if match:
                ids.add(match.group(1))
    return {str(value).lower() for value in ids if value}


def _is_closer(row, identities: set, principal) -> bool:
    """A record that names the closer by any spelling it has, a generation slug of the closer
    (metis-g39) included, or a uid that resolves to the closer's principal. A record whose
    acceptor resolves to no principal is never the closer's by that route alone."""
    uid = str(row.get("accepted_by_uid") or "").strip().lower()
    if not uid:
        return False
    if uid in identities:
        return True
    generation = re.fullmatch(r"([a-z][a-z0-9_.-]*?)-[a-z]\d+", uid)
    if generation and generation.group(1) in identities:
        return True
    return principal is not None and _resolve_principal_uid(uid, STUDIO) == principal


def acceptance_records(front: dict, implied: list, resolution: str, actor: str, party: str,
                       day: str, status: str) -> dict:
    """What a close writes about its acceptors: {rows: the accepted_by list to write or None,
    owner: the owner to write or None, processor: [] when a materialized processor list must be
    emptied or None, recorded: the closer's record was appended, warnings}.

    A done close is the gesture that knows processing ended (the capsule's aggregate rule:
    closed done is all processors completed), so it completes every live acceptance record on
    `day` (Check 21). The closer's own is simply completed; another agent's is completed with a
    note that the close ended it, not that acceptor's own statement, and a warning line names it
    (Argus A204's ruling (a), 2026-09-29). The closer's record is appended when an implied
    acceptance-record gate writes it, and when an implied start has no live record to be its
    processor, unless the closer already holds a live one. The implied accept, being the accept
    move, sets owner to the closer when the task has none, never overwriting one (ruling (b)).
    A reject or a cancel leaves all of it alone."""
    result = {"rows": None, "owner": None, "processor": None, "recorded": False, "warnings": []}
    if resolution != IMPLYING_RESOLUTION:
        return result
    rows = front.get("accepted_by")
    accepts = any(move.gate == "acceptance-record" for move in implied)
    starts = any(move.gate == "processor-start" for move in implied)
    if rows is not None and not isinstance(rows, list):
        if accepts or starts:
            raise Refusal(f"accepted_by is a {type(rows).__name__}, not a list of records, so the "
                          f"implied {'accept' if accepts else 'start'} cannot read or write the "
                          f"closer's record")
        result["warnings"].append(f"accepted_by is a {type(rows).__name__}, not a list of records; "
                                  f"no acceptance record was completed")
        return result
    rows, changed = [dict(r) if isinstance(r, dict) else r for r in rows or []], False
    principal = _resolve_principal_uid(actor, STUDIO)
    identities = closer_identities(actor, party, principal)
    live = [row for row in rows if _live(row)]
    closer_live = any(_is_closer(row, identities, principal) for row in live)
    for row in live:
        row["date_completed"] = day
        changed = True
        if not _is_closer(row, identities, principal):
            ended = (f"Completed by {actor}'s {resolution} close with tropo-close-task.py on {day}: "
                     f"the close ended this processing; not this acceptor's own statement.")
            row["notes"] = f"{row['notes']} {ended}" if row.get("notes") else ended
            result["warnings"].append(
                f"the live acceptance record of {row.get('accepted_by_uid')} is completed by this "
                f"{resolution} close (the capsule's aggregate rule: closed done is all processors "
                f"completed); its notes say the close ended it")
    moves = ", ".join(move.move_id for move in implied)
    if (accepts or (starts and not live)) and not closer_live:
        # The acceptor is an entity (capsule Check 10): the closer's principal where one
        # resolves, which in this Studio is the party uid itself, else the door's party uid.
        acceptor = principal or party
        why = (f"implied the moves {moves}, with the closer, {actor}, as the acceptor" if accepts
               else f"implied the move {moves}, and no live acceptance record was its processor, "
                    f"so the closer, {actor}, is recorded as the acceptor")
        rows.append({"accepted_by_uid": acceptor, "date_accepted": day, "date_completed": day,
                     "notes": f"Recorded by tropo-close-task.py: a {resolution} close from "
                              f"'{status}' {why} (f0158ee57013)."})
        changed = result["recorded"] = True
    if accepts and not front.get("owner"):
        result["owner"] = actor      # the slug, as 714 of 723 task owners are written
    if isinstance(front.get("processor"), list) and front["processor"]:
        result["processor"] = []     # every live record is completed: no processor remains (Check 11)
    result["rows"] = rows if changed else None
    return result


# ── the generated section and the bus ───────────────────────────────────────

def sections(text: str) -> list[dict]:
    """Every generated close section in the body: {key: value} from its JSON lines."""
    found = []
    for block in text.split("\n" + SECTION_HEADING)[1:]:
        values = {}
        for line in block.split("\n")[1:]:
            if line.startswith("## "):
                break
            match = re.match(r"^- ([a-z_]+): (.*)$", line)
            if match and match.group(1) in SECTION_KEYS:
                try:
                    values[match.group(1)] = json.loads(match.group(2))
                except ValueError:
                    continue
        if values.get("close_change_id"):
            found.append(values)
    return found


class UnreadableBus(Exception):
    pass


def find_close_event(change_id: str):
    """The earliest committed tropo.task.closed carrying this close_change_id, or None.

    Stream files only, never an index (item 1, Idempotency). ANY line that does not parse makes
    the absence of the event unprovable, whether or not it holds the id, because a truncated
    line can lose it (Argus A202's ruling RB4(a)): that raises UnreadableBus naming the file and
    the line, and nothing is re-sent over a bus that could not be read."""
    found = None
    numbers: dict[str, int] = {}
    lines = event_identity.iter_raw_event_lines(STUDIO)
    source = None
    while True:
        try:
            source, raw = next(lines)
        except StopIteration:
            break
        except (OSError, UnicodeDecodeError) as exc:  # a whole file will not read
            named = getattr(exc, "filename", None) or f"the event file read after {source or 'none'}"
            raise UnreadableBus(f"{named}: {exc}")
        numbers[source] = numbers.get(source, 0) + 1
        if not raw.strip():
            continue
        try:
            event = event_identity.strict_event_json(raw, source_path=source)
        except Exception as exc:  # noqa: BLE001 - any unparseable line
            raise UnreadableBus(f"{source}, event line {numbers[source]} "
                                f"(blank and # lines not counted): {exc}")
        data = event.get("data") if isinstance(event, dict) else None
        if event.get("type") != TASK_CLOSED or not isinstance(data, dict):
            continue
        if data.get("close_change_id") != change_id:
            continue
        key = (str(event.get("time") or ""), event_identity.immutable_event_uid(event))
        if found is None or key < found[0]:
            found = (key, event)
    return found[1] if found else None


def emit_close(actor: str, data: dict) -> tuple:
    """(event uid or None, error) through the gated door: event_types.check, then the emit tool
    as a subprocess, as tropo-list.py sends a row's change."""
    for complaint in event_types.check(TASK_CLOSED, data):
        warn(complaint)
    argv = [sys.executable, "-B", str(STUDIO / "vault" / "tools" / "tropo-emit-event.py"),
            "--type", TASK_CLOSED, "--source", f"/agents/{actor}", "--as", actor,
            "--lifecycle", "evergreen", "--work", data["work"], "--data", json.dumps(data)]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if done.returncode != 0:
        return None, (done.stderr or done.stdout).strip()[-400:]
    try:
        emitted = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None, f"the emit tool printed no event: {done.stdout.strip()[-200:]}"
    return emitted.get("event_uid") or emitted.get("id"), ""


def refresh_index(uid: str) -> bool:
    """The index follows the write, before the emit; a failure warns with the exact re-run and
    never undoes the write (the slice's AC5, as tropo-list.py's _refresh_rows_index).
    Returns whether the refresh succeeded: the release pages are told when it did not
    (dev-spec f015075f4be2 B6, index_ok=False).

    The `--only` child is told (lib/release_pages_signal) that this gesture makes the one release-page call itself,
    `refresh_release_pages` after the close event; without that the child made a second call on the same uid."""
    rerun = f"python3 vault/tools/tropo-rebuild-index.py --only {uid}"
    tool = STUDIO / "vault" / "tools" / "tropo-rebuild-index.py"
    if not tool.is_file():
        warn(f"index not refreshed for {uid}: no tropo-rebuild-index.py here; the close IS "
             f"written. Re-run: {rerun}")
        return False
    try:
        done = subprocess.run([sys.executable, "-B", str(tool), "--only", uid],
                              capture_output=True, text=True, timeout=300, cwd=STUDIO,
                              env=release_pages_signal.child_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        warn(f"index not refreshed for {uid} ({type(exc).__name__}); the close IS written. "
             f"Re-run: {rerun}")
        return False
    if done.returncode != 0:
        warn(f"index not refreshed for {uid}; the close IS written. Re-run: {rerun}\n  "
             f"{(done.stderr or done.stdout).strip()[-300:]}")
        return False
    return True


def refresh_release_pages(uid: str, *, index_ok: bool) -> None:
    """The release pages after the close event (dev-spec f015075f4be2, B6).

    Called AFTER emit_close, because the page's history reads the close event and the
    index refresh precedes it. Advisory: it never raises into the close and prints nothing
    on stdout (the adapter's one line goes to stderr)."""
    try:
        from lib import release_board_refresh
        release_board_refresh.refresh_after_write(STUDIO, [uid], gesture="close-task", index_ok=index_ok)
    except Exception as exc:  # noqa: BLE001 - a release page is never the gate
        print(f"release pages: not refreshed ({type(exc).__name__}); repair: "
              f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases", file=sys.stderr)


# ── the gates ───────────────────────────────────────────────────────────────

def evidence_resolves(ref: str) -> bool:
    """A reference that resolves to something local: a path, a governed uid, or a commit."""
    try:
        if (STUDIO / ref).exists():
            return True
    except OSError:  # a reference too long to be a path (ENAMETOOLONG): try the next reading
        pass
    try:
        if governed_path.resolve_governed_path(ref, STUDIO) is not None:
            return True
    except Exception:  # noqa: BLE001 - not a governed uid: try the next reading
        pass
    if re.fullmatch(r"[0-9a-f]{7,40}", ref):
        done = subprocess.run(["git", "-C", str(STUDIO), "cat-file", "-e", f"{ref}^{{commit}}"],
                              capture_output=True, text=True)
        return done.returncode == 0
    return False


def check_22(front: dict, approver) -> list[str]:
    """Check 22 as the task capsule states it (capsule :370, Rule 14 :345; Argus A202's ruling
    RB6), warnings only: the approver against the owner and each accepted_by uid, never the
    closing actor and never endorsed_by; a human approver is exempt; an executor that resolves
    to no principal is named, never dropped in silence (sa.skeptic 221, finding 4)."""
    warnings = []
    resolved = _resolve_principal_uid(str(approver), STUDIO)
    if resolved is None:
        return [f"Check 22: the approver {approver!r} resolves to no active principal"]
    if _get_principal_class(resolved, STUDIO) == "human":
        return []
    executors = []
    if front.get("owner"):
        executors.append(("owner", str(front["owner"])))
    for row in front.get("accepted_by") or []:
        if isinstance(row, dict) and row.get("accepted_by_uid"):
            executors.append(("accepted_by_uid", str(row["accepted_by_uid"])))
    for role, name in executors:
        principal = _resolve_principal_uid(name, STUDIO)
        if principal is None:
            warnings.append(f"Check 22: the {role} {name!r} resolves to no active principal, so it "
                            f"was not compared with the approver {approver!r}")
        elif principal == resolved:
            warnings.append(f"Check 22: the approver {approver!r} resolves to {resolved}, the same "
                            f"principal as the {role} {name!r}; an approver must differ from the "
                            f"task's executor (capsule Rule 14)")
    return warnings


def gate_warnings(move, front: dict, verifier, approver, evidence: list) -> list[str]:
    warnings = []
    for ref in evidence:
        if not evidence_resolves(ref):
            warnings.append(f"--evidence {ref!r} resolves to nothing in this Studio; it is written "
                            f"as given")
    if move.gate != "verifier-and-conditional-approver":
        return warnings   # requester-close and requester-cancel neither warn nor refuse (RB2)
    if not verifier:
        warnings.append(f"close-done with no --verifier: the capsule allows it (\"{VERIFIER_SKIP_CLAUSE}\""
                        f", tropo-task.capsule.md :323), and it is recorded that none was named")
    if front.get("approval_required") is True:
        if not approver:
            warnings.append("Check 13: approval_required is true and no --approver was given; a "
                            "done close of such a task names its approver (capsule :361)")
        else:
            warnings.extend(check_22(front, approver))
    if not evidence:
        warnings.append("close-done recorded no evidence: evidence is written as [] (the cure "
                        "f015a59ed5ca names: the close proceeds and says it recorded none)")
    return warnings


# ── the checks (v1.106 item 9, f01596a5e382; lib/task_checks.py) ─────────────

def read_receipt(path):
    """(receipt, its sha256), or (None, None) when no --verdicts was given. A receipt file that
    is missing or unreadable is a bad argument: refused, nothing written. A readable receipt
    with any defect is not refused here: the close records each line it cannot prove unchecked."""
    if not path:
        return None, None
    try:
        return task_checks.load_receipt(path)
    except task_checks.ReceiptUnreadable as exc:
        raise Refusal(f"--verdicts: {exc}.")


def _people():
    return task_checks.People(STUDIO, _load_fm, _is_active_principal, door_party)


def check_criteria(uid, crit, round_now, resolution, note, receipt, receipt_sha, doer_list) -> dict:
    return task_checks.evaluate(
        studio=STUDIO, uid=uid, crit=crit, round_now=round_now, resolution=resolution, note=note,
        receipt=receipt, receipt_sha=receipt_sha, doer_list=doer_list, people_factory=_people,
        door_party=door_party, governed_path=governed_path, event_identity=event_identity,
        closing_session=this_session())


def this_session():
    """A hash of this harness session's id, read as lib/tool_log reads it, or None."""
    from lib import tool_log
    return task_checks.session_hash(*tool_log.session_key(os.environ))


def checks_line(checks: dict) -> str:
    counts = checks["counts"]
    told = ", ".join(f"{counts[key]} {key}" for key in counts)
    return (f"checks: {checks['outcome']} ({told}; criteria {checks['criteria_kind']}, round "
            f"{checks['round']}); the record's generated section names each gap")


def task_for_checks(uid: str):
    """(path, text, front matter, body) of a task, or a Refusal."""
    path = resolve_record(uid)
    text = path.read_text(encoding="utf-8")
    lines, rest = split_record(text)
    front = parse_front_matter(lines)
    if front.get("type") != "task":
        raise Refusal(f"{uid} is a {front.get('type')!r}, not a task; this tool closes tasks only")
    return path, text, front, rest


def show_criteria(args) -> int:
    """--show-criteria: the criteria as the close will read them, numbered, with their digest,
    the review round and the receipt a checker writes. Writes nothing."""
    uid = args.uid
    _path, text, front, rest = task_for_checks(uid)
    crit = task_checks.read_criteria(rest)
    round_now = len(sections(text)) + 1
    print(f"{uid}: {front.get('title') or ''}")
    print(f"criteria: {crit['kind']}, digest {crit['digest']}, review round {round_now}")
    if crit["why"]:
        print(f"  no criterion: {crit['why']}. A done close records no pass.")
    for c in crit["criteria"]:
        first, *more = c["text"].split("\n")
        if c["method"] in task_checks.METHODS:      # the label already says it
            first = first.partition(":")[2].strip()
        print(f"  {c['n']}. [{c['method']}] {first}")
        for line in more:
            print(f"     {line}")
    actor = args.as_agent or os.environ.get("TROPO_AGENT")
    doer_list = task_checks.doers(front, actor) if actor else task_checks.doers(front, "")[1:]
    print("may not check it (they did the work): "
          + (", ".join(f"{name} ({role})" for role, name in doer_list) or "nobody named yet")
          + ("" if actor else "; the closer is added at the close"))
    print("A receipt (--verdicts FILE, JSON) must carry the task, this digest and this round, the "
          "checker, the review kind, how they were dispatched, what they looked at (each file with "
          "its sha256, each commit with its full id) and one verdict per criterion:")
    print(json.dumps(task_checks.skeleton(uid, crit, round_now), indent=2, ensure_ascii=False))
    print(f"The checker records it as themselves before the close: python3 vault/tools/"
          f"tropo-close-task.py {uid} --record-verdicts FILE --as <checker>")
    return 0


def record_review(args) -> int:
    """--record-verdicts: the checker records their receipt, as themselves, as a message on
    their own stream: the act a close later traces the receipt to. Counts and hashes only; no
    criterion or reason text goes on the bus. Refuses a receipt that is not this task's, this
    round's or these criteria's, or not the --as agent's own."""
    uid, actor = args.uid, args.as_agent or os.environ.get("TROPO_AGENT")
    _path, text, front, rest = task_for_checks(uid)
    party = check_actor(actor)
    if str(front.get("status") or "") == closed_state(task_machine()):
        raise Refusal(f"{uid} is closed; a review is recorded before its close (a reopen starts "
                      f"a new round)")
    receipt, receipt_sha = read_receipt(args.record_verdicts)
    crit = task_checks.read_criteria(rest)
    round_now = len(sections(text)) + 1
    problems = task_checks.binding_problems(receipt, uid, crit, round_now)
    if isinstance(receipt, dict):
        if receipt.get("review") != "party":
            problems.append(f"the review is {receipt.get('review')!r}: only a party review is "
                            f"recorded (a delegated one goes to the close as it is)")
        people = _people()
        if task_checks.checker_party(people, receipt.get("checker"), door_party) != party:
            problems.append(f"the receipt's checker {receipt.get('checker')!r} is not {actor}: a "
                            f"checker records only their own receipt")
        doer = task_checks.same_as_doer(people, actor, task_checks.doers(front, "")[1:])
        if doer:
            warn(f"{actor} is the {doer[0]} ({doer[1]}), who did the work: the close will record "
                 f"this review unchecked")
        for role, name in task_checks.doers(front, "")[1:]:
            if not people.known(name):      # said now, not only after the close
                warn(f"the {role} {name!r} resolves to nobody in this Studio: the close will record "
                     f"this review unchecked, because it cannot be told from you")
        _sha, unbound = task_checks.result_binding(STUDIO, receipt.get("looked_at"), governed_path)
        for reason in unbound:
            warn(f"{reason}: the close will record a pass from this receipt unchecked")
    if problems:
        raise Refusal("the receipt cannot be recorded: " + "; ".join(problems) + ".")
    # Who hears that a review was recorded. A newly minted task has no owner, so a missing one must
    # never stop a checker: whoever it was asked of, then asked by, then the checker.
    people = _people()
    named = [args.to] if args.to else [front.get("owner"), front.get("requested_of"),
                                       front.get("requested_by"), actor]
    to_party = next((found for found in (task_checks.checker_party(people, str(name), door_party)
                                         for name in named if name) if found), None)
    if to_party is None:
        raise Refusal(f"--to {args.to!r} does not resolve at the emit door")
    to = args.to or people.slug_of_party(to_party) or to_party
    counts = task_checks.counts_of(receipt.get("verdicts"))
    result_sha, _unbound = task_checks.result_binding(STUDIO, receipt.get("looked_at"), governed_path)
    told = ", ".join(f"{counts[key]} {key}" for key in task_checks.VERDICTS)
    data = {"from": actor, "to": str(to), "headline": f"Review of {uid} recorded",
            "body": f"Review of task {uid}, round {round_now}, recorded through tropo-close-task.py: "
                    f"{len(crit['criteria'])} criteria, {told}. Receipt sha256 {receipt_sha[:16]}.",
            "reply_required": False, "work": uid,
            task_checks.REVIEW_KEY: {"task": uid, "criteria_digest": crit["digest"],
                                     "round": round_now, "receipt_sha256": receipt_sha,
                                     "session_sha256": this_session(),
                                     "result_sha256": result_sha, "counts": counts}}
    argv = [sys.executable, "-B", str(STUDIO / "vault" / "tools" / "tropo-emit-event.py"),
            "--type", task_checks.REVIEW_MESSAGE, "--source", f"/agents/{actor}", "--as", actor,
            "--lifecycle", "evergreen", "--subject", to_party, "--work", uid,
            "--data", json.dumps(data, ensure_ascii=False)]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"REFUSED: the review of {uid} is not recorded ({type(exc).__name__}: {exc})",
              file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    try:
        emitted = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        emitted = {}
    event_uid = emitted.get("event_uid") or emitted.get("id")
    if not event_uid:
        print(f"REFUSED: the review of {uid} is not recorded: "
              f"{(done.stderr or done.stdout).strip()[-400:]}", file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    print(f"{uid}: review recorded as {actor}, {event_uid} (receipt sha256 {receipt_sha[:16]}, "
          f"{told})")
    if done.returncode != 0:
        print((done.stderr or "").strip()[-400:], file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    return 0


# ── the close ───────────────────────────────────────────────────────────────

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def close_change_id(uid: str, instant: str, resolution: str, closed_by: str) -> str:
    payload = json.dumps([uid, instant, resolution, closed_by], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def headline_for(uid: str, resolution: str, closed_by: str, title, checks: str = "") -> str:
    """The close's one line. `checks` is the review summary, counts and the checker only, given
    when a receipt was: the event's eleven keys are locked (f0153c38450b), so the summary rides
    in the headline, before the title, where a 120-character reader still sees it."""
    folded = re.sub(r"\s+", " ", str(title or "")).strip()
    return f"{uid} closed {resolution} by {closed_by}{checks}: {folded}"


def section_text(values: dict) -> str:
    lines = [f"{SECTION_HEADING}{values['closed_by']}, {values['closed_at']}", ""]
    lines += [f"- {key}: {json.dumps(values[key], ensure_ascii=False)}" for key in SECTION_KEYS]
    return "\n".join(lines) + "\n"


def write_once(path: Path, text: str) -> None:
    """One os.replace of a fully built file, from a temporary file beside the record whose name
    no *.md glob sees (item 1, Write once; the mkstemp shape of tropo-generate-mint-registry.py's
    _atomic_write). A reader sees the record before or after, never between. The record keeps
    its mode: mkstemp makes the temporary file 0600, and os.replace would carry that onto the
    record (sa.skeptic 228)."""
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def event_data(uid: str, values: dict) -> dict:
    """The eleven keys: work from the task's uid, every other from what the close stored."""
    data = {"work": uid}
    data.update({key: values.get(key) for key in EVENT_KEYS if key != "work"})
    data["evidence"] = list(data.get("evidence") or [])
    # A section stored before f0158ee57013 has no implied_moves: its close implied none.
    data["implied_moves"] = list(data.get("implied_moves") or [])
    return data


def matching_close(uid: str, path: Path, text: str, front: dict, resolution: str, actor: str,
                   party: str) -> int:
    """The same resolution on a task already closed: write nothing; say which close it is."""
    change_id = front.get("close_change_id")
    if not change_id:
        print(f"{uid} was closed by hand ({front.get('resolution')}, closed_at "
              f"{front.get('closed_at') or 'not recorded'}, closed_by "
              f"{front.get('closed_by') or 'not recorded'}). This tool back-fills no event for a "
              f"close it did not make. Nothing was written.")
        return 0
    stored = next((s for s in sections(text) if s.get("close_change_id") == change_id), None)
    if stored is not None and any(stored.get(key) != front.get(key)
                                  for key in ("closed_at", "closed_by", "resolution")):
        print(f"{uid} carries close_change_id {change_id} from an earlier tool close, but its "
              f"closed_at, closed_by or resolution no longer match what that close stored: it was "
              f"reopened and closed again by another writer (a hand edit after a tool close). "
              f"This tool neither answers for that close nor re-sends {change_id}. Nothing was "
              f"written.")
        return 0
    if stored is None:
        print(f"REFUSED: {uid} carries close_change_id {change_id}, and no generated section "
              f"stores it, so there is nothing this tool wrote to re-send. Nothing was emitted.",
              file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    try:
        event = find_close_event(change_id)
    except UnreadableBus as exc:
        print(f"REFUSED: the bus could not be read ({exc}), so a missing close event cannot be "
              f"told from an unreadable one. Nothing was emitted.", file=sys.stderr)
        return REFUSED_EXIT
    if event is not None:
        print(f"{uid}: this close ({change_id}) is recorded: "
              f"{event_identity.immutable_event_uid(event)} at {event.get('time')}. "
              f"Nothing was written.")
        return 0
    maker = stored.get("closed_by")
    resend = f"python3 vault/tools/tropo-close-task.py {uid} --resolution {resolution} --as {maker}"
    maker_party = door_party(maker)
    if maker_party is None:
        print(f"REFUSED: close {change_id} of {uid} is not recorded, and its maker {maker!r} no "
              f"longer resolves at the emit door, so it cannot be re-sent without re-attributing "
              f"it. Nothing was emitted.", file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    if maker_party != party:
        print(f"REFUSED: close {change_id} of {uid} is not recorded. It was made by {maker}, and "
              f"only its maker re-sends it (a re-send never re-attributes a close). Re-send: "
              f"{resend}", file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    event_uid, error = emit_close(actor, event_data(uid, stored))
    if event_uid is None:
        print(f"REFUSED: close {change_id} of {uid} is still not recorded ({error}). Re-run: "
              f"{resend}", file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    print(f"{uid}: close {change_id} re-sent from what it stored: {event_uid}")
    return 0


def close(args) -> int:
    uid = args.uid
    actor = args.as_agent or os.environ.get("TROPO_AGENT")
    path = resolve_record(uid)
    text = path.read_text(encoding="utf-8")
    lines, rest = split_record(text)
    front = parse_front_matter(lines)
    if front.get("type") != "task":
        raise Refusal(f"{uid} is a {front.get('type')!r}, not a task; this tool closes tasks only")
    party = check_actor(actor)
    machine = task_machine()
    status, resolution = str(front.get("status") or ""), args.resolution
    # A closed task is decided FIRST, before any move lookup: the machine declares no
    # closed-to-closed move (capsule :142-152; ruling RB9: the machine's terminal state).
    if status == closed_state(machine):
        current = front.get("resolution")
        if not current:
            raise Refusal(f"{uid} is closed with no resolution (a Check 9 violation). The machine "
                          f"declares no closed-to-closed move, and this tool repairs no hand close.")
        if current != resolution:
            raise Refusal(f"{uid} is closed {current!r}; a resolution is immutable once set "
                          f"(capsule Rule 11). A different resolution needs a reopen first.")
        return matching_close(uid, path, text, front, resolution, actor, party)
    implied = implied_moves(machine, status, resolution)
    move = find_move(machine, implied[-1].to_state if implied else status, resolution)
    receipt, receipt_sha = read_receipt(args.verdicts)

    # One clock: the acceptance records' dates and closed_at are the same instant's.
    now = utc_now()
    acceptors = acceptance_records(
        front, implied, resolution, actor, party, now.strftime("%Y-%m-%d"), status)
    accepted_by, owner = acceptors["rows"], acceptors["owner"]
    # Check 22 compares the approver with the executors the record will name, the implied
    # acceptor and a materialized owner among them.
    executors = dict(front)
    if accepted_by is not None:
        executors["accepted_by"] = accepted_by
    if owner is not None:
        executors["owner"] = owner
    evidence = list(args.evidence or [])
    for text_line in gate_warnings(move, executors, args.verifier, args.approver, evidence):
        warn(text_line)
    for text_line in acceptors["warnings"]:
        warn(text_line)
    crit = task_checks.read_criteria(rest)
    checked = check_criteria(uid, crit, len(sections(text)) + 1, resolution, args.note, receipt,
                             receipt_sha, task_checks.doers(executors, actor))
    if args.verdicts and resolution != IMPLYING_RESOLUTION:
        warn(f"--verdicts is not used on a {resolution} close: no verdicts are asked, and each "
             f"criterion is recorded not_applicable")
    for text_line in checked["warnings"]:
        warn(text_line)

    closed_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    change_id = close_change_id(uid, now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"), resolution, actor)
    values = {
        "close_change_id": change_id, "move": move.move_id,
        "implied_moves": [step.move_id for step in implied], "resolution": resolution,
        "closed_at": closed_at, "closed_by": actor, "verifier": args.verifier,
        "approver": args.approver, "evidence": evidence, "note": args.note,
        "headline": headline_for(uid, resolution, actor, front.get("title"),
                                 checked["headline_part"]),
        "checks": checked["checks"], "criteria": crit["criteria"],
        "verdicts": checked["verdicts"], "check_gaps": checked["check_gaps"],
    }
    fields = {"status": closed_state(machine), "resolution": resolution, "closed_at": closed_at,
              "closed_by": actor}
    if owner is not None:
        fields["owner"] = owner
    if accepted_by is not None:
        fields["accepted_by"] = accepted_by
    if acceptors["processor"] is not None:
        fields["processor"] = acceptors["processor"]
    if args.verifier is not None:
        fields["verifier"] = args.verifier
    if args.approver is not None:
        fields["approver"] = args.approver
    fields.update({"evidence": evidence, "close_change_id": change_id,
                   "modified": now.strftime("%Y-%m-%d"), "modified_by": actor})
    new_lines = rewrite_front_matter(lines, fields)
    new_lines = checked_rewrite(lines, new_lines, front, fields)
    body = rest.rstrip("\n") + "\n\n" + section_text(values)
    write_once(path, "---\n" + "\n".join(new_lines) + body)
    print(f"{uid} closed {resolution} by the move {move.move_id} at {closed_at} "
          f"(close_change_id {change_id})"
          + (f", after the implied moves {', '.join(values['implied_moves'])}" if implied else "")
          + (", the closer recorded as the acceptor" if acceptors["recorded"] else ""))
    print(checks_line(checked["checks"]))

    index_ok = refresh_index(uid)
    event_uid, error = emit_close(actor, event_data(uid, values))
    refresh_release_pages(uid, index_ok=index_ok)
    if event_uid is None:
        print(f"WARN: {uid} is closed and its event is NOT recorded ({error}). Re-run: "
              f"python3 vault/tools/tropo-close-task.py {uid} --resolution {resolution} --as {actor}",
              file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    print(f"event: {event_uid}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Close a task by its capsule's close move: one write, its own clock, one event. "
                    "A done close from new or accepted also executes the moves the task machine "
                    "requires on the way (accept, start), in the same write. The closing agent is "
                    "recorded as the acceptor, dated the close's day, when the implied accept runs "
                    "or when no live acceptance record can be the implied start's processor; the "
                    "closer is never recorded twice, so one already live is only completed. The "
                    "implied accept also sets owner when the task has none. Every live acceptance "
                    "record is completed. The event and the record's generated section name the "
                    "implied moves, and the success line says whether the closer was recorded.")
    parser.add_argument("uid", help="the task's uid")
    parser.add_argument("--resolution", choices=("done", "rejected", "cancelled"),
                        help="required to close; not with --show-criteria or --record-verdicts")
    parser.add_argument("--as", dest="as_agent",
                        help="the closing agent (else TROPO_AGENT); a done close from new, or from "
                             "accepted with no live acceptor, records it as the acceptor")
    parser.add_argument("--verifier", help="stored verbatim, as typed")
    parser.add_argument("--approver", help="stored verbatim, as typed")
    parser.add_argument("--evidence", action="append", help="a reference, stored verbatim; repeatable")
    parser.add_argument("--note", help="stored verbatim; may carry a newline")
    parser.add_argument("--verdicts", metavar="FILE",
                        help="the checker's review receipt (JSON). Each criterion of the task's "
                             "## Verification is recorded pass, not_yet or not_applicable only "
                             "where the receipt proves it, else unchecked; never blocks the close")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--show-criteria", action="store_true",
                       help="print the criteria, their digest, the review round and the receipt "
                            "to write; writes nothing")
    modes.add_argument("--record-verdicts", metavar="FILE",
                       help="as the checker (--as), record your receipt before the close: one "
                            "message on your own stream, counts and hashes only")
    parser.add_argument("--to", help="with --record-verdicts: who the review goes to (default: "
                                     "the task's owner, else who it was asked of or by)")
    args = parser.parse_args(argv)
    if not (args.show_criteria or args.record_verdicts or args.resolution):
        parser.error("the following arguments are required: --resolution")
    try:
        if args.show_criteria:
            return show_criteria(args)
        if args.record_verdicts:
            return record_review(args)
        return close(args)
    except Refusal as exc:
        print(f"REFUSED: {exc} Nothing was written.", file=sys.stderr)
        return REFUSED_EXIT


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
