"""close_effects.py — a retirement close that does each effect once (f0154b0493ed, step A).

THE RULE THIS MODULE EXISTS FOR, verbatim from the spec: every effect happens once;
nothing belonging to another agent or generation is consumed, committed or published;
and when the tool cannot tell whether something happened, it says so and does not
guess. A missing receipt is never a reason to act again; durable evidence is.

WHAT IS HERE
------------
* The close journal, `agents/<slug>/transfers/<GEN>.close.jsonl`, schema
  `tropo-close-effect/1`: one append-only line per state change of the close's
  intent and of each content effect. Delivery is never journaled.
* The plan for one effect: the decision state from the journal, then a reconciler
  against durable evidence, then (only when the evidence is readable and absent) a
  `pending` line, the effect, and its terminal line.
* One reconciler per content effect, and narrower legacy reconcilers for closes made
  before the journal existed (or whose intent could not be written).
* Own-content extraction for every delivery path, and delivery read from origin.

WHAT IS NOT HERE: the writers themselves (tropo-lineage.py keeps them, with their
markers), and the commit transaction (lib/scoped_commit.py `commit_blobs`).

Nothing here runs a child process at import, and `subprocess` is imported inside
the functions that read git: the journal's intent line is written BEFORE the lineage
append, and nothing outward may be reachable before that line is on disk
(test_lineage.py's invariant, extended here by intent).

Built by the T106 Step A sub-builder, 2026-10-05, against f0154b0493ed v0.5 (locked).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "tropo-close-effect/1"
#: The content effects, in the order a close performs them.
EFFECTS = ("entry_sync", "status_note", "memo", "log", "receipts", "crew_brief", "broadcast")
#: The states a decision is read from. `refused` is an attempt outcome and `intent`
#: belongs to the close itself: neither replaces an effect's decision state.
DECISION_STATES = ("pending", "confirmed", "failed", "unknown")
#: "torn-tail" is the journal's own acknowledgement of a torn write (effect "journal"): it is
#: not a decision state, and no content effect's rows ever carry it.
STATES = ("intent",) + DECISION_STATES + ("refused", "torn-tail")
FAULT_EXIT = 75
#: The trailer a close's commit carries; the close-ahead rule (evt 2052) reads it.
CLOSE_TRAILER = "Tropo-Close"
CAPTAINS_LOG_REL = "library/captains-log.md"
STATUS_NOTES_HEADING = "## §Status-Notes"


def close_id(agent: str, gen: str) -> str:
    return f"close:{agent}:{gen}"


def marker(agent: str, gen: str) -> str:
    """The marker line, always on its own line OUTSIDE the authored text."""
    return f"<!-- {close_id(agent, gen)} -->"


def digest(text) -> str | None:
    if text is None:
        return None
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def gesture_id(kind: str, effect: str, reason: str, payload) -> str:
    """The identity of one person's --accept/--redo: the same command gives the same id."""
    return hashlib.sha256("\0".join([kind, effect, reason, payload or ""]).encode("utf-8")).hexdigest()[:16]


def journal_rel(agent: str, gen: str) -> str:
    return f"agents/{agent}/transfers/{gen}.close.jsonl"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rel(root: Path, path: Path) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------- #
# ONE RULE FOR A LINE OF DATA: it ends at "\n" and nowhere else                 #
# --------------------------------------------------------------------------- #
#
# str.splitlines() also breaks at U+2028, U+2029 and U+0085 (and VT, FF, FS to RS), and
# json.dumps(ensure_ascii=False), the writer of the journal, the lineage, the memo log and
# the real emitter's stream lines, leaves the first three RAW inside a JSON string. Split at
# those and one --reason or memo holding U+2028 tears a JSON line in two: the journal reads
# as unreadable, a memo is not found and is appended again, a neighbour's line quoting the
# marker after U+2028 reads as this close's marker (T106 round 3, reproduced at 828865244).
# Every data split in this module goes through these two helpers.

_LINE_KEEPING_END = re.compile(r"[^\n]*\n|[^\n]+")
_LINE_KEEPING_END_BYTES = re.compile(rb"[^\n]*\n|[^\n]+")


def lines_keeping_ends(data):
    """The lines of `data` (str or bytes), each with its "\\n" when it has one; a final
    partial line (a torn write) is the last element, without one."""
    pattern = _LINE_KEEPING_END_BYTES if isinstance(data, (bytes, bytearray)) else _LINE_KEEPING_END
    return pattern.findall(data)


def text_lines(text: str) -> list:
    """The lines of a text, split at "\\n" only, without a final empty element."""
    return [line[:-1] if line.endswith("\n") else line for line in lines_keeping_ends(text)]


# --------------------------------------------------------------------------- #
# Fault injection: for the tests only, and read only when TROPO_TEST_FAULTS=1   #
# --------------------------------------------------------------------------- #

def _faults_on() -> bool:
    return os.environ.get("TROPO_TEST_FAULTS") == "1"


def fault(point: str) -> None:
    """At a named point: exit 75 (TROPO_CLOSE_FAULT=<point>), or pause until the test
    releases it (TROPO_CLOSE_PAUSE=<point>, TROPO_CLOSE_PAUSE_DIR=<dir>). A no-op unless
    TROPO_TEST_FAULTS=1. The exit is os._exit: a kill, with no cleanup and no finally."""
    if not _faults_on():
        return
    if os.environ.get("TROPO_CLOSE_FAULT") == point:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            os._exit(FAULT_EXIT)
    if os.environ.get("TROPO_CLOSE_PAUSE") == point:
        where = Path(os.environ.get("TROPO_CLOSE_PAUSE_DIR") or ".")
        where.mkdir(parents=True, exist_ok=True)
        (where / f"{point}.reached").write_text(str(os.getpid()), encoding="utf-8")
        deadline = time.monotonic() + 120
        while not (where / f"{point}.release").exists() and time.monotonic() < deadline:
            time.sleep(0.05)


