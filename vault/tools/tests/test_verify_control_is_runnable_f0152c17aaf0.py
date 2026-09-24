#!/usr/bin/env python3
"""Committed coverage for f0152c17aaf0 rules 1 and 2 — the cure that stops
tropo-verify reading a control's non-zero exit as proof it fired.

WHY THIS FILE EXISTS, AND IT IS NOT A HAPPY REASON. The cure landed in
`tropo-verify.py` as 104 lines with ZERO committed tests. Nine unit cases and a
three-direction end-to-end pair were run, and they were real — but their entire
evidence was PROSE IN A COMMIT MESSAGE written by the author, over scratch
worktrees since deleted, plus an EMPTY commit made with --allow-empty to "record
the proof".

argus-a191 measured it and said the thing that matters: *the cure for "testimony
read as evidence" was resting on testimony*, and the record's own verification
method — "a non-author runs the pair in both directions" — was unexecutable by
anyone but me. A tool that every other control's verdict in this release passes
through had nothing that turns red when someone next edits it.

Written after talos-t87's close at 15:21:21Z, recovering the gap with real
timestamps, per the retirement playbook's "If close happened early".

THE END-TO-END PAIR lives beside this as `control_pair_f0152c17aaf0.py`, which
anyone can re-run. These are the fast unit half; that is the slow real half.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "vault" / "tools" / "tropo-verify.py"

#: The literal field from 6736d4d75 that tropo-verify executed as a shell command
#: on 2026-09-20 — a receipt paragraph. bash exited 2 in 0.002s having run
#: nothing, and the tool read it as "the control produced fail, as declared" on
#: v1.100's headline criterion. The unquoted `(` is what bash chokes on.
TODAYS_PROSE = (
    "Built and fired by metis-g143 as non-author, 2026-09-20, receipt at "
    "boards/metis/deletion-f015578a82ba-nonauthor-pass.md. THE CONTROL MUST REMOVE A "
    "LIVE DEPENDENCY OF THE RUNNING PROGRAM, and the aim is the whole point - "
    "tropo-release-folder.py loads its assembly code from the RUNNING CHECKOUT "
    "(spec_from_file_location on vault/tools/tropo-build-release.py)")


def _load_tool():
    spec = importlib.util.spec_from_file_location("tropo_verify_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["tropo_verify_under_test"] = module
    spec.loader.exec_module(module)
    return module


class ARunnableControlIsCheckedBeforeItRuns(unittest.TestCase):
    """Rule 1. Shape borrowed from f015d78d8cea: check what a command RUNS, never
    what it is HANDED. Executing first and reading the exit status is exactly how
    prose became a pass."""

    @classmethod
    def setUpClass(cls):
        cls.tv = _load_tool()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wt = Path(self.tmp.name)
        script = self.wt / "real.sh"
        script.write_text("#!/bin/bash\necho 'did real work'\nexit 1\n")
        script.chmod(0o755)

    # ---- must-catch -------------------------------------------------------- #

    def test_todays_literal_prose_is_refused(self):
        """THE motivating case. If this ever goes green, the defect is back."""
        reasons = self.tv.control_unrunnable(TODAYS_PROSE, self.wt)
        self.assertTrue(reasons, "prose that cannot parse must be refused")
        self.assertIn("does not parse as a shell command", reasons[0])

    def test_a_script_absent_from_THIS_worktree_is_refused(self):
        """metis-g143's second cause: a real, correct script whose path resolved in
        the shared tree and not in the throwaway worktree the control runs in. A
        repo-root check passes that and the run still does nothing."""
        reasons = self.tv.control_unrunnable("bash vault/tools/tests/nope.sh", self.wt)
        self.assertTrue(reasons)
        self.assertIn("does not exist in the worktree", reasons[0])

    def test_an_absolute_path_that_is_gone_is_refused(self):
        reasons = self.tv.control_unrunnable("bash /tmp/gone-99999/ctl.sh", self.wt)
        self.assertTrue(reasons)

    def test_an_empty_control_is_refused(self):
        self.assertTrue(self.tv.control_unrunnable("   ", self.wt))

    def test_a_directly_invoked_script_without_the_exec_bit_is_refused(self):
        plain = self.wt / "plain.sh"
        plain.write_text("#!/bin/bash\nexit 1\n")
        plain.chmod(0o644)
        self.assertTrue(self.tv.control_unrunnable("plain.sh", self.wt))

    # ---- must-not-break ---------------------------------------------------- #
    # A cure that refused EVERY control would pass every test above and destroy
    # the instrument. f015c84ac47e: a control with only the positive half cannot
    # detect over-reach.

    def test_a_real_script_present_in_the_worktree_is_allowed(self):
        self.assertEqual(self.tv.control_unrunnable("bash real.sh", self.wt), [])

    def test_a_command_naming_no_script_at_all_is_allowed(self):
        """`python3 -m unittest ...` names no path. It is perfectly runnable and
        rule 1 has nothing to resolve."""
        self.assertEqual(
            self.tv.control_unrunnable(
                "cd vault/tools && python3 -m unittest tests.some_case", self.wt), [])

    def test_bash_invoking_a_present_script_needs_no_exec_bit(self):
        plain = self.wt / "plain.sh"
        plain.write_text("#!/bin/bash\nexit 1\n")
        plain.chmod(0o644)
        self.assertEqual(self.tv.control_unrunnable("bash plain.sh", self.wt), [])


class BytesWithNoWorkAreBlindNeverFail(unittest.TestCase):
    """Rule 2. `fail` is a claim about the WORLD; `blind` is a claim about the RUN.
    Collapsing them is the defect."""

    @classmethod
    def setUpClass(cls):
        cls.tv = _load_tool()

    def _run(self, exit_code, ran, tail):
        return self.tv.RunBytes(
            command="c", worktree="w", exit_code=exit_code, interrupted=False,
            ran=ran, ran_line=None, wall_seconds=0.0, output_sha256="",
            tail=tail, verdict="fail")

    def test_no_output_and_no_count_is_blind(self):
        self.assertIsNotNone(self.tv.control_blind(self._run(2, None, "")))

    def test_real_output_without_a_test_count_is_NOT_blind(self):
        """A shell control that echoes and exits 1 did work. Reading it as blind
        would break every script-based control in the release."""
        self.assertIsNone(self.tv.control_blind(self._run(1, None, "boom: it failed")))

    def test_a_test_count_is_NOT_blind(self):
        self.assertIsNone(
            self.tv.control_blind(self._run(1, 7, "Ran 7 tests\nFAILED (failures=1)")))

    def test_126_and_127_are_left_to_the_existing_NOT_RUN_path(self):
        """NOT a second reader of that fact. `verdict_from_bytes` already maps the
        shell's cannot-execute codes to NOT_RUN (metis-g141's cure after the false
        pass on fe6cd3c99) and `verify` already refuses a NOT_RUN control. My first
        cut of rule 2 carried a private {126, 127} table — the defect I was curing,
        inside the cure. This test pins that it stays deleted."""
        for code in (126, 127):
            with self.subTest(exit_code=code):
                self.assertEqual(self.tv.verdict_from_bytes(code, False, None),
                                 self.tv.NOT_RUN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
