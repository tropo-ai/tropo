#!/usr/bin/env python3
"""f015c8796108 — tropo-verify's control pre-check follows the command's own `cd`.

THE DEFECT, measured by argus-a199 on 2026-09-27 at `aec8703ae` (AC10 of the v1.102
slice). The pre-check resolved every `.py`/`.sh` token against the worktree root. The
Studio writes nearly every control as `cd vault/tools && python3 -B tests/<file>.py`,
so the real, present `vault/tools/tests/<file>.py` was looked for at `tests/<file>.py`,
reported missing, and the control was marked blind without running. Run verbatim in a
clone, the same control failed by assertion exactly as designed.

    cd vault/tools && python3 -B -m unittest tests.test_verify_follows_cd_f015c8796108 -v

WHAT TURNS IT RED: tests/mutate_verify_follows_cd_f015c8796108.py --all. Each mutation
there names the test it must turn red and the pair that must stay green.
Built by talos-t96; the tool is argus's line, so the non-author verifier is Metis or Vela.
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


def _load_tool():
    spec = importlib.util.spec_from_file_location("tropo_verify_follows_cd", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["tropo_verify_follows_cd"] = module
    spec.loader.exec_module(module)
    return module


class _Worktree(unittest.TestCase):
    """A throwaway worktree in the house layout: scripts live under vault/tools/tests/,
    and there is deliberately NO tests/ directory at the root, so a check that ignores
    `cd` can only find nothing."""

    @classmethod
    def setUpClass(cls):
        cls.tv = _load_tool()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wt = Path(tmp.name)
        tests = self.wt / "vault" / "tools" / "tests"
        tests.mkdir(parents=True)
        (tests / "x.py").write_text("print('did real work')\n")
        control = tests / "control.sh"
        control.write_text("#!/bin/bash\nexit 1\n")
        control.chmod(0o755)
        plain = tests / "plain.sh"
        plain.write_text("#!/bin/bash\nexit 1\n")
        plain.chmod(0o644)
        self.assertFalse((self.wt / "tests").exists(), "fixture premise: nothing at the root")

    def reasons(self, command: str) -> list:
        return self.tv.control_unrunnable(command, self.wt)


class TheHouseFormResolvesWhereItRuns(_Worktree):
    """The spec's pair, plus the separators and cd shapes the walk must follow."""

    def test_the_house_form_with_its_script_present_is_runnable(self):
        """THE motivating case (AC10's control shape). If this goes red, the defect is back."""
        self.assertEqual(self.reasons(
            "cd vault/tools && python3 -B tests/x.py --mutation scope-record-only --test a.b"), [])

    def test_the_house_form_with_its_script_absent_is_blind(self):
        """The true positive survives: absent under the directory it runs in is still blind."""
        reasons = self.reasons("cd vault/tools && python3 tests/gone.py")
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("does not exist in the worktree", reasons[0])
        self.assertIn("vault/tools/tests/gone.py", reasons[0], "names where it looked")

    def test_a_semicolon_and_an_unquoted_newline_separate_like_and(self):
        self.assertEqual(self.reasons("cd vault/tools; python3 tests/x.py"), [])
        self.assertEqual(self.reasons("cd vault/tools\npython3 tests/x.py"), [])

    def test_chained_and_absolute_cds_are_followed(self):
        self.assertEqual(self.reasons("cd vault && cd tools && python3 tests/x.py"), [])
        self.assertEqual(self.reasons(f"cd {self.wt}/vault/tools && python3 tests/x.py"), [])

    def test_a_script_invoked_directly_after_cd_needs_the_exec_bit(self):
        self.assertEqual(self.reasons("cd vault/tools && tests/control.sh"), [])
        reasons = self.reasons("cd vault/tools && tests/plain.sh")
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("not executable", reasons[0])

    def test_quoted_code_does_not_split_the_command(self):
        """A `;` or newline inside quotes is data, not a separator."""
        self.assertEqual(self.reasons(
            "cd vault/tools && python3 tests/x.py --note 'a; cd elsewhere'"), [])


class WhatTheWalkCannotFollowIsNeverCalledMissing(_Worktree):
    """Anything the walk cannot follow is reported as unresolvable, never as missing."""

    def assertUnresolvable(self, command: str):
        reasons = self.reasons(command)
        self.assertTrue(reasons, command)
        self.assertTrue(all("cannot be resolved statically" in r for r in reasons), reasons)
        self.assertFalse(any("does not exist" in r for r in reasons), reasons)

    def test_a_cd_to_a_variable(self):
        self.assertUnresolvable('cd "$DIR" && python3 tests/x.py')

    def test_pushd(self):
        self.assertUnresolvable("pushd vault/tools && python3 tests/x.py")

    def test_a_subshell(self):
        self.assertUnresolvable("(cd vault/tools && python3 tests/x.py)")

    def test_a_path_built_at_run_time(self):
        self.assertUnresolvable('python3 "$ROOT/vault/tools/tests/x.py"')