def journal_fault_unwritable() -> bool:
    return _faults_on() and os.environ.get("TROPO_CLOSE_FAULT") == "journal-unwritable"


def emit_timeout(default: int = 30) -> int:
    """The emitter's per-attempt timeout; a test may shorten it (TROPO_TEST_FAULTS=1 only)."""
    if _faults_on() and os.environ.get("TROPO_CLOSE_EMIT_TIMEOUT"):
        return int(os.environ["TROPO_CLOSE_EMIT_TIMEOUT"])
    return default


# --------------------------------------------------------------------------- #
# Evidence: what a reconciler found                                            #
# --------------------------------------------------------------------------- #

class Evidence:
    """found (with the found payload's digest, or None when it cannot be known),
    absent (the evidence was readable and holds no mark), or unknown (it could not
    be read, or the match was ambiguous)."""

    __slots__ = ("kind", "digest", "paths", "detail", "legacy")

    def __init__(self, kind, digest=None, paths=(), detail="", legacy=False):
        self.kind, self.digest, self.paths = kind, digest, list(paths)
        self.detail, self.legacy = detail, legacy

    def __repr__(self):
        return f"Evidence({self.kind}, {self.detail!r})"


def found(digest_value=None, paths=(), detail=""):
    return Evidence("found", digest_value, paths, detail)


def absent(paths=(), detail=""):
    return Evidence("absent", None, paths, detail)


def unknown(paths=(), detail=""):
    return Evidence("unknown", None, paths, detail)


def _read_text(path: Path):
    """(text, None) | (None, error) | ('', 'missing'): missing is readable-and-absent."""
    try:
        return path.read_bytes().decode("utf-8", errors="replace"), None
    except FileNotFoundError:
        return None, "missing"
    except OSError as error:
        return None, f"{type(error).__name__}: {error}"


# --------------------------------------------------------------------------- #
# The journal                                                                   #
# --------------------------------------------------------------------------- #

