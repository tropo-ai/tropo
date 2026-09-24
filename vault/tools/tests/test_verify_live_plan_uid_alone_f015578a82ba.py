#!/usr/bin/env python3
"""The live verifier no longer resolves a plan to its run folder — f015578a82ba, commit 3.

`tropo-verify-release-live.py --release-plan-uid X` (with no `--run-dir`) used to load the
release facade and ask it for the run folder. The spec deletes the facade and this branch
together ("one commit, both, or neither"). What an operator who still types the old form
must get is a sentence that says what to pass instead, not a traceback on a missing file.

THE COLLIDING STATE: the tool already exits non-zero for a run folder that does not exist.
A test that only asserted "non-zero" could not tell this refusal from that one, so each is
asserted by its own words and the two are required to differ.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
TOOL = TOOLS / "tropo-verify-release-live.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(TOOL), *args],
                          capture_output=True, text=True, timeout=120)


class APlanUidAloneIsRefusedInWords(unittest.TestCase):

    def test_it_says_what_to_pass_instead_and_does_not_trace(self) -> None:
        done = run("--release-plan-uid", "f0150000aaaa")
        self.assertEqual(done.returncode, 2, done.stderr[-400:])
        self.assertIn("Pass --run-dir", done.stderr)
        self.assertIn("f015578a82ba", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertNotIn("No such file", done.stderr)

    def test_THE_CONTROL_a_missing_run_folder_is_a_different_refusal(self) -> None:
        done = run("--run-dir", "vault/pipeline-runs/does-not-exist-f015578a82ba")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no such run directory", done.stderr)
        self.assertNotIn("Pass --run-dir", done.stderr,
                         "the two refusals must not be the same words")

    def test_the_tool_no_longer_names_the_deleted_facade_in_code(self) -> None:
        """The branch loaded it by path. A comment may describe it; code may not reach for it."""
        source = TOOL.read_text(encoding="utf-8")
        self.assertNotIn("tropo_release_for_resolution", source)
        self.assertNotIn("resolve_run_dir(", source)


if __name__ == "__main__":
    unittest.main()
