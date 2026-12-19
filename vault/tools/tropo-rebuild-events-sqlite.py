#!/usr/bin/env python3
"""
---
uid: 4d20a322
type: tool
name: rebuild-events-sqlite
title: "rebuild-events-sqlite — Regenerate SQLite from Canonical JSONL"
status: active
owner: talos
domain: messaging
transport: cli
cli_command: "python3 vault/tools/tropo-rebuild-events-sqlite.py"
implementation_kind: python-script
spawnable_by: [talos, vela]
input:
  type: object
  properties:
    dry_run: {type: boolean, description: "Print row count without writing"}
output:
  type: object
  properties:
    rows_written: {type: integer}
write_scope: [vault/events/]
created: 2026-05-26
created_by: talos-t10
version: "1.3"
v1_3_note: "Argus A228's hold on finding 15 (evt_b51c083be28ac6fe_00004072, task f01520ac33a6), three changes. (a) A failure is named by what it is: busy, read-only, disk I/O, known corruption, or unknown; only known corruption (or an unknown error whose own integrity check fails) says 'damaged' and advises moving files, so a healthy file opened read-only is no longer told to be moved. (b) The damaged-file instruction requires every process that uses the events database to be closed first. (c) An automatic run (the heal sets TROPO_SQLITE_AUTOHEAL_ACTIVE) waits at most 5 s in all (1 s for WAL setup, 2 s for the write lock, 2 s for the commit), so a held reader cannot stall a read for 30 s, and the load runs with the page-cache spill off so no step in it can wait longer (a spill needs an exclusive lock; measured: the heal stalled its whole 120 s on a 2.6 MB load without this); a manual run keeps the 30 s wait at each step, or --wait SECONDS. (d) A read-only integrity check runs before any write open: a failing file is reported as found and never opened for writing (the write open switches the journal mode and its close checkpoints a leftover -wal into the file), and damage outside the events table is no longer reported as a rebuild."
v1_2_note: "Rebuilds IN PLACE (architecture review v7 finding 15, Argus A228 ruling evt_b51c083be28ac6fe_00004070, task f01520ac33a6): one BEGIN IMMEDIATE before the union is read; drop and recreate the table and indexes, load, verify and commit together; roll back and close on failure; never unlinks the database or its WAL files. Corruption and a busy timeout exit 1 and leave the file as found, so a corrupt projection is no longer cured by the rebuild: move it aside first (the canonical JSONL stays the delivery truth). Signature, module paths and the success line are unchanged."
v1_1_note: "Distributed Event Ledger projection: unions immutable legacy epoch + per-writer streams, keys by event_uid, derives display_seq, and carries writer/local/correlation/causation fields."
governed_by: d5e1b4a3
member_of: ["8dd772a0"]
schema_version: 2
extraction_scope: ship
---

Recovery tool: regenerate 00-events-index.sqlite from canonical 00-events.jsonl.
Use when SQLite is missing or diverged from JSONL. It rebuilds IN PLACE in one transaction and never unlinks the file
or its WAL files. A failure is reported (exit 1) with its own name and next step, and the file is left as found; the
canonical JSONL stays the delivery truth. Only a damaged file is told to be moved aside, and only after EVERY process that
uses the events database (agents, watches, the app) has been closed. A manual run waits up to 30 s for another process
(--wait SECONDS changes it) at each of three steps, so up to three times that in all; an automatic run, started by the
heal, waits at most 5 s in all, plus about 1 s (up to 2 s under a writer that commits in a loop) to open the read-only integrity check that runs first. A file that fails
that check is reported and never opened for writing.
"""

from __future__ import annotations
import argparse, json, os, sqlite3, sys
from pathlib import Path

from lib import event_identity

VAULT_ROOT = Path(__file__).resolve().parents[2]
JSONL_PATH = VAULT_ROOT / "vault" / "events" / "00-events.jsonl"
SQLITE_PATH = VAULT_ROOT / "vault" / "events" / "00-events-index.sqlite"


# How long a MANUAL repair waits for another process before it gives up and reports, at each step (--wait overrides it).
BUSY_TIMEOUT_SECONDS = 30.0

# An AUTOMATIC repair (the heal sets this variable) is a read that happens to be repairing, so it waits a few seconds in
# all, not 30: WAL setup, then the write lock, then the commit. A reader that is still open on a database that is not in
# WAL mode blocks the commit, and nobody should sit behind it for half a minute.
AUTOMATIC_WAITS = {"wal": 1.0, "lock": 2.0, "commit": 2.0}
MAX_WAIT_SECONDS = 3600.0