class Journal:
    """The close's own append-only journal. Lines are only ever appended, through the
    same append primitive as the lineage (passed in), and never edited."""

    def __init__(self, root, agent, gen, append_fn):
        self.root, self.agent, self.gen = Path(root), agent, gen
        self.path = self.root / journal_rel(agent, gen)
        self._append = append_fn
        self.lines: list = []
        self.status = "absent"          # absent | readable | unreadable
        self.error = ""
        self.appended = 0
        self.write_error = ""
        self.attempt = 1
        #: the torn tail read past, as "line N is not JSON and is the unterminated last line
        #: (K bytes)", or "" (round 5: the only malformed line a read may pass over unacknowledged)
        self.torn_tail = ""

    @property
    def rel(self) -> str:
        return _rel(self.root, self.path)

    # THE JOURNAL'S READ CONTRACT (round 5; Metis's gate finding, the policy A209 accepted, evt
    # 2167). The locked rule stands: a journal holding a line that is not a journal row is
    # UNREADABLE, every effect unknown, nothing performed, --accept/--redo refused. Two
    # exceptions, both a torn write and nothing else: (1) the LAST line of the file, with no
    # terminating newline (a kill mid-append), read past with a WARN; (2) a line the NEXT row
    # acknowledges as a torn tail, by line number, byte count AND sha256, all three. That
    # acknowledgement is written by the append that terminated the torn line. A blank line is
    # skipped and never counted. No journal line is ever edited or deleted.

    def load(self) -> "Journal":
        try:
            data = self.path.read_bytes()
        except FileNotFoundError:
            self.status, self.lines = "absent", []
            self.attempt = 1
            return self
        except OSError as error:
            self.status, self.error = "unreadable", f"{type(error).__name__}: {error}"
            return self
        items = []    # ("row", number, row) | ("bad", number, body bytes, terminated, why)
        for number, piece in enumerate(lines_keeping_ends(data), 1):
            terminated = piece.endswith(b"\n")
            body = piece[:-1] if terminated else piece
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                items.append(("bad", number, body, terminated, "not UTF-8"))
                continue
            if not text.strip():
                continue      # a blank line (a doubled newline, a hand edit) is skipped, never bad
            try:
                row = json.loads(text)
            except ValueError:
                items.append(("bad", number, body, terminated, "not JSON"))
                continue
            if not isinstance(row, dict) or row.get("schema") != SCHEMA:
                items.append(("bad", number, body, terminated, f"not a {SCHEMA} row"))
                continue
            items.append(("row", number, row))
        lines, untolerated = [], []
        for index, item in enumerate(items):
            if item[0] == "row":
                if item[2].get("close") == close_id(self.agent, self.gen):
                    lines.append(item[2])
                continue
            _kind, number, body, terminated, why = item
            if not terminated and index == len(items) - 1:
                # The last line of the file, without its newline: the torn tail.
                self.torn_tail = f"line {number} is {why} and is the unterminated last line ({len(body)} bytes)"
                continue
            following = items[index + 1] if index + 1 < len(items) else None
            if following is not None and following[0] == "row" and self._acknowledges(following[2], number, body):
                continue
            untolerated.append(f"line {number}: {why}: {body[:60]!r}")
        if untolerated:
            self.status, self.error = "unreadable", "; ".join(untolerated[:3])
            return self
        self.status, self.lines = "readable", lines
        self.attempt = 1 + max((int(r.get("attempt") or 0) for r in self.lines), default=0)
        return self

    def _acknowledges(self, row, number, body) -> bool:
        """Whether `row` acknowledges the torn line `number` holding `body`: line, byte count
        and sha256 must ALL match; a mismatch in any one is a corrupt journal (evt 2167)."""
        checks = (
            row.get("effect") == "journal",
            row.get("state") == "torn-tail",
            row.get("close") == close_id(self.agent, self.gen),
            row.get("line") == number,
            row.get("bytes") == len(body),
            row.get("sha256") == hashlib.sha256(body).hexdigest(),
        )
        return all(checks)

    def _acknowledge_torn_tail(self):
        """Before an append: a last line with no newline is terminated, and when it is not a
        journal row, ONE acknowledgement row is appended first, naming it by line number, byte
        count and sha256, so a later read knows that line was a torn write and not a corrupt
        receipt. The torn line's bytes are never changed. Its effect is "journal", which no
        content effect's decision, last line or gesture lookup ever reads."""
        try:
            data = self.path.read_bytes()
        except FileNotFoundError:
            return
        if not data or data.endswith(b"\n"):
            return
        pieces = lines_keeping_ends(data)
        number, body = len(pieces), pieces[-1]
        self._terminate_partial_line()
        try:
            row = json.loads(body.decode("utf-8"))
            if isinstance(row, dict) and row.get("schema") == SCHEMA:
                return    # a complete row missing only its newline: nothing to acknowledge
        except (ValueError, UnicodeDecodeError):
            pass
        ack = {"schema": SCHEMA, "close": close_id(self.agent, self.gen), "effect": "journal",
               "attempt": self.attempt, "at": now(), "state": "torn-tail", "payload_sha256": None,
               "paths": [self.rel], "reconciled": False, "legacy": False, "accepted": False, "by": None,
               "detail": f"line {number} was a torn write ({len(body)} bytes); terminated, never edited",
               "line": number, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        self._append(self.path, ack)
        self.lines.append(ack)
        self.appended += 1

    def _terminate_partial_line(self):
        """A partial last line (a kill mid-append) gets its newline before the next append,
        so the new line is never glued onto it. The partial line's bytes are not changed."""
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            return
        if not size:
            return
        with self.path.open("rb") as handle:
            handle.seek(size - 1)
            if handle.read(1) == b"\n":
                return
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND)
        try:
            os.write(fd, b"\n")
            os.fsync(fd)
        finally:
            os.close(fd)

    # -- reads ------------------------------------------------------------
    def has_intent(self) -> bool:
        return any(r.get("effect") == "close" and r.get("state") == "intent" for r in self.lines)

    def last(self, effect):
        for row in reversed(self.lines):
            if row.get("effect") == effect:
                return row
        return None

    def decision(self, effect):
        for row in reversed(self.lines):
            if row.get("effect") == effect and row.get("state") in DECISION_STATES:
                return row
        return None

    def accepted_digest(self, effect):
        for row in reversed(self.lines):
            if row.get("effect") == effect and row.get("state") == "confirmed":
                return row.get("payload_sha256")
        return None

    def last_pending_digest(self, effect):
        for row in reversed(self.lines):
            if row.get("effect") == effect and row.get("state") == "pending":
                return row.get("payload_sha256")
        return None

    # -- writes -----------------------------------------------------------
    def record(self, effect, state, *, payload_sha256=None, paths=(), reconciled=False,
               legacy=False, accepted=False, by=None, detail="", force=False, **extra) -> bool:
        """Append one line, unless the outcome equals the effect's last line (the spec's
        "a run appends a line only when its outcome differs"). True when the journal now
        holds this outcome; False when it could not be written."""
        if state not in STATES:   # a misspelt state is a line no reader understands
            raise ValueError(f"journal state {state!r} is not one of {STATES}")
        last = self.last(effect)
        if (not force and last is not None and last.get("state") == state
                and last.get("payload_sha256") == payload_sha256
                and bool(last.get("accepted")) == bool(accepted)):
            return True
        row = {"schema": SCHEMA, "close": close_id(self.agent, self.gen), "effect": effect,
               "attempt": self.attempt, "at": now(), "state": state,
               "payload_sha256": payload_sha256, "paths": list(paths),
               "reconciled": bool(reconciled), "legacy": bool(legacy),
               "accepted": bool(accepted), "by": by, "detail": str(detail)[:400]}
        row.update(extra)
        try:
            if journal_fault_unwritable():
                raise PermissionError(f"[fault journal-unwritable] {self.path}")
            self._acknowledge_torn_tail()
            self._append(self.path, row)
        except OSError as error:
            self.write_error = f"{type(error).__name__}: {error}"
            return False
        self.lines.append(row)
        self.appended += 1
        if self.status == "absent":
            self.status = "readable"
        return True

    def write_intent(self, lineage_rel: str) -> bool:
        """The intent line, immediately before the lineage append. Local preparation,
        like the letter: a death after it and before the append leaves no retired row,
        so the retry is a fresh close."""
        if self.has_intent() and (self.last("close") or {}).get("state") == "intent":
            return True
        return self.record("close", "intent", paths=[lineage_rel],
                           detail="intent to close; the lineage append follows")


# --------------------------------------------------------------------------- #
# Reconcilers                                                                   #
# --------------------------------------------------------------------------- #

