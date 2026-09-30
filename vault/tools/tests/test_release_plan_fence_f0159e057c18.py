#!/usr/bin/env python3
"""f0159e057c18 — the release-plan lock reads frontmatter by ONE fence rule, at all four sites.

The defect (Metis evt 1097): tropo-lock-release-plan.py split frontmatter with `text.split("---", 2)`,
which cuts at the first three hyphens ANYWHERE. C7 f0151ea6799c quotes `---` inside a YAML scalar on
its line 60, so the record was cut there, before its `acceptance_evidence` at line 260, and
`lock --check` reported that key empty. The same split sat at four sites: read_entry (a READ),
_patch_plan_frontmatter (a WRITE: the surgical plan edit), _assert_run_binding_verifies and the inner
_frontmatter of _assert_entry_projection_verifies.

The cure is one splitter, governed_path.split_frontmatter (the first line exactly `---`, closed by the
next line exactly `---`, the same ceiling behaviour as frontmatter_text, which is now built on it), and
the four sites routed through it. Nothing here edits C7: the witness is a fixture with the same shape.

    python3 -B vault/tools/tests/test_release_plan_fence_f0159e057c18.py -v
Controls (each restores raw.split at one site and must turn its case red by assertion):
    python3 -B vault/tools/tests/mutate_release_plan_fence_f0159e057c18.py --all
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import governed_path as gp  # noqa: E402


def load_lock():
    spec = importlib.util.spec_from_file_location("lock_release_plan_fence", TOOLS / "tropo-lock-release-plan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The witness's shape: a quoted `---` inside a scalar, BEFORE the key the reader must reach, and another
#: `---` in the body. `after_the_rule` and `acceptance_evidence` sit past the first quoted rule.
QUOTED = (
    "---\n"
    "uid: f0159abcdef1\n"
    "type: dev-spec\n"
    'note: "a table rule --- inside a quoted scalar"\n'
    "after_the_rule: reached\n"
    "acceptance_evidence:\n"
    "  - f015bbbbbbbb\n"
    "---\n"
    "\n"
    "# Body\n"
    "text with a --- rule in it\n"
)


class TheSharedSplitter(unittest.TestCase):
    """governed_path.split_frontmatter: the rule, and parity with frontmatter_text."""

    def test_a_quoted_fence_inside_a_scalar_is_not_a_fence(self):
        got = gp.split_frontmatter(QUOTED)
        self.assertIsNotNone(got)
        self.assertIn("after_the_rule: reached", got.body)
        self.assertIn("  - f015bbbbbbbb", got.body)
        self.assertEqual(got.rest, "\n\n# Body\ntext with a --- rule in it\n")

    def test_only_a_line_of_exactly_three_hyphens_opens_or_closes(self):
        self.assertIsNone(gp.split_frontmatter("----\nuid: x\n---\n"))          # four hyphens do not open
        self.assertIsNone(gp.split_frontmatter("---junk\nuid: x\n---\n"))       # a fence with a tail does not open
        self.assertIsNone(gp.split_frontmatter("uid: x\n---\nbody\n"))          # a file that does not begin with one
        got = gp.split_frontmatter("---\nuid: x\n---junk\nmore: y\n---\nbody\n")
        self.assertEqual(got.body, "uid: x\n---junk\nmore: y")                  # `---junk` does not close it

    def test_an_unterminated_block_is_not_frontmatter(self):
        self.assertIsNone(gp.split_frontmatter("---\nuid: x\nstill open\n"))

    def test_a_block_open_at_the_ceiling_raises_never_reads_as_absent(self):
        with mock.patch.object(gp, "FRONTMATTER_CEILING", 64):
            with self.assertRaises(gp.FrontmatterTooLong):
                gp.split_frontmatter("---\n" + "key: value\n" * 40)
            self.assertIsNone(gp.split_frontmatter("---\nuid: x\n"))            # inside the ceiling and never closed: None

    def test_the_rest_is_byte_for_byte_so_a_rewrite_keeps_the_file(self):
        got = gp.split_frontmatter(QUOTED)
        self.assertEqual("---\n" + got.body + "\n---" + got.rest, QUOTED)

    def test_frontmatter_text_is_the_splitters_body_for_every_shape(self):
        shapes = {"quoted": QUOTED, "plain": "---\nuid: x\n---\nbody\n", "empty body": "---\n---\nbody\n",
                  "crlf": "---\r\nuid: x\r\n---\r\nbody\r\n", "unterminated": "---\nuid: x\n",
                  "four hyphens": "----\nuid: x\n---\n", "no fence": "just text\n"}
        with tempfile.TemporaryDirectory(prefix="t-fence-") as tmp:
            for name, text in shapes.items():
                with self.subTest(shape=name):
                    path = Path(tmp) / f"{name.replace(' ', '-')}.md"
                    path.write_bytes(text.encode("utf-8"))
                    split = gp.split_frontmatter(text)
                    self.assertEqual(gp.frontmatter_text(path), split.body if split else None)

    def test_frontmatter_text_still_names_the_path_when_the_block_is_too_long(self):
        with tempfile.TemporaryDirectory(prefix="t-fence-") as tmp, mock.patch.object(gp, "FRONTMATTER_CEILING", 64):
            path = Path(tmp) / "long.md"
            path.write_text("---\n" + "key: value\n" * 40)
            with self.assertRaisesRegex(gp.FrontmatterTooLong, "long.md"):
                gp.frontmatter_text(path)


class TheFourSitesReadOneRule(unittest.TestCase):
    """A quoted `---` reads whole at every site of the lock tool that used to split on the first three hyphens."""

    @classmethod
    def setUpClass(cls):
        cls.lock = load_lock()

    def test_read_entry_reads_a_record_whole_past_a_quoted_fence(self):
        with tempfile.TemporaryDirectory(prefix="t-fence-") as tmp:
            files = Path(tmp)
            (files / "f0159abcdef1.md").write_text(QUOTED, encoding="utf-8")
            entry = self.lock.read_entry("f0159abcdef1", files)
            self.assertIsNotNone(entry, "the record was read as if it had no frontmatter")
            self.assertEqual(entry["frontmatter"].get("after_the_rule"), "reached")
            self.assertEqual(entry["frontmatter"].get("acceptance_evidence"), ["f015bbbbbbbb"])
            self.assertEqual(entry["raw"], QUOTED, "raw is returned untouched")

    def test_read_entry_still_reads_an_unfenced_or_unterminated_file_as_none(self):
        with tempfile.TemporaryDirectory(prefix="t-fence-") as tmp:
            files = Path(tmp)
            (files / "f0159000000a.md").write_text("no frontmatter here\n")
            (files / "f0159000000b.md").write_text("---\nuid: f0159000000b\nnever closed\n")
            self.assertIsNone(self.lock.read_entry("f0159000000a", files))
            self.assertIsNone(self.lock.read_entry("f0159000000b", files))

    PLAN = (
        "---\n"
        "uid: f0159plan001\n"
        "type: release-plan\n"
        'summary: "one --- two"\n'
        "status: design\n"
        "dev_spec_uids:\n"
        "  - f015aaaaaaaa\n"
        "---\n"
        "\n"
        "# Plan\n"
        "a body line with --- in it\n"
    )

    def test_the_surgical_plan_edit_changes_only_the_intended_lines(self):
        """The WRITE site. A plan whose frontmatter quotes `---` used to be cut there and the edit rebuilt
        from the fragment. The diff must be exactly the managed keys, and everything else, the quoted
        scalar, the closing fence and the whole body, byte for byte."""
        fields = {"status": "locked", "locked_by": "argus", "dev_spec_uids": ["f015aaaaaaaa", "f015bbbbbbbb"]}
        result = self.lock._patch_plan_frontmatter(self.PLAN, fields)
        old, new = self.PLAN.split("\n"), result.split("\n")
        removed, added = [l for l in old if l not in new], [l for l in new if l not in old]
        self.assertEqual(removed, ["status: design"])       # the old dev_spec_uids block is re-emitted as one, whole
        self.assertIn("status: locked", added)
        self.assertIn("  - f015bbbbbbbb", added)
        self.assertIn('summary: "one --- two"', new, "the quoted scalar was lost or cut")
        self.assertEqual(gp.split_frontmatter(result).rest, gp.split_frontmatter(self.PLAN).rest)
        self.assertTrue(result.endswith("\n# Plan\na body line with --- in it\n"))
        self.assertEqual(result.count("dev_spec_uids:"), 1, "a second copy of a managed key was left behind")

    def test_the_surgical_plan_edit_refuses_a_plan_with_no_closed_frontmatter(self):
        with self.assertRaises(self.lock.LockRefused):
            self.lock._patch_plan_frontmatter("---\nuid: x\nnever closed\n", {"status": "locked"})

    RENDERED = ("---\nuid: f015aaaaaaaa\n"
                'note: "quoted --- rule"\n'
                "after_the_rule: reached\n"
                "---\nbody\n")

    def test_the_rendered_run_is_read_whole_before_its_binding_is_verified(self):
        seen = {}

        def fake(frontmatter):
            seen.update(frontmatter)
            return []
        with mock.patch.object(self.lock.rcc, "check_run_policy_binding", side_effect=fake):
            try:
                self.lock._assert_run_binding_verifies("f015aaaaaaaa", self.RENDERED)
            except self.lock.LockRefused as exc:   # a cut fragment does not parse: a refusal, said by assertion
                self.fail(f"the rendered run was cut at a quoted fence and refused: {exc}")
        self.assertEqual(seen.get("after_the_rule"), "reached", "the rendered run was cut at a quoted fence")

    def test_the_rendered_entry_and_run_are_read_whole_before_their_projection_is_compared(self):
        seen = {}

        def fake(entry_fm, run_fm):
            seen["entry"], seen["run"] = dict(entry_fm), dict(run_fm)
            return []
        with mock.patch.object(self.lock.rcc, "check_release_entry_policy_binding", side_effect=fake):
            try:
                self.lock._assert_entry_projection_verifies("f015eeeeeeee", self.RENDERED, "f015aaaaaaaa", self.RENDERED)
            except self.lock.LockRefused as exc:
                self.fail(f"the rendered entry or run was cut at a quoted fence and refused: {exc}")
        self.assertEqual(seen["entry"].get("after_the_rule"), "reached")
        self.assertEqual(seen["run"].get("after_the_rule"), "reached")

    def test_no_site_still_splits_on_the_first_three_hyphens(self):
        """The census this fix started from: the tool holds no raw `split("---", ...)` call."""
        import re
        text = (TOOLS / "tropo-lock-release-plan.py").read_text(encoding="utf-8")
        code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        self.assertEqual(re.findall(r'\.split\(\s*["\']---["\']', code), [])


if __name__ == "__main__":
    unittest.main()
