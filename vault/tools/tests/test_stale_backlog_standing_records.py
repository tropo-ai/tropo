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


if __name__ == "__main__":
    unittest.main()
