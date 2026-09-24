"""AC5's count lines, proved both ways (f015578a82ba; step 1 of metis-g145's order).

The isolating pair compares FAIL/ERROR finding sets. Seven members were summary lines
whose numbers move with any commit, so every moved number read as one finding removed
and one added. compare() now pairs a count line with its one same-shaped counterpart
and reads it as ADDED only when a DEFECT number rose. These tests pin both halves of
metis-g145's ask: a pure count drift leaves the set unchanged, and a real new defect
still goes red. talos-t89's warning is the third half: normalising digits is how a real
regression hides, so the guards that stop that each carry a control below.

WHAT TURNS EACH TEST RED:
  test_pure_population_drift_leaves_the_set_unchanged -> drop the pairing (the old
        behaviour: every moved number is added AND removed).
  test_a_real_new_defect_in_a_summary_line_goes_red -> drop the "any rose" comparison.
  test_a_uid_is_never_read_as_a_count -> widen COUNT_LINE to every line.
  test_an_ambiguous_shape_is_never_paired -> judge uniqueness on the unmatched lines only.
  The three *_is_load_bearing controls perform those mutations themselves and require
  the verdict to CHANGE, so a guard that stopped mattering would turn them red.
"""
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "ac5_isolating_pair_f015578a82ba.py"
_spec = importlib.util.spec_from_file_location("ac5_pair_under_test", SCRIPT)
ac5 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ac5)

OWNED_1091 = "1091 owned work-item(s) checked; 295 post-2026-06-28 undispositioned-stale (>45 days)"
OWNED_1092 = "1092 owned work-item(s) checked; 295 post-2026-06-28 undispositioned-stale (>45 days)"
OWNED_1092_WORSE = "1092 owned work-item(s) checked; 296 post-2026-06-28 undispositioned-stale (>45 days)"
DONE_BEFORE = "167 done dev-spec(s) checked; 108 finding(s), 18 at ERROR"
DONE_AFTER_ORPHAN_RULE = "167 done dev-spec(s) checked; 96 finding(s), 6 at ERROR"
M2_TASK_4 = ("M2: 4 task entries resolve to lifecycle-N/A (no rollup match; ERROR — ratcheted "
             "per v1.68 S1 post-explained-to-zero)")
PER_FILE = "vault/files/f015c03beeed.md — a closed task sits in the studio inbox"


def m2_task(n):
    return M2_TASK_4.replace("M2: 4 task", f"M2: {n} task")


class BothWays(unittest.TestCase):

    def test_pure_population_drift_leaves_the_set_unchanged(self):
        added, removed, drifted = ac5.compare({OWNED_1091, PER_FILE}, {OWNED_1092, PER_FILE})
        self.assertEqual([], added)
        self.assertEqual([], removed)
        self.assertEqual([(OWNED_1091, OWNED_1092)], drifted)

    def test_a_real_new_defect_in_a_summary_line_goes_red(self):
        added, removed, _ = ac5.compare({OWNED_1091}, {OWNED_1092_WORSE})
        self.assertEqual(1, len(added))
        self.assertTrue(added[0].startswith(OWNED_1092_WORSE))
        self.assertIn(f"(was: {OWNED_1091})", added[0])
        self.assertEqual([], removed)

    def test_a_real_new_per_file_finding_goes_red_beside_a_drift(self):
        new = "vault/files/f0151234abcd.md — committed_substrate names an unresolvable target"
        added, _, drifted = ac5.compare({OWNED_1091}, {OWNED_1092, new})
        self.assertEqual([new], added)
        self.assertEqual(1, len(drifted))

    def test_fewer_defects_is_a_drift_not_an_addition(self):
        added, removed, drifted = ac5.compare({DONE_BEFORE}, {DONE_AFTER_ORPHAN_RULE})
        self.assertEqual(([], []), (added, removed))
        self.assertEqual(1, len(drifted))

    def test_only_the_at_error_count_is_judged_where_a_line_states_one(self):
        """'108 finding(s), 18 at ERROR': the 108 includes warnings, which AC5 does not judge."""
        more_warnings_fewer_errors = "167 done dev-spec(s) checked; 110 finding(s), 9 at ERROR"
        self.assertEqual([], ac5.compare({DONE_BEFORE}, {more_warnings_fewer_errors})[0])
        more_errors = "167 done dev-spec(s) checked; 108 finding(s), 19 at ERROR"
        self.assertEqual(1, len(ac5.compare({DONE_BEFORE}, {more_errors})[0]))

    def test_a_warning_count_is_never_judged(self):
        before = "117 test-spec entries checked; 14 strict defect(s), 302 warning(s)"
        self.assertEqual([], ac5.compare({before}, {before.replace("302", "340")})[0])
        self.assertEqual(1, len(ac5.compare({before}, {before.replace("14 strict", "15 strict")})[0]))

    def test_an_m2_line_rising_is_red_and_falling_is_not(self):
        self.assertEqual(1, len(ac5.compare({M2_TASK_4}, {m2_task(5)})[0]))
        self.assertEqual([], ac5.compare({M2_TASK_4}, {m2_task(3)})[0])

    def test_a_summary_line_with_no_counterpart_is_added(self):
        new = "1 agent-identity-unified defect(s) — see below"
        added, _, _ = ac5.compare({OWNED_1091}, {OWNED_1091, new})
        self.assertEqual([new], added)