def _waits(wait_seconds: float | None) -> dict:
    """How long each step may wait for another process: --wait if given, the short bound when the heal started this
    run, else the manual default."""
    if wait_seconds is not None:
        return {step: float(wait_seconds) for step in AUTOMATIC_WAITS}
    if os.environ.get(event_identity.AUTOHEAL_ACTIVE_ENV):
        return dict(AUTOMATIC_WAITS)
    return {step: BUSY_TIMEOUT_SECONDS for step in AUTOMATIC_WAITS}


def _set_wait(conn: sqlite3.Connection, seconds: float) -> None:
    conn.execute(f"PRAGMA busy_timeout = {int(seconds * 1000)}")


# What a failure is, by SQLite's own result code when this Python has it (3.11 and later) and by its message when not.
_CODE_KINDS = {5: "busy", 6: "busy", 8: "readonly", 10: "io", 13: "io", 14: "io", 11: "corrupt", 26: "corrupt"}
_MESSAGE_KINDS = (
    ("busy", ("locked", "busy")),
    ("readonly", ("readonly", "read-only", "read only")),
    ("io", ("disk i/o", "i/o error", "disk is full", "unable to open")),
    ("corrupt", ("malformed", "not a database", "corrupt", "encrypted")),
)


def classify_failure(exc: sqlite3.Error) -> str:
    """Name what failed: busy, readonly, io, corrupt (known damage) or unknown. Only corrupt means a damaged file."""
    code = getattr(exc, "sqlite_errorcode", None)
    if isinstance(code, int) and (code & 0xFF) in _CODE_KINDS:
        return _CODE_KINDS[code & 0xFF]
    text = str(exc).lower()
    for kind, words in _MESSAGE_KINDS:
        if any(word in text for word in words):
            return kind
    return "unknown"


def _check_once(uri: str):
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
    except (sqlite3.Error, OSError):
        return None
    try:
        return [row[0] for row in conn.execute("PRAGMA integrity_check")] == ["ok"]
    except sqlite3.Error as exc:
        return False if classify_failure(exc) == "corrupt" else None
    finally:
        conn.close()


def _nothing_to_recover(path: Path) -> bool:
    """True when no -wal holds frames and no -journal exists beside the file, so reading it as it stands cannot show a
    half-applied transaction as damage."""
    wal, journal = Path(str(path) + "-wal"), Path(str(path) + "-journal")
    return not journal.exists() and not (wal.exists() and wal.stat().st_size > 0)


def _integrity_ok(path: Path):
    """True or False from SQLite's own integrity check on a fresh READ-ONLY connection (it never writes, never switches
    the journal mode and never checkpoints a leftover -wal into the file); None when the check could not be run (busy,
    cannot open). A check that itself fails with a corruption error is a failed check: False. Waits about 1 s to open
    (up to about 2 s under a writer that commits in a loop).

    Some SQLite builds (Apple's) cannot open a WAL-mode file read-only when neither -wal nor -shm sits beside it, as after
    a copy or restore. With nothing to recover (no -wal frames, no -journal) the file is then read `immutable`, which
    needs no sidecar and writes nothing; with anything to recover it never is, since that could call a healthy file damaged."""
    base = path.resolve().as_uri()
    verdict = _check_once(f"{base}?mode=ro")
    if verdict is None and _nothing_to_recover(path):
        verdict = _check_once(f"{base}?mode=ro&immutable=1")
    return verdict