def memo_path(root, agent) -> Path:
    """The agent log the memo goes to, resolved through memory_surfaces.agent_log. When
    neither name exists the LEGACY name is created: memory_surfaces' own rule is that
    sites which CREATE a surface keep writing the legacy name until the rename's step 2
    (talos-t65's module docstring), and the live Studio carries only legacy names."""
    from lib import memory_surfaces
    resolved = memory_surfaces.agent_log(root, agent)
    if resolved.is_file():
        return resolved
    return resolved.with_name(memory_surfaces.AGENT_LOG_LEGACY)


def _jsonl_rows(text):
    for raw in text_lines(text):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def reconcile_memo(root, agent, gen) -> Evidence:
    path = memo_path(root, agent)
    rel = _rel(root, path)
    text, error = _read_text(path)
    if error == "missing":
        return absent([rel], "no memo log yet")
    if error:
        return unknown([rel], f"memo log unreadable: {error}")
    cid = close_id(agent, gen)
    for row in _jsonl_rows(text):
        if row.get("close") == cid:
            return found(digest(row.get("note")), [rel], f"memo line marked {cid}")
    return absent([rel], f"no memo line marked {cid}")


def legacy_memo(root, agent, gen) -> Evidence:
    path = memo_path(root, agent)
    rel = _rel(root, path)
    text, error = _read_text(path)
    if error == "missing":
        return absent([rel], "no memo log")
    if error:
        return unknown([rel], f"memo log unreadable: {error}")
    hits = [row for row in _jsonl_rows(text)
            if row.get("kind") == "retirement" and str(row.get("generation")) == gen]
    if len(hits) == 1:
        return found(None, [rel], f"one legacy memo line, kind retirement, generation {gen}")
    if len(hits) > 1:
        return unknown([rel], f"ambiguous: {len(hits)} legacy memo lines for {gen}")
    return absent([rel], f"no legacy memo line for {gen}")


def _log_section(text, agent, gen):
    """(start, end, authored text) of this close's marked Captain's Log section, or None.

    The writer appends `\\n## <agent> <GEN> — <date>\\n\\n<text>\\n<marker>\\n` in one write, so
    the section runs from the FIRST such heading before the marker to the marker line's
    end, and the authored text is what lies between the heading's blank line and the
    marker. A heading inside the authored text cannot come first."""
    mark = marker(agent, gen)
    hit = re.search(rf"^{re.escape(mark)}$\n?", text, re.MULTILINE)
    if not hit:
        return None
    at, end = hit.start(), hit.end()
    head = text.find(f"\n## {agent} {gen} — ")
    if head < 0 or head >= at:
        return (at, end, None)
    heading_end = text.find("\n", head + 1)
    body_start = heading_end + 1
    if text[body_start:body_start + 1] == "\n":
        body_start += 1
    return (head, end, text[body_start:max(body_start, at - 1)])


def reconcile_log(root, agent, gen) -> Evidence:
    path = Path(root) / CAPTAINS_LOG_REL
    text, error = _read_text(path)
    if error == "missing":
        return absent([CAPTAINS_LOG_REL], "no Captain's Log yet")
    if error:
        return unknown([CAPTAINS_LOG_REL], f"Captain's Log unreadable: {error}")
    mark = marker(agent, gen)
    if mark not in text_lines(text):
        return absent([CAPTAINS_LOG_REL], f"no {mark} line")
    section = _log_section(text, agent, gen)
    return found(digest(section[2]) if section and section[2] is not None else None,
                 [CAPTAINS_LOG_REL], f"marker {mark} in the Captain's Log")


def legacy_log(root, agent, gen) -> Evidence:
    path = Path(root) / CAPTAINS_LOG_REL
    text, error = _read_text(path)
    if error == "missing":
        return absent([CAPTAINS_LOG_REL], "no Captain's Log")
    if error:
        return unknown([CAPTAINS_LOG_REL], f"Captain's Log unreadable: {error}")
    hits = re.findall(rf"^##\s+{re.escape(agent)}\s+{re.escape(gen)}\b", text, re.MULTILINE | re.IGNORECASE)
    if len(hits) == 1:
        return found(None, [CAPTAINS_LOG_REL], f"one legacy heading '## {agent} {gen}'")
    if len(hits) > 1:
        return unknown([CAPTAINS_LOG_REL], f"ambiguous: {len(hits)} headings for {agent} {gen}")
    return absent([CAPTAINS_LOG_REL], f"no heading for {agent} {gen}")


def _status_section(body):
    start = body.find(STATUS_NOTES_HEADING)
    if start < 0:
        return None
    rest = body[start + len(STATUS_NOTES_HEADING):]
    nxt = re.search(r"^#{1,2}\s", rest, re.MULTILINE)
    return rest[:nxt.start()] if nxt else rest


def reconcile_status_note(root, agent, gen, *, entry=None, row=None, text=None, journal=None,
                          lineage_rel=None) -> Evidence:
    """The marker line in §Status-Notes of the entry; on the row path, the digest of the
    retired row's `status_note`."""
    if row and row.get("status_note") is not None:
        return found(digest(row.get("status_note")), [lineage_rel] if lineage_rel else [],
                     "carried on the lineage row")
    if entry is None:
        return absent([], "no entry and no note on the row")
    rel = _rel(root, entry)
    body, error = _read_text(Path(entry))
    if error == "missing":
        return absent([rel], "no entry")
    if error:
        return unknown([rel], f"entry unreadable: {error}")
    mark = marker(agent, gen)
    if mark not in text_lines(body):
        return absent([rel], f"no {mark} line")
    if text is not None and f"{text}\n{mark}\n" in body:
        return found(digest(text), [rel], f"marker {mark} after the supplied text")
    pending = journal.last_pending_digest("status_note") if journal else None
    return found(pending, [rel], f"marker {mark} in §Status-Notes")