class ControlFlowThatDoesNotCarryACd(_Worktree):
    """Metis's review 204 (reproduced by her witness, raw evidence in the record): bash does not
    carry a `cd` across `|`, `&`, or a failed `cd ... ||`, and the first build did, naming a
    PRESENT script missing. Per the ruling these are refused as unresolvable, never missing."""

    def setUp(self):
        super().setUp()
        wired = self.wt / "vault" / "tools" / "tests" / "wired.sh"
        wired.write_text("#!/bin/bash\ncontrol_require_throwaway_worktree\n")
        wired.chmod(0o755)

    def assertRefusedNotMissing(self, command: str):
        reasons = self.reasons(command)
        self.assertTrue(reasons, command)
        self.assertFalse(any("does not exist" in r for r in reasons), reasons)
        self.assertTrue(all("cannot be resolved statically" in r for r in reasons), reasons)

    def test_metis_pipeline_witness(self):
        self.assertRefusedNotMissing("cd vault/tools | cat; python3 vault/tools/tests/x.py")

    def test_metis_background_witness(self):
        self.assertRefusedNotMissing("cd vault/tools & wait; python3 vault/tools/tests/x.py")

    def test_metis_failed_cd_or_witness(self):
        self.assertRefusedNotMissing("cd absent || python3 vault/tools/tests/x.py")

    def test_the_witnesses_keep_a_wired_control_out_of_aim_scope(self):
        for command in ("cd vault/tools | cat; bash vault/tools/tests/wired.sh",
                        "cd vault/tools & wait; bash vault/tools/tests/wired.sh",
                        "cd absent || bash vault/tools/tests/wired.sh"):
            with self.subTest(command=command):
                self.assertFalse(self.tv.control_is_in_scope_for_aim(command, self.wt))

    def test_a_cd_to_a_directory_that_does_not_exist(self):
        """Bash runs the next command where it started; the walk must not pretend it moved."""
        self.assertRefusedNotMissing("cd missing ; python3 vault/tools/tests/x.py")

    def test_a_cd_that_ran_only_after_an_earlier_success_stops_at_a_semicolon(self):
        """`A && cd x ; B`: B runs whether or not the cd did."""
        self.assertRefusedNotMissing("false && cd vault/tools ; python3 vault/tools/tests/x.py")

    def test_a_pipe_after_the_script_is_not_a_cd_pipe(self):
        """Must-not-break: the cd is joined by `&&`; the pipe only follows the script."""
        self.assertEqual(self.reasons("cd vault/tools && python3 tests/x.py | tee /dev/null"), [])

    def test_a_conditional_cd_followed_only_by_and_is_still_followed(self):
        """Must-not-break: in `A && cd x && B`, B runs only if the cd ran."""
        self.assertEqual(self.reasons("test -d vault && cd vault/tools && python3 tests/x.py"), [])


