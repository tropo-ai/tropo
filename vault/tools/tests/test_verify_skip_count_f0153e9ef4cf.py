"""f0153e9ef4cf — tropo-verify's skip count must come from a test RUNNER's summary, never
from prose. The control pair is the real line that fooled it and a real skip that must
still count. Loaded by path, like every tropo-verify test (the tool is a script)."""
import importlib.util
import pathlib
import sys
import unittest

TOOL = pathlib.Path(__file__).resolve().parents[1] / "tropo-verify.py"
spec = importlib.util.spec_from_file_location("tropo_verify_under_test", TOOL)
tv = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tv  # the tool declares dataclasses, which look their module up here
spec.loader.exec_module(tv)

REAL_BUILD_LINE = (
    "assembled: 1608 members from 504 ship entries at 8434c3ee6e9d\n"
    "Kernel doctrine records (.tropo/, ADR-064): 17 (48 skipped: no governed uid)\n"
    "content_sha256: 6c337872ed56f4f02cf829408f1606c067d0df804b18177c8fc2d8c97746235a\n"
    "stops: 0\n"
)


class ASkipCountComesFromARunnerSummaryOnly(unittest.TestCase):
    def test_the_real_manifest_line_that_fooled_it_counts_zero(self):
        # The colliding state (f015a7546c60): "48 skipped" in prose, no runner ran.
        self.assertEqual(tv.count_skipped(REAL_BUILD_LINE), 0)

    def test_a_pytest_terminal_summary_still_counts(self):
        out = "collected 4 items\n\n===== 1 passed, 3 skipped in 0.10s =====\n"
        self.assertEqual(tv.count_skipped(out), 3)

    def test_a_pytest_summary_with_only_skips_counts(self):
        out = "=================== 2 skipped in 0.52s ===================\n"
        self.assertEqual(tv.count_skipped(out), 2)

    def test_a_real_unittest_skip_still_counts(self):
        # f0152dd99f6d behaviour preserved: a runner's declared skip is unbuilt work.
        out = "Ran 5 tests in 0.020s\n\nOK (skipped=2)\n"
        self.assertEqual(tv.count_skipped(out), 2)

    def test_prose_beside_a_real_unittest_summary_does_not_add(self):
        out = REAL_BUILD_LINE + "Ran 3 tests in 0.010s\n\nOK\n"
        self.assertEqual(tv.count_skipped(out), 0)

    def test_the_verdict_on_the_real_line_is_a_pass_not_partial(self):
        # exit 0, no test count, no runner skip: a --check-style pass (ran: null).
        skipped = tv.count_skipped(REAL_BUILD_LINE)
        self.assertEqual(tv.verdict_from_bytes(0, False, None, skipped), "pass")


if __name__ == "__main__":
    unittest.main()