def legacy_status_note(root, agent, gen, *, entry=None, row=None, lineage_rel=None) -> Evidence:
    if row and row.get("status_note") is not None:
        return found(None, [lineage_rel] if lineage_rel else [], "legacy note on the lineage row")
    if entry is None:
        return absent([], "no entry")
    rel = _rel(root, entry)
    body, error = _read_text(Path(entry))
    if error == "missing":
        return absent([rel], "no entry")
    if error:
        return unknown([rel], f"entry unreadable: {error}")
    section = _status_section(body)
    if section is None:
        return absent([rel], "no §Status-Notes")
    hits = re.findall(rf"(?:\A|\n\n)\s*{re.escape(gen)} -", section)
    if len(hits) == 1:
        return found(None, [rel], f"one legacy paragraph beginning '{gen} -'")
    if len(hits) > 1:
        return unknown([rel], f"ambiguous: {len(hits)} paragraphs beginning '{gen} -'")
    return absent([rel], f"no paragraph beginning '{gen} -'")


def reconcile_receipts(root, agent, gen) -> Evidence:
    rel = f"agents/{agent}/transfers/{gen}.receipts.md"
    try:
        os.stat(Path(root) / rel)
    except FileNotFoundError:
        return absent([rel], "no receipts table")
    except OSError as error:
        return unknown([rel], f"receipts table unreadable: {error}")
    return found(None, [rel], "receipts table exists")


STREAMS_REL = "vault/events/streams"


def _scan_streams(root, match):
    """[(stream rel, line bytes, event)] for events `match` accepts, or an Evidence
    'unknown' when a stream cannot be read. A line that does not parse is skipped:
    a neighbour's half-written line is not this close's event."""
    streams = Path(root) / STREAMS_REL
    if not streams.is_dir():
        return []
    hits = []
    for path in sorted(streams.glob("*.jsonl")):
        try:
            raw = path.read_bytes()
        except OSError as error:
            return unknown([_rel(root, path)], f"stream unreadable: {error}")
        for line in lines_keeping_ends(raw):
            try:
                event = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(event, dict) and match(event):
                hits.append((_rel(root, path), line, event))
    return hits


def _retirement_from(agent):
    def base(event):
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        return (event.get("type") == "tropo.broadcast.crew"
                and event.get("source") == f"/agents/{agent}"
                and data.get("category") == "retirement")
    return base


def find_broadcast(root, agent, gen, legacy=False):
    """The stream hits for this close's broadcast (modern: data.close equal), or the
    legacy match (agent and generation, or a matching headline)."""
    base = _retirement_from(agent)
    cid = close_id(agent, gen)
    if not legacy:
        return _scan_streams(root, lambda e: base(e) and (e.get("data") or {}).get("close") == cid)
    pattern = re.compile(rf"\b{re.escape(agent)}\s+{re.escape(gen)}\b", re.IGNORECASE)

    def legacy_match(event):
        if not base(event):
            return False
        data = event.get("data") or {}
        if data.get("agent") == agent and str(data.get("gen")) == gen:
            return True
        for key in ("headline", "subject", "message", "body"):
            first = str(data.get(key) or "").split("\n", 1)[0]
            if first and pattern.search(first):
                return True
        return False
    return _scan_streams(root, legacy_match)


def reconcile_broadcast(root, agent, gen) -> Evidence:
    hits = find_broadcast(root, agent, gen)
    if isinstance(hits, Evidence):
        return hits
    if hits:
        stream, _line, event = hits[0]
        return found(None, [stream], f"event {event.get('id')} carries data.close")
    return absent([], f"no retirement event carries data.close {close_id(agent, gen)}")


def legacy_broadcast(root, agent, gen) -> Evidence:
    """No legacy evidence for a broadcast means UNKNOWN, never a new emit:
    `--redo broadcast --reason <text>` is the explicit path."""
    hits = find_broadcast(root, agent, gen, legacy=True)
    if isinstance(hits, Evidence):
        return hits
    if len(hits) == 1:
        stream, _line, event = hits[0]
        return found(None, [stream], f"one legacy retirement event {event.get('id')}")
    if len(hits) > 1:
        return unknown(sorted({h[0] for h in hits}), f"ambiguous: {len(hits)} legacy retirement events")
    return unknown([], "no legacy evidence of a broadcast; not sent. --redo broadcast --reason <text> "
                       "is the explicit path")


# --------------------------------------------------------------------------- #
# The plan for one effect                                                       #
# --------------------------------------------------------------------------- #

REDO_CURE = "re-run with the accepted text; or record a person's decision with --redo {e} --reason <text>"


