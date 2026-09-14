#!/usr/bin/env python3
"""A fresh box ships its maintenance loops as never run (f0153bec06cc).

Cal C1 found it in the F1 real run's Day 1 (2026-09-13); metis-g131 verified it in a
built box. Three shipped `type: loop` entries carried the source Studio's `last_run`
(2026-08-27, 2026-08-28, 2026-09-13) and a `last_run_cost` naming our own agents, so a
customer's first boot warned that loops it had never run were 10 and 15 days overdue.

The world case runs the builder's real sanitize step over a box holding COPIES OF THE
REAL shipped loop entries, found by scanning this Studio's `vault/files` for
`type: loop` + `extraction_scope: ship`. It is not a fixture written in the reader's
own shape. The unit cases pin the edges: a cost block in the middle and at the end of
the frontmatter, an already-null loop, and a non-loop file that must be left alone.
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

BUILD_TOOL = TOOLS / "tropo-build-release.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_release_loops_never_run", BUILD_TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_release_loops_never_run"] = mod
    spec.loader.exec_module(mod)
    return mod


def _frontmatter(text: str) -> str:
    end = text.find("\n---", 4)
    return text[4:end] if text.startswith("---\n") and end != -1 else ""


def shipped_loops():
    """This Studio's shipped loop entries, by the fields the builder ships them by."""
    found = []
    for path in sorted((STUDIO / "vault" / "files").glob("*.md")):
        head = _frontmatter(path.read_text(encoding="utf-8"))
        if re.search(r"^type:[ \t]*loop[ \t]*$", head, re.M) and \
                re.search(r"^extraction_scope:[ \t]*ship[ \t]*$", head, re.M):
            found.append(path)
    return found


class TheShippedLoopsReadNeverRun(unittest.TestCase):
    def setUp(self):
        self.mod = _load()
        self.mod.DRY_RUN = False
        self.box = Path(tempfile.mkdtemp(prefix="loops-never-run-")).resolve()
        self.addCleanup(shutil.rmtree, self.box, True)

    def test_the_real_shipped_loops_leave_the_sanitizer_never_run_and_the_source_untouched(self):
        loops = shipped_loops()
        self.assertTrue(loops, "this Studio ships loop entries; a census of none proves nothing")
        dated = [p for p in loops if re.search(r"^last_run:[ \t]*'?\d{4}-\d{2}-\d{2}", _frontmatter(
            p.read_text(encoding="utf-8")), re.M)]
        self.assertTrue(dated, "at least one shipped loop carries a real run date in the source, or this case "
                               "is not exercising the defect")
        before = {p.name: p.read_bytes() for p in loops}
        # the sanitizer regenerates the box's mint registry, which needs real capsules
        shutil.copytree(STUDIO / "vault" / "capsules", self.box / "vault" / "capsules")
        files = self.box / "vault" / "files"
        files.mkdir(parents=True, exist_ok=True)
        for p in loops:
            shutil.copy2(p, files / p.name)
        self.mod.step_10_sanitize_argo_identity(str(self.box))
        for p in loops:
            head = _frontmatter((files / p.name).read_text(encoding="utf-8"))
            self.assertRegex(head, r"(?m)^last_run: null$", f"{p.name} still ships a run date")
            self.assertNotRegex(head, r"(?m)^last_run_cost:", f"{p.name} still ships a recorded run cost")
            self.assertEqual(p.read_bytes(), before[p.name], f"the source {p.name} was changed")

    def write(self, name: str, text: str) -> Path:
        path = self.box / "vault" / "files" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_the_edges_of_the_rewrite(self):
        middle = self.write("aaaa0001.md", "---\nuid: aaaa0001\ntype: loop\ncadence: daily\nlast_run: 2026-08-28\n"
                            "last_run_cost:\n  tokens: null\n  recorded_by: vela-v74\n  recorded_at: '2026-08-28T00:00:00Z'\n"
                            "runner: sa.x\n---\n\n# body\nlast_run: 2026-01-01 in prose stays\n")
        last = self.write("aaaa0002.md", "---\nuid: aaaa0002\ntype: loop\nlast_run: '2026-09-13'\nlast_run_cost:\n"
                          "  tokens: null\n  recorded_by: vela-v77\n---\n\n# body\n")
        already = self.write("aaaa0003.md", "---\nuid: aaaa0003\ntype: loop\nlast_run: null\n---\n\n# body\n")
        not_a_loop = self.write("aaaa0004.md", "---\nuid: aaaa0004\ntype: task\nlast_run: 2026-08-28\n---\n\n# body\n")
        untouched = {p: p.read_bytes() for p in (already, not_a_loop)}

        self.assertEqual(self.mod.reset_shipped_loop_run_state(str(self.box)), 2)
        self.assertEqual(middle.read_text(encoding="utf-8"),
                         "---\nuid: aaaa0001\ntype: loop\ncadence: daily\nlast_run: null\nrunner: sa.x\n---\n\n"
                         "# body\nlast_run: 2026-01-01 in prose stays\n",
                         "only the frontmatter is rewritten; the body is not frontmatter")
        self.assertEqual(last.read_text(encoding="utf-8"),
                         "---\nuid: aaaa0002\ntype: loop\nlast_run: null\n---\n\n# body\n",
                         "a removed last field leaves no blank line above the fence")
        for path, data in untouched.items():
            self.assertEqual(path.read_bytes(), data, f"{path.name} must be left exactly as it was")
        self.assertEqual(self.mod.reset_shipped_loop_run_state(str(self.box)), 0, "idempotent")


if __name__ == "__main__":
    unittest.main()
