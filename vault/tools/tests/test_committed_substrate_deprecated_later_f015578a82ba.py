"""The orphan rule (v1.100, f015578a82ba; metis-g145's ruling, built by argus-a193).

A done dev-spec's committed_substrate records what THAT cycle touched. When a LATER
locked-or-done dev-spec declares a target `change_class: DEPRECATED` and removes it, the
earlier record did not become false. The validator now lists such a target as history
(one WARN naming the spec that deprecated it) instead of an ERROR, per TARGET. Anything
else on the same spec is judged exactly as before.

WHAT TURNS EACH TEST RED:
  test_a_target_a_later_spec_deprecated_is_history -> drop the deprecation pass in
        _scan_committed_substrate_at_done.
  test_a_target_nobody_deprecated_stays_red -> THE RULING'S REQUIRED CONTROL: exempt
        every unresolved target.
  test_an_earlier_or_same_day_deprecation_exempts_nothing -> compare dates with >= or
        drop the comparison.
  test_a_draft_deprecator_exempts_nothing / ..._a_spec_never_exempts_itself -> widen
        the deprecator statuses, or drop the `by != row['uid']` guard.
  test_a_mixed_spec_keeps_its_other_target_exactly -> exempt per spec instead of per
        target.
  test_a_baselined_remainder_keeps_its_baseline_verdict -> compute the debt signature
        before the deprecated target leaves `unresolved`.
  The *_is_load_bearing controls perform a mutation themselves and require the verdict
  to change.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location("validator_orphan_rule", TOOLS / "tropo-validate.py")
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)

GONE = "vault/tools/tropo-gone.py"
NEVER = "vault/tools/tests/test_never_built.py"


class OrphanRule(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="orphan-rule-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.files = self.tmp / "vault" / "files"
        self.files.mkdir(parents=True)
        (self.tmp / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")

    def spec(self, uid, status, locked_at, targets, deprecates=()):
        lines = [f"uid: {uid}", "type: dev-spec", f"status: {status}", "capsule_version: '1.9'",
                 f"locked_at: '{locked_at}'", f"created: '{locked_at}'", "committed_substrate:"]
        for target in targets:
            lines += [f"  - target: {target}", "    change_class: NEW", "    description: x"]
        for target in deprecates:
            lines += [f"  - target: {target}", "    change_class: DEPRECATED", "    description: deleted"]
        (self.files / f"{uid}.md").write_text("---\n" + "\n".join(lines) + "\n---\n\n# x\n",
                                              encoding="utf-8")

    def check(self, baseline=None):
        findings, _checked, errors = validator.check_committed_substrate_resolves_at_done(
            self.tmp, baseline=baseline)
        return findings, errors

    def orphan_and_deleter(self, orphan_date="2026-08-26", deleter_date="2026-09-18",
                           deleter_status="locked"):
        self.spec("aaaa1111", "done", orphan_date, [GONE])
        self.spec("dddd2222", deleter_status, deleter_date, [], deprecates=[GONE])

    # --- the rule ---------------------------------------------------------------------

    def test_a_target_a_later_spec_deprecated_is_history(self):
        self.orphan_and_deleter()
        findings, errors = self.check()
        self.assertEqual(0, errors, findings)
        self.assertEqual(1, len(findings))
        self.assertTrue(findings[0].startswith("[WARN] aaaa1111"))
        self.assertIn("deprecated by dddd2222", findings[0])

    def test_a_done_deprecator_counts_as_well_as_a_locked_one(self):
        """Also the deletion's own future: at its close it is a DONE spec whose
        DEPRECATED rows name the files it deleted. Those absences are intended."""
        self.orphan_and_deleter(deleter_status="done")
        findings, errors = self.check()
        self.assertEqual(0, errors, findings)

    def test_a_specs_own_deprecated_row_is_never_unresolved(self):
        """The check ignored change_class and demanded a DELETED target still exist."""
        self.spec("dddd2222", "done", "2026-09-18", [], deprecates=[GONE])
        self.assertEqual(([], 0), self.check())

    def test_an_absent_new_row_on_the_deleting_spec_still_goes_red(self):
        """The control for the line above: only DEPRECATED rows are exempt from resolving."""
        self.spec("dddd2222", "done", "2026-09-18", [NEVER], deprecates=[GONE])
        findings, errors = self.check()
        self.assertEqual(1, errors)
        self.assertIn(NEVER, findings[0])
        self.assertNotIn(GONE, findings[0])

    def test_a_target_nobody_deprecated_stays_red(self):
        """The control metis-g145's ruling requires."""
        self.spec("aaaa1111", "done", "2026-08-26", [GONE])
        findings, errors = self.check()
        self.assertEqual(1, errors)
        self.assertTrue(findings[0].startswith("[ERROR] aaaa1111"))
        self.assertIn(GONE, findings[0])

    def test_an_earlier_or_same_day_deprecation_exempts_nothing(self):
        for deleter_date in ("2026-08-20", "2026-08-26"):
            with self.subTest(deleter_date=deleter_date):
                self.orphan_and_deleter(deleter_date=deleter_date)
                self.assertEqual(1, self.check()[1])

    def test_a_draft_deprecator_exempts_nothing(self):
        self.orphan_and_deleter(deleter_status="draft")
        self.assertEqual(1, self.check()[1])

    def test_a_spec_never_exempts_itself(self):
        self.spec("aaaa1111", "done", "2026-08-26", [GONE], deprecates=[GONE])
        self.assertEqual(1, self.check()[1])

    def test_a_mixed_spec_keeps_its_other_target_exactly(self):
        """Per TARGET: the never-built target is reported exactly as if the other were absent."""
        self.spec("aaaa1111", "done", "2026-08-26", [NEVER])
        alone, _ = self.check()
        self.spec("aaaa1111", "done", "2026-08-26", [GONE, NEVER])
        self.spec("dddd2222", "locked", "2026-09-18", [], deprecates=[GONE])
        mixed, errors = self.check()
        self.assertEqual(1, errors)
        self.assertIn(alone[0], mixed, "the remaining target's finding changed text")
        self.assertTrue(any(f.startswith("[WARN] aaaa1111") and "deprecated by dddd2222" in f
                            for f in mixed))

    def test_a_baselined_remainder_keeps_its_baseline_verdict(self):
        """2cb346d6's shape: its never-built target was debt-baselined before the deletion."""
        signature = validator._committed_substrate_debt_signature("aaaa1111", [NEVER])
        self.spec("aaaa1111", "done", "2026-08-26", [GONE, NEVER])
        self.spec("dddd2222", "locked", "2026-09-18", [], deprecates=[GONE])
        findings, errors = self.check(baseline={"signatures": {signature: {}}})
        self.assertEqual(0, errors, findings)

    # --- the guards are load-bearing ----------------------------------------------------

    def test_the_date_comparison_is_load_bearing(self):
        self.orphan_and_deleter()
        self.assertEqual(0, self.check()[1])
        with mock.patch.object(validator, "_spec_commitment_date", lambda fm: ""):
            self.assertEqual(1, self.check()[1], "undated specs must never be exempt")

    def test_the_target_key_is_load_bearing(self):
        self.spec("aaaa1111", "done", "2026-08-26", ["./" + GONE])
        self.spec("dddd2222", "locked", "2026-09-18", [], deprecates=[GONE])
        self.assertEqual(0, self.check()[1])
        with mock.patch.object(validator, "_substrate_target_key", lambda target: target):
            self.assertEqual(1, self.check()[1], "without one spelling, './x' and 'x' never meet")


if __name__ == "__main__":
    unittest.main()
