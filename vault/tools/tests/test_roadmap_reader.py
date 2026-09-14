#!/usr/bin/env python3
"""The shared roadmap reader: normalization, selection, predicates, order.

Supplementary to the R1 acceptance criteria, not a substitute for them. AC2-AC5
are proven through the production CLI, renderer and status paths, and the
contract is explicit that "fixtures must exercise the public paths, not mirror
helpers". This suite covers `lib/roadmap.py` directly because it is the module
the contract forbids consumers from duplicating -- if its rules are wrong, all
three consumers are wrong in the same way and their own tests would agree with
each other.

The interesting cases here are the quiet ones: an unreadable roadmap that must
not read as empty, a themed empty release that must not be pruned, and rows
whose source order must survive being grouped for display.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import roadmap as R  # noqa: E402


ROADMAP = """---
uid: 'aaaa11112222'
type: roadmap
title: "Fixture roadmap"
owner: talos
status: active
state: active
releases:
{releases}
rows:
{rows}
---

## The road

A fixture.
"""


def _write_studio(tmp: Path, releases: str, rows: str, *, name="aaaa11112222.md") -> Path:
    files = tmp / "vault" / "files"
    files.mkdir(parents=True, exist_ok=True)
    (tmp / ".tropo").mkdir(exist_ok=True)
    path = files / name
    path.write_text(ROADMAP.format(releases=releases, rows=rows), encoding="utf-8")
    return path


class Normalization(unittest.TestCase):
    def test_the_capsule_rule_exactly(self) -> None:
        cases = {
            "1.97.0": ("1.97.0", True),
            "1.97": ("1.97.0", True),          # pad two components
            "1": ("1.0.0", True),              # pad one
            "v1.97.0": ("1.97.0", True),       # strip one v
            "V1.97": ("1.97.0", True),
            "  1.97  ": ("1.97.0", True),      # outer trim
            "later": ("later", False),
            "LATER": ("later", False),
            " Later ": ("later", False),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(R.normalize_release(raw), expected)

    def test_only_one_leading_v_is_stripped(self) -> None:
        """'vv1.2' is not a version -- it is a bucket someone spelled that way.

        Stripping greedily would be this module inventing intent.
        """
        self.assertEqual(R.normalize_release("vv1.2"), ("vv1.2", False))

    def test_unknown_spelling_is_preserved_not_corrected(self) -> None:
        for raw in ("someday", "2026.1.2.3", "next-ish"):
            with self.subTest(raw=raw):
                normalized, numeric = R.normalize_release(raw)
                self.assertEqual(normalized, raw)
                self.assertFalse(numeric)

    def test_sizes_fold_and_unknown_survives_flagged(self) -> None:
        self.assertEqual(R.normalize_size("small"), ("S", True))
        self.assertEqual(R.normalize_size("Medium"), ("M", True))
        self.assertEqual(R.normalize_size("large"), ("L", True))
        self.assertEqual(R.normalize_size("XL"), ("XL", False))  # preserved
        self.assertEqual(R.normalize_size(None), (None, True))


class HorizonOrder(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_numeric_ascending_unknown_in_declaration_order_later_last(self) -> None:
        releases = (
            '  - version: "later"\n'
            '  - version: "someday"\n'
            '  - version: "1.98.0"\n'
            '  - version: "another"\n'
            '  - version: "1.97.0"\n'
        )
        path = _write_studio(self.root, releases, '  - record: aaaa0001\n    release: "1.97.0"\n')
        rm = R.load_roadmap(path)
        order = [r.normalized for r in R.sorted_horizon(rm.releases)]
        self.assertEqual(order, ["1.97.0", "1.98.0", "someday", "another", "later"])

    def test_source_order_of_rows_is_never_resorted(self) -> None:
        rows = "".join(
            f'  - record: aaaa000{i}\n    release: "1.97.0"\n' for i in (3, 1, 2)
        )
        path = _write_studio(self.root, '  - version: "1.97.0"\n', rows)
        rm = R.load_roadmap(path)
        self.assertEqual([r.record for r in rm.rows_for("1.97.0")],
                         ["aaaa0003", "aaaa0001", "aaaa0002"])


class EmptyHorizonsTellTheTruth(unittest.TestCase):
    """Capsule rule 5: only an UNTHEMED auto_added entry may be pruned."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_prunability(self) -> None:
        releases = (
            '  - version: "1.97.0"\n'
            '  - version: "1.98.0"\n    auto_added: true\n'
            '  - version: "1.99.0"\n    auto_added: true\n    theme: "has a theme"\n'
        )
        path = _write_studio(self.root, releases, '  - record: aaaa0001\n    release: "1.97.0"\n')
        by = {r.normalized: r for r in R.load_roadmap(path).releases}
        self.assertFalse(by["1.97.0"].prunable_when_empty, "declared entry must survive")
        self.assertTrue(by["1.98.0"].prunable_when_empty, "unthemed auto_added is prunable")
        self.assertFalse(by["1.99.0"].prunable_when_empty, "a theme is intent; keep it")


