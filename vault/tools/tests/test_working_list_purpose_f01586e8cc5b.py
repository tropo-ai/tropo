"""A working list is healthy the moment `new` creates it (f01586e8cc5b, first-use walk 012).

Found by a stranger, not by a suite: the canonical boot's Step 3.0a ran
`tropo-list.py new --title "darin — working to-do" --as darin --kind working`,
which reported DONE, and the customer validator the README prescribes then
failed the Studio on that list:

    [FAIL] 382240403615 (list): INCOMPLETE — required placeholder survived:
    "what this list is for, and who reads it"

The judge here is the validator's OWN reader (`template_leg`), the functions
`tropo-check-one.py` calls for this finding, never a copy of the template's words.

THE PAIR, because a fill that ran for every list would pass the first test and
hide an author's unwritten purpose: a working list must leave no REQUIRED
placeholder, and an ordinary list must still carry its one. The mutation that
matters, removing the fill, was run against the unpatched candidate
(3b5e1544b): the first test goes red and the control stays green.

argus-a197, 2026-09-27.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent)]

from lib import template_leg  # noqa: E402
from test_list_first_build import ListStudio  # noqa: E402


class WorkingListIsHealthyAtBirth(unittest.TestCase):
    AGENT = "fixture-agent-not-a-real-slug"

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root

    def new(self, *extra):
        proc = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), "new",
             "--title", "fixture — working to-do", "--as", self.AGENT, *extra],
            cwd=self.root, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        uid = proc.stdout.splitlines()[0].split()[2]
        hits = sorted((self.root / "vault" / "files").glob(f"*{uid}*.md"))
        self.assertTrue(hits, f"no wrapper minted for {uid}")
        return hits[0].read_text(encoding="utf-8"), proc

    def test_a_working_list_leaves_no_required_placeholder(self):
        text, proc = self.new("--kind", "working")
        self.assertEqual(
            template_leg.find_required_placeholders(text, "list"), [],
            "the boot's own `new --kind working` left a REQUIRED placeholder, so "
            "the customer validator fails the first agent's first list")
        self.assertNotIn("[WARN]", proc.stderr, "the fill reported it could not run")

    def test_the_purpose_names_the_owner_under_the_required_heading(self):
        """The validator also requires the `## Purpose` heading to survive, and the
        filled text must be about THIS agent, not a generic sentence."""
        text, _ = self.new("--kind", "working")
        leg = template_leg.load_verifier_template(self.root, "list")
        found = template_leg.find_sections(text)
        for title in leg.required_sections():
            self.assertIn(title, found, f"required section {title!r} was lost")
        purpose = text.split("## Purpose", 1)[1].split("\n## ", 1)[0]
        self.assertIn(self.AGENT, purpose)

    def test_control_an_ordinary_list_keeps_its_placeholder(self):
        """Over-cure control: only the author knows an ordinary list's purpose, so
        the placeholder stays and the validator is right to ask for it."""
        text, _ = self.new()
        self.assertNotEqual(
            template_leg.find_required_placeholders(text, "list"), [],
            "an ordinary list lost its REQUIRED placeholder: the fill is running "
            "for lists whose purpose the tool cannot know")

    def load_tool(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_list_under_test", self.root / "vault/tools/tropo-list.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_fill_writes_nothing_unless_it_finds_exactly_one_placeholder(self):
        """Absent or ambiguous: return False and leave every byte as it was. (The
        template's own bytes are hash-pinned by its capsule, so these shapes are
        built directly rather than by editing the template.)"""
        module = self.load_tool()
        placeholder = "<!-- REQUIRED: what this list is for, and who reads it -->"
        for label, body in (
            ("absent", "## Purpose\n\nWritten by hand.\n\n## How this list is used\n"),
            ("ambiguous", f"## Purpose\n\n{placeholder}\n{placeholder}\n"),
            ("outside Purpose", f"## Purpose\n\nWritten.\n\n## Other\n\n{placeholder}\n"),
        ):
            path = self.root / f"shape-{label.replace(' ', '-')}.md"
            path.write_text(body, encoding="utf-8")
            self.assertFalse(module._fill_working_purpose(path, self.AGENT), label)
            self.assertEqual(path.read_text(encoding="utf-8"), body, label)

    def test_when_the_fill_cannot_run_the_list_is_created_and_the_tool_warns(self):
        """The skip path must emit: warn-safe, never a refusal and never silence."""
        import argparse
        import contextlib
        import io
        module = self.load_tool()
        module._fill_working_purpose = lambda path, agent: False
        args = argparse.Namespace(title="fixture — working to-do", as_agent=self.AGENT,
                                  author=None, kind="working", activation_uid=None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.action_new(args), 0)
        self.assertIn("[WARN]", err.getvalue())
        self.assertIn("Purpose", err.getvalue())


if __name__ == "__main__":
    unittest.main()
