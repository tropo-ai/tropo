#!/usr/bin/env python3
"""The shipped backlog renderer uses only supplied seed data and Studio state."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
TOOL = TOOLS / "tropo-render-backlog-board.py"
sys.path.insert(0, str(TOOLS))
from lib.governed_path import UID_SHAPES  # noqa: E402


class PortableBacklogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="backlog-portable-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "vault").mkdir()

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), "--studio", str(self.root), *args],
            capture_output=True, text=True, timeout=15)

    def seed(self, data):
        path = self.root / "verification.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_seed_is_required_before_any_output_write(self):
        proc = self.run_tool()
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("--seed", proc.stderr)
        self.assertFalse((self.root / "boards").exists())
        self.assertNotIn("agents/metis", proc.stderr)

    def test_supplied_seed_uses_generic_output_without_invented_provenance(self):
        proc = self.run_tool("--seed", str(self.seed({})), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        target = self.root / "boards" / "backlog" / "current.html"
        self.assertEqual(Path(json.loads(proc.stdout)["out"]), target)
        page = target.read_text()
        self.assertIn("No seed provenance supplied.", page)
        for private_claim in ("14 agents", "2026-09-07", "Argus", "Mike", "metis", "vela",
                              "21 NOT-A-FEATURE", "15 NEEDS-A-DECISION", "2 BUILD-READY"):
            self.assertNotIn(private_claim, page)
        self.assertFalse((self.root / "agents").exists())

    def test_authored_provenance_is_retained_and_html_escaped(self):
        seed = self.seed({"generated": "2026-09-01 by Rowan & Ash",
                          "provenance": {"review": "<script>claimed pass</script>"}})
        proc = self.run_tool("--seed", str(seed), "--out", "boards/custom.html")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        page = (self.root / "boards" / "custom.html").read_text()
        self.assertIn("2026-09-01 by Rowan &amp; Ash", page)
        self.assertIn("&lt;script&gt;claimed pass&lt;/script&gt;", page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("No seed provenance supplied.", page)

    def test_unknown_record_is_unresolved_not_reported_closed(self):
        seed = self.seed({"already_built_close_these": ["abcdef01 — supplied finding"]})
        proc = self.run_tool("--seed", str(seed), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["built_closed_since_pass"], 0)
        page = (self.root / "boards" / "backlog" / "current.html").read_text()
        self.assertIn("0 closed, 0 still open, 1 unresolved", page)

    def test_uid_extraction_accepts_authority_shapes_from_other_studios(self):
        spec = importlib.util.spec_from_file_location("portable_backlog_under_test", TOOL)
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        for width in UID_SHAPES:
            uid = "a" * width
            with self.subTest(width=width):
                index = {uid: {"status": "active", "state": "active", "title": "Another Studio"}}
                rows = renderer.rows_from_pool([f"{uid} — supplied finding"], index)
                self.assertEqual(rows[0]["uid"], uid)
                self.assertEqual(rows[0]["live"]["live"], "still open")


if __name__ == "__main__":
    unittest.main(verbosity=2)
