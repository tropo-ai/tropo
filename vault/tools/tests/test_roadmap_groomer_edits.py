#!/usr/bin/env python3
"""The groomer's edits are surgical, and its refusals write nothing.

R1 development contract `f015bc9a82a5` §4 and roadmap capsule `f0152eaf5662`
rules 3, 5, 6 and 7. This covers the parts of `tropo-roadmap.py` that decide
what the bytes become. The end-to-end production-entrypoint proof is AC2's
`test_roadmap_grooming`, which needs a minted temp Studio; these are the unit
guarantees that AC2 will then exercise through the real CLI.

The failure this suite is built around is the quiet one. A groomer that
round-trips the whole document through a YAML writer produces a correct-looking
roadmap and silently reformats unrelated keys, drops comments and rewrites the
body. Nothing fails; the diff is just enormous and someone's prose is gone.
So the central assertions are about what did NOT change.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import roadmap as R  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "tropo_roadmap_groomer", TOOLS / "tropo-roadmap.py"
)
groomer = importlib.util.module_from_spec(_spec)
sys.modules["tropo_roadmap_groomer"] = groomer
_spec.loader.exec_module(groomer)


ROADMAP_SOURCE = """---
uid: 'aaaa11112222'
type: roadmap
title: "Fixture roadmap"
owner: talos
# a comment that must survive every edit
status: active
state: active
description: "unrelated key"
releases:
  - version: "1.97.0"
    theme: "First"
  - version: "later"
rows:
  - record: aaaa0001
    release: "1.97.0"
    tier: core
    size: M
    note: "keep me"
tags:
  - after-the-blocks
---

## The road

Body prose that must survive byte-for-byte.

