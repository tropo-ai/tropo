"""f0159e57fd79: the morning signal does not say ACTION REQUIRED every day for the release rehearsal.

The rehearsal is owed per release and never runs on a nightly build (Metis evt_18a966e2925916eb_00002872; lane ruling
f015e0581314). The reports here come from the trigger's own `decide`, so their shape is the product's, not a fixture's.
"""
import importlib.util
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


status = _load("rehearsal_line_status", "tropo-studio-status.py")
trigger = _load("rehearsal_line_trigger", "tropo-candidate-rehearsal.py")

QUIET = ("  candidate rehearsal: not run on nightly builds -- owed at a release's adoption, "
         "on Mike's word")


def _report(release_run_uid=None, allow_execution=False):
    return trigger.decide(candidate_sha256="a" * 64, scenario_version=trigger.SCENARIO_VERSION,
                          required_coverage="fresh-context", attempts=[], release_run_uid=release_run_uid,
                          return_on_or_after=None, allow_execution=allow_execution, today=date(2026, 12, 16))


class TheNightlyBuildIsNotAnAlarm(unittest.TestCase):
    def test_the_nightly_lane_report_reads_as_owed_at_a_release(self):
        report = _report()
        self.assertEqual((report["status"], report["mode"], report["host_detail"]["reason"]),
                         ("ACTION_REQUIRED", "UNCLASSIFIED", "execution-not-enabled"),
                         "premise: this is what the nightly lane records")
        self.assertEqual(status.rehearsal_line(report), QUIET)


class ARealDebtStaysLoud(unittest.TestCase):
    def assertLoud(self, line):
        self.assertIn("candidate rehearsal: ACTION REQUIRED", line)
        self.assertNotIn("ok --", line)

    def test_a_release_run_waiting_on_it(self):
        report = _report(release_run_uid="f015aaaaaaaa")
        self.assertEqual((report["status"], report["mode"]), ("ACTION_REQUIRED", "PLANNED"), "premise")
        self.assertLoud(status.rehearsal_line(report))
        self.assertIn("on the PLANNED lane", status.rehearsal_line(report))

    def test_an_unplanned_build_that_was_allowed_to_run_and_could_not(self):
        with mock.patch.dict(os.environ, {"PATH": "", "TROPO_CODEX_EXECUTABLE": ""}):
            report = _report(allow_execution=True)
        self.assertNotEqual(report["host_detail"].get("reason"), "execution-not-enabled", "premise")
        self.assertEqual((report["status"], report["mode"]), ("ACTION_REQUIRED", "UNCLASSIFIED"), "premise")
        self.assertLoud(status.rehearsal_line(report))

    def test_only_action_required_goes_quiet(self):
        for said in ("PENDING_RETURN", "SOMETHING_NEW"):
            with self.subTest(status=said):
                line = status.rehearsal_line(dict(_report(), status=said))
                self.assertIn("candidate rehearsal: %s on the UNCLASSIFIED lane" % said.replace("_", " "), line)

    def test_a_report_that_does_not_say_why(self):
        report = _report()
        for broken in ({}, {"host_detail": None}, {"host_detail": "execution-not-enabled"}):
            with self.subTest(broken=broken):
                report.pop("host_detail", None)
                report.update(broken)
                self.assertLoud(status.rehearsal_line(report))


if __name__ == "__main__":
    unittest.main()
