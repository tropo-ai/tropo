#!/usr/bin/env python3
"""f015e7f4196b: `rebuild --only <uid>` could not register a fresh memory entry.

MindBridge (cosmo-c20, v1.96.0): `--only` for a valid agent-scope memory entry printed
"no governed file for <uid> ... a full rebuild reconciles deletions". The file was there; a
full `--apply` registered it. An agent that followed `--only` believed its pin was
registered, or believed it had deleted something. The cause: the incremental resolver tried
vault/files and the One-Home folders and never the two memory homes the FULL rebuild collects
(`.tropo-studio/memory/entries` and `agents/*/.tropo-capsule/memory/entries`). An entry that
was ALREADY indexed freshened fine through its index row's path, which is what masked it.

The incremental path now probes the same two homes, bare name first and then an anchored
`<slug>-<uid>.md`, and a uid that exists nowhere still refuses.

Each check is a plain function run against the real code and again under a MUTATION of the
mechanism it names, where it must fail.
"""
from __future__ import annotations

import contextlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from .test_index_lifecycle import FixtureStudio, _entry_text, _git, rebuild
except ImportError:  # run as a bare module
    from test_index_lifecycle import FixtureStudio, _entry_text, _git, rebuild

AGENT_HOME = "agents/alice/.tropo-capsule/memory/entries"
STUDIO_HOME = ".tropo-studio/memory/entries"


def _indexed(fixture, uid):
    con = sqlite3.connect(str(fixture.root / "vault" / "00-index.sqlite"))
    try:
        return con.execute(
            "SELECT json_extract(fm_json,'$.path'), json_extract(fm_json,'$.title'), "
            "json_extract(fm_json,'$.type') FROM entries WHERE uid=?", (uid,)).fetchone()
    finally:
        con.close()


def _freshen(fixture, uid):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = rebuild.freshen_one(uid, fixture.root)
    return rc, err.getvalue()


def _plant(fixture, home, filename, uid, title="A fresh memory pin"):
    path = fixture.root / home / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_entry_text(uid, state="active", status="active", title=title, entry_type="memory"),
                    encoding="utf-8")
    return path


def _studio(tmp):
    fixture = FixtureStudio(Path(tmp), current_count=1, archive_count=0)
    with contextlib.redirect_stdout(io.StringIO()):
        fixture.prime()
    return fixture


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


def check_an_agent_scope_entry_registers(tmp):
    fixture = _studio(tmp)
    path = _plant(fixture, AGENT_HOME, "abcd1234.md", "abcd1234")
    rc, err = _freshen(fixture, "abcd1234")
    assert rc == 0, "agent-scope memory entry was refused: " + err
    row = _indexed(fixture, "abcd1234")
    assert row and row[0] == str(path.relative_to(fixture.root)), row


def check_a_studio_scope_entry_registers(tmp):
    fixture = _studio(tmp)
    path = _plant(fixture, STUDIO_HOME, "bcde2345.md", "bcde2345")
    rc, err = _freshen(fixture, "bcde2345")
    assert rc == 0, "studio-scope memory entry was refused: " + err
    row = _indexed(fixture, "bcde2345")
    assert row and row[0] == str(path.relative_to(fixture.root)), row


def check_a_slug_named_entry_registers(tmp):
    fixture = _studio(tmp)
    path = _plant(fixture, AGENT_HOME, "a-fresh-pin-f015aaaabbbb.md", "f015aaaabbbb")
    rc, err = _freshen(fixture, "f015aaaabbbb")
    assert rc == 0, "slug-named memory entry was refused: " + err
    row = _indexed(fixture, "f015aaaabbbb")
    assert row and row[0] == str(path.relative_to(fixture.root)), row


