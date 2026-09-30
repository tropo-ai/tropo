#!/usr/bin/env python3
"""f0150240df92 — the night lock's liveness classifier, both directions proven.

The defect: tropo-fleet-ops-night.py's guard tested only os.path.exists(LOCK), so
a crashed run's leftover lock (found EMPTY on 2026-09-29 after three silent SKIP
nights) muted the sweep indefinitely. The cure classifies before skipping.

These tests fail against the pre-fix tool by construction (lock_state did not
exist), and the 'live' case is the control that keeps live-owner exclusion: it
must stay green so recovery can never eat a genuinely running sweep.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'tropo-fleet-ops-night.py'


def load_subject():
    spec = importlib.util.spec_from_file_location('night_lock_subject', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LockState(unittest.TestCase):
    def setUp(self):
        self.night = load_subject()
        self.tmp = tempfile.TemporaryDirectory()
        self.lock = os.path.join(self.tmp.name, 'night.lock')
        self.addCleanup(self.tmp.cleanup)

    # --- every stale shape recovers ---

    def test_empty_lock_is_stale_the_three_night_mute_shape(self):
        open(self.lock, 'w').close()  # exactly the 2026-09-26 leftover
        state = self.night.lock_state(self.lock)
        self.assertTrue(state.startswith('stale:empty'), state)

    def test_dead_pid_is_stale(self):
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        child.wait()
        with open(self.lock, 'w') as f:
            f.write(str(child.pid))
        state = self.night.lock_state(self.lock)
        self.assertTrue(state.startswith('stale:pid-dead'), state)

    def test_garbage_content_is_stale(self):
        with open(self.lock, 'w') as f:
            f.write('not-a-pid')
        state = self.night.lock_state(self.lock)
        self.assertTrue(state.startswith('stale:garbage'), state)

    def test_aged_lock_is_stale_even_with_a_live_answering_pid(self):
        with open(self.lock, 'w') as f:
            f.write(str(os.getpid()))  # live pid, but recycled/orphaned holder
        old = time.time() - 27 * 3600
        os.utime(self.lock, (old, old))
        state = self.night.lock_state(self.lock)
        self.assertTrue(state.startswith('stale:aged'), state)

    # --- the control: live-owner exclusion survives the cure ---

    def test_live_pid_with_fresh_mtime_is_live(self):
        with open(self.lock, 'w') as f:
            f.write(str(os.getpid()))
        state = self.night.lock_state(self.lock)
        self.assertEqual(state, 'live')

    def test_absent_lock_is_absent(self):
        self.assertEqual(self.night.lock_state(self.lock), 'absent')


if __name__ == '__main__':
    unittest.main(verbosity=2)