def failure_message(kind: str, exc: sqlite3.Error, path: Path) -> str:
    """The sentence a person is given: what happened, that nothing was changed, and what to do next."""
    kept = "It was not replaced or removed; the canonical JSONL remains the delivery truth."
    head = f"ERROR: the projection could not be rebuilt in place: {exc}. {kept} "
    damaged = ("It is damaged: close every process that uses the events database (agents, watches, the app) first, "
               "then move it and any -wal and -shm files beside it aside, then run this tool again.")
    if kind == "busy":
        return head + ("Another process holds it, a writer or a reader that is still open: run this tool again when "
                       "that is done (--wait SECONDS waits longer). If nothing else is using it, check that the folder "
                       "and the -wal and -shm files beside it are writable.")
    if kind == "readonly":
        return head + ("The file is not damaged by this: this process may not write to it (a read-only file, folder or "
                       "mount, or a read-only connection). Fix the permission and run this tool again; do not move it.")
    if kind == "io":
        return head + ("The disk reported an error (a full disk, unreadable media or a missing folder), which says "
                       "nothing about the file itself. Fix the disk and run this tool again; do not move the file.")
    if kind == "corrupt":
        return head + damaged
    verdict = _integrity_ok(path)
    if verdict is True:
        return head + ("The cause is not one this tool knows, and the file passes SQLite's own integrity check, so it "
                       "does not look damaged: do not move it. Run this tool again, and report this line if it repeats.")
    if verdict is False:
        return head + "SQLite's integrity check also fails. " + damaged
    return head + ("The cause is not one this tool knows, and the integrity check could not be run: do not move the "
                   "file yet. Report this line.")


