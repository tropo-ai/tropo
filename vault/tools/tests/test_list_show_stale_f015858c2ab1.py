#!/usr/bin/env python3
"""f015858c2ab1 (Argus A219's ruling of 24 Oct 2026, compaction-recovery package f0153bb9806c): `tropo-list.py show LIST --stale` lists
the open rows whose record is already done or closed, read-only, so the owner can read each and close the ones that are finished.
`--open` hides the finished rows (f01595b068c6), on the same reader.

THE DEFECT. A working list is how an agent knows what it is doing across sessions and compactions, and it has no end of life for rows: a
record closing does not touch the rows that point at it (by design: a row done never closes its record, and the reverse is undefined).
Talos's list had 55 of its 141 open rows pointing at a record that was already done or closed, and nothing showed them. NEVER auto-close:
a done record does not always mean a row's own remaining work is done (a handoff row can name a record in passing), so the owner reads
each row.

    python3 -B vault/tools/tests/test_list_show_stale_f015858c2ab1.py

Controls: mutate_compaction_lane_f0153bb9806c.py.
"""
from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from test_v1102_slice_f015ead18727 import SurrogateStudio  # noqa: E402

LIST = "11570001"
T_ACTIVE, T_DONE, T_CLOSED, T_ARCHIVED, T_NEW, T_GONE = "7a5c0001", "7a5c0002", "7a5c0003", "7a5c0004", "7a5c0005", "7a5c0099"


class Stale(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="list-stale-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = SurrogateStudio(self.tmp)
        common = {"type": "task", "state": "active"}
        self.studio.write(T_ACTIVE, title="'Still being worked'", status="active", **common)
        self.studio.write(T_DONE, title="'Finished work'", status="done", **common)
        self.studio.write(T_CLOSED, title="'Closed work'", status="closed", resolution="done", closed_by="argus",
                          closed_at="'2026-10-24T07:31:30Z'", type="task", state="active")
        self.studio.write(T_ARCHIVED, title="'Archived work'", status="active", type="task", state="archived")
        self.studio.write(T_NEW, title="'Not started'", status="new", **common)
        self.studio.working_list(LIST, owner="alice")
        for record, text in ((T_ACTIVE, "R1 active"), (T_DONE, "R2 done"), (T_CLOSED, "R3 closed"), (T_ARCHIVED, "R4 archived"),
                             (T_NEW, "R5 new"), (None, "R6 no record at all"), (T_CLOSED, "R7 closed, but its row is finished"),
                             (T_GONE, "R8 points at a record that is not there")):
            args = ["add", LIST, "--text", text, "--as", "alice"] + (["--record", record] if record else [])
            done = self.studio.tl(*args)
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        finish = self.studio.tl("done", LIST, "r7", "--as", "alice", "--reason", "fixture: a finished row")
        self.assertEqual(0, finish.returncode, finish.stdout + finish.stderr)

    def show(self, *flags):
        proc = self.studio.tl("show", LIST, *flags)
        return proc.returncode, proc.stdout + proc.stderr

    def row_ids(self, out):
        import re
        return re.findall(r"^  (r\d+)\b", out, re.M)

    # -- --stale ----------------------------------------------------------------------------------------------------------------------

    def test_stale_lists_exactly_the_open_rows_whose_record_is_done_closed_or_archived(self):
        rc, out = self.show("--stale")
        self.assertEqual(0, rc, out)
        self.assertEqual(["r2", "r3", "r4"], self.row_ids(out), out)

    def test_stale_says_why_each_one_is_listed(self):
        rc, out = self.show("--stale")
        self.assertIn("status done", out)
        self.assertIn("status closed", out)
        self.assertIn("resolution done", out, "a closed record's resolution")
        self.assertIn("closed by argus", out)
        self.assertIn("2026-10-24", out, "and when")
        self.assertIn("archived", out, "an archived record is stale whatever its status says")

    def test_stale_names_the_rows_own_words_so_the_owner_can_decide(self):
        rc, out = self.show("--stale")
        for words in ("R2 done", "R3 closed", "R4 archived"):
            self.assertIn(words, out)

    def test_stale_counts_what_it_found_against_what_is_open(self):
        rc, out = self.show("--stale")
        self.assertIn("3 open row(s) point at a record that is already done or closed (of 7 open)", out)

    def test_stale_is_read_only_and_closes_nothing(self):
        data = self.studio.root / "vault" / "lists" / f"{LIST}.jsonl"
        before = hashlib.sha256(data.read_bytes()).hexdigest()
        events_before = list((self.studio.root / "vault" / "events").rglob("*.jsonl"))
        sizes = {p: p.stat().st_size for p in events_before}
        self.show("--stale")
        self.assertEqual(before, hashlib.sha256(data.read_bytes()).hexdigest(), "the list was written")
        self.assertEqual(sizes, {p: p.stat().st_size for p in (self.studio.root / "vault" / "events").rglob("*.jsonl")}, "an event was written")
        rc, out = self.show("--open")
        self.assertEqual(["r1", "r2", "r3", "r4", "r5", "r6", "r8"], self.row_ids(out), "and every row is still open")

    def test_stale_shows_how_to_close_one_and_never_does_it(self):
        rc, out = self.show("--stale")
        self.assertIn(f"tropo-list.py done {LIST} <row> --as <you> --reason", out)

    def test_a_row_whose_record_cannot_be_read_is_not_called_stale_but_is_named(self):
        rc, out = self.show("--stale")
        self.assertNotIn("r8", self.row_ids(out), "it cannot be said to be stale")
        self.assertIn("1 open row(s) point at a record that was not found", out)

    def test_a_list_with_nothing_stale_says_so(self):
        for row in ("r2", "r3", "r4"):
            self.assertEqual(0, self.studio.tl("done", LIST, row, "--as", "alice", "--reason", "fixture").returncode)
        rc, out = self.show("--stale")
        self.assertEqual(0, rc, out)
        self.assertEqual([], self.row_ids(out))
        self.assertIn("no open row points at a record that is already done or closed", out)

    # -- --open and the plain show -----------------------------------------------------------------------------------------------------

    def test_open_hides_the_finished_rows_and_keeps_the_rest_in_the_lists_order(self):
        rc, out = self.show("--open")
        self.assertEqual(0, rc, out)
        self.assertEqual(["r1", "r2", "r3", "r4", "r5", "r6", "r8"], self.row_ids(out))
        self.assertIn("7 open row(s)", out)
        self.assertNotIn("r7", self.row_ids(out))

    def test_plain_show_is_unchanged_and_still_prints_every_row(self):
        rc, out = self.show()
        self.assertEqual(0, rc, out)
        self.assertEqual(["r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8"], self.row_ids(out))
        self.assertIn("8 row(s)", out)

    def test_open_and_stale_together_are_stale(self):
        rc, out = self.show("--open", "--stale")
        self.assertEqual(["r2", "r3", "r4"], self.row_ids(out))


if __name__ == "__main__":
    unittest.main()