class OnlyRegistersMemoryEntries(unittest.TestCase):
    """MUTATIONS (verdict flips), applied by the controls below: the memory lookup returns
    nothing (the old resolver); the lookup is narrowed to the studio home only."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_an_agent_scope_entry_registers(self):
        check_an_agent_scope_entry_registers(self.tmp)

    def test_a_studio_scope_entry_registers(self):
        check_a_studio_scope_entry_registers(self.tmp)

    def test_a_slug_named_entry_registers(self):
        check_a_slug_named_entry_registers(self.tmp)

    def test_a_uid_that_exists_nowhere_still_refuses_and_names_the_memory_homes(self):
        fixture = _studio(self.tmp)
        _plant(fixture, AGENT_HOME, "abcd1234.md", "abcd1234")
        rc, err = _freshen(fixture, "abcd1235")          # one digit off: not this entry
        self.assertEqual(1, rc)
        self.assertIn("no governed file for abcd1235", err)
        self.assertIn("both memory entry homes", err)
        self.assertIsNone(_indexed(fixture, "abcd1235"))

    def test_the_refusal_for_a_deleted_file_names_the_call_that_removes_its_rows_and_that_call_works(self):
        """r120, A207's close note: the refusal ended "a full rebuild reconciles deletions", which sent an agent who
        had not deleted anything toward a rebuild. A file deleted on purpose leaves a stale index row; the call that
        removes it is `--remove <uid>` (the deletion counterpart of `--only`, the one recycle uses). The message must
        name that call, and the call it names must do what the message says."""
        fixture = _studio(self.tmp)
        path = _plant(fixture, AGENT_HOME, "abcd1234.md", "abcd1234")
        rc, err = _freshen(fixture, "abcd1234")
        self.assertEqual(0, rc, err)
        self.assertIsNotNone(_indexed(fixture, "abcd1234"), "premise: the entry is indexed before it is deleted")
        path.unlink()
        rc, err = _freshen(fixture, "abcd1234")
        self.assertEqual(1, rc, "premise: the incremental freshen refuses a file that is gone")
        self.assertIn("--remove abcd1234", err, "the refusal does not name the call that removes a deleted file's rows")
        self.assertNotIn("reconciles deletions", err, "the old sentence sends a reader to a rebuild")
        self.assertIsNotNone(_indexed(fixture, "abcd1234"), "premise: the stale row is still there when --only refuses")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            removed = rebuild.remove_one("abcd1234", fixture.root)
        self.assertEqual(0, removed, "the call the message names failed")
        self.assertIsNone(_indexed(fixture, "abcd1234"), "the call the message names did not remove the stale row")

    def test_an_entry_in_another_agents_home_is_found_too(self):
        fixture = _studio(self.tmp)
        _plant(fixture, "agents/bob/.tropo-capsule/memory/entries", "cdef3456.md", "cdef3456")
        rc, err = _freshen(fixture, "cdef3456")
        self.assertEqual(0, rc, err)

    def test_the_row_only_writes_matches_the_row_a_full_rebuild_writes(self):
        """One entry, two paths to the index: they must describe it the same way."""
        fixture = _studio(self.tmp)
        _plant(fixture, AGENT_HOME, "abcd1234.md", "abcd1234", title="Parity pin")
        rc, err = _freshen(fixture, "abcd1234")
        self.assertEqual(0, rc, err)
        via_only = _indexed(fixture, "abcd1234")
        # a full RECONCILE refuses uncommitted derivation inputs by design, so land the
        # entry the way a real Studio has before it reconciles
        _git(fixture.root, "add", "-f", "agents")
        _git(fixture.root, "commit", "-q", "-m", "land the memory entry")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, rebuild.rebuild_index(fixture.root, True, reconcile=True))
        via_full = _indexed(fixture, "abcd1234")
        self.assertEqual(via_full, via_only)
        self.assertEqual("Parity pin", via_only[1])

    def test_an_ordinary_vault_file_is_unaffected(self):
        fixture = _studio(self.tmp)
        (fixture.files / "cdef3456.md").write_text(
            _entry_text("cdef3456", state="active", status="active"), encoding="utf-8")
        rc, err = _freshen(fixture, "cdef3456")
        self.assertEqual(0, rc, err)

    # -- controls: remove the mechanism, the verdict must flip ----------------

    def test_control_the_old_resolver_refuses_every_memory_entry(self):
        with mock.patch.object(rebuild, "_memory_entry_fp", lambda uid, vault_root: None):
            for check in (check_an_agent_scope_entry_registers, check_a_studio_scope_entry_registers,
                          check_a_slug_named_entry_registers):
                with self.subTest(check=check.__name__):
                    with tempfile.TemporaryDirectory() as tmp:
                        with self.assertRaises(AssertionError):
                            check(tmp)

    def test_control_a_lookup_narrowed_to_the_studio_home_misses_the_agent_home(self):
        def studio_only(vault_root):
            yield vault_root / ".tropo-studio" / "memory" / "entries"
        with mock.patch.object(rebuild, "_memory_entry_homes", studio_only):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(AssertionError):
                    check_an_agent_scope_entry_registers(tmp)
            with tempfile.TemporaryDirectory() as tmp:
                check_a_studio_scope_entry_registers(tmp)   # and the home it kept still works

    def test_control_the_baseline_checks_pass_against_the_real_code(self):
        for check in (check_an_agent_scope_entry_registers, check_a_studio_scope_entry_registers,
                      check_a_slug_named_entry_registers):
            with tempfile.TemporaryDirectory() as tmp:
                check(tmp)


if __name__ == "__main__":
    unittest.main()