class SelectionAndFailureModes(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_zero_roadmaps_is_normal_and_quiet(self) -> None:
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / ".tropo").mkdir()
        sel = R.select_active_roadmap(self.root)
        self.assertFalse(sel.has_roadmap)
        self.assertEqual(sel.warnings, [], "no roadmap must not warn")
        self.assertEqual(sel.unreadable, [])

    def test_an_unreadable_roadmap_is_never_treated_as_empty(self) -> None:
        """Capsule rule 1. An empty map and a broken map are different facts.

        The failure this guards is the quiet one: a parse error swallowed into
        an empty roadmap renders a truthful-looking board with no rows.
        """
        files = self.root / "vault" / "files"
        files.mkdir(parents=True)
        (self.root / ".tropo").mkdir()
        (files / "bbbb11112222.md").write_text(
            "---\ntype: roadmap\nstate: active\nreleases: [oh: no\n---\n", encoding="utf-8"
        )
        sel = R.select_active_roadmap(self.root)
        self.assertFalse(sel.has_roadmap)
        self.assertTrue(sel.unreadable, "the parse failure must be reported")
        self.assertTrue(any("NOT" in w and "empty" in w for w in sel.warnings))

    def test_multiple_active_warns_and_picks_newest_source_mtime(self) -> None:
        older = _write_studio(self.root, '  - version: "1.0.0"\n',
                              '  - record: aaaa0001\n    release: "1.0.0"\n',
                              name="aaaa11112222.md")
        newer = _write_studio(self.root, '  - version: "2.0.0"\n',
                              '  - record: aaaa0002\n    release: "2.0.0"\n',
                              name="cccc11112222.md")
        os.utime(older, (time.time() - 500, time.time() - 500))
        os.utime(newer, (time.time(), time.time()))

        sel = R.select_active_roadmap(self.root)
        self.assertEqual(sel.roadmap.path, newer)
        self.assertEqual(sel.others, [older])
        self.assertTrue(any("state: archived" in w for w in sel.warnings),
                        "the losers must be named with the archive cure")

    def test_archived_roadmaps_are_not_selected(self) -> None:
        path = _write_studio(self.root, '  - version: "1.0.0"\n', '  - record: aaaa0001\n    release: "1.0.0"\n')
        path.write_text(path.read_text().replace("state: active", "state: archived"), encoding="utf-8")
        self.assertFalse(R.select_active_roadmap(self.root).has_roadmap)


class AdvisoryWarnings(unittest.TestCase):
    """The four placement checks WARN and never raise (capsule rule 9)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_row_outside_horizon_warns_and_still_loads(self) -> None:
        path = _write_studio(self.root, '  - version: "1.97.0"\n',
                             '  - record: aaaa0001\n    release: "3.0.0"\n')
        rm = R.load_roadmap(path)
        self.assertEqual(len(rm.rows), 1, "the row must still load")
        self.assertTrue(any("not on the declared horizon" in w for w in rm.warnings))

    def test_invalid_release_number_warns_and_preserves_text(self) -> None:
        path = _write_studio(self.root, '  - version: "banana"\n',
                             '  - record: aaaa0001\n    release: "banana"\n')
        rm = R.load_roadmap(path)
        self.assertEqual(rm.releases[0].normalized, "banana")
        self.assertTrue(any("does not normalize" in w for w in rm.warnings))

    def test_unknown_tier_and_size_warn_without_dropping_the_row(self) -> None:
        path = _write_studio(
            self.root, '  - version: "1.97.0"\n',
            '  - record: aaaa0001\n    release: "1.97.0"\n    tier: urgent\n    size: XL\n')
        rm = R.load_roadmap(path)
        self.assertEqual(len(rm.rows), 1)
        self.assertTrue(any("unknown tier" in w for w in rm.warnings))
        self.assertTrue(any("unknown size" in w for w in rm.warnings))


class Predicates(unittest.TestCase):
    def test_is_closed(self) -> None:
        self.assertTrue(R.is_closed({"status": "closed"}))
        self.assertTrue(R.is_closed({"status": "Done"}))
        self.assertTrue(R.is_closed({"status": "cancelled"}))
        self.assertTrue(R.is_closed({"state": "archived", "status": "active"}))
        self.assertFalse(R.is_closed({"status": "active"}))
        self.assertFalse(R.is_closed({}))

    def test_roadmap_types_matches_the_capsule(self) -> None:
        self.assertEqual(
            set(R.ROADMAP_TYPES),
            {"task", "design-brief", "dev-spec", "design-spec", "test-spec"},
        )


class AgainstTheLiveStudio(unittest.TestCase):
    """Read the Studio's own roadmap if it has one. Skips cleanly in a box."""

    def test_live_roadmap_reads_and_totals_agree(self) -> None:
        studio = TOOLS.parents[1]
        sel = R.select_active_roadmap(studio)
        if not sel.has_roadmap:
            self.skipTest("no active roadmap in this Studio (a valid state)")
        rm = sel.roadmap
        grouped = sum(len(rm.rows_for(r.normalized)) for r in rm.releases)
        self.assertEqual(
            grouped, len(rm.rows),
            "every row must land in exactly one declared release bucket",
        )
        self.assertEqual(R.sorted_horizon(rm.releases)[-1].normalized, R.LATER)


if __name__ == "__main__":
    unittest.main()