class ADirectoryTheCheckCannotReadIsRefusedNotACrash(_Worktree):
    """Metis's correction review (event 866; witness verify-cd-permission-witness.py in her
    g147 workspace). A directory can exist and still be untraversable. At 8d7f76738 the
    walk's `is_dir` probe raised PermissionError out of BOTH callers. What the check cannot
    inspect is now refused as unresolvable, like everything else the walk cannot follow.
    Each case is a matched pair: the same command, and only the mode bit differs."""

    def setUp(self):
        super().setUp()
        self.locked = self.wt / "locked"
        (self.locked / "child").mkdir(parents=True)
        (self.locked / "tests").mkdir()
        (self.locked / "tests" / "x.py").write_text("print('did real work')\n")
        wired = self.locked / "tests" / "wired.sh"
        wired.write_text("#!/bin/bash\ncontrol_require_throwaway_worktree\n")
        wired.chmod(0o755)
        self.witness = self.wt / "vault" / "tools" / "tests" / "witness.py"
        self.witness.write_text("# control_require_throwaway_worktree\nprint('RAN-X')\n")
        # Registered after the tmpdir's cleanup, so it runs before it: the tree stays removable.
        self.addCleanup(self.locked.chmod, 0o755)

    def lock(self):
        self.locked.chmod(0)
        try:
            os.listdir(self.locked)
        except PermissionError:
            return
        self.skipTest("mode bits do not bind for this user, so nothing here can be unreadable")

    def call(self, fn, command: str):
        """A raise is the defect, so it fails by assertion, never by error."""
        try:
            return fn(command, self.wt)
        except Exception as exc:
            self.fail(f"{fn.__name__} raised {type(exc).__name__}: {exc}")

    def test_metis_witness_readable_half_follows_the_cd(self):
        command = f"cd locked/child; python3 {self.witness}"
        self.assertEqual(self.call(self.tv.control_unrunnable, command), [])
        self.assertTrue(self.call(self.tv.control_is_in_scope_for_aim, command))

    def test_metis_witness_unreadable_half_is_refused_not_raised(self):
        """Her exact shape: `locked/child` exists under a mode-000 parent."""
        command = f"cd locked/child; python3 {self.witness}"
        self.lock()
        reasons = self.call(self.tv.control_unrunnable, command)
        self.assertTrue(reasons, command)
        self.assertTrue(all("cannot be resolved statically" in r for r in reasons), reasons)
        self.assertTrue(all("cannot read (PermissionError)" in r for r in reasons), reasons)
        self.assertFalse(any("does not exist" in r or "no directory present" in r
                             for r in reasons), reasons)
        self.assertFalse(self.call(self.tv.control_is_in_scope_for_aim, command))

    def test_a_script_under_an_unreadable_cd_target_readable_half(self):
        self.assertEqual(self.call(self.tv.control_unrunnable, "cd locked && python3 tests/x.py"), [])
        self.assertTrue(self.call(self.tv.control_is_in_scope_for_aim,
                                  "cd locked && bash tests/wired.sh"))

    def test_a_script_under_an_unreadable_cd_target_is_refused_not_raised(self):
        """The cd target itself can be stat'ed; the script under it cannot."""
        self.lock()
        reasons = self.call(self.tv.control_unrunnable, "cd locked && python3 tests/x.py")
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("cannot be resolved statically", reasons[0])
        self.assertIn("cannot be read here (PermissionError)", reasons[0])
        self.assertNotIn("does not exist", reasons[0])
        self.assertFalse(self.call(self.tv.control_is_in_scope_for_aim,
                                   "cd locked && bash tests/wired.sh"))


class TheRootRelativeFormStillResolvesAtTheRoot(_Worktree):
    """Must-not-break: a command with no `cd` resolves exactly as before."""

    def test_a_present_root_relative_script_is_runnable(self):
        self.assertEqual(self.reasons("bash vault/tools/tests/control.sh"), [])

    def test_a_missing_root_relative_script_is_still_blind(self):
        reasons = self.reasons("python3 vault/tools/tests/gone.py")
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("does not exist in the worktree", reasons[0])

    def test_a_script_before_a_later_subshell_is_still_resolved(self):
        """A trailing `|| (...)` must not make the script before it unresolvable."""
        self.assertEqual(self.reasons(
            "bash vault/tools/tests/control.sh || (echo control failed; exit 1)"), [])


class TheAimScopeReadsTheSameResolver(_Worktree):
    """PENDING argus's ruling (a separate commit). `control_is_in_scope_for_aim` resolves
    the control's script with the pre-check's resolver, so a house-form WIRED control is
    no longer exempted from the aim rule because its path was read at the root."""

    def setUp(self):
        super().setUp()
        wired = self.wt / "vault" / "tools" / "tests" / "wired.sh"
        wired.write_text("#!/bin/bash\n. lib/control_guard.sh\ncontrol_require_throwaway_worktree\n")
        wired.chmod(0o755)

    def in_scope(self, command: str) -> bool:
        return self.tv.control_is_in_scope_for_aim(command, self.wt)

    def test_a_house_form_wired_control_is_in_scope(self):
        self.assertTrue(self.in_scope("cd vault/tools && bash tests/wired.sh"))

    def test_a_root_relative_wired_control_is_still_in_scope(self):
        self.assertTrue(self.in_scope("bash vault/tools/tests/wired.sh"))

    def test_a_house_form_unwired_control_is_not(self):
        self.assertFalse(self.in_scope("cd vault/tools && bash tests/control.sh"))

    def test_what_the_walk_cannot_follow_stays_out_of_scope(self):
        """Unchanged direction: refusing on a subject it cannot read is the false red."""
        self.assertFalse(self.in_scope('cd "$DIR" && bash tests/wired.sh'))


if __name__ == "__main__":
    unittest.main()
