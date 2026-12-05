"""The undispositioned-stale backlog check counts work, not standing records (argus-a218, 2026-10-15).

A loop is a standing definition and a memory entry is a pin. Counted as work, two shipped loops and one
memory entry crossed 45 days and turned a v1.103 box's own post-upgrade diagnostic red: a failure that
time alone produces, in every customer box. The control is the sibling in the same folder: a task of the
same age must still count, so the check can still fail.

Run: python3 -B vault/tools/tests/test_stale_backlog_standing_records.py
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
_spec = importlib.util.spec_from_file_location("validate_for_stale_backlog", str(TOOLS / "tropo-validate.py"))
validate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate)


def _record(files: Path, uid: str, rtype: str, modified: dt.date) -> None:
    (files / f"{uid}.md").write_text(
        f"---\nuid: {uid}\ntype: {rtype}\ntitle: \"{rtype} fixture\"\nstatus: active\nstate: active\n"
        f"owner: fixture\nmodified: '{modified.isoformat()}'\n---\n\nbody\n", encoding="utf-8")


class StandingRecordsAreNotBacklog(unittest.TestCase):

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="stale-backlog-"))
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        grandfather = dt.date.fromisoformat(validate.CHECK_UDB_GRANDFATHER_DATE)
        # Older than 45 days but after the grandfather cutoff, so a work item would count as stale.
        self.old = max(dt.date.today() - dt.timedelta(days=60), grandfather + dt.timedelta(days=1))
        self.assertLess(self.old, dt.date.today() - dt.timedelta(days=45), "fixture date is not stale")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_an_old_loop_and_an_old_memory_entry_are_not_counted(self):
        _record(self.files, "f015aaaa0001", "loop", self.old)
        _record(self.files, "f015aaaa0002", "memory", self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        self.assertEqual((0, 0), (checked, stale))

    def test_an_old_task_beside_them_still_counts(self):
        _record(self.files, "f015aaaa0001", "loop", self.old)
        _record(self.files, "f015aaaa0002", "memory", self.old)
        _record(self.files, "f015aaaa0003", "task", self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        self.assertEqual((1, 1), (checked, stale))

    # f015000b1cb8 (argus-a220, 2026-11-30): the denylist missed `board-definition` exactly as it had missed
    # `loop` and `memory`, and three shipped board definitions turned the v1.103 box red on the calendar alone.
    # The check now ages only the declared work types (lib/work_item_types.BOARD_TYPES).

    def test_an_old_board_definition_is_not_counted(self):
        _record(self.files, "f015aaaa0004", "board-definition", self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        self.assertEqual((0, 0), (checked, stale))

    def test_a_type_nobody_classified_is_not_aged_as_work(self):
        # The next definition type someone adds must not need a denylist entry to keep boxes green.
        _record(self.files, "f015aaaa0005", "widget-definition", self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        self.assertEqual((0, 0), (checked, stale))

    def test_every_declared_work_type_still_counts(self):
        # The pair control: someone narrowing the allowlist must turn this red.
        from lib import work_item_types
        for n, rtype in enumerate(sorted(work_item_types.BOARD_TYPES)):
            _record(self.files, f"f015bbbb{n:04d}", rtype, self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        expected = len(work_item_types.BOARD_TYPES)
        self.assertEqual((expected, expected), (checked, stale))

    def test_the_eight_declared_work_types_are_named_here_not_read_from_the_library(self):
        # Non-author control (vela-v88, f015000b1cb8). The test above builds its expected set from the very
        # list the check reads, so narrowing that list shrinks the test with it and it stays green. Measured:
        # dropping 'test-spec' from BOARD_TYPES left it green while a harness with its own list failed.
        # This one names the types, so removing one from the library turns it red.
        declared = ["arch-spec", "decision", "design-brief", "design-spec",
                    "dev-spec", "release-plan", "task", "test-spec"]
        for n, rtype in enumerate(declared):
            _record(self.files, f"f015cccc{n:04d}", rtype, self.old)
        _findings, checked, stale = validate.check_undispositioned_backlog(self.root)
        self.assertEqual((8, 8), (checked, stale))


if __name__ == "__main__":
    unittest.main()