<!-- an HTML comment in the body -->
"""


def _load(text: str, tmp: Path) -> R.Roadmap:
    path = tmp / "aaaa11112222.md"
    path.write_text(text, encoding="utf-8")
    return R.load_roadmap(path)


class SurgicalEditing(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.roadmap = _load(ROADMAP_SOURCE, self.dir)

    def test_a_no_op_splice_preserves_everything_outside_the_blocks(self) -> None:
        out = groomer.splice_roadmap(
            ROADMAP_SOURCE, self.roadmap.releases, self.roadmap.rows)
        for survivor in (
            "# a comment that must survive every edit",
            'description: "unrelated key"',
            "tags:\n  - after-the-blocks",
            "Body prose that must survive byte-for-byte.",
            "<!-- an HTML comment in the body -->",
            'title: "Fixture roadmap"',
        ):
            with self.subTest(survivor=survivor[:40]):
                self.assertIn(survivor, out)

    def test_adding_a_row_changes_only_the_rows_block(self) -> None:
        rows, is_new = groomer.upsert_row(
            list(self.roadmap.rows), "bbbb0002", "1.97.0", tier="extended", size="L")
        self.assertTrue(is_new)
        out = groomer.splice_roadmap(ROADMAP_SOURCE, self.roadmap.releases, rows)

        self.assertIn("record: bbbb0002", out)
        self.assertIn("tier: extended", out)
        # The untouched neighbours are still byte-identical.
        self.assertIn("# a comment that must survive every edit", out)
        self.assertIn("tags:\n  - after-the-blocks", out)
        self.assertIn('note: "keep me"', out)
        # And it re-parses as the roadmap we meant.
        reparsed = _load(out, self.dir)
        self.assertEqual(len(reparsed.rows), 2)
        self.assertEqual(reparsed.rows[1].record, "bbbb0002")
        self.assertEqual(reparsed.rows[1].size, "L")

    def test_re_adding_a_record_updates_in_place_and_never_duplicates(self) -> None:
        """Capsule rule 3. A second row for one record makes the board lie."""
        rows, is_new = groomer.upsert_row(
            list(self.roadmap.rows), "aaaa0001", "later", tier="extended")
        self.assertFalse(is_new)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].normalized_release, "later")
        self.assertEqual(rows[0].tier, "extended")
        self.assertEqual(rows[0].note, "keep me",
                         "an unrelated field must survive a move")

    def test_row_order_is_preserved_across_an_update(self) -> None:
        rows = list(self.roadmap.rows)
        rows, _ = groomer.upsert_row(rows, "bbbb0002", "1.97.0")
        rows, _ = groomer.upsert_row(rows, "cccc0003", "1.97.0")
        rows, _ = groomer.upsert_row(rows, "aaaa0001", "later")  # update the first
        self.assertEqual([r.record for r in rows],
                         ["aaaa0001", "bbbb0002", "cccc0003"])


class Labels(unittest.TestCase):
    RECORD = ('---\nuid: aaaa0001\ntype: task\n'
              'title: "A task"\nstatus: new\n---\n\n# A task\n\nBody.\n')

    def test_a_label_is_added_as_one_line(self) -> None:
        out = groomer.set_label(self.RECORD, "1.97.0")
        self.assertIn('target_release: "1.97.0"', out)
        self.assertIn("# A task", out)
        self.assertIn("Body.", out)
        self.assertEqual(len(out.splitlines()), len(self.RECORD.splitlines()) + 1)

    def test_an_existing_label_is_replaced_not_duplicated(self) -> None:
        once = groomer.set_label(self.RECORD, "1.97.0")
        twice = groomer.set_label(once, "1.98.0")
        self.assertEqual(twice.count("target_release:"), 1)
        self.assertIn('target_release: "1.98.0"', twice)

    def test_clearing_removes_the_line_and_nothing_else(self) -> None:
        labelled = groomer.set_label(self.RECORD, "1.97.0")
        cleared = groomer.set_label(labelled, None)
        self.assertNotIn("target_release:", cleared)
        self.assertEqual(cleared, self.RECORD)

    def test_clearing_an_absent_label_is_a_no_op(self) -> None:
        self.assertEqual(groomer.set_label(self.RECORD, None), self.RECORD)


class EmptyHorizonPruning(unittest.TestCase):
    """Capsule rule 5, at the writer this time."""

    def _releases(self):
        return [
            R.Release("1.97.0", "1.97.0", True, 0, theme="declared"),
            R.Release("1.98.0", "1.98.0", True, 1, theme=None, auto_added=True),
            R.Release("1.99.0", "1.99.0", True, 2, theme="themed", auto_added=True),
        ]

    def test_only_an_unthemed_auto_added_release_is_pruned(self) -> None:
        kept = groomer.prune_empty_auto_release(self._releases(), rows=[])
        self.assertEqual([r.normalized for r in kept], ["1.97.0", "1.99.0"])

    def test_an_occupied_auto_release_survives(self) -> None:
        rows = [R.Row("aaaa0001", "1.98.0", "1.98.0", True)]
        kept = groomer.prune_empty_auto_release(self._releases(), rows)
        self.assertIn("1.98.0", [r.normalized for r in kept])

    def test_ensure_release_appends_as_auto_added(self) -> None:
        releases, added = groomer.ensure_release(self._releases(), "2.0")
        self.assertTrue(added)
        self.assertEqual(releases[-1].normalized, "2.0.0")
        self.assertTrue(releases[-1].auto_added)

    def test_ensure_release_is_idempotent_on_a_normalized_match(self) -> None:
        """'v1.97' and '1.97.0' are the same bucket; never two entries."""
        releases, added = groomer.ensure_release(self._releases(), "v1.97")
        self.assertFalse(added)
        self.assertEqual(len(releases), 3)


class ActorResolution(unittest.TestCase):
    """Contract §3: no record is ever created to make an actor resolve."""

    def setUp(self) -> None:
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)

    def _principal(self, uid, cls, name, **extra):
        lines = [f"uid: {uid}", "type: principal", f"principal_class: {cls}",
                 f"name: {name}", "status: active", "state: active"]
        for key, value in extra.items():
            lines.append(f"{key}: {value}")
        (self.files / f"{uid}.md").write_text(
            "---\n" + "\n".join(lines) + "\n---\n\n# " + name + "\n", encoding="utf-8")

    def test_the_sole_active_human_is_the_default_actor(self) -> None:
        self._principal("11111111", "human", "founder")
        self._principal("22222222", "agent-executive", "talos")
        uid, slug = groomer.resolve_actor(self.root, None)
        self.assertEqual(uid, "11111111")
        self.assertEqual(slug, "founder")

    def test_no_human_explains_and_creates_nothing(self) -> None:
        self._principal("22222222", "agent-executive", "talos")
        before = sorted(p.name for p in self.files.glob("*.md"))
        with self.assertRaises(groomer.JudgmentFailure) as caught:
            groomer.resolve_actor(self.root, None)
        self.assertIn("--as", str(caught.exception))
        self.assertEqual(before, sorted(p.name for p in self.files.glob("*.md")),
                         "resolution must never mint a principal")

    def test_several_humans_asks_rather_than_guessing(self) -> None:
        self._principal("11111111", "human", "one")
        self._principal("33333333", "human", "two")
        with self.assertRaises(groomer.JudgmentFailure):
            groomer.resolve_actor(self.root, None)

    def test_a_superseded_human_is_not_eligible(self) -> None:
        self._principal("11111111", "human", "old", superseded_by="44444444")
        self._principal("44444444", "human", "current")
        uid, _ = groomer.resolve_actor(self.root, None)
        self.assertEqual(uid, "44444444")

    def test_as_resolves_a_slug_alias(self) -> None:
        (self.files / "11111111.md").write_text(
            "---\nuid: 11111111\ntype: principal\nprincipal_class: human\n"
            "name: mike-maziarz\nstatus: active\nstate: active\n"
            "slug_aliases:\n  - maz\n---\n\n# Mike\n", encoding="utf-8")
        self.assertEqual(groomer.resolve_actor(self.root, "maz")[0], "11111111")

    def test_an_unresolvable_actor_is_refused_not_invented(self) -> None:
        self._principal("11111111", "human", "founder")
        before = sorted(p.name for p in self.files.glob("*.md"))
        with self.assertRaises(groomer.JudgmentFailure) as caught:
            groomer.resolve_actor(self.root, "nobody-by-that-name")
        self.assertIn("No record was created", str(caught.exception))
        self.assertEqual(before, sorted(p.name for p in self.files.glob("*.md")))


if __name__ == "__main__":
    unittest.main()
