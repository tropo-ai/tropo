#!/usr/bin/env python3
"""test_smoke_plants_throwaway_f015467d0a8f.py — a killed smoke run leaves no plant in the real tree.

Task f015467d0a8f (p2, argus-a204 evt 1912). test_capability_chain_smoke.py's three adversarial
checks each plant a fixture and run the validator: a two-home duplicate of tropo-mint-id.py in
.tropo/scripts, a token_hex(4) bypass in vault/tools, a locked off-pipeline dev-spec feed0001 in
vault/files. They removed the plant in a `finally`, which a suite runner's SIGKILL skips, so killed
runs left plants in the real tree three times: every agent's validator reported them, and the
dev-spec (owner: talos) cost a booting Talos his work inventory. The cure plants into a throwaway
Studio (plant_studio) whose copied validator validates that Studio and never the real one.

  KillLeavesNoPlant  start one plant check (--only <check>) in its own process group, wait until
                     the validator child is running with the plant on disk, SIGKILL the group, and
                     assert nothing is at the plant's real-tree path. The plant must have existed
                     somewhere at the moment of the kill, or the test proved nothing.
  AdversarialHalf    each check still passes end to end: its gate names the plant, and stops
                     naming it after removal.

ROOT is this file's Studio (parents[3]), so tests/mutate_smoke_plants_f015467d0a8f.py can run these
in a detached worktree, where a mutated plant lands in the worktree, never the shared tree.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SMOKE = Path(__file__).resolve().parent / "test_capability_chain_smoke.py"

#: Each plant check: its real-tree path, and its path inside a throwaway Studio.
PLANTS = {
    "two-homes": (".tropo/scripts/tropo-mint-id.py", ".tropo/scripts/tropo-mint-id.py"),
    "mint-id": ("vault/tools/_test_mint_id_bypass_fixture.py", "vault/tools/_test_mint_id_bypass_fixture.py"),
    "coupling": ("vault/files/feed0001.md", "vault/files/feed0001.md"),
}


def _validator_children(pid: int) -> list[int]:
    r = subprocess.run(["pgrep", "-P", str(pid), "-f", "tropo-validate.py"], capture_output=True, text=True)
    return [int(p) for p in r.stdout.split()]


class KillLeavesNoPlant(unittest.TestCase):
    def _kill_mid_validator(self, check: str) -> None:
        real_rel, studio_rel = PLANTS[check]
        real = ROOT / real_rel
        if real.exists():
            self.fail(f"{real_rel} is already in the real tree before the run; recycle it "
                      "(tropo-recycle.py) and rerun, since this test cannot tell its plant from that one")
        tmp = Path(tempfile.mkdtemp(prefix="smoke-kill-"))
        self.addCleanup(shutil.rmtree, tmp, True)

        def remove_our_leftover():
            # Only under a mutation does a plant reach the real tree; this run made it, so it goes.
            if real.exists():
                real.unlink()
        self.addCleanup(remove_our_leftover)

        proc = subprocess.Popen(
            [sys.executable, "-B", str(SMOKE), "--only", check],
            cwd=str(ROOT),
            env={**os.environ, "TROPO_SMOKE_TMP": str(tmp)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.addCleanup(lambda: proc.poll() is None and os.killpg(proc.pid, signal.SIGKILL))
        planted_at = None
        deadline = time.time() + 180
        while time.time() < deadline and proc.poll() is None:
            in_studio = list(tmp.glob(f"*/studio/{studio_rel}"))
            where = real if real.exists() else (in_studio[0] if in_studio else None)
            if where is not None and _validator_children(proc.pid):
                planted_at = where
                break
            time.sleep(0.2)
        self.assertIsNotNone(planted_at, f"{check}: the run never reached a validator call with its plant on disk "
                                         f"(exit {proc.poll()}); the kill would prove nothing")
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=30)
        self.assertEqual(proc.returncode, -signal.SIGKILL)
        self.assertFalse(real.exists(), f"{check}: a SIGKILLed run left its plant in the real tree at {real_rel}")

    def test_two_homes(self):
        self._kill_mid_validator("two-homes")

    def test_mint_id(self):
        self._kill_mid_validator("mint-id")

    def test_coupling(self):
        self._kill_mid_validator("coupling")


class AdversarialHalf(unittest.TestCase):
    """The checks keep their teeth in the throwaway: each gate names its plant, then stops."""

    def _passes(self, check: str) -> None:
        r = subprocess.run([sys.executable, "-B", str(SMOKE), "--only", check], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=900)
        self.assertEqual(r.returncode, 0, f"{check}: {(r.stdout + r.stderr)[-1500:]}")
        self.assertIn("  PASS — ", r.stdout)

    def test_two_homes(self):
        self._passes("two-homes")

    def test_mint_id(self):
        self._passes("mint-id")

    def test_coupling(self):
        self._passes("coupling")


if __name__ == "__main__":
    unittest.main()
