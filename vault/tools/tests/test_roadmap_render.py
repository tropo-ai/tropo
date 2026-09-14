#!/usr/bin/env python3
"""AC4: the board tells the truth about the roadmap and the live records.

  python3 -m unittest vault.tools.tests.test_roadmap_render -v

R1 development contract `f015bc9a82a5` §5. The board is the current planning
record of truth, so the tests that matter are the ones about honesty rather
than appearance: an empty declared release is SHOWN, cancelled work is not
reported as done, nothing is silently capped, and a section the renderer does
not recognise is surfaced rather than dropped.

Two structural claims get their own tests because both fail silently:

* **Source beats a stale index.** The board is rendered from source, so a
  machine whose gitignored index lags cannot make work disappear from it.
* **It renders with no index at all**, which is the state of a fresh box.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for candidate in (str(TOOLS), str(TESTS)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from test_identity_layer_v194 import _load  # noqa: E402
from test_roadmap_grooming import GroomingCase  # noqa: E402

renderer = _load("roadmap_render_tool", TOOLS / "tropo-render-roadmap.py")


class RenderCase(GroomingCase):
    def board(self) -> str:
        out = self.root / "boards" / "roadmap.html"
        renderer.render(self.root, out)
        return out.read_text(encoding="utf-8")


class TheBoardTellsTheTruth(RenderCase):
    def test_a_declared_empty_release_is_shown_not_hidden(self) -> None:
        self.run_cli("add", "Anchor", "--release", "1.0")
        self.run_cli("horizon", "--add", "2.0", "--theme", "Next")
        page = self.board()
        self.assertIn("2.0.0", page, "an empty declared release vanished")
        self.assertIn("Next", page)
        self.assertIn("declared, nothing placed yet", page)

    def test_rows_render_in_source_order(self) -> None:
        for title in ("Alpha row", "Bravo row", "Charlie row"):
            self.run_cli("add", title, "--release", "1.0")
        page = self.board()
        positions = [page.index(t) for t in ("Alpha row", "Bravo row", "Charlie row")]
        self.assertEqual(positions, sorted(positions),
                         "the board re-sorted rows; order belongs to the source")

    def test_cancelled_is_not_reported_as_done(self) -> None:
        """Capsule rule 7: cancelled work is not built work."""
        self.plant("beefdddd0001", type="task", title='"Abandoned"',
                   status="cancelled", state="active")
        self.run_cli("add", "Anchor", "--release", "1.0")
        self.run_cli("add", "beefdddd0001", "--release", "1.0")
        page = self.board()
        self.assertIn("cancelled — not built", page)

    def test_a_missing_record_is_named_not_skipped(self) -> None:
        self.run_cli("add", "Anchor", "--release", "1.0")
        record = self.roadmap().rows[0].record
        (self.files / f"{record}.md").unlink()
        for stray in self.files.glob(f"*-{record}.md"):
            stray.unlink()
        page = self.board()
        self.assertIn("does not resolve", page)
        self.assertIn(record, page)

    def test_ungroomed_work_is_listed_without_a_silent_cap(self) -> None:
        for i in range(12):
            self.plant(f"beefeeee{i:04d}", type="task",
                       title=f'"Ungroomed {i}"', status="new", state="active")
        self.run_cli("add", "Anchor", "--release", "1.0")
        page = self.board()
        for i in range(12):
            self.assertIn(f"Ungroomed {i}", page, f"item {i} was capped away")
        self.assertIn("nothing is capped", page)

    def test_a_label_with_no_row_gets_a_corrective_command(self) -> None:
        self.plant("beefffff0001", type="task", title='"Labelled orphan"',
                   status="new", state="active", target_release='"1.0.0"')
        self.run_cli("add", "Anchor", "--release", "1.0")
        page = self.board()
        self.assertIn("beefffff0001", page)
        self.assertIn("tropo-roadmap.py add beefffff0001", page)


class Escaping(RenderCase):
    def test_a_title_carrying_markup_is_escaped(self) -> None:
        self.plant("beef99990001", type="task",
                   title='"<script>alert(1)</script> & co"',
                   status="new", state="active")
        self.run_cli("add", "Anchor", "--release", "1.0")
        self.run_cli("add", "beef99990001", "--release", "1.0")
        page = self.board()
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("&amp;", page)


class SourceIsAuthoritative(RenderCase):
    def test_a_stale_index_cannot_hide_or_misreport_work(self) -> None:
        """The defect family this whole lane exists to end."""
        self.run_cli("add", "Original title", "--release", "1.0")
        record = self.roadmap().rows[0].record
        path = renderer.R.resolve_record(record, self.root)

        # Change SOURCE without refreshing the derived index.
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "Original title", "Corrected in source"), encoding="utf-8")
        index = self.root / "vault" / "00-index.jsonl"
        self.assertIn("Original title", index.read_text(encoding="utf-8"),
                      "fixture precondition: the index should still be stale")

        page = self.board()
        self.assertIn("Corrected in source", page)
        self.assertNotIn("Original title", page,
                         "the board reported a stale index over live source")

    def test_the_board_renders_with_no_index_at_all(self) -> None:
        """A fresh box has no index; the board must still be honest."""
        self.run_cli("add", "Boxed work", "--release", "1.0")
        for derived in (self.root / "vault").glob("00-*"):
            derived.unlink()
        page = self.board()
        self.assertIn("Boxed work", page)
        self.assertIn("1.0.0", page)


class DefinitionDrivesPresentation(RenderCase):
    """Titles, order and null_result are the definition's; roles are the tuple's."""

    def _definition(self, sections):
        return {"name": "release-board", "title": "Custom board",
                "sections": sections}

    def test_role_survives_a_renamed_title(self) -> None:
        section = dict(renderer.DEFAULT_DEFINITION["sections"][0])
        section["title"] = "Where we are going"
        self.assertEqual(renderer.role_of(section), renderer.ROLE_HORIZON)

    def test_role_is_the_tuple_not_the_title(self) -> None:
        section = dict(renderer.DEFAULT_DEFINITION["sections"][0])
        section["columns"] = ["rows"]          # same query+render, other column
        self.assertEqual(renderer.role_of(section), renderer.ROLE_PLACED)

    def test_an_unknown_tuple_warns_visibly_and_is_not_hidden(self) -> None:
        page_section = {"title": "Mystery", "query": "something else entirely",
                        "render": "table", "columns": ["nope"]}
        self.assertEqual(renderer.role_of(page_section), renderer.ROLE_UNKNOWN)
        body = renderer.render_unknown(page_section, self.root)
        self.assertIn("Unrecognised section", body)
        self.assertIn("something else entirely", body)

    def test_null_result_text_comes_from_the_definition(self) -> None:
        section = dict(renderer.DEFAULT_DEFINITION["sections"][0])
        section["null_result"] = "— nothing here, said my way —"
        body = renderer.render_horizon(None, section, self.root)
        self.assertIn("nothing here, said my way", body)


class Determinism(RenderCase):
    def test_two_renders_agree_once_only_the_clock_is_excluded(self) -> None:
        self.run_cli("add", "Stable", "--release", "1.0")
        first = self.board()
        second = self.board()
        self.assertEqual(renderer.strip_render_clock(first),
                         renderer.strip_render_clock(second))

    def test_the_stripper_removes_the_clock_and_nothing_more(self) -> None:
        """A stripper that removed too much would hide real nondeterminism."""
        self.run_cli("add", "Stable", "--release", "1.0")
        page = self.board()
        stripped = renderer.strip_render_clock(page)
        self.assertNotIn(renderer.FOOTER_MARKER, stripped)
        self.assertIn("Stable", stripped)
        self.assertIn("1.0.0", stripped)
        self.assertEqual(len(page.splitlines()) - 1, len(stripped.splitlines()),
                         "exactly one line -- the footer -- should be removed")

    def test_the_board_carries_no_machine_local_fingerprint(self) -> None:
        self.run_cli("add", "Stable", "--release", "1.0")
        page = self.board()
        for forbidden in ("source_hash", "git", "commit", str(Path.home())):
            self.assertNotIn(forbidden, page.casefold())


if __name__ == "__main__":
    unittest.main()
