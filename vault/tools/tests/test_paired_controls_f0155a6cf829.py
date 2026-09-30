#!/usr/bin/env python3
"""f0155a6cf829 — a criterion's controls resolve from the dev-spec OR its paired test-spec,
through one helper that tropo-verify and tropo-evidence-bridge both read.

THE DEFECT, measured by argus-a199 on 2026-09-27. Both readers read only the dev-spec's
`verify.control`. The paired test-spec declares controls per behavior
(`behaviors_covered[].control`), and the slice's shipped harness catches every one of
them, yet tropo-verify receipted those criteria `unverified`. The evidence bridge read
all four C6 criteria as uncontrolled and refused C6 outright: "no criterion carries a
control". Ruled (argus-a199 on Metis 857): fix the readers through one shared helper,
never copy the controls. Metis G147's verification preparation adds two rules: every
matched control is judged, and a declared source that cannot be read is never taken to
mean "no controls anywhere".

    cd vault/tools && python3 -B -m unittest tests.test_paired_controls_f0155a6cf829 -v

WHAT TURNS IT RED: tests/mutate_paired_controls_f0155a6cf829.py --all. Each mutation
there names the test it must turn red and the pair that must stay green.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
if str(TESTS.parent) not in sys.path:
    sys.path.insert(0, str(TESTS.parent))

# The module, not its classes: a TestCase imported into this namespace would run twice.
from tests import test_tropo_verify as TV  # noqa: E402

VERIFY = TV.VERIFY
TS_UID = "f0150000beef"
#: Mutates the fixture's passing test so it fails: a control that fires, expecting `fail`.
BREAKS = TV.ControlMustChangeVerdict.BREAKS_THE_TEST
#: Runs the unchanged test and passes, the command's own verdict: a BLIND control.
BLIND_CONTROL = TV.RUN_PRESENT


def behavior(ac: str, control: str = None, expect: str = "fail") -> dict:
    entry = {"behavior_description": "b", "verifies_acceptance_criterion": ac,
             "test_substrate_path": "vault/tools/tests/test_real.py",
             "verification_method": "automated"}
    if control:
        entry.update(control=control, control_expect=expect)
    return entry


class _Paired(TV._Studio):
    """The fixture Studio, plus a paired test-spec named by the dev-spec."""

    def write_record(self, uid: str, fm: dict) -> None:
        path = self.root / "vault" / "files" / f"a-record-{uid}.md"
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# r\n",
                        encoding="utf-8")

    def paired(self, criteria: list, behaviors: list = None, test_spec: bool = True) -> None:
        """Write the test-spec (unless told not to) and the dev-spec naming it; commit both."""
        if test_spec:
            self.write_record(TS_UID, {"uid": TS_UID, "type": "test-spec", "status": "draft",
                                       "behaviors_covered": behaviors or []})
        self.spec(criteria, extra={"triggered_test_spec_uids": [TS_UID]})

    def one(self, cid: str = "AC1") -> dict:
        return self.only(self.verify(cid))


class TheTestSpecControlDecides(_Paired):
    """The spec's pair: a test-spec control decides a criterion that declares none itself."""

    def test_a_criterion_with_only_a_test_spec_control_passes_when_it_fails_as_expected(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], [behavior("AC1", BREAKS)])
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.PASS, result["rationale"])
        self.assertEqual([c["source"] for c in result["paired_controls"]],
                         [f"test-spec {TS_UID} behavior 0"])
        self.assertEqual(result["paired_controls"][0]["verdict"], VERIFY.PASS)
        self.assertIn("test-spec", result["control_source"])

    def test_no_control_anywhere_stays_unverified_and_names_the_records_read(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], [behavior("AC1")])
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED, result["rationale"])
        self.assertIn(TV.UID, result["rationale"])
        self.assertIn(TS_UID, result["rationale"])
        self.assertEqual(result["paired_controls"], [])

    def test_the_criterions_own_control_takes_precedence(self):
        """Unchanged behavior for every criterion that already has one: the test-spec's
        control for the same AC is not run (here it is blind, and must not count)."""
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT, control=BREAKS)],
                    [behavior("AC1", BLIND_CONTROL)])
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.PASS, result["rationale"])
        self.assertEqual(result["paired_controls"], [])
        self.assertIn("dev-spec", result["control_source"])

    def test_the_receipt_names_where_each_control_came_from(self):
        journal = TV.ReceiptInTheRunJournal.with_run(self, [TV.criterion("AC1", TV.RUN_PRESENT)])
        self.write_record(TS_UID, {"uid": TS_UID, "type": "test-spec", "status": "draft",
                                   "behaviors_covered": [behavior("AC1", BREAKS)]})
        # Re-written with the run link with_run gave it, plus the pairing.
        self.spec([TV.criterion("AC1", TV.RUN_PRESENT)],
                  extra={"dev_spec_activation_uid": TV.ACTIVATION,
                         "triggered_test_spec_uids": [TS_UID]})
        VERIFY.verify_spec(self.root, TV.UID, "metis", None, None, self.scratch, False, 120)
        receipts = TV.ReceiptInTheRunJournal.receipts(journal)
        self.assertTrue(receipts, "no receipt was written")
        run = receipts[-1]["data"]["tropo_verify"]["runs"][0]
        self.assertIn("test-spec", run["control_source"])
        self.assertEqual(run["paired_controls"][0]["source"], f"test-spec {TS_UID} behavior 0")


