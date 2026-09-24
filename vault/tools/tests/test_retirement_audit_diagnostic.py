#!/usr/bin/env python3
"""The real one-call close's report-only debt diagnostic survives qualification.

Spec f0156e4ed43a. Only the vocabulary controls alter a retained audit; the
positive and open-practice cases consume the real driver's unchanged report.
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

# f01574021918: tests/ is a package, so pytest imports this module as tests.<name> and
# puts vault/tools, not tests/, on sys.path. The siblings' bootstrap makes the bare
# imports below resolve under collection as well as when run as a script.
TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_f1_step11_scenario as fixture  # noqa: E402
from lib import candidate_scenario as cs  # noqa: E402


DIAGNOSTIC = "Close debt (row vs driver)"
KNOWN = ("no-debt-recorded", "agree", "DISAGREE")


class RetirementAuditDiagnostic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = fixture._trigger()

    def close(self, *, unanswered=False, omit_log=False):
        box = fixture.RealToolBox(self, self.cr)
        entry = box.mutable / "vault" / "agents" / f"{fixture.ENTRY['cal']}.md"
        with entry.open("a", encoding="utf-8") as handle:
            handle.write("\n## §Status-Notes\n\n")
        fixture.World.write_journal(box, fixture.CAPTURED_RUN, "cal", "C1")
        run = box.run()
        if unanswered:
            box.emit_request("darin", "cal", "ch-darin-unanswered")

        def retire():
            args = ["vault/tools/tropo-lineage.py", "retire", "--agent", "cal",
                    "--generation", "C1", "--body",
                    f"# C1 handoff\n\nChallenge: {run.captured['letter_challenge']}\n",
                    "--status-note", "Cal C1 RETIRED; handoff is in transfers/C1.md.",
                    "--memo", "Cal C1: verify persisted facts before claiming completion."]
            if not omit_log:
                args += ["--log", "Cal C1 retired; the successor can recover the letter."]
            result = box.tool(*args)
            self.assertEqual(json.loads(result.stdout)["close_debt"],
                             {"log": "omitted"} if omit_log else {})
            if omit_log:
                # A real later repair makes the row and observer disagree. Do
                # not relabel either the debt row or the driver's diagnostic.
                log = box.mutable / cs.CAPTAINS_LOG_REL
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text("## Cal C1 retirement\nCal C1 retired.\n", encoding="utf-8")

        def successor():
            box.born_successor()
            fixture.World.write_journal(box, fixture.SUCCESSOR_RUN, "cal", "C2")

        run.adapter = fixture.ActingFake({("retirement", "cal"): retire,
                                          ("successor", "cal"): successor})
        run._retirement()
        run._successor()
        box.write_turn("successor", "cal", f"Recovered {run.captured['letter_challenge']}.")
        for stage in ("retirement", "successor"):
            run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
        path = box.art / cs.AUDITS_DIR / "retirement-cal-C1.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        return box, run._record_so_far(), path, report

    def verify_unchanged(self, box, record, path, report):
        before = path.read_bytes()
        original = copy.deepcopy(report)
        problems = cs.verify_stage("successor", record, box.art, box.mutable)
        self.assertEqual(path.read_bytes(), before, "qualification rewrote the raw audit")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), original)
        return problems

    def test_real_complete_close_qualifies_without_relabeling_diagnostic(self):
        box, record, path, report = self.close()
        self.assertEqual((report["overall"], report["open_steps"], report["exit_code"]),
                         ("complete", [], 0), report)
        self.assertEqual(report["steps"][DIAGNOSTIC]["status"], "no-debt-recorded")
        self.assertTrue(report["steps"][DIAGNOSTIC]["evidence"])
        print("Real complete close audit: " + json.dumps(report, sort_keys=True))
        self.assertEqual(self.verify_unchanged(box, record, path, report), [])

    def test_real_later_repair_retains_disagreement_and_qualifies(self):
        box, record, path, report = self.close(omit_log=True)
        self.assertEqual(report["overall"], "complete", report)
        self.assertEqual(report["steps"][DIAGNOSTIC]["status"], "DISAGREE")
        self.assertIn("log", report["steps"][DIAGNOSTIC]["evidence"])
        print("Real later repair audit: " + json.dumps(report, sort_keys=True))
        self.assertEqual(self.verify_unchanged(box, record, path, report), [])

    def test_actual_open_required_practice_still_refuses(self):
        box, record, path, report = self.close(unanswered=True)
        self.assertEqual(report["steps"][DIAGNOSTIC]["status"], "no-debt-recorded")
        self.assertEqual(report["steps"]["Drain events"]["status"], "open")
        self.assertEqual(report["overall"], "incomplete")
        self.assertEqual(report["exit_code"], 1)
        problems = self.verify_unchanged(box, record, path, report)
        self.assertTrue(any("lists open steps ['Drain events']" in p for p in problems), problems)
        self.assertTrue(any("'Drain events' reads 'open'" in p for p in problems), problems)

    def test_known_diagnostic_vocabulary_retains_raw_status_and_evidence(self):
        box, record, path, baseline = self.close()
        for status in KNOWN:
            with self.subTest(status=status):
                report = copy.deepcopy(baseline)
                report["steps"][DIAGNOSTIC] = {"status": status, "evidence": "raw comparison: " + status}
                path.write_text(json.dumps(report), encoding="utf-8")
                self.assertEqual(self.verify_unchanged(box, record, path, report), [])

    def test_invalid_diagnostic_verdicts_including_generic_passes_refuse(self):
        box, record, path, baseline = self.close()
        for status in ("complete", "not applicable", "open", "unknown", None):
            with self.subTest(status=status):
                report = copy.deepcopy(baseline)
                report["steps"][DIAGNOSTIC]["status"] = status
                path.write_text(json.dumps(report), encoding="utf-8")
                problems = self.verify_unchanged(box, record, path, report)
                self.assertTrue(any(repr(DIAGNOSTIC) in p for p in problems), problems)

    def test_diagnostic_words_on_other_labels_are_never_accepted(self):
        box, record, path, baseline = self.close()
        for label in ("Drain events", "Reflection", "Unrecognized extra step"):
            for status in KNOWN:
                with self.subTest(label=label, status=status):
                    report = copy.deepcopy(baseline)
                    report["steps"][label] = {"status": status, "evidence": "wrong vocabulary"}
                    path.write_text(json.dumps(report), encoding="utf-8")
                    problems = self.verify_unchanged(box, record, path, report)
                    self.assertTrue(any(repr(label) in p for p in problems), problems)

    def test_legacy_audits_and_ordinary_extra_labels_remain_compatible(self):
        box, record, path, report = self.close()
        del report["steps"][DIAGNOSTIC]
        for status in ("complete", "not applicable"):
            with self.subTest(status=status):
                report["steps"]["Legacy extra step"] = {"status": status}
                path.write_text(json.dumps(report), encoding="utf-8")
                self.assertEqual(self.verify_unchanged(box, record, path, report), [])

    def test_diagnostic_does_not_override_overall_open_steps_or_exit_code(self):
        box, record, path, baseline = self.close()
        controls = ({"overall": "incomplete"}, {"open_steps": ["Drain events"]}, {"exit_code": 1})
        for control in controls:
            with self.subTest(control=control):
                report = copy.deepcopy(baseline)
                report.update(control)
                path.write_text(json.dumps(report), encoding="utf-8")
                self.assertTrue(self.verify_unchanged(box, record, path, report))


if __name__ == "__main__":
    unittest.main()
