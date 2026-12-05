#!/usr/bin/env python3
"""f0155821f22d (part 1, Argus A219's ruling of 24 Oct 2026): the working position shows the rows this generation and its predecessor
wrote or changed FIRST, then fills the cap by rank.

THE DEFECT. `list_rows.open_position` ordered open rows by `item_rank`, unranked last. On a long-lived list the ranked rows are the
oldest: Talos T120's list had 141 open rows, boot and recovery showed the 20 top-ranked (work from five generations back) and cut 121,
including the six rows that held the live generation's own state. The one reader serves boot (`orient_boot_current._working_position`),
compaction recovery (`tropo-compact-continue.working_todo`) and the roadmap (no cap), so the cure is one optional argument on the
reader, and callers that do not pass it behave exactly as before.

    python3 -B vault/tools/tests/test_recent_first_position_f0155821f22d.py

Controls: mutate_recent_first_position_f0155821f22d.py.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import list_rows  # noqa: E402

LIST = "11570001"
WRAPPER = (f"---\nuid: '{LIST}'\ntype: list\ntitle: working to-do\nowner: alice\nlist_kind: working\nlist_order: item_rank\n"
           f"data_path: vault/lists/{LIST}.jsonl\nstate: active\n---\n\n## Purpose\nFixture working list.\n")


def row(item_id, *, rank=None, changed=None, added=None, status=None, text=None):
    out = {"item_id": item_id, "item_text": text or f"text of {item_id}"}
    if rank is not None:
        out["item_rank"] = rank
    if changed:
        out["item_changed_at"] = changed
    if added:
        out["item_added_date"] = added
    if status:
        out["item_status"] = status
    return out


class Studio:
    def __init__(self, case, rows, lineage=None):
        self.root = Path(tempfile.mkdtemp(prefix="recent-first-")).resolve()
        case.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "lists").mkdir(parents=True)
        (self.root / "vault" / "files" / f"{LIST}.md").write_text(WRAPPER, encoding="utf-8")
        (self.root / "vault" / "lists" / f"{LIST}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        if lineage is not None:
            (self.root / "agents" / "alice").mkdir(parents=True)
            (self.root / "agents" / "alice" / "lineage.jsonl").write_text(lineage, encoding="utf-8")


def ids(result):
    return [r["item_id"] for r in result["rows"]]


#: Two old ranked rows from long ago, a ranked row changed recently, two unranked rows added this generation, one finished recent row.
OLD1 = row("r1", rank=1, changed="2026-09-01T10:00:00.000000Z", added="2026-09-01")
OLD2 = row("r2", rank=2, changed="2026-09-02T10:00:00.000000Z", added="2026-09-02")
OLD3 = row("r3", changed="2026-09-03T10:00:00.000000Z", added="2026-09-03")            # unranked, old
RECENT_RANKED = row("r4", rank=3, changed="2026-10-16T09:00:00.500000Z", added="2026-09-04")
NEW1 = row("r5", changed="2026-10-16T17:38:57.808116Z", added="2026-10-16")
NEW2 = row("r6", changed="2026-10-24T07:00:00.000000Z", added="2026-10-24")
DONE_RECENT = row("r7", changed="2026-10-24T08:00:00.000000Z", added="2026-10-24", status="done")
SINCE = "2026-10-14T14:10:11Z"


class RecentFirst(unittest.TestCase):
    def test_without_the_argument_the_order_is_the_old_one_exactly(self):
        studio = Studio(self, [NEW2, OLD3, OLD2, NEW1, RECENT_RANKED, OLD1, DONE_RECENT])
        plain = list_rows.open_position(studio.root, "alice", cap=4)
        self.assertEqual(["r1", "r2", "r4", "r3"], ids(plain), "ranked rows by rank, then unranked by id, as today")
        self.assertNotIn("recent_ids", plain, "a caller that asks for no window gets no new keys")

    def test_recent_rows_come_first_newest_first_then_the_rest_by_rank(self):
        studio = Studio(self, [OLD1, OLD2, OLD3, RECENT_RANKED, NEW1, NEW2, DONE_RECENT])
        result = list_rows.open_position(studio.root, "alice", cap=None, recent_since=SINCE)
        self.assertEqual(["r6", "r5", "r4", "r1", "r2", "r3"], ids(result))
        self.assertEqual(["r6", "r5", "r4"], result["recent_ids"])
        self.assertEqual(3, result["recent_count"])
        self.assertEqual(SINCE, result["recent_since"])

    def test_the_defect_the_cap_no_longer_hides_this_generations_rows(self):
        old = [row(f"o{i}", rank=i, changed="2026-09-01T10:00:00.000000Z") for i in range(1, 31)]
        studio = Studio(self, old + [NEW1, NEW2])
        cut_as_before = list_rows.open_position(studio.root, "alice", cap=20)
        self.assertNotIn("r6", ids(cut_as_before), "premise: today the cap hides the newest rows")
        fixed = list_rows.open_position(studio.root, "alice", cap=20, recent_since=SINCE)
        self.assertEqual(["r6", "r5"], ids(fixed)[:2])
        self.assertEqual(20, len(fixed["rows"]))
        self.assertEqual(12, fixed["omitted"], "32 open rows, 20 shown")
        self.assertEqual(32, fixed["open_count"])

    def test_more_recent_rows_than_the_cap_keep_the_newest(self):
        many = [row(f"n{i:02d}", changed=f"2026-10-2{i % 9}T10:00:00.000000Z") for i in range(1, 9)]
        studio = Studio(self, many + [OLD1])
        result = list_rows.open_position(studio.root, "alice", cap=3, recent_since=SINCE)
        self.assertEqual(3, len(result["rows"]))
        stamps = [next(r for r in many if r["item_id"] == i)["item_changed_at"] for i in ids(result)]
        self.assertEqual(sorted(stamps, reverse=True), stamps, "newest first")
        self.assertEqual(8, result["recent_count"], "the count is of all recent open rows, not only the shown ones")
        self.assertEqual(3, len(result["recent_ids"]), "the ids are of the SHOWN recent rows, in the order shown")
        self.assertEqual(ids(result), result["recent_ids"])
        self.assertEqual(6, result["omitted"])
        self.assertNotIn("r1", ids(result))

    def test_a_row_with_only_an_added_date_is_recent_by_that_date(self):
        studio = Studio(self, [OLD1, row("x1", added="2026-10-20")])
        result = list_rows.open_position(studio.root, "alice", recent_since=SINCE)
        self.assertEqual(["x1", "r1"], ids(result))

    def test_a_row_with_no_stamp_at_all_is_not_recent(self):
        studio = Studio(self, [row("x1"), OLD1])
        result = list_rows.open_position(studio.root, "alice", recent_since=SINCE)
        self.assertEqual(["r1", "x1"], ids(result))
        self.assertEqual([], result["recent_ids"])

    def test_a_finished_row_is_never_shown_however_recent(self):
        studio = Studio(self, [DONE_RECENT, OLD1])
        for since in (None, SINCE):
            with self.subTest(since=since):
                self.assertEqual(["r1"], ids(list_rows.open_position(studio.root, "alice", recent_since=since)))

    def test_the_window_is_read_as_a_time_not_as_text(self):
        """Fractional seconds sort before 'Z' as text: 10:00:00.5 is LATER than 10:00:00 but a text compare says earlier."""
        studio = Studio(self, [row("late", changed="2026-10-14T14:10:11.500000Z"), row("early", changed="2026-10-14T14:10:10.999999Z"),
                               OLD1])
        result = list_rows.open_position(studio.root, "alice", recent_since="2026-10-14T14:10:11Z")
        self.assertEqual(["late"], result["recent_ids"])

    def test_an_unreadable_window_changes_nothing(self):
        studio = Studio(self, [OLD2, NEW2, OLD1])
        plain = ids(list_rows.open_position(studio.root, "alice"))
        for bad in ("", "not a time", "2026-13-45"):
            with self.subTest(since=bad):
                self.assertEqual(plain, ids(list_rows.open_position(studio.root, "alice", recent_since=bad)))

    #: A plain row entry's keys, as boot and the roadmap have always had them. Pinned by NAME, not against the same call with a window: a
    #: marker added to every entry would otherwise make the two agree and pass.
    ENTRY_KEYS = ["basis_changes", "basis_now", "basis_state", "item_basis", "item_depends_on", "item_id", "item_rank", "item_record",
                  "item_status", "item_text", "item_why", "provenance"]

    def test_an_entry_keeps_exactly_its_old_shape(self):
        studio = Studio(self, [OLD1, NEW1])
        for since in (None, SINCE):
            with self.subTest(since=since):
                for entry in list_rows.open_position(studio.root, "alice", recent_since=since)["rows"]:
                    self.assertEqual(self.ENTRY_KEYS, sorted(entry),
                                     "the 'recent' facts live on the result, never on a row entry (the roadmap and boot pin the shape)")


LINEAGE = ('{"at": "2026-10-04T10:00:00Z", "gen": "T118", "t": "born"}\n'
           '{"at": "2026-10-14T14:10:11Z", "gen": "T119", "t": "born"}\n'
           '{"at": "2026-10-15T09:00:00Z", "boot_baseline": {"reason": "x"}}\n'
           '{"at": "2026-10-16T17:11:53Z", "gen": "T119", "t": "retired"}\n'
           '{"at": "2026-10-16T17:35:59Z", "gen": "T120", "t": "born"}\n')


class WindowStart(unittest.TestCase):
    def start(self, lineage):
        studio = Studio(self, [OLD1], lineage=lineage)
        return self.window(studio)

    def window(self, studio):
        """The window, or a FAILURE (not an error) when the reader raises: it must never raise into boot."""
        try:
            return list_rows.recent_window_start(studio.root, "alice")
        except Exception as exc:  # noqa: BLE001
            self.fail(f"recent_window_start raised {type(exc).__name__}: {exc}")

    def test_it_is_the_predecessors_birth(self):
        self.assertEqual("2026-10-14T14:10:11Z", self.start(LINEAGE))

    def test_a_first_generation_has_its_own_birth(self):
        self.assertEqual("2026-10-04T10:00:00Z", self.start('{"at": "2026-10-04T10:00:00Z", "gen": "T1", "t": "born"}\n'))

    def test_retire_and_baseline_lines_are_not_births(self):
        """Only `born` lines count. With T120's birth turned into a retire line the births are T118 and T119, and the window is the
        second-to-last of them: T118's."""
        lineage = LINEAGE.replace('"gen": "T120", "t": "born"', '"gen": "T120", "t": "retired"')
        self.assertEqual("2026-10-04T10:00:00Z", self.start(lineage))

    def test_a_generation_born_twice_in_a_row_keeps_the_predecessor_in_the_window(self):
        """Argus A139's history has two consecutive born lines for one generation. The window is the previous DISTINCT generation's
        first birth: taking the second-to-last LINE would start at this generation's own first birth and drop the predecessor's rows."""
        lineage = ('{"at": "2026-10-04T10:00:00Z", "gen": "T118", "t": "born"}\n'
                   '{"at": "2026-10-14T14:10:11Z", "gen": "T119", "t": "born"}\n'
                   '{"at": "2026-10-14T14:40:00Z", "gen": "T119", "t": "born"}\n'
                   '{"at": "2026-10-16T17:35:59Z", "gen": "T120", "t": "born"}\n'
                   '{"at": "2026-10-16T18:00:00Z", "gen": "T120", "t": "born"}\n')
        self.assertEqual("2026-10-14T14:10:11Z", self.start(lineage))

    def test_nothing_readable_is_none_and_never_raises(self):
        for lineage in ("", "\n\n", "not json\n{broken\n", '{"t": "born"}\n', '[1, 2]\n'):
            with self.subTest(lineage=lineage[:20]):
                self.assertIsNone(self.start(lineage))

    def test_no_lineage_file_is_none(self):
        studio = Studio(self, [OLD1], lineage=None)
        self.assertIsNone(self.window(studio))