class CloseRun:
    """One run of `retire` over the journal: each content effect planned, performed at
    most once, and its outcome recorded."""

    def __init__(self, root, agent, gen, journal: Journal, *, legacy=False, untracked="",
                 gestures=None, by=None):
        self.root, self.agent, self.gen, self.journal = Path(root), agent, gen, journal
        self.legacy, self.untracked = legacy, untracked
        self.gestures = gestures or {}
        self.consulted: set = set()     # effects whose gesture this run actually read
        self.by = by
        self.effects: dict = {}
        self.warnings: list = []

    # -- reporting ----------------------------------------------------------
    def _report(self, effect, outcome, detail="", paths=(), payload=None):
        row = self.journal.decision(effect) if not self.untracked else None
        report = {"state": "unknown" if self.untracked else (row or {}).get("state"),
                  "outcome": outcome, "detail": detail, "paths": list(paths),
                  "payload_sha256": payload}
        self.effects[effect] = report
        if outcome in ("unknown", "failed", "refused", "refused: no-home") or outcome.startswith("WARN"):
            self.warnings.append(f"{effect}: {outcome} — {detail}")
        return report

    def _cannot_record(self, effect, payload, paths, why):
        return self._report(effect, "unknown",
                            f"the journal could not be written ({self.journal.write_error}); {why}",
                            paths, payload)

    def _unrecorded(self, recorded: bool) -> str:
        """'' when the line was written; otherwise the true sentence (sa.skeptic 290 finding 7:
        an unchecked record() let a no-home refusal claim its text was kept)."""
        return "" if recorded else (f"; NOT RECORDED: the close journal could not be written "
                                    f"({self.journal.write_error}), so this outcome is not on file")

    # -- the plan -----------------------------------------------------------
    def run(self, effect, *, text=None, has_payload=False, reconcile=None, legacy_reconcile=None,
            perform=None, no_home=None):
        """reconcile() -> Evidence; perform() -> (ok, paths, detail). `no_home` names why
        the effect cannot be placed (a status note with no home), or is None."""
        payload = digest(text) if has_payload else None
        if self.untracked:
            return self._report(effect, "unknown", self.untracked + "; not performed", [], payload)

        gesture = self.gestures.get(effect)
        if gesture:
            self.consulted.add(effect)
            return self._gesture(effect, gesture, text, payload, perform, no_home)

        decision = self.journal.decision(effect)
        if decision is not None and decision.get("state") == "confirmed":
            accepted = self.journal.accepted_digest(effect)
            if accepted is None or payload is None or payload == accepted:
                return self._report(effect, "already confirmed", decision.get("detail") or "",
                                    decision.get("paths") or [], payload)
            return self._refuse_changed(effect, payload, accepted)

        evidence = reconcile() if reconcile else absent()
        if evidence.kind == "absent" and self.legacy and legacy_reconcile is not None:
            evidence = legacy_reconcile()
            evidence.legacy = True
        if evidence.kind == "found":
            if not self.journal.record(effect, "confirmed", payload_sha256=evidence.digest,
                                       paths=evidence.paths, reconciled=True, legacy=evidence.legacy,
                                       detail=f"reconciled: {evidence.detail}"):
                return self._cannot_record(effect, payload, evidence.paths, "found, but not recorded")
            if evidence.digest is not None and payload is not None and evidence.digest != payload:
                return self._refuse_changed(effect, payload, evidence.digest)
            return self._report(effect, "reconciled" + (" (legacy)" if evidence.legacy else ""),
                                evidence.detail, evidence.paths, payload)
        if evidence.kind == "unknown":
            recorded = self.journal.record(effect, "unknown", payload_sha256=payload, paths=evidence.paths,
                                           legacy=evidence.legacy, detail=evidence.detail)
            return self._report(effect, "unknown", f"{evidence.detail}; not performed "
                                f"({', '.join(evidence.paths) or 'no path'})" + self._unrecorded(recorded),
                                evidence.paths, payload)
        return self._perform(effect, text, payload, perform, no_home)

    def _refuse_changed(self, effect, payload, accepted):
        detail = (f"changed payload: supplied sha256 {payload} differs from the accepted sha256 "
                  f"{accepted}; nothing was appended and the accepted text stands. Cure: "
                  + REDO_CURE.format(e=effect))
        recorded = self.journal.record(effect, "refused", payload_sha256=payload, accepted_sha256=accepted,
                                       detail=detail)
        return self._report(effect, "refused", detail + self._unrecorded(recorded), [], payload)

    def _gesture(self, effect, gesture, text, payload, perform, no_home):
        """A person's --accept or --redo, CONSUMED BY THE JOURNAL (sa.skeptic 290 finding 1).

        Each gesture has an identity (kind, effect, reason, payload digest) carried on its
        journal lines. The same gesture found in the journal is reported and never performed
        again, so re-running the same command (as a not-committed cure says to) cannot send
        a second broadcast or append a second memo. A new --reason is a new gesture."""
        kind, reason = gesture
        gid = gesture_id(kind, effect, reason, payload)
        earlier = [r for r in self.journal.lines if r.get("effect") == effect and r.get("gesture") == gid]
        if earlier:
            last = earlier[-1]
            if last.get("state") == "pending":
                detail = (f"the same --{kind} {effect} was begun at attempt {last.get('attempt')} and has no "
                          f"outcome line, so whether it happened is unknown; it is not performed again. "
                          f"Check its target, then --accept {effect} --reason <text>, or --redo {effect} "
                          f"with a new --reason")
                recorded = self.journal.record(effect, "unknown", payload_sha256=payload, gesture=gid,
                                               detail=detail)
                return self._report(effect, "unknown", detail + self._unrecorded(recorded),
                                    last.get("paths") or [], payload)
            done = last.get("state") == "confirmed"
            word = ("already accepted" if kind == "accept" else "already redone") if done else \
                f"already tried ({last.get('state')})"
            return self._report(effect, word, f"the same --{kind} {effect} with this --reason is recorded at "
                                f"attempt {last.get('attempt')} ({last.get('state')}: {last.get('detail')}) and "
                                f"is not repeated; give a new --reason to {kind} it again",
                                last.get("paths") or [], payload)
        if kind == "accept":
            if not self.journal.record(effect, "confirmed", payload_sha256=payload, accepted=True, by=self.by,
                                       gesture=gid, detail=f"accepted by a person: {reason}", force=True):
                return self._cannot_record(effect, payload, [], "nothing was accepted")
            return self._report(effect, "accepted", f"accepted by {self.by}: {reason}", [], payload)
        return self._perform(effect, text, payload, perform, no_home, redo=f"redo by {self.by}: {reason}",
                             gesture=gid)

    def _perform(self, effect, text, payload, perform, no_home, redo=None, gesture=None):
        extra = {"gesture": gesture} if gesture else {}
        if no_home:
            kept = self.journal.record(effect, "refused", payload_sha256=payload, detail="no-home",
                                       text=text, force=bool(redo), **extra)
            said = "the text is kept in the journal line (no-home)"
            if not kept:
                said = "the text is NOT kept" + self._unrecorded(kept)
            return self._report(effect, "refused: no-home", f"{no_home}; {said}", [], payload)
        if perform is None:
            return self._report(effect, "absent", "nothing to perform", [], payload)
        if not self.journal.record(effect, "pending", payload_sha256=payload, by=self.by if redo else None,
                                   detail=redo or "performing", force=bool(redo), **extra):
            return self._cannot_record(effect, payload, [], "not performed: nothing outward runs untracked")
        ok, paths, detail = perform()
        fault(f"after-{effect}-write")
        if ok is None:
            # The writer found the effect already there and wrote nothing (the create-only
            # receipts table). A redo says so instead of "redone"; an ordinary run records it.
            if redo:
                note = f"redo not performed: {detail}; nothing was rewritten"
                recorded = self.journal.record(effect, "refused", payload_sha256=payload, paths=paths,
                                               by=self.by, detail=f"{redo}; {note}", **extra)
                return self._report(effect, "refused", note + self._unrecorded(recorded), paths, payload)
            ok = True
        state = "confirmed" if ok else "failed"
        if not self.journal.record(effect, state, payload_sha256=payload, paths=paths, by=self.by if redo else None,
                                   detail=(f"{redo}; " if redo else "") + detail, **extra):
            return self._report(effect, "performed" if ok else "failed",
                                f"{detail}; WARN: its terminal journal line could not be written "
                                f"({self.journal.write_error}); a retry reconciles it", paths, payload)
        return self._report(effect, ("redone" if redo else "performed") if ok else "failed",
                            detail, paths, payload)

    def record_done(self, effect, text, paths, detail):
        """An effect the lineage append itself performed (the status note on the row)."""
        payload = digest(text)
        if self.untracked:
            return self._report(effect, "unknown", self.untracked + "; carried on the lineage row "
                                "with the close itself", paths, payload)
        if not self.journal.record(effect, "confirmed", payload_sha256=payload, paths=paths, detail=detail):
            return self._cannot_record(effect, payload, paths, "carried on the lineage row")
        return self._report(effect, "performed", detail, paths, payload)

    def run_idempotent(self, effect, perform):
        """entry_sync and crew_brief: no marker and no payload. Recorded only when the
        perform changed something; already confirmed is skipped."""
        if self.untracked:
            return self._report(effect, "unknown", self.untracked + "; not performed")
        if effect in self.gestures:
            def adapted():
                outcome, paths, detail = perform()
                return outcome in ("changed", "unchanged"), paths, f"{outcome}: {detail}"
            return self.run(effect, perform=adapted)
        decision = self.journal.decision(effect)
        if decision is not None and decision.get("state") == "confirmed":
            return self._report(effect, "already confirmed", decision.get("detail") or "",
                                decision.get("paths") or [])
        outcome, paths, detail = perform()      # outcome: changed | unchanged | absent | failed
        fault(f"after-{effect}-write")
        if outcome == "changed":
            if not self.journal.record(effect, "confirmed", paths=paths, detail=detail):
                return self._cannot_record(effect, None, paths, "performed, not recorded")
            return self._report(effect, "performed", detail, paths)
        if outcome == "failed":
            return self._report(effect, "failed", detail, paths)
        return self._report(effect, outcome, detail, paths)