def rebuild(dry_run: bool = False, wait_seconds: float | None = None) -> int:
    """Rebuild the projection IN PLACE: the database file and its WAL files are never unlinked or swapped.

    Argus A228's ruling on finding 15 (evt_b51c083be28ac6fe_00004070): one explicit BEGIN IMMEDIATE before the union is
    read, so the read and the load are one unit under the write lock and no other writer to the projection (an emitter's
    dual-write) can interleave; recreate the table and its indexes, load, verify and commit together, and roll back and
    close on any failure. A reader that is open meanwhile keeps its snapshot until the commit. Unlinking a WAL-mode
    database under a reader let that reader's later close damage the new file's shared WAL index. On corruption or a
    busy timeout the old file is left as it was, the failure is reported with a non-zero exit, and the canonical JSONL
    stays the delivery truth either way.

    What the lock does NOT do: canonical appends (the JSONL and stream files) never take the SQLite lock, so an event
    appended while the load runs is not in this load. Its dual-write waits for the lock; if that outlasts the emitter's own
    timeout the projection is left detectably incomplete and the next read's heal repairs it. An independent reader found
    no path where an event is missing and the projection still reports itself complete (14 December).
    """
    if not JSONL_PATH.exists():
        print("ERROR: 00-events.jsonl not found", file=sys.stderr)
        return 1

    if dry_run:
        try:
            records = event_identity.load_event_union_records(VAULT_ROOT)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"ERROR: event union invalid: {exc}", file=sys.stderr)
            return 1
        print(f"DRY RUN: {len(records)} unique event(s) would be written to SQLite")
        return 0

    # Look before writing: a file that fails SQLite's own integrity check is reported as found, and is never opened for
    # writing here (the read-write open below switches the journal mode, and its close checkpoints a leftover -wal into the
    # file), and damage outside the events table is no longer reported as a successful rebuild.
    if SQLITE_PATH.exists() and _integrity_ok(SQLITE_PATH) is False:
        print(failure_message("corrupt", "SQLite's own integrity check fails on it", SQLITE_PATH), file=sys.stderr)
        return 1

    waits = _waits(wait_seconds)
    try:
        # isolation_level=None: no implicit transactions, so the one BEGIN IMMEDIATE below is the only one there is.
        conn = sqlite3.connect(str(SQLITE_PATH), timeout=waits["lock"], isolation_level=None)
    except sqlite3.Error as exc:
        print(f"ERROR: cannot open the projection {SQLITE_PATH.name}: {exc}. It was not replaced; "
              "the canonical JSONL remains the delivery truth.", file=sys.stderr)
        return 1
    in_transaction = False
    try:
        try:
            _set_wait(conn, waits["wal"])
            conn.execute("PRAGMA journal_mode=WAL")      # outside any transaction; a no-op on a database already in WAL
        except sqlite3.OperationalError:
            pass                                          # another connection holds it in another mode: not needed for correctness
        # Without this, a load bigger than the page cache spills dirty pages to the file as it goes, and on a database that
        # is not in WAL mode every spill asks for an exclusive lock and waits the full wait for a reader that is still open:
        # the heal stalled for its whole 120 s on a 2.6 MB load. Held in memory, the load takes no lock beyond the write
        # lock until the commit, which waits its own bounded time. The cost is the projection's size in memory, once.
        conn.execute("PRAGMA cache_spill = OFF")
        _set_wait(conn, waits["lock"])
        conn.execute("BEGIN IMMEDIATE")                   # the write lock, taken BEFORE the union is read
        in_transaction = True
        records = event_identity.load_event_union_records(VAULT_ROOT)
        ordered = event_identity.derive_display_record_order(records)
        _load_projection(conn, records, ordered)
        _set_wait(conn, waits["commit"])
        conn.execute("COMMIT")
        in_transaction = False
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: event union invalid: {exc}. The projection's rows were not changed.", file=sys.stderr)
        return 1
    except sqlite3.Error as exc:
        # Each kind of failure gets the same exit and the same promise (nothing replaced, JSONL still the truth) and its
        # own name and next step: only known damage is told to be moved. Roll back and close first, so the integrity
        # check an unknown error runs is not held up by this connection.
        if in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            in_transaction = False
        conn.close()
        print(failure_message(classify_failure(exc), exc, SQLITE_PATH), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERROR: the projection rebuild failed and was rolled back: {exc}", file=sys.stderr)
        return 1
    finally:
        if in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        conn.close()
    print(f"Rebuilt: {len(records)} unique event(s) → {SQLITE_PATH.name}")
    return 0


def _load_projection(conn: sqlite3.Connection, records: list, ordered: list) -> None:
    """Recreate the table and indexes and load every record inside the caller's transaction, then verify the rows
    against the union. Raises (so the caller rolls back) when the rows are not exactly the union's identities."""
    conn.execute("DROP TABLE IF EXISTS events")           # its indexes go with it
    conn.execute("""
        CREATE TABLE events (
            event_uid TEXT PRIMARY KEY, id TEXT NOT NULL,
            display_seq INTEGER NOT NULL,
            specversion TEXT NOT NULL, type TEXT NOT NULL,
            source TEXT NOT NULL, time TEXT NOT NULL, subject TEXT,
            source_uid TEXT NOT NULL, lifecycle TEXT NOT NULL,
            correlationid TEXT, causationid TEXT,
            writer_instance_uid TEXT, stream_uid TEXT, local_seq INTEGER,
            data TEXT, raw TEXT NOT NULL
        )
    """)
    conn.execute("CREATE UNIQUE INDEX idx_raw_id ON events(id)")
    conn.execute("CREATE INDEX idx_display_seq ON events(display_seq)")
    conn.execute("CREATE INDEX idx_type ON events(type)")
    conn.execute("CREATE INDEX idx_source_uid ON events(source_uid)")
    conn.execute("CREATE INDEX idx_correlationid ON events(correlationid)")
    conn.execute("CREATE INDEX idx_causationid ON events(causationid)")

    for display_seq, record in ordered:
        ev = record["event"]
        event_uid = record["event_uid"]
        conn.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (event_uid, ev.get("id"), display_seq, ev.get("specversion"),
             ev.get("type"), ev.get("source"), ev.get("time"), ev.get("subject"),
             ev.get("source_uid"), ev.get("lifecycle"), ev.get("correlationid"),
             ev.get("causationid"), ev.get("writer_instance_uid"),
             ev.get("stream_uid"), ev.get("local_seq"),
             json.dumps(ev.get("data")) if ev.get("data") else None,
             record["raw"])
        )

    # Verify before the commit: the rows are exactly the union's identities, once each. A mismatch rolls the whole load back.
    loaded = [row[0] for row in conn.execute("SELECT event_uid FROM events")]
    expected = {record["event_uid"] for record in records}
    if len(loaded) != len(records) or set(loaded) != expected:
        raise RuntimeError(f"verification failed: {len(loaded)} row(s) loaded, {len(records)} expected, "
                           f"{len(set(loaded) ^ expected)} identity difference(s)")


def main() -> int:
    p = argparse.ArgumentParser(description="Rebuild SQLite from canonical JSONL")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--wait", type=float, metavar="SECONDS",
                   help=f"how long EACH of three steps (WAL setup, write lock, commit) waits for another process "
                        f"(default {BUSY_TIMEOUT_SECONDS:g}, so up to three times that in all; when the heal runs this the "
                        f"waits are {sum(AUTOMATIC_WAITS.values()):g} s in all, plus about 1 s for the integrity check)")
    args = p.parse_args()
    if args.wait is not None and not (0 <= args.wait <= MAX_WAIT_SECONDS):
        p.error(f"--wait must be a number of seconds from 0 to {MAX_WAIT_SECONDS:g}")
    return rebuild(dry_run=args.dry_run, wait_seconds=args.wait)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
