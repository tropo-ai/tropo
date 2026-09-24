#!/usr/bin/env python3
"""f015bda876ac item 1 — an exit code is not a measurement.

THE DEFECT, measured by argus-a189 and populated by argus-a190: over the two
recorded whole-harness runs, **24 of this Studio's 414 suites reported `green`
with `tests: 0`**. Files holding fifty `def test_` functions and no
`unittest.main()` execute NOTHING when run as a script, exit 0, and
`tropo-run-suites.py` called that green because it read only the return code.

It is not cosmetic. A per-suite diff read `test_f1_step14a_reuse_integration` as
red-to-green — a cure that never happened — and 24 suites were not evidence on
any harness run this Studio has ever recorded.

This is the empty-state class (`f01537fce4f1`): "there was nothing to check" and
"I could not look" printing the same thing.

THE CURE IS AT THE HARNESS, NOT IN 24 FILES (argus-a190's ruling): a suite that
exits 0 with no `Ran N tests` line is UNMEASURED, the harness runs it once more
under `python3 -m pytest -q`, and THAT verdict is recorded with its count.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
RUNNER = TOOLS / "tropo-run-suites.py"


def _load():
    spec = importlib.util.spec_from_file_location("_run_suites_under_test", RUNNER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


#: 50 `def test_` functions and no __main__ block — the exact shape of
#: test_release_folder.py, which is in the measured 24.
BARE_FUNCTIONS = '''
def test_one():
    assert True


def test_two():
    assert True
'''

#: A file with nothing collectable at all. Genuinely empty is a real state and
#: must be reported as such — not green, and not red either.
GENUINELY_EMPTY = '''
"""No tests here at all."""
VALUE = 1
'''

#: The ordinary case, which must be untouched by any of this.
NORMAL_UNITTEST = '''
import unittest


class Works(unittest.TestCase):
    def test_it(self):
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
'''


class AnExitCodeIsNotAMeasurement(unittest.TestCase):
    """The parser half: did the runner SAY how many tests it ran?"""

    def setUp(self):
        self.mod = _load()

    def test_a_ran_line_is_a_measurement(self):
        count, measured = self.mod._measurement("Ran 7 tests in 0.1s\nOK\n")
        self.assertEqual((count, measured), (7, True))

    def test_silence_is_NOT_a_measurement_of_zero(self):
        """The whole defect in one assertion.

        `_tests_executed` returned 0 for silence and 0 for a genuine zero, and
        the caller could not tell them apart — so it used the exit code, which
        for a script that executed nothing is 0.
        """
        count, measured = self.mod._measurement("")
        self.assertEqual(count, 0)
        self.assertFalse(measured,
                         "silence was reported as a measurement of zero; that is "
                         "the conflation this task exists to cure")

    def test_a_declared_zero_IS_a_measurement(self):
        """`Ran 0 tests` is a runner saying it looked and found none. That is a
        different fact from silence, and it must not be lost by curing silence."""
        count, measured = self.mod._measurement("Ran 0 tests in 0.0s\n\nOK\n")
        self.assertEqual((count, measured), (0, True))


class TheHarnessNeverCallsAnUnmeasuredSuiteGreen(unittest.TestCase):
    """The end-to-end half, driving the real runner over planted suites.

    The task's control, verbatim: "a test file with no collectable tests must
    not be counted green... Remove each check and its control goes green again."
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="unmeasured-")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_one(self, name: str, body: str) -> dict:
        """Run the REAL harness over one planted suite and return its row."""
        mod = _load()
        path = self.dir / name
        path.write_text(body, encoding="utf-8")
        return mod.run_one(path, timeout=120)

    def test_bare_test_functions_are_MEASURED_not_green_with_zero(self):
        """The 24's shape. pytest collects what a script run never reaches."""
        row = self.run_one("test_bare_functions_fixture.py", BARE_FUNCTIONS)
        self.assertEqual(row["status"], "green", row)
        self.assertEqual(row["tests"], 2,
                         f"the suite was called green with {row['tests']} tests; "
                         f"two real tests exist in it and a script run reaches "
                         f"neither (f015bda876ac)")

    def test_a_genuinely_empty_file_is_EMPTY_and_NEVER_green(self):
        """The other side, and the one that must not be swept into green.

        A cure that simply re-ran everything under pytest and trusted exit 0
        would call this green too — pytest exits 5, not 0, and that distinction
        is what keeps "nothing to check" from reading as "checked, fine".
        """
        row = self.run_one("test_genuinely_empty_fixture.py", GENUINELY_EMPTY)
        self.assertNotEqual(row["status"], "green",
                            "a file with no collectable tests was called green")
        self.assertIn(row["status"], ("EMPTY", "UNMEASURED"), row)
        self.assertEqual(row["tests"], 0)

    def test_an_ordinary_unittest_suite_is_UNCHANGED(self):
        """The false-positive half. A cure that made every normal suite take a
        second pytest run would double the harness's cost for nothing, and a
        cure that reclassified working suites would be worse than the defect."""
        row = self.run_one("test_normal_fixture.py", NORMAL_UNITTEST)
        self.assertEqual((row["status"], row["tests"]), ("green", 1), row)
        self.assertEqual(row["detail"], "",
                         "a green suite carried failure text")