class StampsThatAreNotTimes(unittest.TestCase):
    """One odd stamp must never cost boot its whole working position: parse_stamp says "not a time", it does not raise."""

    OVERFLOW = ("0001-01-01T00:00:00+05:00", "9999-12-31T23:00:00-05:00")

    def test_an_out_of_range_stamp_is_none(self):
        for stamp in self.OVERFLOW + ("2026-02-30", "2026-13-01T00:00:00Z", "not a time", "", None):
            with self.subTest(stamp=stamp):
                try:
                    self.assertIsNone(list_rows.parse_stamp(stamp))
                except Exception as exc:  # noqa: BLE001
                    self.fail(f"parse_stamp raised {type(exc).__name__}: {exc}")

    def test_a_row_with_such_a_stamp_does_not_take_the_block_down(self):
        odd = row("x1", changed=self.OVERFLOW[0])
        studio = Studio(self, [OLD1, odd, NEW1])
        for since in (None, SINCE, self.OVERFLOW[1]):
            with self.subTest(since=since):
                try:
                    result = list_rows.open_position(studio.root, "alice", recent_since=since)
                except Exception as exc:  # noqa: BLE001
                    self.fail(f"open_position raised {type(exc).__name__}: {exc}")
                self.assertEqual("found", result["outcome"])
                self.assertEqual({"r1", "x1", "r5"}, set(ids(result)), "every row is still shown")

    def test_a_lineage_line_with_such_a_stamp_is_skipped_not_fatal(self):
        lineage = ('{"at": "0001-01-01T00:00:00+05:00", "gen": "T1", "t": "born"}\n'
                   '{"at": "2026-10-14T14:10:11Z", "gen": "T119", "t": "born"}\n')
        studio = Studio(self, [OLD1], lineage=lineage)
        try:
            self.assertEqual("2026-10-14T14:10:11Z", list_rows.recent_window_start(studio.root, "alice"))
        except Exception as exc:  # noqa: BLE001
            self.fail(f"recent_window_start raised {type(exc).__name__}: {exc}")


