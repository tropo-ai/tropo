#!/usr/bin/env python3
"""tropo-fleet-ops-night.py takes a Studio path, never an option — both directions proven.

The defect (measured 2026-09-29, T102 boot scan): the first argument was read as the Studio
path, so `--help` made a relative Studio called `--help`; the 02:56Z run created
`--help/vault/studio-ops/logs/...` and `--help/.tropo-studio/event-writer-instance.json` at the
Studio root and the commit backstop landed them. The cure refuses an option-shaped argument on
the command line, before any write.

The 'path still works' cases are the control: the refusal must not eat a real Studio argument.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'tropo-fleet-ops-night.py'


def load_subject():
    spec = importlib.util.spec_from_file_location('night_argv_subject', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ArgvRefusal(unittest.TestCase):
    def setUp(self):
        self.night = load_subject()

    def test_help_is_usage_and_exit_zero(self):
        self.assertEqual(self.night.argv_refusal(['x', '--help'])[0], 0)
        self.assertEqual(self.night.argv_refusal(['x', '-h'])[0], 0)

    def test_any_other_option_is_refused_with_exit_two_naming_it(self):
        code, msg = self.night.argv_refusal(['x', '--frobnicate'])
        self.assertEqual(code, 2)
        self.assertIn('--frobnicate', msg)

    def test_a_studio_path_is_not_refused(self):  # the control: real use survives
        self.assertIsNone(self.night.argv_refusal(['x', '/some/studio']))
        self.assertIsNone(self.night.argv_refusal(['x']))
        self.assertIsNone(self.night.argv_refusal(['x', 'relative/studio']))


class RunsTheRealCommandLine(unittest.TestCase):
    def run_in_empty_dir(self, *args):
        with tempfile.TemporaryDirectory() as cwd:
            r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd,
                               capture_output=True, text=True, timeout=60)
            return r, sorted(os.listdir(cwd))

    def test_help_prints_usage_and_creates_nothing(self):
        r, left = self.run_in_empty_dir('--help')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('usage:', r.stdout)
        self.assertEqual(left, [], 'the run left files behind: %s' % left)

    def test_unknown_option_exits_two_and_creates_nothing(self):
        r, left = self.run_in_empty_dir('--bogus')
        self.assertEqual(r.returncode, 2)
        self.assertIn('--bogus', r.stderr)
        self.assertEqual(left, [], 'the run left files behind: %s' % left)


if __name__ == '__main__':
    unittest.main()