class EveryMatchedControlIsJudged(_Paired):
    """Metis's preparation: an AC with several matched controls has every one judged."""

    def test_one_blind_control_of_two_keeps_the_criterion_from_passing(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)],
                    [behavior("AC1", BREAKS), behavior("AC1", BLIND_CONTROL)])
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.BLIND, result["rationale"])
        self.assertEqual([c["verdict"] for c in result["paired_controls"]],
                         [VERIFY.PASS, VERIFY.BLIND])

    def test_controls_for_another_criterion_are_not_run(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], [behavior("AC2", BREAKS)])
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED, result["rationale"])
        self.assertEqual(result["paired_controls"], [])


class AnUnreadableSourceIsNeverNoControls(_Paired):
    """A declared source that cannot be read stays ineligible, and says which one."""

    def test_a_paired_record_absent_at_the_tested_commit_reads_blind(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], test_spec=False)
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.BLIND, result["rationale"])
        self.assertIn(TS_UID, result["rationale"])
        self.assertIn("could not be read", result["rationale"])

    def test_a_paired_record_that_is_not_a_test_spec_reads_blind(self):
        self.write_record(TS_UID, {"uid": TS_UID, "type": "task", "status": "new"})
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], test_spec=False)
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.BLIND, result["rationale"])
        self.assertIn("not a test-spec", result["rationale"])

    def test_the_test_spec_is_read_at_the_tested_commit_not_the_shared_tree(self):
        """An uncommitted control did not run, so it cannot decide anything (f015c9eb85e0)."""
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], [behavior("AC1")])
        self.write_record(TS_UID, {"uid": TS_UID, "type": "test-spec", "status": "draft",
                                   "behaviors_covered": [behavior("AC1", BREAKS)]})
        result = self.one()
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED, result["rationale"])


def _load_bridge(files_dir: Path):
    spec = importlib.util.spec_from_file_location(
        "evidence_bridge_f0155a6cf829", TESTS.parent / "tropo-evidence-bridge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.FILES = str(files_dir)
    return module


class TheBridgeReadsTheSameResolver(_Paired):
    """The second reader: controlled means what tropo-verify ran, from the same helper."""

    def pass_receipt(self, verdict: str = "pass") -> dict:
        return {"verdict": verdict, "verifier": "metis", "author": "talos-t96",
                "verifier_is_author_line": False, "tested_tree_state": "clean",
                "commit": "0" * 40, "at": "run.jsonl:1"}

    def test_the_bridge_counts_a_test_spec_control_as_a_control(self):
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT)], [behavior("AC1", BREAKS)])
        bridge = _load_bridge(self.root / "vault" / "files")
        crits = bridge.criteria(TV.UID)
        self.assertEqual([c["controlled"] for c in crits], [True], crits)
        self.assertIn("test-spec", crits[0]["control_source"])
        self.assertEqual(bridge.judge(crits, {"AC1": self.pass_receipt()}, {})["verdict"], "pass")

    def test_an_unreadable_source_blocks_even_beside_a_controlled_pass(self):
        """AC1 carries its own control and passes, so the no-controls guard stays quiet;
        AC2 declares no control and its paired record is absent: blocked, and named."""
        self.paired([TV.criterion("AC1", TV.RUN_PRESENT, control=BREAKS),
                     TV.criterion("AC2", TV.RUN_PRESENT)], test_spec=False)
        bridge = _load_bridge(self.root / "vault" / "files")
        crits = bridge.criteria(TV.UID)
        verdict = bridge.judge(crits, {"AC1": self.pass_receipt(),
                                       "AC2": self.pass_receipt("unverified")}, {})
        self.assertEqual(verdict["verdict"], "fail", verdict)
        self.assertTrue(any(b.startswith("AC2: declared control source") and TS_UID in b
                            for b in verdict["blockers"]), verdict["blockers"])
        self.assertFalse(any("no criterion carries a control" in b for b in verdict["blockers"]))


if __name__ == "__main__":
    unittest.main()
