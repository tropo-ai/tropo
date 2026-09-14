#!/usr/bin/env python3
"""AC5: drift is advisory, quiet when absent, and never a nag.

  python3 -m unittest vault.tools.tests.test_roadmap_drift -v

R1 development contract `f015bc9a82a5` §5. The constraint that shapes every
test here is a single sentence: "This helper does not write events/logs,
invoke emit, or change exit status." An advisory that alters what Studio
status reports about anything else has failed, however correct its own lines.

The two failures worth naming:

* **A reassuring line when nothing was checked.** "No roadmap" and "zero
  drift" must be SILENT, but a duplicate or unreadable roadmap must SPEAK --
  pretending an unperformed check was all-clear is the exact shape this lane
  exists to end.
* **Protected divergence read as a broken writer.** A locked dev-spec whose
  label differs from its row is behaving as designed. Reporting it beside
  genuine writer drift sends someone to fix a writer that is correct.
"""
from __future__ import annotations

import ast
import io
import contextlib
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for candidate in (str(TOOLS), str(TESTS)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from lib import roadmap as R  # noqa: E402
from test_identity_layer_v194 import _load  # noqa: E402

status = _load("roadmap_drift_status", TOOLS / "tropo-studio-status.py")


class DriftStudio(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.files = self.root / "vault" / "files"
        self.files.mkdir(parents=True)
        (self.root / ".tropo").mkdir()

    def roadmap(self, releases: str, rows: str, uid="aaaa11112222") -> Path:
        path = self.files / f"{uid}.md"
        path.write_text(
            f"---\nuid: '{uid}'\ntype: roadmap\ntitle: \"Fixture\"\nowner: t\n"
            f"status: active\nstate: active\nreleases:\n{releases}rows:\n{rows}"
            f"---\n\n## The road\n\nx\n", encoding="utf-8")
        return path

    def work(self, uid, **fields) -> Path:
        lines = [f"uid: {uid}", "type: task", 'title: "Work"',
                 "status: new", "state: active"]
        lines += [f"{k}: {v}" for k, v in fields.items()]
        path = self.files / f"{uid}.md"
        path.write_text("---\n" + "\n".join(lines) + "\n---\n\n# w\n",
                        encoding="utf-8")
        return path

    def advisory(self) -> list[str]:
        return status.roadmap_advisory_lines(self.root)


class QuietWhenThereIsNothingToSay(DriftStudio):
    def test_no_roadmap_is_silent(self) -> None:
        self.work("bbbb00000001")
        self.assertEqual(self.advisory(), [])

    def test_zero_drift_is_silent(self) -> None:
        self.roadmap('  - version: "1.0.0"\n',
                     '  - record: bbbb00000001\n    release: "1.0.0"\n')
        self.work("bbbb00000001", target_release='"1.0.0"')
        self.assertEqual(self.advisory(), [])

    def test_unlabelled_unplaced_work_is_never_a_nag(self) -> None:
        """No permanent stale-backlog warning: ungroomed is not drift."""
        self.roadmap('  - version: "1.0.0"\n', "")
        for i in range(5):
            self.work(f"bbbb0000000{i}")
        self.assertEqual(self.advisory(), [],
                         "a backlog must not become a permanent warning")

    def test_a_closed_record_off_the_horizon_is_not_drift(self) -> None:
        """Its placement is history, and history does not drift."""
        self.roadmap('  - version: "2.0.0"\n', "")
        self.work("bbbb00000001", status="done", target_release='"1.0.0"')
        self.assertEqual(self.advisory(), [])


class LoudWhenTheCheckCouldNotBeDone(DriftStudio):
    def test_an_unreadable_roadmap_speaks_and_is_not_an_all_clear(self) -> None:
        (self.files / "cccc11112222.md").write_text(
            "---\ntype: roadmap\nstate: active\nreleases: [oh: no\n---\n",
            encoding="utf-8")
        lines = self.advisory()
        self.assertTrue(lines, "an unreadable roadmap must not be silent")
        self.assertTrue(any("WARN" in line for line in lines))
        self.assertTrue(any("NOT" in line and "empty" in line for line in lines))

    def test_duplicate_active_roadmaps_are_visible(self) -> None:
        self.roadmap('  - version: "1.0.0"\n', "", uid="aaaa11112222")
        self.roadmap('  - version: "2.0.0"\n', "", uid="dddd11112222")
        lines = self.advisory()
        self.assertTrue(any("state: archived" in line for line in lines),
                        "the duplicate must be named with its cure")


class FourDistinctObservations(DriftStudio):
    def test_outside_horizon_and_unplaced_are_reported_separately(self) -> None:
        self.roadmap('  - version: "1.0.0"\n', "")
        self.work("bbbb00000001", target_release='"9.9.9"')   # not on horizon
        self.work("bbbb00000002", target_release='"1.0.0"')   # on it, no row
        drift = R.compute_drift(self.root)
        self.assertEqual([u for u, _ in drift.outside_horizon], ["bbbb00000001"])
        self.assertEqual([u for u, _ in drift.unplaced_labelled], ["bbbb00000002"])

    def test_protected_divergence_is_distinct_from_writer_drift(self) -> None:
        """The distinction the capsule names explicitly."""
        self.roadmap(
            '  - version: "1.0.0"\n',
            '  - record: bbbb00000001\n    release: "1.0.0"\n'
            '  - record: bbbb00000002\n    release: "1.0.0"\n')
        # editable: label disagrees -> genuine writer drift
        self.work("bbbb00000001", target_release='"2.0.0"')
        # protected: a locked dev-spec whose label differs -> intentional
        (self.files / "bbbb00000002.md").write_text(
            "---\nuid: bbbb00000002\ntype: dev-spec\ntitle: \"Locked\"\n"
            "status: locked\nstate: active\ntarget_release: \"2.0.0\"\n---\n\n# d\n",
            encoding="utf-8")

        drift = R.compute_drift(self.root)
        self.assertEqual([u for u, _, _ in drift.label_mismatch], ["bbbb00000001"])
        self.assertEqual([u for u, _, _ in drift.protected_divergence],
                         ["bbbb00000002"])

        lines = self.advisory()
        intentional = [l for l in lines if "bbbb00000002" in l]
        self.assertTrue(intentional)
        self.assertIn("intentional divergence", intentional[0])
        self.assertNotIn("writer drift", intentional[0])

        writer = [l for l in lines if "bbbb00000001" in l]
        self.assertIn("writer drift", writer[0])


class ItChangesNothing(DriftStudio):
    def test_the_advisory_writes_nothing_at_all(self) -> None:
        self.roadmap('  - version: "1.0.0"\n', "")
        self.work("bbbb00000001", target_release='"9.9.9"')
        before = {p.name: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        lines = self.advisory()
        self.assertTrue(lines, "fixture should produce drift")
        after = {p.name: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after, "the advisory wrote to the Studio")

    def test_it_degrades_to_a_named_warning_rather_than_raising(self) -> None:
        """Status is read-only reporting; a broken advisory must not end it."""
        lines = status.roadmap_advisory_lines("/nonexistent/studio/root")
        self.assertIsInstance(lines, list)
        self.assertTrue(all(isinstance(line, str) for line in lines))

    def test_the_advisory_is_appended_after_the_signature_is_computed(self) -> None:
        """The ordering constraint, asserted structurally.

        The signature must be computed from sections BEFORE the advisory is
        appended, or a roadmap-only change would move the persisted signature,
        the nightly cache and the status-check payload. Source order is what
        guarantees it, so source order is what is asserted.
        """
        source = (TOOLS / "tropo-studio-status.py").read_text(encoding="utf-8")
        sig_at = source.index("sig = hashlib.sha256(")
        advisory_at = source.index("roadmap_advisory_lines(ROOT)")
        self.assertLess(sig_at, advisory_at,
                        "the advisory is appended BEFORE the signature is "
                        "computed; a roadmap-only change would move it")

    def test_the_advisory_is_not_inside_section_nightly(self) -> None:
        """section_nightly's output is cached and called on every invocation."""
        tree = ast.parse((TOOLS / "tropo-studio-status.py").read_text(encoding="utf-8"))
        nightly = next(n for n in ast.walk(tree)
                       if isinstance(n, ast.FunctionDef) and n.name == "section_nightly")
        called = {n.func.id for n in ast.walk(nightly)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertNotIn("roadmap_advisory_lines", called)

    def test_it_is_gated_to_studio_wide_and_never_per_agent(self) -> None:
        source = (TOOLS / "tropo-studio-status.py").read_text(encoding="utf-8")
        gate = source.index("if not args.as_agent:")
        advisory = source.index("roadmap_advisory_lines(ROOT)")
        self.assertLess(gate, advisory)
        self.assertLess(advisory - gate, 400,
                        "the --as gate must guard the advisory, not sit far above it")


if __name__ == "__main__":
    unittest.main()
