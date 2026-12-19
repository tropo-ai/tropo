"""f01520ac33a6 (architecture review v7, finding 15): the events projection rebuilds IN PLACE.

The rebuild used to unlink 00-events-index.sqlite and create a new file at the same path, leaving the old file's -wal and
-shm beside it. A WAL-mode connection still open on the old file then shared the new file's WAL index (the same -shm
inode), and closing it after the new database existed left the next read failing with "no such table: events" (measured
by Talos T132 on the M5, Python 3.9.6 / SQLite 3.54.0; workspace/t132/sqlite/). Argus A228's ruling
(evt_b51c083be28ac6fe_00004070): keep the file in place; one BEGIN IMMEDIATE before the union is read; recreate the table
and indexes, load, verify and commit together; roll back and close on failure; never unlink live WAL files; on corruption
or a busy timeout preserve JSONL delivery and report the failure.

Run: python3 -m pytest vault/tools/tests/test_events_rebuild_in_place_f01520ac33a6.py -q
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))              # the rebuild tool does `from lib import event_identity`


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ledger = _load("rebuild_in_place_ledger_helpers", HERE / "test_event_ledger_distributed_identity.py")
event_identity = ledger.event_identity


class InPlaceRebuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        helper = ledger.DistributedEventIdentityTests("test_emit_dual_writes_only_complete_projection")
        self.tools = helper._prepare_event_cli_sandbox(self.root)
        self.db = self.root / "vault" / "events" / "00-events-index.sqlite"
        self.shm = Path(str(self.db) + "-shm")

    # --- helpers -------------------------------------------------------------------------------------------------
    def emit(self, body: str) -> dict:
        done = subprocess.run(
            [sys.executable, str(self.tools / "tropo-emit-event.py"), "--type", "tropo.message.sent",
             "--source", "/agents/argus", "--as", "argus", "--lifecycle", "evergreen", "--subject", "cdf9b3ad",
             "--data", json.dumps({"body": body})],
            cwd=self.root, capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def rebuild(self) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.tools / "tropo-rebuild-events-sqlite.py")],
                              cwd=self.root, capture_output=True, text=True)

    def seeded(self) -> None:
        """A complete projection holding the legacy event and two emitted ones, built by the real tool."""
        self.emit("one")
        self.assertEqual(0, self.rebuild().returncode)
        self.emit("two")                                           # dual-writes into the complete projection
        self.assertTrue(self.complete())

    def complete(self) -> bool:
        return event_identity.sqlite_projection_complete(self.db, event_identity.load_event_union(self.root))

    def rows(self) -> set:
        conn = sqlite3.connect(self.db)
        try:
            return {r[0] for r in conn.execute("SELECT event_uid FROM events")}
        finally:
            conn.close()

    def inode(self, path: Path):
        return os.stat(path).st_ino if path.exists() else None

    def diverge(self) -> None:
        """Delete one row through its own connection, which is closed: a curable divergence."""
        conn = sqlite3.connect(self.db)
        conn.execute("DELETE FROM events WHERE event_uid = 'legacy_00000001'")
        conn.commit()
        conn.close()
        self.assertFalse(self.complete())

    def tool_module(self):
        """The rebuild tool loaded in this process, pointed at the sandbox the way the pipeline engine points it."""
        module = _load("rebuild_in_place_tool", TOOLS / "tropo-rebuild-events-sqlite.py")
        module.VAULT_ROOT = self.root
        module.JSONL_PATH = self.root / "vault" / "events" / "00-events.jsonl"
        module.SQLITE_PATH = self.db
        return module

    # --- the finding, in the order that failed -----------------------------------------------------------------
    def test_a_reader_that_closes_after_the_rebuild_does_not_break_the_new_projection(self) -> None:
        """The exact order of test_emit_dual_writes_only_complete_projection: an old connection held open, the rebuild
        runs in another process, a new connection is opened, THEN the old one is closed, THEN the new one reads."""
        self.seeded()
        held = sqlite3.connect(self.db)                            # opened, used, never closed: `with` does not close it
        held.execute("DELETE FROM events WHERE event_uid = 'legacy_00000001'")
        held.commit()
        self.assertEqual(0, self.rebuild().returncode)
        fresh = sqlite3.connect(self.db)
        held.close()                                               # the old reader closes after the new database exists
        try:
            self.assertEqual(self.rows(), {r[0] for r in fresh.execute("SELECT event_uid FROM events")})
            self.assertIn("legacy_00000001", {r[0] for r in fresh.execute("SELECT event_uid FROM events")})
        finally:
            fresh.close()
        self.assertTrue(self.complete())

    def test_the_file_and_its_wal_files_stay_in_place_and_an_open_reader_keeps_its_snapshot_through_the_commit(self) -> None:
        """Argus's order: keep the old reader open through commit, close it, then verify fresh reads and emit parity."""
        self.seeded()
        db_inode, shm_inode = self.inode(self.db), self.inode(self.shm)
        self.assertIsNotNone(shm_inode, "a WAL-mode projection keeps its -shm while a connection is open")
        reader = sqlite3.connect(self.db, isolation_level=None)
        reader.execute("BEGIN")
        before = {r[0] for r in reader.execute("SELECT event_uid FROM events")}   # a read snapshot, held open
        self.diverge()                                             # its own connection: delete, commit, close
        self.assertEqual(0, self.rebuild().returncode)             # the rebuild commits while the reader is open
        self.assertEqual(db_inode, self.inode(self.db), "the database file was replaced, not rebuilt in place")
        self.assertEqual(shm_inode, self.inode(self.shm), "the shared-memory file was replaced under an open reader")
        self.assertEqual(before, {r[0] for r in reader.execute("SELECT event_uid FROM events")},
                         "an open reader must keep its snapshot until it ends")
        reader.execute("COMMIT")                                   # snapshot over; the reader now sees the rebuilt rows
        self.assertEqual(self.rows(), {r[0] for r in reader.execute("SELECT event_uid FROM events")})
        reader.close()
        self.assertTrue(self.complete())
        third = self.emit("three")                                 # emit parity after the rebuild
        self.assertIn(third["event_uid"], self.rows())
        self.assertTrue(self.complete())

    # --- failures: reported, rolled back, left as found ----------------------------------------------------------
    def test_an_invalid_union_rolls_back_leaves_the_projection_and_releases_the_lock(self) -> None:
        self.seeded()
        before, inode = self.rows(), self.inode(self.db)
        with (self.root / "vault" / "events" / "00-events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write("{this is not json\n")
        done = self.rebuild()
        self.assertEqual(1, done.returncode)
        self.assertIn("event union invalid", done.stderr)
        self.assertEqual(before, self.rows(), "a failed rebuild changed the projection")
        self.assertEqual(inode, self.inode(self.db))
        other = sqlite3.connect(self.db, timeout=0, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")                       # the rebuild's write lock is gone: it rolled back and closed
            other.execute("ROLLBACK")
        finally:
            other.close()

    def test_a_corrupt_projection_is_reported_and_left_exactly_as_found(self) -> None:
        self.seeded()
        for suffix in ("-wal", "-shm"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        junk = b"this is not a SQLite database " * 64
        self.db.write_bytes(junk)
        inode = self.inode(self.db)
        done = self.rebuild()
        self.assertEqual(1, done.returncode)
        self.assertIn("not replaced", done.stderr)
        self.assertIn("move it and any -wal and -shm files beside it aside", done.stderr, "the failure does not say what to do next")
        self.assertIn("close every process that uses the events database", done.stderr, "recovery must require every user closed")
        self.assertEqual(junk, self.db.read_bytes(), "the corrupt file was changed or replaced")
        self.assertEqual(inode, self.inode(self.db))
        self.assertTrue(event_identity.load_event_union(self.root), "the canonical JSONL stays the delivery truth")

    def test_a_projection_another_writer_holds_is_reported_after_the_busy_timeout_and_left_as_found(self) -> None:
        self.seeded()
        before = self.rows()
        tool = self.tool_module()
        tool.BUSY_TIMEOUT_SECONDS = 0.3
        holder = sqlite3.connect(self.db, timeout=0, isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")                          # another writer holds the write lock
        try:
            started, err = time.monotonic(), io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = tool.rebuild()
            self.assertEqual(1, rc)
            self.assertLess(time.monotonic() - started, 2.5, "the rebuild did not honour BUSY_TIMEOUT_SECONDS")
            self.assertIn("not replaced or removed", err.getvalue())
            self.assertIn("run this tool again when that is done", err.getvalue(), "the failure does not say what to do next")
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(before, self.rows())
        self.diverge()                                             # once the lock is free the same call repairs
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, tool.rebuild())
        self.assertTrue(self.complete())

    def test_a_failure_in_the_middle_of_the_load_restores_the_old_table_whole(self) -> None:
        """The table is dropped and recreated INSIDE the transaction, so an error after the drop must bring back the old
        table with its rows and indexes, not leave an empty or half-loaded one."""
        self.seeded()
        before = self.rows()
        tool = self.tool_module()
        original = tool.event_identity.derive_display_record_order

        def twice_the_first(records):
            ordered = original(records)
            return ordered + [ordered[0]]                          # a duplicate identity: the PRIMARY KEY refuses it

        indexes = lambda: sorted(r[0] for r in sqlite3.connect(self.db).execute(  # noqa: E731
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='events'"))
        indexes_before = indexes()
        err = io.StringIO()
        with mock.patch.object(tool.event_identity, "derive_display_record_order", twice_the_first), \
                contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertEqual(before, self.rows())
        self.assertEqual(indexes_before, indexes())

    def test_a_load_that_does_not_cover_the_union_is_refused_and_rolled_back(self) -> None:
        """Verify before the commit: the rows must be exactly the union's identities. A load that silently drops one is
        a wrong projection that readers would then trust, so it must fail the rebuild and change nothing."""
        self.seeded()
        before = self.rows()
        tool = self.tool_module()
        original = tool.event_identity.derive_display_record_order
        err = io.StringIO()
        with mock.patch.object(tool.event_identity, "derive_display_record_order",
                               lambda records: original(records)[:-1]), contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertIn("verification failed", err.getvalue())
        self.assertEqual(before, self.rows())

    def test_the_write_lock_is_taken_before_the_union_is_read(self) -> None:
        """Argus: one explicit BEGIN IMMEDIATE before reading the union, so the read and the load are one unit under the
        write lock and no other writer to the projection can interleave. (Canonical appends never take this lock, so an
        event appended meanwhile is not in this load; its dual-write waits and the heal covers a timeout.) Observed from
        inside the read: at that moment another writer must already be locked out."""
        self.seeded()
        tool = self.tool_module()
        observed = {}
        original = tool.event_identity.load_event_union_records

        def watching(vault_root):
            probe = sqlite3.connect(self.db, timeout=0, isolation_level=None)
            try:
                probe.execute("BEGIN IMMEDIATE")
                probe.execute("ROLLBACK")
                observed["locked_out"] = False
            except sqlite3.OperationalError:
                observed["locked_out"] = True
            finally:
                probe.close()
            return original(vault_root)

        with mock.patch.object(tool.event_identity, "load_event_union_records", watching), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, tool.rebuild())
        self.assertTrue(observed.get("locked_out"), "the union was read before the write lock was held")

    # --- Argus's hold (evt_b51c083be28ac6fe_00004072): a failure is named by what it is --------------------------------
    def read_only_connect(self, tool):
        """sqlite3.connect forced to open the projection read-only (URI mode=ro), the way Argus's probe did."""
        real = sqlite3.connect

        def connect(target, *args, **kwargs):
            if str(target) == str(self.db):
                return real(f"{self.db.resolve().as_uri()}?mode=ro", uri=True, **kwargs)
            return real(target, *args, **kwargs)
        return mock.patch.object(tool.sqlite3, "connect", connect)

    def test_a_healthy_projection_opened_read_only_is_not_called_damaged_or_told_to_be_moved(self) -> None:
        """Argus's probe: the read-only open succeeds, the write fails later, and a separate connection's integrity_check
        says ok. The old text said 'It is damaged' and advised moving the file and its WAL files: wrong, and harmful."""
        self.seeded()
        before, inode = self.rows(), self.inode(self.db)
        tool = self.tool_module()
        err = io.StringIO()
        with self.read_only_connect(tool), contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        text = err.getvalue()
        probe = sqlite3.connect(self.db)
        try:
            self.assertEqual([("ok",)], probe.execute("PRAGMA integrity_check").fetchall(), "the file really is healthy")
        finally:
            probe.close()
        self.assertNotIn("damaged", text.replace("is not damaged", ""), "a healthy read-only file was called damaged")
        self.assertNotIn("move it", text.replace("do not move it", ""), "a healthy read-only file was told to be moved")
        self.assertIn("may not write to it", text)
        self.assertIn("do not move it", text)
        self.assertEqual(before, self.rows())
        self.assertEqual(inode, self.inode(self.db))
        self.assertTrue(self.complete())

    def test_a_projection_the_process_may_not_write_by_permission_gets_the_same_answer(self) -> None:
        """The product path, no mock: the files are made read-only for this user."""
        self.seeded()
        before = self.rows()
        sidecars = [self.db] + [Path(str(self.db) + s) for s in ("-wal", "-shm") if Path(str(self.db) + s).exists()]
        modes = {p: p.stat().st_mode for p in sidecars}
        for p in sidecars:
            p.chmod(0o444)
        try:
            done = self.rebuild()
        finally:
            for p, mode in modes.items():
                p.chmod(mode)
        self.assertEqual(1, done.returncode)
        self.assertNotIn("It is damaged", done.stderr)
        self.assertNotIn("move it and any", done.stderr)
        self.assertEqual(before, self.rows())

    def test_classify_failure_names_each_kind_by_its_code_or_its_message(self) -> None:
        tool = self.tool_module()

        def err(message, code=None):
            exc = sqlite3.OperationalError(message)
            if code is not None:
                exc.sqlite_errorcode = code                      # what Python 3.11 and later sets
            return exc
        cases = [
            ("database is locked", None, "busy"), ("database table is locked", None, "busy"),
            ("attempt to write a readonly database", None, "readonly"),
            ("disk I/O error", None, "io"), ("database or disk is full", None, "io"),
            ("unable to open database file", None, "io"),
            ("database disk image is malformed", None, "corrupt"), ("file is not a database", None, "corrupt"),
            ("something nobody has seen", None, "unknown"),
            ("whatever the words say", 5, "busy"), ("whatever the words say", 8, "readonly"),
            ("whatever the words say", 10, "io"), ("whatever the words say", 11, "corrupt"),
            ("whatever the words say", 26, "corrupt"), ("whatever the words say", 8 | (2 << 8), "readonly"),
            ("database disk image is malformed", 8, "readonly"),   # the code, when there is one, outranks the words
        ]
        for message, code, kind in cases:
            with self.subTest(message=message, code=code):
                self.assertEqual(kind, tool.classify_failure(err(message, code)))

    def test_only_known_damage_says_damaged_and_it_requires_every_user_closed_first(self) -> None:
        self.seeded()
        tool = self.tool_module()
        exc = sqlite3.DatabaseError("database disk image is malformed")
        damaged = tool.failure_message("corrupt", exc, self.db)
        self.assertIn("It is damaged", damaged)
        self.assertIn("close every process that uses the events database", damaged)
        self.assertLess(damaged.index("close every process"), damaged.index("move it and any -wal and -shm files"),
                        "the instruction to close every user must come before the instruction to move the files")
        for kind in ("busy", "readonly", "io"):
            text = tool.failure_message(kind, sqlite3.OperationalError("x"), self.db)
            self.assertNotIn("It is damaged", text, kind)
            self.assertNotIn("move it and any", text, kind)

    def test_an_error_nobody_recognises_is_judged_by_the_integrity_check(self) -> None:
        self.seeded()
        tool = self.tool_module()
        exc = sqlite3.DatabaseError("a failure nobody has seen before")
        healthy = tool.failure_message(tool.classify_failure(exc), exc, self.db)             # the real check, a healthy file
        self.assertIn("does not look damaged", healthy)
        self.assertIn("do not move it", healthy)
        with mock.patch.object(tool, "_integrity_ok", return_value=False):
            failing = tool.failure_message("unknown", exc, self.db)
        self.assertIn("integrity check also fails", failing)
        self.assertIn("close every process", failing)
        with mock.patch.object(tool, "_integrity_ok", return_value=None):
            unchecked = tool.failure_message("unknown", exc, self.db)
        self.assertIn("could not be run", unchecked)
        self.assertNotIn("It is damaged", unchecked)

    def test_a_failure_in_the_load_that_nobody_recognises_leaves_the_file_and_says_so(self) -> None:
        """An error raised from inside the load (here the PRIMARY KEY refusing a duplicate) is not corruption."""
        self.seeded()
        before = self.rows()
        tool = self.tool_module()
        original = tool.event_identity.derive_display_record_order
        err = io.StringIO()
        with mock.patch.object(tool.event_identity, "derive_display_record_order",
                               lambda records: original(records) + original(records)[:1]), contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertNotIn("It is damaged", err.getvalue())
        self.assertEqual(before, self.rows())

    # --- a held reader on a database that is not in WAL mode blocks the commit --------------------------------------------
    def hold_delete_mode_reader(self):
        """Put the projection in DELETE journal mode (no other connection open) and hold a read transaction on it."""
        switch = sqlite3.connect(self.db)
        try:
            self.assertEqual("delete", switch.execute("PRAGMA journal_mode=DELETE").fetchone()[0])
        finally:
            switch.close()
        reader = sqlite3.connect(self.db, isolation_level=None)
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM events").fetchone()      # a SHARED lock, held until the reader ends
        return reader

    def test_a_held_delete_mode_reader_stalls_a_manual_rebuild_only_for_its_wait_and_leaves_the_file_as_found(self) -> None:
        self.seeded()
        before = self.rows()
        reader = self.hold_delete_mode_reader()
        tool = self.tool_module()
        tool.BUSY_TIMEOUT_SECONDS = 0.4
        err = io.StringIO()
        try:
            started = time.monotonic()
            with contextlib.redirect_stderr(err):
                rc = tool.rebuild()
            elapsed = time.monotonic() - started
        finally:
            reader.execute("ROLLBACK")
            reader.close()
        self.assertEqual(1, rc)
        self.assertGreater(elapsed, 0.3, "the manual run did not wait for the reader at all")
        self.assertLess(elapsed, 4.0)
        self.assertIn("run this tool again when that is done", err.getvalue())
        self.assertNotIn("It is damaged", err.getvalue())
        self.assertEqual(before, self.rows())
        self.diverge()                                                 # the reader is gone: the same call repairs
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, tool.rebuild())
        self.assertTrue(self.complete())

    def test_the_automatic_wait_is_a_few_seconds_in_all_with_a_held_delete_mode_reader(self) -> None:
        """The heal runs the tool with TROPO_SQLITE_AUTOHEAL_ACTIVE set. Through the production entry point
        (heal_sqlite_projection, a real subprocess), with the real bounds: a reader held on a DELETE-mode projection must
        not stall the read that triggered the repair for the manual 30 s."""
        self.seeded()
        self.diverge()
        before = self.rows()
        reader = self.hold_delete_mode_reader()
        bound = sum(self.automatic_bounds())
        try:
            started = time.monotonic()
            healed = event_identity.heal_sqlite_projection(self.root, log=lambda message: None)
            elapsed = time.monotonic() - started
        finally:
            reader.execute("ROLLBACK")
            reader.close()
        self.assertFalse(healed, "a rebuild blocked by a held reader reported success")
        self.assertLess(elapsed, bound + 4.0, f"the heal waited {elapsed:.1f} s; the bound is {bound:g} s plus start-up")
        self.assertEqual(before, self.rows(), "the failed repair changed the projection")

    def automatic_bounds(self):
        return list(self.tool_module().AUTOMATIC_WAITS.values())

    def test_the_heal_starts_the_tool_with_the_automatic_marker_and_a_manual_run_has_none(self) -> None:
        self.seeded()
        self.diverge()
        seen = {}
        real = subprocess.run

        def spy(args, *a, **kw):
            seen["env"] = dict(kw.get("env") or {})
            return real(args, *a, **kw)
        with mock.patch.object(event_identity.subprocess, "run", spy):
            self.assertTrue(event_identity.heal_sqlite_projection(self.root, log=lambda message: None))
        self.assertTrue(seen["env"].get(event_identity.AUTOHEAL_ACTIVE_ENV), "the heal does not mark its run as automatic")
        tool = self.tool_module()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(event_identity.AUTOHEAL_ACTIVE_ENV, None)
            self.assertEqual(tool.BUSY_TIMEOUT_SECONDS, tool._waits(None)["commit"])
        with mock.patch.dict(os.environ, {event_identity.AUTOHEAL_ACTIVE_ENV: "1"}):
            self.assertEqual(tool.AUTOMATIC_WAITS, tool._waits(None))
        self.assertEqual({"wal": 7.0, "lock": 7.0, "commit": 7.0}, tool._waits(7.0))   # --wait outranks both

    def test_wait_option_sets_the_manual_wait_and_refuses_a_negative_one(self) -> None:
        self.seeded()
        holder = sqlite3.connect(self.db, timeout=0, isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")
        try:
            started = time.monotonic()
            done = subprocess.run([sys.executable, str(self.tools / "tropo-rebuild-events-sqlite.py"), "--wait", "0.3"],
                                  cwd=self.root, capture_output=True, text=True)
            elapsed = time.monotonic() - started
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(1, done.returncode)
        self.assertLess(elapsed, 6.0, "--wait 0.3 still waited the default")
        negative = subprocess.run([sys.executable, str(self.tools / "tropo-rebuild-events-sqlite.py"), "--wait", "-1"],
                                  cwd=self.root, capture_output=True, text=True)
        self.assertEqual(2, negative.returncode)

    # --- the independent reader's findings (tip 8d099ff46a): what the first revision still got wrong -----------------
    def grow_legacy_events(self, count: int) -> None:
        """Append `count` legacy events of about 700 bytes each, so a load is bigger than a small page cache."""
        with (self.root / "vault" / "events" / "00-events.jsonl").open("a", encoding="utf-8") as fh:
            for n in range(2, count + 2):
                fh.write(json.dumps({"id": f"{n:08d}", "specversion": "1.0", "type": "tropo.message.sent",
                                     "source": "/agents/argus", "time": "2026-07-15T00:00:00Z", "source_uid": "cdf9b3ad",
                                     "lifecycle": "evergreen", "subject": "cdf9b3ad", "data": {"body": "x" * 700}}) + "\n")

    def test_a_load_bigger_than_the_page_cache_does_not_stall_behind_a_held_delete_mode_reader(self) -> None:
        """F1: every cache spill needs an exclusive lock, and with a reader held on a database that is not in WAL mode
        each spill waited the full wait: the heal stalled its whole 120 s timeout on a 2.6 MB load (stock SQLite; Apple's
        spill threshold is about 82 MB, so only a small cache can show it here). The connection is given a tiny cache the
        way a stock build has one; the tool must turn spilling off for the load."""
        self.grow_legacy_events(600)
        self.assertEqual(0, self.rebuild().returncode)
        self.diverge()
        before = self.rows()
        reader = self.hold_delete_mode_reader()
        tool = self.tool_module()
        tool.AUTOMATIC_WAITS = {"wal": 0.1, "lock": 0.2, "commit": 0.2}
        real = sqlite3.connect

        def small_cache(target, *args, **kwargs):
            conn = real(target, *args, **kwargs)
            if str(target) == str(self.db):
                conn.execute("PRAGMA cache_size = 8")
                conn.execute("PRAGMA cache_spill = 8")             # spill after eight dirty pages
            return conn
        err = io.StringIO()
        try:
            started = time.monotonic()
            with mock.patch.object(tool.sqlite3, "connect", small_cache), \
                    mock.patch.dict(os.environ, {event_identity.AUTOHEAL_ACTIVE_ENV: "1"}), contextlib.redirect_stderr(err):
                rc = tool.rebuild()
            elapsed = time.monotonic() - started
        finally:
            reader.execute("ROLLBACK")
            reader.close()
        self.assertEqual(1, rc)
        self.assertLess(elapsed, 2.0, f"the load waited on the reader at every spill: {elapsed:.1f} s")
        self.assertIn("run this tool again when that is done", err.getvalue())
        self.assertEqual(before, self.rows())

    def damage_a_page(self, db: Path, page: int) -> None:
        """Overwrite one page past the header, so the file still opens and only SQLite's own check can see it."""
        size = sqlite3.connect(db).execute("PRAGMA page_size").fetchone()[0]
        with db.open("r+b") as fh:
            fh.seek((page - 1) * size)
            fh.write(b"\xff" * size)

    def failing_check(self, db: Path) -> bool:
        probe = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return [r[0] for r in probe.execute("PRAGMA integrity_check")] != ["ok"]
        except sqlite3.DatabaseError:
            return True
        finally:
            probe.close()

    def test_a_damaged_delete_mode_file_is_reported_without_being_opened_for_writing(self) -> None:
        """F2a: the write open used to switch the journal mode (header and change counter) before the failure, then tell
        the person to move the file. The damaged file must come out byte for byte as it went in."""
        self.seeded()
        keep = sqlite3.connect(self.db)
        keep.execute("PRAGMA journal_mode=DELETE")
        keep.close()
        for suffix in ("-wal", "-shm"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        self.damage_a_page(self.db, 2)
        self.assertTrue(self.failing_check(self.db), "the fixture is not damaged")
        before = self.db.read_bytes()
        tool = self.tool_module()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertIn("It is damaged", err.getvalue())
        self.assertIn("close every process", err.getvalue())
        self.assertEqual(before, self.db.read_bytes(), "a failed rebuild changed the damaged file")
        self.assertFalse(Path(str(self.db) + "-wal").exists(), "a failed rebuild created a -wal beside the damaged file")

    def test_a_damaged_wal_mode_file_with_a_leftover_wal_is_not_folded_by_the_failed_run(self) -> None:
        """F2b: closing the write connection checkpointed a crash-leftover -wal INTO the damaged database."""
        self.seeded()
        crash = self.root / "crash"
        crash.mkdir()
        live = sqlite3.connect(self.db, isolation_level=None)
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("UPDATE events SET data = '{}' WHERE event_uid = 'legacy_00000001'")   # one page, in the -wal only
        for suffix in ("", "-wal", "-shm"):
            source = Path(str(self.db) + suffix)
            if source.exists():
                (crash / (self.db.name + suffix)).write_bytes(source.read_bytes())
        live.close()
        copy = crash / self.db.name
        self.assertGreater(Path(str(copy) + "-wal").stat().st_size, 0, "the fixture has no leftover -wal frames")
        pristine = copy.read_bytes()
        for page in range(2, len(pristine) // 4096 + 1):             # a page the -wal does not shadow, so reads see it
            copy.write_bytes(pristine)
            self.damage_a_page(copy, page)
            if self.failing_check(copy):
                break
        self.assertTrue(self.failing_check(copy), "the fixture is not damaged")
        wal_before, db_before = Path(str(copy) + "-wal").read_bytes(), copy.read_bytes()
        tool = self.tool_module()
        tool.SQLITE_PATH = copy
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertIn("It is damaged", err.getvalue())
        self.assertEqual(db_before, copy.read_bytes(), "the leftover -wal was folded into the damaged database")
        self.assertEqual(wal_before, Path(str(copy) + "-wal").read_bytes())

    def test_damage_outside_the_events_table_is_reported_not_called_a_rebuild(self) -> None:
        """F4: the rebuild recreates the events table only; damage in another table used to exit 0 as 'Rebuilt'."""
        self.seeded()
        keep = sqlite3.connect(self.db)
        keep.execute("PRAGMA journal_mode=DELETE")
        keep.execute("CREATE TABLE other (x TEXT)")
        keep.executemany("INSERT INTO other VALUES (?)", [("row %d" % n,) for n in range(50)])
        keep.commit()
        root_page = keep.execute("SELECT rootpage FROM sqlite_master WHERE name='other'").fetchone()[0]
        keep.close()
        for suffix in ("-wal", "-shm"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        self.damage_a_page(self.db, root_page)
        self.assertTrue(self.failing_check(self.db), "the fixture is not damaged")
        done = self.rebuild()
        self.assertEqual(1, done.returncode, done.stdout)
        self.assertNotIn("Rebuilt", done.stdout)
        self.assertIn("It is damaged", done.stderr)

    def test_a_failed_open_is_reported_as_one_and_never_tells_the_person_to_move_the_file(self) -> None:
        """F6: nothing opened a file that cannot be opened. Real permission, and the same error through the connection."""
        self.seeded()
        tool = self.tool_module()
        before = self.db.read_bytes()
        err = io.StringIO()
        real = sqlite3.connect

        def refuse(target, *args, **kwargs):
            if str(target) == str(self.db):
                raise sqlite3.OperationalError("unable to open database file")
            return real(target, *args, **kwargs)
        with mock.patch.object(tool.sqlite3, "connect", refuse), contextlib.redirect_stderr(err):
            self.assertEqual(1, tool.rebuild())
        self.assertIn("cannot open the projection", err.getvalue())
        self.assertNotIn("move it", err.getvalue())
        self.assertNotIn("damaged", err.getvalue())
        mode = self.db.stat().st_mode
        self.db.chmod(0)
        try:
            done = self.rebuild()
        finally:
            self.db.chmod(mode)
        self.assertEqual(1, done.returncode)
        self.assertNotIn("move it", done.stderr)
        self.assertNotIn("It is damaged", done.stderr)
        self.assertEqual(before, self.db.read_bytes())

    def test_a_failed_run_leaves_the_wal_and_shm_in_place_while_a_connection_is_open(self) -> None:
        """F7: nothing asserted that the sidecars survive a failure (the 'never unlinks' half of the ruling)."""
        self.seeded()
        held = sqlite3.connect(self.db)                              # keeps the WAL files alive on every SQLite build
        held.execute("SELECT COUNT(*) FROM events").fetchone()
        wal, shm = Path(str(self.db) + "-wal"), Path(str(self.db) + "-shm")
        self.assertTrue(wal.exists() and shm.exists())
        inodes = (self.inode(self.db), self.inode(wal), self.inode(shm))
        try:
            with (self.root / "vault" / "events" / "00-events.jsonl").open("a", encoding="utf-8") as fh:
                fh.write("{this is not json\n")
            self.assertEqual(1, self.rebuild().returncode)           # an invalid union: fails after the lock is taken
            self.assertEqual(inodes, (self.inode(self.db), self.inode(wal), self.inode(shm)),
                             "a failed rebuild replaced or removed the database or a WAL file")
            tool = self.tool_module()
            tool.BUSY_TIMEOUT_SECONDS = 0.2
            holder = sqlite3.connect(self.db, timeout=0, isolation_level=None)
            holder.execute("BEGIN IMMEDIATE")
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, tool.rebuild())              # busy: fails at the lock
            finally:
                holder.execute("ROLLBACK")
                holder.close()
            self.assertEqual(inodes, (self.inode(self.db), self.inode(wal), self.inode(shm)))
        finally:
            held.close()

    def test_wait_option_refuses_what_is_not_a_sensible_number_of_seconds(self) -> None:
        """F9: nan and inf got past the check and failed later with the wrong error."""
        for value in ("nan", "inf", "-1", "-inf", "99999", "abc"):
            with self.subTest(value=value):
                done = subprocess.run([sys.executable, str(self.tools / "tropo-rebuild-events-sqlite.py"),
                                       "--wait", value], cwd=self.root, capture_output=True, text=True)
                self.assertEqual(2, done.returncode, (value, done.stderr))
                self.assertNotIn("event union invalid", done.stderr)

    def test_a_damaged_wal_mode_file_with_no_sidecars_is_still_reported_not_rebuilt(self) -> None:
        """G1 of the second read: Apple's SQLite cannot open a WAL-mode file read-only when neither -wal nor -shm sits
        beside it (a copied or restored file), so the pre-check was silently skipped and damage outside the events table
        came back as 'Rebuilt'. With nothing to recover the check reads the file immutable."""
        self.seeded()
        keep = sqlite3.connect(self.db)
        keep.execute("CREATE TABLE other (x TEXT)")
        keep.executemany("INSERT INTO other VALUES (?)", [("row %d" % n,) for n in range(50)])
        keep.commit()
        self.assertEqual("wal", keep.execute("PRAGMA journal_mode").fetchone()[0])
        keep.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        root_page = keep.execute("SELECT rootpage FROM sqlite_master WHERE name='other'").fetchone()[0]
        keep.close()
        for suffix in ("-wal", "-shm"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        self.damage_a_page(self.db, root_page)
        before = self.db.read_bytes()
        done = self.rebuild()
        self.assertEqual(1, done.returncode, done.stdout)
        self.assertNotIn("Rebuilt", done.stdout)
        self.assertIn("It is damaged", done.stderr)
        self.assertEqual(before, self.db.read_bytes(), "the damaged file was changed")

    def test_the_immutable_fallback_is_used_only_when_nothing_is_left_to_recover(self) -> None:
        """Read immutable, a hot -journal or a -wal with frames is ignored: a half-applied transaction would read as
        damage in a healthy file. So the fallback is refused whenever either exists."""
        self.seeded()
        tool = self.tool_module()
        for suffix in ("-wal", "-shm", "-journal"):
            Path(str(self.db) + suffix).unlink(missing_ok=True)
        calls = []

        def cannot_open(uri):
            calls.append(uri)
            return None
        with mock.patch.object(tool, "_check_once", cannot_open):
            self.assertIsNone(tool._integrity_ok(self.db))
            self.assertEqual(2, len(calls))
            self.assertTrue(calls[0].endswith("?mode=ro") and calls[1].endswith("?mode=ro&immutable=1"), calls)
            for name, content in (("-wal", b"frames"), ("-journal", b"hot")):
                with self.subTest(sidecar=name):
                    calls.clear()
                    sidecar = Path(str(self.db) + name)
                    sidecar.write_bytes(content)
                    try:
                        self.assertIsNone(tool._integrity_ok(self.db))
                    finally:
                        sidecar.unlink()
                    self.assertEqual(1, len(calls), "read a file with something to recover as if it were settled")
            Path(str(self.db) + "-wal").write_bytes(b"")                   # an empty -wal holds nothing to recover
            calls.clear()
            self.assertIsNone(tool._integrity_ok(self.db))
            self.assertEqual(2, len(calls))
            Path(str(self.db) + "-wal").unlink()


if __name__ == "__main__":
    unittest.main(verbosity=2)
