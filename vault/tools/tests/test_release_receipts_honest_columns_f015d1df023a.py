#!/usr/bin/env python3
"""f015d1df023a — the release-status report gives each verdict an honest column.

THE DEFECT, found by argus-a200's verdict-reader census on 2026-09-27.
`tropo-release-receipts.py` builds the criteria table release boards show the founder.
- It counted `blind`, `not-yet` and `interrupted` under "green, no control".
- It counted `vacuous` and `not-run` under "could not read".
- A verdict word it did not list matched no row, so it printed as NOT YET RUN.

None of those is what it was labelled. The first overstates green.

    cd vault/tools && python3 -B -m unittest tests.test_release_receipts_honest_columns_f015d1df023a -v

WHAT TURNS IT RED: tests/mutate_paired_controls_f0155a6cf829.py --all, whose last two
mutations are this record's. It rides with f0155a6cf829, where an unreadable paired
control source reads `blind`: argus-a200 ruled that this must land so the report stops
counting blind as green.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RR = _load("release_receipts_f015d1df023a", "tropo-release-receipts.py")
VERIFY = _load("tropo_verify_f015d1df023a", "tropo-verify.py")

#: Every tropo-verify verdict, and the one column the report must put it in.
HONEST = {"pass": "pass", "partial": "partial", "unverified": "unverified",
          "blind": "blind", "fail": "fail", "vacuous": "not_measured",
          "not-run": "not_measured", "not-yet": "not_measured",
          "interrupted": "not_measured", "unmeasured": "not_measured"}


def counts_for(*verdicts: str, closed: bool = False) -> dict:
    """member_state over a --show view with one row per verdict, as tropo-verify prints."""
    show = "".join(f"  AC{n + 1:<4} {v:<11} metis · 0000000 clean run.jsonl:{n}\n"
                   for n, v in enumerate(verdicts))
    done = subprocess.CompletedProcess([], 0, stdout=show, stderr="")
    front = {"title": "t", "acceptance_criteria": [{}] * len(verdicts),
             "status": "done" if closed else "active"}
    with mock.patch.object(RR, "_entry", return_value="x.md"), \
         mock.patch.object(RR, "_frontmatter", return_value=front), \
         mock.patch.object(RR.subprocess, "run", return_value=done):
        return RR.member_state("f015d1df023a")


class EveryVerdictLandsInItsHonestColumn(unittest.TestCase):

    def test_the_table_covers_every_verdict_tropo_verify_can_print(self):
        """The next new verdict goes red here until it has an honest column."""
        self.assertEqual(set(HONEST), set(VERIFY.VERDICTS))

    def test_each_verdict_word_lands_in_its_column(self):
        for verdict, column in HONEST.items():
            with self.subTest(verdict=verdict):
                counts = counts_for(verdict)["counts"]
                self.assertEqual(counts[column], 1, counts)
                self.assertEqual(sum(counts.values()), 1, counts)

    def test_blind_is_its_own_column_never_green(self):
        counts = counts_for("blind", "unverified")["counts"]
        self.assertEqual((counts["blind"], counts["unverified"]), (1, 1), counts)

    def test_nothing_measured_is_never_could_not_read(self):
        counts = counts_for("vacuous", "not-run", "not-yet", "interrupted", "unmeasured")["counts"]
        self.assertEqual(counts["not_measured"], 5, counts)
        self.assertEqual(counts["unreadable"], 0, counts)
        self.assertEqual(counts["unverified"], 0, counts)


class AnUnknownVerdictIsVisible(unittest.TestCase):

    def test_an_unknown_word_is_counted_and_named_never_not_yet_run(self):
        state = counts_for("pass", "glorious")
        self.assertEqual(state["counts"]["unknown"], 1, state)
        self.assertEqual(state["counts"]["not_run"], 0, state)
        self.assertIn("AC2: 'glorious'", state["error"])

    def test_prose_only_is_still_not_yet_run_or_closed(self):
        self.assertEqual(counts_for("prose only")["counts"]["not_run"], 1)
        self.assertEqual(counts_for("prose only", closed=True)["counts"]["closed_pre_receipts"], 1)

    def test_could_not_read_is_only_a_failed_show(self):
        failed = subprocess.CompletedProcess([], 2, stdout="", stderr="boom")
        with mock.patch.object(RR, "_entry", return_value="x.md"), \
             mock.patch.object(RR, "_frontmatter",
                               return_value={"title": "t", "acceptance_criteria": [{}, {}]}), \
             mock.patch.object(RR.subprocess, "run", return_value=failed):
            state = RR.member_state("f015d1df023a")
        self.assertEqual(state["counts"]["unreadable"], 2, state)


if __name__ == "__main__":
    unittest.main()
