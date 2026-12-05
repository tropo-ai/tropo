#!/usr/bin/env python3
"""f0152a0e62ae — the cockpit-driving orient tests skip, naming why, when the TypeScript runner is not installed.

THE DEFECT. Two tests in test_orient_completion.py (ComposedPath) run the real cockpit with `node --import tsx` from `tropo-app/`. A fresh
clone, a release capture's copy and a sealed box have no `tropo-app/node_modules`, so that step died with ERR_MODULE_NOT_FOUND and read as a
PRODUCT failure in every release capture (v1.103.0's own logs: `Cannot find package 'tsx'`, attempts 299 and 300).

WHAT IS PROVED, AND HOW. The tests are run for real, through unittest, with the question "is the runner installed here?" answered either way
by a patch on the one function that answers it (tsx_runtime.unavailable_reason), and with the node step replaced by a guard that records
whether it was reached:
  - runner absent  -> each test is SKIPPED (not failed, not errored), the reason names tsx, and the node step is never started;
  - the skip comes AFTER the assertions that need no runner (boot packet built, the boot-read report checked): they still run;
  - runner present -> each test goes on to the node step and passes on its result;
  - the helper itself: absent, present, an empty node_modules, and node missing.

NOT COVERED, and said so: tests/a180-composed-schema.tsx itself (it is the thing the runner runs; Argus's schema-break control exercises it,
by hand, in the evidence note), and test_orient_cockpit_route.py (it gets NO skip: see the evidence note for why).

Controls: mutate_tsx_runtime_f0152a0e62ae.py.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / 'vault/tools'
sys.path[:0] = [str(ROOT), str(TOOLS)]

from vault.tools.tests import test_orient_completion as oc_tests  # noqa: E402
from vault.tools.tests import test_orient_adoption  # noqa: E402
from vault.tools.tests import tsx_runtime  # noqa: E402

REASON = 'tsx is not installed (the fixture says so)'
BOTH = ('test_actual_external_packet_is_not_silently_omitted_by_cockpit',
        'test_boot_callback_and_real_cockpit_consume_the_packet_schema')


class Helper(unittest.TestCase):
    def app(self, with_node_modules=False, with_tsx=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = Path(tmp.name)
        if with_node_modules:
            (app / 'node_modules').mkdir()
        if with_tsx:
            (app / 'node_modules' / 'tsx').mkdir(parents=True)
            (app / 'node_modules' / 'tsx' / 'package.json').write_text('{"name": "tsx"}\n')
        return app

    def test_an_app_with_no_node_modules_is_named(self):
        reason = tsx_runtime.unavailable_reason(self.app())
        self.assertIsNotNone(reason, 'an app with no node_modules was taken for an installed runner')
        self.assertIsInstance(reason, str)
        self.assertIn('tsx', reason)
        self.assertNotIn('\n', reason, 'the reason is one line: it ends up in a test report')

    def test_an_empty_node_modules_is_still_named(self):
        """The slip a lazier check makes: node_modules exists, tsx is not in it."""
        reason = tsx_runtime.unavailable_reason(self.app(with_node_modules=True))
        self.assertIsNotNone(reason, 'an empty node_modules was taken for an installed runner')
        self.assertIn('tsx', reason)

    def test_an_installed_runner_is_none(self):
        with mock.patch.object(tsx_runtime.shutil, 'which', return_value='/usr/bin/node'):
            self.assertIsNone(tsx_runtime.unavailable_reason(self.app(with_node_modules=True, with_tsx=True)))

    def test_a_missing_node_is_named_even_when_tsx_is_there(self):
        with mock.patch.object(tsx_runtime.shutil, 'which', return_value=None):
            reason = tsx_runtime.unavailable_reason(self.app(with_node_modules=True, with_tsx=True))
        self.assertIsNotNone(reason, 'a missing node was not noticed')
        self.assertIn('node', reason)


class Wired(unittest.TestCase):
    """The two ComposedPath tests, run for real, with the runner question answered by a patch and the node step watched."""

    def run_one(self, name, reason, node_result=None):
        node_calls = []
        real_run = subprocess.run

        def watched(cmd, *args, **kwargs):
            if cmd and cmd[0] == 'node':
                node_calls.append(list(cmd))
                if node_result is None:
                    raise AssertionError('the node step was started although the runner was reported unavailable')
                return node_result
            return real_run(cmd, *args, **kwargs)

        boots = []
        real_boot = test_orient_adoption.BootFixture.boot

        def counting_boot(fixture, *args, **kwargs):
            boots.append(1)
            return real_boot(fixture, *args, **kwargs)

        result = unittest.TestResult()
        with mock.patch.object(tsx_runtime, 'unavailable_reason', return_value=reason), \
                mock.patch.object(subprocess, 'run', side_effect=watched), \
                mock.patch.object(test_orient_adoption.BootFixture, 'boot', counting_boot):
            oc_tests.ComposedPath(name).run(result)
        return result, node_calls, boots

    def test_each_is_skipped_not_failed_when_the_runner_is_absent(self):
        for name in BOTH:
            with self.subTest(name):
                result, node_calls, _ = self.run_one(name, REASON)
                self.assertEqual((len(result.skipped), len(result.failures), len(result.errors)), (1, 0, 0),
                                 (result.failures + result.errors))
                self.assertIn('tsx', result.skipped[0][1])
                self.assertEqual(node_calls, [], 'the node step must not start')

    def test_the_assertions_that_need_no_runner_still_run_before_the_skip(self):
        for name in BOTH:
            with self.subTest(name):
                result, _, boots = self.run_one(name, REASON)
                self.assertEqual(len(result.skipped), 1)
                self.assertGreaterEqual(len(boots), 1, 'the skip came before the boot packet was built: a whole-test skip')

    def test_each_goes_on_to_the_node_step_when_the_runner_is_present(self):
        fake = subprocess.CompletedProcess(['node'], 0, stdout='{"status": "same-schema"}\n', stderr='')
        for name in BOTH:
            with self.subTest(name):
                result, node_calls, _ = self.run_one(name, None, node_result=fake)
                self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
                self.assertEqual((len(result.skipped), len(node_calls)), (0, 1))
                self.assertEqual(node_calls[0][:3], ['node', '--import', 'tsx'])

    def test_a_failing_node_step_still_fails_when_the_runner_is_present(self):
        """The skip must not swallow a real failure: with the runner there, a non-zero exit is a FAIL."""
        fake = subprocess.CompletedProcess(['node'], 1, stdout='', stderr='boom')
        for name in BOTH:
            with self.subTest(name):
                result, _, _ = self.run_one(name, None, node_result=fake)
                self.assertEqual((len(result.failures), len(result.skipped)), (1, 0))


if __name__ == '__main__':
    unittest.main()