# --------------------------------------------------------------------------- #
# Own content per delivery path                                                 #
# --------------------------------------------------------------------------- #

def _git_bytes(root, *args, timeout=60):
    import subprocess  # deliberately local: never reached before the lineage append
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["LC_ALL"] = "C"
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=env, timeout=timeout)


def blob_at(root, ref, rel):
    """The bytes of `rel` at `ref`, or None when the path is not there."""
    done = _git_bytes(root, "cat-file", "blob", f"{ref}:{rel}")
    return done.stdout if done.returncode == 0 else None


class Owned:
    """What this close owns at one path. `kind` is 'whole' (the whole working file is
    this close's) or 'append' (HEAD's blob plus only this close's own units). `blob` is
    the bytes to commit; `pending` names why a person must decide instead."""

    __slots__ = ("path", "kind", "blob", "units", "pending", "head")

    def __init__(self, path, kind, blob=None, units=(), pending="", head=None):
        self.path, self.kind, self.blob, self.units = path, kind, blob, list(units)
        self.pending, self.head = pending, head


def own_whole(root, rel, head_ref):
    path = Path(root) / rel
    try:
        work = path.read_bytes()
    except OSError as error:
        return Owned(rel, "whole", pending=f"could not read {rel}: {error}")
    return Owned(rel, "whole", blob=work, head=blob_at(root, head_ref, rel))


def _line_units(data: bytes, is_own):
    return [line for line in lines_keeping_ends(data) if is_own(line)]