class WhatNeverPairs(unittest.TestCase):

    def test_a_uid_is_never_read_as_a_count(self):
        """Two different files whose identifiers differ only in digits: strict set semantics."""
        before = "vault/files/f015c03beeed.md — a closed task sits in the studio inbox"
        after = "vault/files/f015c04beeed.md — a closed task sits in the studio inbox"
        added, removed, drifted = ac5.compare({before}, {after})
        self.assertEqual([after], added)
        self.assertEqual([before], removed)
        self.assertEqual([], drifted)

    def test_an_identifier_at_the_start_is_not_a_count(self):
        before = "05de711d: status:done but committed_substrate names unresolvable target(s)"
        after = "06de711d: status:done but committed_substrate names unresolvable target(s)"
        self.assertEqual([after], ac5.compare({before}, {after})[0])

    def test_an_ambiguous_shape_is_never_paired(self):
        """One shape twice on the baseline side: which one moved is unknowable, so strict."""
        a = "117 test-spec(s) checked; 21 pairing defect(s) detected"
        b = "118 test-spec(s) checked; 20 pairing defect(s) detected"
        c = "119 test-spec(s) checked; 19 pairing defect(s) detected"
        added, removed, drifted = ac5.compare({a, b}, {c})
        self.assertEqual([c], added)
        self.assertEqual(sorted([a, b]), removed)
        self.assertEqual([], drifted)


class TheGuardsAreLoadBearing(unittest.TestCase):
    """Each control performs a mutation and requires the verdict to CHANGE."""

    def test_the_count_line_guard_is_load_bearing(self):
        before = "vault/files/f015c09beeed.md — a closed task sits in the studio inbox"
        after = "vault/files/f015c03beeed.md — a closed task sits in the studio inbox"
        self.assertEqual([after], ac5.compare({before}, {after})[0])
        import re
        with mock.patch.object(ac5, "COUNT_LINE", re.compile(r"")):
            self.assertEqual([], ac5.compare({before}, {after})[0],
                             "widening COUNT_LINE should have hidden the new per-file finding; "
                             "if it does not, this control proves nothing")

    def test_the_population_exclusion_is_load_bearing(self):
        self.assertEqual([], ac5.compare({OWNED_1091}, {OWNED_1092})[0])
        everything = lambda text: [int(n) for n in ac5.DIGITS.findall(text)]  # noqa: E731
        with mock.patch.object(ac5, "defect_numbers", everything):
            self.assertEqual(1, len(ac5.compare({OWNED_1091}, {OWNED_1092})[0]),
                             "counting the population should have reddened a pure drift")

    def test_the_rise_check_is_load_bearing(self):
        self.assertEqual(1, len(ac5.compare({OWNED_1091}, {OWNED_1092_WORSE})[0]))
        with mock.patch.object(ac5, "defect_numbers", lambda text: []):
            self.assertEqual([], ac5.compare({OWNED_1091}, {OWNED_1092_WORSE})[0],
                             "with no defect numbers to compare, a real rise should have passed")


if __name__ == "__main__":
    unittest.main()