class CutRecentRowsAreAnnounced(unittest.TestCase):
    """When more rows were written since the window than the cap shows, the report says some recent rows are cut."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location("cc_cut_recent", TOOLS / "tropo-compact-continue.py")
        cls.CC = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.CC
        spec.loader.exec_module(cls.CC)

    def todo(self, **fields):
        base = {"status": "read", "outcome": "found", "items": [{"item_id": "r9", "item_text": "x"}], "cap": 20, "cut": 5, "open_count": 25,
                "recent_since": SINCE, "recent_ids": ["r9"], "recent_count": 1}
        return {**base, **fields}

    def test_a_cut_recent_row_is_named_in_the_recovery_report(self):
        text = "\n".join(self.CC.render_todo(self.todo(recent_count=4)))
        self.assertIn("3 MORE row(s) written since that time are cut by the cap", text)

    def test_nothing_is_said_when_every_recent_row_is_shown(self):
        text = "\n".join(self.CC.render_todo(self.todo(recent_count=1)))
        self.assertNotIn("MORE row(s)", text)


class CallersPassTheWindow(unittest.TestCase):
    """Boot and compaction recovery read the position through the one reader, and BOTH must pass the window: a reader that can order
    recent-first is no cure while the callers never ask. The roadmap, which passes none, keeps rank order (RecentFirst above)."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        spec = importlib.util.spec_from_file_location("cc_recent_first", TOOLS / "tropo-compact-continue.py")
        cls.CC = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.CC
        spec.loader.exec_module(cls.CC)
        from lib import orient_boot_current
        cls.obc = orient_boot_current

    def studio(self, lineage):
        old = [row(f"o{i}", rank=i, changed="2026-09-01T10:00:00.000000Z") for i in range(1, 31)]
        return Studio(self, old + [NEW1, NEW2], lineage=lineage)

    def test_boot_puts_this_generations_rows_first(self):
        position = self.obc._working_position(self.studio(LINEAGE).root, "alice")
        self.assertEqual(["r6", "r5"], ids(position)[:2])
        self.assertEqual(["r6", "r5"], position["recent_ids"])
        self.assertEqual(self.obc.WORKING_POSITION_CAP, len(position["rows"]))

    def test_recovery_puts_this_generations_rows_first_and_says_so(self):
        todo = self.CC.working_todo(self.studio(LINEAGE).root, "alice")
        self.assertEqual(["r6", "r5"], [i["item_id"] for i in todo["items"]][:2])
        self.assertEqual(["r6", "r5"], todo["recent_ids"])
        text = "\n".join(self.CC.render_todo(todo))
        self.assertIn("2 row(s) written since 2026-10-14T14:10:11Z first, newest first", text)

    def test_boot_and_recovery_agree_on_the_rows_and_their_order(self):
        studio = self.studio(LINEAGE)
        boot = ids(self.obc._working_position(studio.root, "alice"))
        recovery = [i["item_id"] for i in self.CC.working_todo(studio.root, "alice")["items"]]
        self.assertEqual(boot, recovery)

    def test_with_no_lineage_both_keep_rank_order_and_the_old_header(self):
        studio = self.studio(None)
        boot = self.obc._working_position(studio.root, "alice")
        todo = self.CC.working_todo(studio.root, "alice")
        self.assertEqual(["o1", "o2", "o3"], ids(boot)[:3])
        self.assertEqual(["o1", "o2", "o3"], [i["item_id"] for i in todo["items"]][:3])
        self.assertNotIn("recent_ids", boot)
        self.assertIn("from the top in the list's own order (item_rank)", "\n".join(self.CC.render_todo(todo)))


if __name__ == "__main__":
    unittest.main()