class TheSecondAttemptIsBounded(unittest.TestCase):
    """The re-run costs real time, and the release is judged with this harness.

    MEASURED: `pytest test_release_folder.py` — 50 test functions a script run
    never reaches — exceeds 600 SECONDS. Spending each suite's full timeout on a
    SECOND attempt, for every such suite, on every whole-harness run Metis diffs
    the release with, buys no extra truth: "not measured within the budget" is
    the same honest answer at 120s as at 600s and arrives five times sooner.

    A TIMEOUT IS UNMEASURED, NEVER GREEN AND NEVER EMPTY. It is precisely "I
    could not look", which is the state this whole task exists to stop reading
    as fine.
    """

    def test_the_retry_budget_is_bounded_and_smaller_than_a_suite_timeout(self):
        mod = _load()
        self.assertLessEqual(mod.PYTEST_RETRY_SECONDS, 300,
                             "the second attempt may not cost a full suite budget")
        self.assertGreater(mod.PYTEST_RETRY_SECONDS, 0)
        self.assertLess(mod.PYTEST_RETRY_SECONDS, mod.DEFAULT_TIMEOUT,
                        "the re-run budget is not smaller than the primary one")

    def test_a_retry_timeout_reads_UNMEASURED_and_says_the_budget(self):
        """The reason must name the number, or the next reader re-measures it."""
        mod = _load()
        import subprocess as sp
        real = sp.run

        def slow(*a, **k):
            raise sp.TimeoutExpired(cmd="pytest", timeout=k.get("timeout", 0))

        sp.run = slow
        try:
            count, status, detail = mod._pytest_measure(Path("x.py"), 600)
        finally:
            sp.run = real
        self.assertEqual((count, status), (0, "UNMEASURED"))
        self.assertIn("120", detail, f"the reason does not name the budget: {detail}")


class TheSummaryCountsUnmeasuredSeparately(unittest.TestCase):
    """Item 1's second half: "the summary counts it separately".

    Folding UNMEASURED into RED hides it inside a number a reader takes for
    broken code; folding it into green is the defect. It is its own state:
    nobody has looked at this suite.
    """

    def test_EMPTY_and_UNMEASURED_are_different_facts_and_only_one_fails(self):
        """The call argus-a190 left to me, and the reason for it.

        `test_scripts_one_home.py` is NOT a test suite. It is a CHECK SCRIPT: it
        prints "PASS — no .tropo/scripts/ duplicates" and exits 0, and it holds
        zero `def test_`. It DID look, and it passed. Failing the harness on it
        would say the opposite — which is this task's own defect one level up.

        So the two are split: EMPTY ("contains no tests") is reported, counted
        apart from green, and does NOT break the exit. UNMEASURED ("nobody could
        determine whether it was looked at") does, because a reader takes exit 0
        for "fine".

        THE BLAST RADIUS WAS MEASURED BEFORE DECIDING, because three npm scripts
        run this harness and read its exit code: of 419 suite files, 9 have no
        `__main__` block and ALL NINE hold `def test_` functions, so every one of
        them becomes MEASURED rather than empty.
        """
        done = subprocess.run(
            [sys.executable, "-B", str(RUNNER), "--filter", "test_scripts_one_home",
             "--json"],
            capture_output=True, text=True, cwd=str(STUDIO), timeout=600)
        payload = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertIn("empty", payload, "the machine record has no separate empty count")
        self.assertIn("unmeasured", payload, "empty and unmeasured share one count")
        self.assertEqual(payload["empty"], 1, payload)
        self.assertEqual(payload["unmeasured"], 0, payload)
        self.assertEqual(payload["green"], 0,
                         "a file with no tests is still being counted green")
        self.assertEqual(done.returncode, 0,
                         "a check script that ran and passed broke the exit code; "
                         "three npm scripts read that code")


if __name__ == "__main__":
    unittest.main()
