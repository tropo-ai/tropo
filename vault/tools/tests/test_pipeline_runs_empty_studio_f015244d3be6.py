"""f015244d3be6 (v1.106 item 5): a Studio that has never run a pipeline is not a broken Studio.

The startup status printed "freshness UNAVAILABLE (JSONDecodeError) — NOT an all-clear" at every boot of such a Studio,
because the census exited 2 for a folder that does not exist yet (maz-crew: 44 of 44 logged calls).

    python3 -B -m pytest vault/tools/tests/test_pipeline_runs_empty_studio_f015244d3be6.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
CENSUS = TOOLS / "tropo-pipeline-run-freshness.py"


def _status():
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("studio_status_pipeline_runs", TOOLS / "tropo-studio-status.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Studio(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pipeline-runs-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "studio"
        (self.root / "vault" / "tools").mkdir(parents=True)
        shutil.copy2(CENSUS, self.root / "vault" / "tools" / CENSUS.name)
        shutil.copytree(TOOLS / "lib", self.root / "vault" / "tools" / "lib", ignore=shutil.ignore_patterns("__pycache__"))

    def census(self, *args: str, root: Path = None, cwd: Path = None):
        return subprocess.run([sys.executable, "-B", str(CENSUS), "--studio-root", str(root or self.root), *args],
                              cwd=str(cwd or self.root), capture_output=True, text=True, timeout=120)

    def run_journal(self, name: str, *events: dict) -> None:
        folder = self.root / "vault" / "pipeline-runs" / name
        folder.mkdir(parents=True)
        (folder / "run.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


class AStudioWithNoRunsIsNotAnError(_Studio):

    def test_no_folder_and_an_empty_folder_both_answer_with_nothing(self):
        for label in ("absent", "empty"):
            with self.subTest(label):
                if label == "empty":
                    (self.root / "vault" / "pipeline-runs").mkdir()
                done = self.census("--json")
                self.assertEqual((0, []), (done.returncode, json.loads(done.stdout or "null")), done.stderr)
                plain = self.census()
                self.assertEqual(0, plain.returncode, plain.stderr)
                self.assertIn("no pipeline runs", plain.stdout)

    def test_a_folder_that_is_not_a_studio_is_still_an_error(self):
        done = self.census("--json", root=self.root.parent)
        self.assertEqual(2, done.returncode)
        self.assertIn("not a Studio", done.stderr)


class TheStartupStatusSaysWhatIsTrue(_Studio):

    def lines(self, cwd: Path = None) -> list:
        status = _status()
        before = os.getcwd()
        os.chdir(cwd or self.root)
        try:
            with mock.patch.object(status, "ROOT", str(self.root)):
                return status.pipeline_run_freshness_lines()
        finally:
            os.chdir(before)

    def test_no_runs_reads_as_none_not_unavailable(self):
        self.assertEqual(["  pipeline runs: none in this Studio"], self.lines())

    def test_it_reads_this_studio_from_any_folder(self):
        self.run_journal("one", {"event": "run_created", "ts": "2000-01-01T00:00:00Z"})
        said = self.lines(cwd=self.root.parent)
        self.assertEqual(1, len(said), said)
        self.assertIn("1 open-QUIET 30d+", said[0])

    def test_a_census_that_fails_says_why(self):
        (self.root / "vault" / "tools" / CENSUS.name).write_text(
            "import sys\nprint('the disk is on fire', file=sys.stderr)\nraise SystemExit(2)\n", encoding="utf-8")
        said = self.lines()
        self.assertIn("UNAVAILABLE", said[0])
        self.assertIn("the disk is on fire", said[0])


if __name__ == "__main__":
    unittest.main()
