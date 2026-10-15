#!/usr/bin/env python3
"""AC2 and AC3: one gesture, one transaction, and protected bytes stay put.

R1 development contract `f015bc9a82a5`.

  AC2  python3 -m unittest vault.tools.tests.test_roadmap_grooming -v
  AC3  python3 -m unittest vault.tools.tests.test_roadmap_grooming.ProtectedRecords -v

Every test drives the PRODUCTION entrypoint -- `tropo-roadmap.py`'s own
`main()` -- inside an isolated Studio with a real capsule/template/registry
toolchain and a real index. The contract is explicit that fixtures must
exercise the public paths, not mirror helpers, and that production release
journals are never fixtures.

The isolated Studio is built on the existing `_FlagFixture`, which already
exists precisely so a REAL unmocked canonical mint can run against a temp
tree. Rebuilding that from scratch would have been a second copy of a
capability the Studio already has.
"""
from __future__ import annotations

import hashlib
import io
import contextlib
import shutil
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for candidate in (str(TOOLS), str(TESTS)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from test_identity_layer_v194 import ROOT, _FlagFixture, _load, template_leg  # noqa: E402

from lib import roadmap as R  # noqa: E402

groomer = _load("roadmap_grooming_cli", TOOLS / "tropo-roadmap.py")

HUMAN = "beefaaaa0001"


class RoadmapStudio(_FlagFixture):
    """A Studio that can mint a roadmap and knows who its founder is."""

    def __init__(self) -> None:
        super().__init__()
        for relative in (
            "vault/capsules/tropo-roadmap.capsule.md",
            "vault/capsules/templates/roadmap.template.md",
            "vault/capsules/tropo-capsule-definition.capsule.md",
            # The capsule-definition capsule binds a companion template since f015219a69e7 (it stamps the draft
            # scaffold of a Studio's own type); a Studio that holds the capsule holds its template, or the
            # registry refuses to build.
            "vault/capsules/templates/capsule-definition.template.md",
        ):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, target)
        (self.root / template_leg.MINT_REGISTRY_REL).write_bytes(
            template_leg.build_mint_registry_bytes(self.root))
        (self.root / "vault" / "files" / f"{HUMAN}.md").write_text(
            f"---\nuid: {HUMAN}\ntype: principal\nprincipal_class: human\n"
            f"name: founder\nstatus: active\nstate: active\n---\n\n# Founder\n",
            encoding="utf-8")


class GroomingCase(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = RoadmapStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.files = self.root / "vault" / "files"

    def run_cli(self, *argv) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = groomer.main(["--studio-root", str(self.root), *argv,
                                 "--no-render"])
        return code, out.getvalue()

    def roadmap(self) -> R.Roadmap:
        selection = R.select_active_roadmap(self.root)
        self.assertTrue(selection.has_roadmap, "expected a roadmap by now")
        return selection.roadmap

    def snapshot(self) -> dict:
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.files.glob("*.md"))}

    def plant(self, uid: str, **fields) -> Path:
        lines = [f"uid: {uid}"] + [f"{k}: {v}" for k, v in fields.items()]
        path = self.files / f"{uid}.md"
        path.write_text("---\n" + "\n".join(lines) + "\n---\n\n# " + uid +
                        "\n\nBody prose.\n", encoding="utf-8")
        return path


