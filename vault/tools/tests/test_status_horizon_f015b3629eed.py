#!/usr/bin/env python3
"""f015b3629eed: the studio-ops report's "ops-log horizon" line never reads later than the moment the report runs.

V88 measured it on 28 November 2026: the report printed `ops-log horizon: newest run_complete 2026-11-29T00:00:00Z` while the clock
read `2026-11-28T01:59:12Z`. The newest row was the update-check's, written with `"at": "2026-11-28"` and `"precision": "date"`;
`parse_at` puts a date-only stamp at the END of its day (a conservative convention for the schedule buckets, ruled and kept), and the
horizon line printed that end-of-day moment as if it were a time that had been reached. The fix is in how the line SAYS it, not in
`parse_at`: a date-only row is shown as its date, and a row dated after now is clamped to now and says so.

Each check runs the real `section_ops` with fixture rows and a fixed clock; no file, network or event is touched.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import re
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tropo-studio-status.py"
NOW = dt.datetime(2026, 11, 28, 1, 59, 12, tzinfo=dt.timezone.utc)
ROSTER = {"items": [{"runner": "update-discovery", "cadence": "daily", "kind": "tool"}]}


class OpsLogHorizon(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("status_horizon_subject", SCRIPT)
        self.status = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.status)
        self.status.NOW = NOW
        # section_ops asks the memory-surface check, which reads the Studio's files: out of this test's reach
        self.status.memory_surface_staleness = lambda: None

    def horizon(self, *rows):
        header, lines, attention, last = self.status.section_ops(ROSTER, list(rows), 0)
        found = [line for line in lines if "ops-log horizon" in line]
        self.assertEqual(1, len(found), "the report must print exactly one horizon line: %s" % lines)
        return found[0]

    @staticmethod
    def row(at, precision=None):
        out = {"runner": "update-discovery", "event": "run_complete", "at": at}
        if precision:
            out["precision"] = precision
        return out

    def stamps_in(self, line):
        return [dt.datetime.fromisoformat(s.replace("Z", "+00:00")) for s in re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", line)]

    def test_a_date_only_row_for_today_never_reads_later_than_now(self):
        line = self.horizon(self.row("2026-11-28", "date"))
        for stamp in self.stamps_in(line):
            self.assertLessEqual(stamp, NOW, "the horizon printed a time that has not come: %s" % line)
        self.assertIn("2026-11-28", line)
        self.assertIn("date only", line, "a date-only row is shown as a date, and says so")

    def test_a_timed_row_in_the_past_prints_its_own_time(self):
        """The pair for the case above: a row with a real time is untouched."""
        line = self.horizon(self.row("2026-11-27T10:30:00Z"))
        self.assertIn("2026-11-27T10:30:00Z", line)
        self.assertNotIn("date only", line)

    def test_a_row_dated_after_now_is_clamped_to_now_and_says_so(self):
        line = self.horizon(self.row("2026-11-29T05:00:00Z"))
        for stamp in self.stamps_in(line):
            self.assertLessEqual(stamp, NOW, "the horizon printed a time that has not come: %s" % line)
        self.assertIn("after now", line)

    def test_the_newest_of_several_rows_is_the_one_shown(self):
        line = self.horizon(self.row("2026-11-26T08:00:00Z"), self.row("2026-11-27T09:15:00Z"), self.row("2026-11-20", "date"))
        self.assertIn("2026-11-27T09:15:00Z", line)

    def test_an_old_date_only_row_still_marks_the_view_stale(self):
        """The stale-view rule reads the same instants as before: only how the line SAYS it changed."""
        line = self.horizon(self.row("2026-11-24", "date"))
        self.assertIn("STALE VIEW", line)
        self.assertIn("2026-11-24", line)


if __name__ == "__main__":
    unittest.main(verbosity=2)
