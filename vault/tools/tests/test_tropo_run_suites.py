#!/usr/bin/env python3
"""Regression coverage for the studio test-suite runner."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[3]
RUNNER_PATH = ROOT / "vault" / "tools" / "tropo-run-suites.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("tropo_run_suites", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


class TestSuiteRunnerTimeoutAccounting(unittest.TestCase):
    def test_timeout_preserves_completed_verbose_test_count(self):
        partial_stderr = (
            "test_first (__main__.Example.test_first) ... ok\n"
            "test_second (__main__.Example.test_second) ... skipped 'environment'\n"
            "test_third (__main__.Example.test_third) ... "
        )
        timeout = subprocess.TimeoutExpired(
            cmd=["python3", "example.py"],
            timeout=180,
        )
        process = Mock(pid=4321)
        process.wait.side_effect = timeout

        with (
            patch.object(
                runner.subprocess,
                "Popen",
                return_value=process,
            ) as popen,
            patch.object(
                runner,
                "_terminate_process_group",
            ) as terminate,
            patch.object(
                runner,
                "_read_capture",
                side_effect=["", partial_stderr],
            ),
            patch.object(runner.time, "monotonic", side_effect=[10.0, 190.2]),
        ):
            result = runner.run_one(Path("example.py"), 180)

        terminate.assert_called_once_with(process)
        self.assertEqual(
            popen.call_args.kwargs["start_new_session"],
            runner.os.name == "posix",
        )
        self.assertIsNot(
            popen.call_args.kwargs["stdout"],
            runner.subprocess.PIPE,
        )
        self.assertIsNot(
            popen.call_args.kwargs["stderr"],
            runner.subprocess.PIPE,
        )
        process.wait.assert_called_once_with(timeout=180)
        self.assertEqual(result["status"], "TIMEOUT")
        self.assertEqual(result["tests"], 2)
        self.assertEqual(result["seconds"], 180.2)
        self.assertEqual(result["detail"], "exceeded 180s")

    def test_final_unittest_summary_remains_authoritative(self):
        output = (
            "test_first (__main__.Example.test_first) ... ok\n"
            "test_second (__main__.Example.test_second) ... ok\n"
            "Ran 3 tests in 0.001s\n"
        )
        self.assertEqual(runner._tests_executed(output), 3)

    @unittest.skipUnless(runner.os.name == "posix", "process groups are POSIX-only")
    def test_timeout_cleanup_terminates_the_suite_process_group(self):
        process = Mock(pid=4321)
        process.wait.return_value = -runner.signal.SIGTERM

        with patch.object(runner.os, "killpg") as killpg:
            runner._terminate_process_group(process)

        killpg.assert_called_once_with(4321, runner.signal.SIGTERM)
        process.wait.assert_called_once_with(timeout=5)

    @unittest.skipUnless(runner.os.name == "posix", "process groups are POSIX-only")
    def test_completed_suite_is_not_blocked_by_pipe_inheriting_descendant(self):
        with tempfile.TemporaryDirectory() as temporary:
            suite = Path(temporary) / "test_pipe_inheritor.py"
            suite.write_text(
                "\n".join(
                    (
                        "import subprocess",
                        "import sys",
                        "subprocess.Popen([",
                        "    sys.executable, '-c',",
                        "    'import signal; signal.pause()',",
                        "])",
                        "print('test_done (__main__.Example.test_done) ... ok',",
                        "      file=sys.stderr, flush=True)",
                        "print('Ran 1 test in 0.001s', file=sys.stderr, flush=True)",
                    )
                ),
                encoding="utf-8",
            )

            result = runner.run_one(suite, timeout=5)

        self.assertEqual(result["status"], "green")
        self.assertEqual(result["tests"], 1)
        self.assertLess(result["seconds"], 5)


class CleanupCanNeverChangeASuitesVerdict(unittest.TestCase):
    """f015ef208c5f (p1) — metis-g143: this suite goes RED UNDER LOAD.

    `test_completed_suite_is_not_blocked_by_pipe_inheriting_descendant` failed
    with AssertionError 'ERROR' != 'green'. It cost her a scare in the deletion
    pass, where it was the ONLY green-to-RED in the whole-harness diff and
    therefore the only blocking result — a false regression in the instrument
    every release is judged with. She proved it was not a regression: the branch
    does not touch the runner or its test, both blobs byte-identical at base and
    tip, and 12 of 12 interleaved runs were OK on an unloaded box.

    THE MECHANISM, reproduced rather than reasoned: with the machine loaded, 6
    of 12 runs came back ERROR at 0.0 SECONDS with
    `PermissionError: [Errno 1] Operation not permitted`. That is `os.killpg`
    inside `_cleanup_completed_process_group`, which runs AFTER `proc.wait()` —
    so the suite had already finished and already printed `Ran 1 test`. The
    cleanup caught only `ProcessLookupError`; EPERM escaped to run_one's generic
    handler and returned `status: ERROR, tests: 0` for a suite that had passed.

    Tidying up is housekeeping; a suite's verdict is evidence. Letting the first
    overwrite the second is how an idle box and a busy box disagree about the
    same code.

    WHY THIS CONTROL IS DETERMINISTIC AND NOT A LOAD TEST. After the cure I ran
    20 loaded iterations and got 20 green — with ZERO cleanup notes, meaning the
    EPERM never fired in them. That green proved nothing about the cure, which
    is precisely Metis's warning: "a fix verified on an idle box against a
    load-sensitive defect is a green test over a blind mechanism." So the
    failure is FORCED here, and the assertion is that the verdict survives it.
    """

    def _runner(self):
        spec = importlib.util.spec_from_file_location(
            "_runner_cleanup_under_test",
            Path(__file__).resolve().parents[1] / "tropo-run-suites.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    #: A suite that finishes cleanly and reports one passing test.
    SUITE = "\n".join((
        "import sys",
        "print('t (__main__.E.t) ... ok', file=sys.stderr, flush=True)",
        "print('Ran 1 test in 0.001s', file=sys.stderr, flush=True)",
    ))

    def run_with_killpg(self, raiser):
        runner = self._runner()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_cleanup_fixture.py"
            path.write_text(self.SUITE, encoding="utf-8")
            with patch.object(os, "killpg", raiser):
                return runner.run_one(path, timeout=10)

    def test_an_EPERM_from_killpg_does_not_turn_a_passing_suite_into_an_ERROR(self):
        def eperm(_pgid, _sig):
            raise PermissionError(1, "Operation not permitted")

        result = self.run_with_killpg(eperm)
        self.assertEqual(
            result["status"], "green",
            "a cleanup failure AFTER the suite finished overwrote its verdict — "
            "this is f015ef208c5f, the false green-to-RED in the release diff")
        self.assertEqual(result["tests"], 1,
                         "the suite's own reported count was discarded")

    def test_the_cleanup_failure_is_REPORTED_not_swallowed(self):
        """Surviving silently would be the other half of the defect.

        A harness that cannot tidy up its process groups is worth knowing about;
        it just is not a statement about the suite.
        """
        def eperm(_pgid, _sig):
            raise PermissionError(1, "Operation not permitted")

        detail = self.run_with_killpg(eperm)["detail"]
        self.assertIn("cleanup", detail)
        self.assertIn("PermissionError", detail,
                      f"the note does not name what failed: {detail!r}")

    def test_a_clean_run_carries_no_cleanup_note(self):
        """The false-positive half: no note when nothing went wrong."""
        result = self.run_with_killpg(lambda _pgid, _sig: None)
        self.assertEqual(result["status"], "green")
        self.assertEqual(result["detail"], "",
                         "a healthy run carried a cleanup note")

    def test_a_vanished_group_is_not_a_note_either(self):
        """ProcessLookupError means the group is already gone. Normal, silent."""
        def gone(_pgid, _sig):
            raise ProcessLookupError(3, "No such process")

        result = self.run_with_killpg(gone)
        self.assertEqual((result["status"], result["detail"]), ("green", ""))


class SlowSuitesIsAnAuditableList(unittest.TestCase):
    """SLOW_SUITES defers real suites, so a stale or vague entry silently costs
    evidence. Same discipline ENVIRONMENTAL_SKIPS is held to: a suite cannot join
    quietly, and an entry whose reason stopped being true must be findable.

    Written after argus-a191 caught that the mechanism these cover had NO CALLER —
    I built a thing to make suites into evidence and the thing itself was not
    evidence. (talos-t87, 2026-09-20)
    """

    def setUp(self):
        self.runner = _load_runner()

    def test_every_deferred_suite_names_a_file_that_exists(self):
        """A stale key defers nothing and reads like a covered suite."""
        tests_dir = ROOT / "vault" / "tools" / "tests"
        for name in self.runner.SLOW_SUITES:
            with self.subTest(suite=name):
                self.assertTrue((tests_dir / name).is_file(),
                                f"SLOW_SUITES names {name}, which does not exist; "
                                f"a stale entry defers nothing and hides that it does")

    def test_every_environmental_skip_names_a_file_that_exists(self):
        tests_dir = ROOT / "vault" / "tools" / "tests"
        for name in self.runner.ENVIRONMENTAL_SKIPS:
            with self.subTest(suite=name):
                self.assertTrue((tests_dir / name).is_file(),
                                f"ENVIRONMENTAL_SKIPS names {name}, which does not exist")

    def test_a_deferred_suite_declares_a_budget_above_the_generic_cap(self):
        """A budget at or below PYTEST_RETRY_SECONDS defers a suite for no reason:
        the generic path would have measured it."""
        for name, (budget, _why) in self.runner.SLOW_SUITES.items():
            with self.subTest(suite=name):
                self.assertGreater(budget, self.runner.PYTEST_RETRY_SECONDS,
                                   f"{name} declares {budget}s, which the generic "
                                   f"retry cap already allows — it does not need "
                                   f"deferring")

    def test_the_reason_carries_a_measurement_not_an_adjective(self):
        """'it is slow' is not a reason; a number somebody took is."""
        for name, (_b, why) in self.runner.SLOW_SUITES.items():
            with self.subTest(suite=name):
                self.assertRegex(
                    why, r"\d+(\.\d+)?s",
                    f"{name}'s reason states no measured duration. A deferral "
                    f"without a number is an opinion.")


class TheSlowRunRecordCannotLieAboutAMeasurement(unittest.TestCase):
    """DEFERRED is two states — ran green last night, versus never ran at all —
    and without a record they print identically (f015a7546c60)."""

    def setUp(self):
        self.runner = _load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runner.SLOW_RUN_RECORD = Path(self.tmp.name) / "slow-suite-runs.json"

    def test_no_record_reads_as_empty_rather_than_raising(self):
        self.assertEqual(self.runner._slow_history(), {})

    def test_a_corrupt_record_reads_as_empty_rather_than_raising(self):
        """A half-written file must not take down the run it describes."""
        self.runner.SLOW_RUN_RECORD.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.runner._slow_history(), {})

    def test_a_green_run_round_trips(self):
        self.runner._record_slow_run("test_x.py", "green", 48, 966.6)
        got = self.runner._slow_history()["test_x.py"]
        self.assertEqual((got["status"], got["tests"], got["seconds"]),
                         ("green", 48, 966.6))
        self.assertRegex(got["at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_a_RED_run_is_recorded_as_RED_and_not_flattened_to_green(self):
        """The state I had NOT observed when I shipped this. A record that only
        ever says green would make a deferred suite look healthy forever."""
        self.runner._record_slow_run("test_x.py", "RED", 12, 40.0)
        self.assertEqual(self.runner._slow_history()["test_x.py"]["status"], "RED")

    def test_a_later_run_replaces_the_earlier_verdict(self):
        self.runner._record_slow_run("test_x.py", "green", 48, 900.0)
        self.runner._record_slow_run("test_x.py", "RED", 48, 910.0)
        self.assertEqual(self.runner._slow_history()["test_x.py"]["status"], "RED")

    def test_an_unwritable_record_does_not_fail_the_run_it_describes(self):
        self.runner.SLOW_RUN_RECORD = Path("/does/not/exist/nope.json")
        self.runner._record_slow_run("test_x.py", "green", 1, 1.0)   # must not raise


class TheMachineLocalRecordIsDeclaredEverywhereItMustBe(unittest.TestCase):
    """ONE fact, THREE readers: the runner writes the path, .gitignore must ignore
    it, and test_machine_local_state_untracked.MACHINE_LOCAL must list it. Two of
    the three agreeing is how a machine-local file gets committed."""

    def setUp(self):
        self.runner = _load_runner()
        self.rel = str(self.runner.SLOW_RUN_RECORD.relative_to(ROOT))

    def test_git_ignores_the_path_the_runner_writes(self):
        proc = subprocess.run(["git", "-C", str(ROOT), "check-ignore", self.rel],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         f"{self.rel} is written by the runner and NOT gitignored")

    def test_the_declared_machine_local_list_names_it(self):
        spec = importlib.util.spec_from_file_location(
            "mls", ROOT / "vault" / "tools" / "tests" /
            "test_machine_local_state_untracked.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn(self.rel, mod.MACHINE_LOCAL,
                      f"{self.rel} is gitignored but absent from MACHINE_LOCAL, so "
                      f"the list that keeps the two agreeing does not know about it")


if __name__ == "__main__":
    unittest.main(verbosity=2)