class OneGestureOneTransaction(GroomingCase):
    """AC2."""

    def test_the_first_add_creates_a_task_and_a_roadmap_together(self) -> None:
        """Two simultaneous titled births -- the case the bijection unblocked.

        Before this, the opening gesture was circular: add refused because no
        roadmap existed, and the only way to make one was add.
        """
        code, output = self.run_cli("add", "Ship the thing", "--release", "1.0")
        self.assertEqual(code, 0, output)

        roadmap = self.roadmap()
        self.assertEqual(len(roadmap.rows), 1, output)
        self.assertEqual(roadmap.horizon_versions(), {"1.0.0"})

        record = roadmap.rows[0].record
        path = R.resolve_record(record, self.root)
        self.assertIsNotNone(path, "the placed record must resolve to live source")
        text = path.read_text(encoding="utf-8")
        self.assertIn("type: task", text)
        self.assertIn('target_release: "1.0.0"', text)

    def test_both_births_are_indexed_not_just_written(self) -> None:
        code, output = self.run_cli("add", "Indexed too", "--release", "1.0")
        self.assertEqual(code, 0, output)
        index = (self.root / "vault" / "00-index.jsonl").read_text(encoding="utf-8")
        roadmap = self.roadmap()
        self.assertIn(roadmap.uid, index, "the roadmap is not in the index")
        self.assertIn(roadmap.rows[0].record, index, "the task is not in the index")

    def test_re_adding_the_same_record_updates_in_place(self) -> None:
        self.run_cli("add", "Only once", "--release", "1.0")
        record = self.roadmap().rows[0].record
        code, output = self.run_cli("add", record, "--release", "2.0",
                                    "--tier", "extended")
        self.assertEqual(code, 0, output)
        roadmap = self.roadmap()
        self.assertEqual(len(roadmap.rows), 1, "a second row would make the board lie")
        self.assertEqual(roadmap.rows[0].normalized_release, "2.0.0")
        self.assertEqual(roadmap.rows[0].tier, "extended")

    def test_move_preserves_row_order_and_other_records(self) -> None:
        for title in ("First", "Second", "Third"):
            self.run_cli("add", title, "--release", "1.0")
        roadmap = self.roadmap()
        order = [r.record for r in roadmap.rows]
        self.assertEqual(len(order), 3)

        before = self.snapshot()
        code, output = self.run_cli("move", order[0], "--to", "2.0")
        self.assertEqual(code, 0, output)

        after_rows = self.roadmap().rows
        self.assertEqual([r.record for r in after_rows], order,
                         "move must preserve the row's position")
        self.assertEqual(after_rows[0].normalized_release, "2.0.0")

        after = self.snapshot()
        for uid in (order[1], order[2]):
            name = next(n for n in before if uid in n)
            self.assertEqual(before[name], after[name],
                             f"{uid} changed during an unrelated move")

    def test_a_judgment_failure_exits_zero_and_writes_nothing(self) -> None:
        self.run_cli("add", "Something", "--release", "1.0")
        before = self.snapshot()
        code, output = self.run_cli("move", "no-such-record-anywhere", "--to", "2.0")
        self.assertEqual(code, 0, "a judgment failure is not an error exit")
        self.assertEqual(before, self.snapshot(), output)

    def test_remove_reports_what_went_and_prints_the_undo(self) -> None:
        self.run_cli("add", "Removable", "--release", "1.0")
        record = self.roadmap().rows[0].record
        code, output = self.run_cli("remove", record)
        self.assertEqual(code, 0, output)
        self.assertEqual(len(self.roadmap().rows), 0)
        self.assertIn("Undo:", output)
        self.assertIn(record, output)
        path = R.resolve_record(record, self.root)
        self.assertNotIn("target_release:", path.read_text(encoding="utf-8"),
                         "an editable label should be cleared on removal")

    def test_no_receipt_event_or_placement_history_is_written(self) -> None:
        """Capsule rule 2: placement requires no ceremony at all."""
        self.run_cli("add", "No ceremony", "--release", "1.0")
        roadmap_text = self.roadmap().path.read_text(encoding="utf-8")
        for forbidden in ("placed_by", "placed_at", "approval", "receipt"):
            self.assertNotIn(forbidden, roadmap_text)
        streams = self.root / "vault" / "events" / "streams"
        if streams.is_dir():
            self.assertEqual(list(streams.glob("*.jsonl")), [],
                             "grooming must emit no bus event")


class ProtectedRecords(GroomingCase):
    """AC3: protected bytes survive; the row still moves."""

    def _protected_dev_spec(self, uid: str = "beefbbbb0002") -> Path:
        return self.plant(uid, type="dev-spec", title='"Locked work"',
                          status="locked", state="active")

    def test_a_locked_dev_spec_keeps_its_bytes_through_add_and_move(self) -> None:
        path = self._protected_dev_spec()
        original = path.read_bytes()

        self.run_cli("add", "Anchor", "--release", "1.0")
        code, output = self.run_cli("add", "beefbbbb0002", "--release", "1.0")
        self.assertEqual(code, 0, output)
        self.assertEqual(path.read_bytes(), original,
                         "a locked dev-spec was rewritten by a placement")
        self.assertIn("beefbbbb0002", [r.record for r in self.roadmap().rows])

        code, output = self.run_cli("move", "beefbbbb0002", "--to", "2.0")
        self.assertEqual(code, 0, output)
        self.assertEqual(path.read_bytes(), original)
        row = next(r for r in self.roadmap().rows if r.record == "beefbbbb0002")
        self.assertEqual(row.normalized_release, "2.0.0",
                         "the row must still move even though the bytes do not")

    def test_the_divergence_is_explained_as_intentional(self) -> None:
        self._protected_dev_spec()
        self.run_cli("add", "Anchor", "--release", "1.0")
        _, output = self.run_cli("add", "beefbbbb0002", "--release", "1.0")
        self.assertIn("protected", output.lower())
        self.assertIn("intentional divergence", output.lower())

    def test_remove_never_clears_a_protected_label(self) -> None:
        path = self.plant("beefbbbb0003", type="dev-spec", title='"Done work"',
                          status="done", state="active",
                          target_release='"9.9.9"')
        original = path.read_bytes()
        self.run_cli("add", "Anchor", "--release", "1.0")
        self.run_cli("add", "beefbbbb0003", "--release", "1.0")
        self.assertEqual(path.read_bytes(), original)

        code, output = self.run_cli("remove", "beefbbbb0003")
        self.assertEqual(code, 0, output)
        self.assertEqual(path.read_bytes(), original,
                         "remove cleared a PROTECTED label")
        self.assertNotIn("beefbbbb0003", [r.record for r in self.roadmap().rows])

    def test_an_editable_record_is_labelled_where_a_protected_one_is_not(self) -> None:
        """The control: protection must be the reason, not a broken writer."""
        editable = self.plant("beefcccc0004", type="task", title='"Open work"',
                              status="new", state="active")
        protected = self._protected_dev_spec()
        protected_before = protected.read_bytes()

        self.run_cli("add", "Anchor", "--release", "1.0")
        self.run_cli("add", "beefcccc0004", "--release", "1.0")
        self.run_cli("add", "beefbbbb0002", "--release", "1.0")

        self.assertIn('target_release: "1.0.0"',
                      editable.read_text(encoding="utf-8"),
                      "an EDITABLE record must actually get its label")
        self.assertEqual(protected.read_bytes(), protected_before)


if __name__ == "__main__":
    unittest.main()