def own_append(root, rel, head_ref, units_in, *, require=False, header=b""):
    """HEAD's blob plus only this close's own units, in file order. `units_in(data)`
    returns the own units of a byte string. Pending when HEAD's blob is not a prefix of
    the working file once this close's own units are set aside on both sides, or when
    `require` and no own unit is found anywhere."""
    path = Path(root) / rel
    head = blob_at(root, head_ref, rel)
    try:
        work = path.read_bytes()
    except FileNotFoundError:
        work = None
    except OSError as error:
        if not require:   # nothing of this close is expected here; an unreadable file is not its to deliver
            return Owned(rel, "append", head=head)
        return Owned(rel, "append", pending=f"could not read {rel}: {error}", head=head)
    base = head or b""
    if work is None:
        if require and not units_in(base):
            return Owned(rel, "append", pending=f"{rel} is gone and this close's own lines cannot be "
                                                f"identified", head=head)
        return Owned(rel, "append", blob=base if head is not None else None, units=units_in(base), head=head)
    if work.startswith(base):
        tail = work[len(base):]
        in_head, in_tail = units_in(base), units_in(tail)
    else:
        # THE PREFIX RULE, READ WITHOUT THIS CLOSE'S OWN UNITS. An earlier run of this close
        # committed HEAD's blob plus its own units, appended after HEAD's lines, while a
        # foreign line (a successor's uncommitted birth row, a neighbour's paragraph) sat
        # before them in the working file. That commit is not a prefix of the working file,
        # yet nothing earlier changed: only this close's own units moved. So the rule is
        # applied to both sides with this close's own units removed; any other difference is
        # still an earlier line that changed, and a person decides.
        in_head, in_work = units_in(base), units_in(work)
        if not _strip(work, in_work).startswith(_strip(base, in_head)) or \
                any(unit not in in_work for unit in in_head):
            return Owned(rel, "append", pending=f"HEAD's blob of {rel} is not a prefix of the working file "
                                                f"(an earlier line changed); a person decides", head=head)
        in_tail = [unit for unit in in_work if unit not in in_head]
    if require and not in_head and not in_tail:
        return Owned(rel, "append", pending=f"this close's own lines in {rel} cannot be identified by "
                                            f"marker, row or id", head=head)
    prefix = b""
    if head is None and header and tail.startswith(header) and in_tail:
        prefix = header
    blob = base + prefix + b"".join(in_tail)
    return Owned(rel, "append", blob=blob, units=in_head + in_tail, head=head)


def _strip(data: bytes, units) -> bytes:
    for unit in units:
        data = data.replace(unit, b"", 1)
    return data


def lineage_units(gen):
    def units(data: bytes):
        def mine(line):
            try:
                row = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return False
            return isinstance(row, dict) and row.get("t") == "retired" and row.get("gen") == gen
        return _line_units(data, mine)
    return units


def memo_units(agent, gen, legacy=False):
    cid = close_id(agent, gen)

    def units(data: bytes):
        def mine(line):
            try:
                row = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return False
            if not isinstance(row, dict):
                return False
            if row.get("close") == cid:
                return True
            return legacy and row.get("kind") == "retirement" and str(row.get("generation")) == gen
        return _line_units(data, mine)
    return units


def log_units(agent, gen, legacy=False):
    def units(data: bytes):
        text = data.decode("utf-8", errors="surrogateescape")
        section = _log_section(text, agent, gen)
        if section is not None:
            return [text[section[0]:section[1]].encode("utf-8", errors="surrogateescape")]
        if legacy:
            hit = re.search(rf"^##\s+{re.escape(agent)}\s+{re.escape(gen)}\b.*?(?=^##\s|\Z)", text,
                            re.MULTILINE | re.IGNORECASE | re.DOTALL)
            if hit:
                return [hit.group(0).encode("utf-8", errors="surrogateescape")]
        return []
    return units


def event_units(event_id):
    def units(data: bytes):
        def mine(line):
            try:
                event = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return False
            return isinstance(event, dict) and event.get("id") == event_id
        return _line_units(data, mine)
    return units


def delivered(root, owned: dict, ref="origin/main"):
    """(delivered, missing): every path's own content is on `ref`. Whole-file paths:
    `ref`'s blob equals the own blob; append-only paths: every own unit is in it.
    A pending path is never delivered."""
    missing = []
    for path, own in owned.items():
        if own.pending:
            missing.append(path)
            continue
        there = blob_at(root, ref, path)
        if own.kind == "whole":
            ok = there is not None and there == own.blob
        else:
            ok = there is not None and all(unit in there for unit in own.units)
        if not ok:
            missing.append(path)
    return (not missing), missing


# --------------------------------------------------------------------------- #
# The close-ahead rule (evt 2052): what a push of HEAD:main would publish       #
# --------------------------------------------------------------------------- #

def unpushed(root, ref="origin/main"):
    """[(sha, subject, close trailers, fold trailers)] in ref..HEAD, oldest last; None
    when git cannot answer."""
    fmt = (f"%H%x1f%s%x1f%(trailers:key={CLOSE_TRAILER},valueonly,separator=%x1d)"
           "%x1f%(trailers:key=Tropo-Fold,valueonly,separator=%x1d)%x1e")
    done = _git_bytes(root, "log", f"--format={fmt}", f"{ref}..HEAD")
    if done.returncode != 0:
        return None
    rows = []
    for record in done.stdout.decode("utf-8", "replace").split("\x1e"):
        record = record.strip("\n")
        if not record.strip():
            continue
        sha, subject, closes, folds = (record.split("\x1f") + ["", "", "", ""])[:4]
        rows.append((sha.strip(), subject, [c.strip() for c in closes.split("\x1d") if c.strip()],
                     [f.strip() for f in folds.split("\x1d") if f.strip()]))
    return rows


def is_own_lifecycle(commit, agent, gen) -> bool:
    """A commit this close may push: it carries this generation's lifecycle trailer."""
    _sha, _subject, closes, folds = commit
    return close_id(agent, gen) in closes or any(f.startswith(f"fold:{agent}:{gen}:") for f in folds)
