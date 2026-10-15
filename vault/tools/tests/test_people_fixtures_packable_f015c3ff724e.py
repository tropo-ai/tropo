"""f015c3ff724e — the people tool's synthetic fixtures are packable: none states a private scope (A213 1542, ruled at 2681).

The nightly candidate build refused on 2026-10-08 (run 37790594087, Step 10.0): 146 files under
vault/tools/tests/fixtures/people/ each stated `extraction_scope: argo-private`, and the build copies
vault/tools wholesale, so every one would have been packed into the shipped box. They are synthetic
(Northfield, Priya Anand), not copies of a private record; the cure ruled at 2681 is to state `ship`, the scope
the shipped fixtures elsewhere and tropo-people.py itself state, and to leave the pack guard as it is.

These tests ask the build's OWN reader (`source_extraction_scopes`) and its own private-word pattern, not a copy of
either, so they cannot drift from what Step 10.0 judges.

    cd vault/tools && python3 -m unittest tests.test_people_fixtures_packable_f015c3ff724e -v

WHAT TURNS EACH TEST RED:
  test_no_people_fixture_is_private_at_source -> any file under fixtures/people/ stating a private scope (re-mark one
      fixture `argo-private` or `private`).
  test_the_reader_read_the_scopes_it_judged -> the walk reading nothing (a moved tree, a reader that stops returning
      scopes), which would make the first test pass for the wrong reason.
  test_the_same_reader_does_name_a_private_fixture -> the reader losing the ability to see a private scope at all.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "people"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

builder = None


def setUpModule():
    """The builder loads here, not at import: a release box collects every shipped test module in-box (Step 10b), and
    collecting this one must not run the build's own module code."""
    global builder
    spec = importlib.util.spec_from_file_location("people_fixtures_packable_f015c3ff724e", TOOLS / "tropo-build-release.py")
    builder = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = builder
    spec.loader.exec_module(builder)


def _judge(root: Path) -> dict:
    """{relative path: (scopes, why_unreadable)} for every markdown file under `root`, read by the build's own reader."""
    return {str(path.relative_to(root)): builder.source_extraction_scopes(path) for path in sorted(root.rglob("*.md"))}


def _private(judged: dict) -> list:
    return [f"{rel} ({scope})" for rel, (scopes, _why) in judged.items() for scope in scopes
            if builder._PRIVATE_SCOPE_WORD.search(scope)]


class PeopleFixturesArePackable(unittest.TestCase):

    def test_no_people_fixture_is_private_at_source(self):
        judged = _judge(FIXTURES)
        offenders = _private(judged)
        self.assertEqual(offenders, [],
                         f"{len(offenders)} people fixture(s) state a private scope, so Step 10.0 would refuse the build and name them; "
                         f"first: {offenders[:5]}")

    def test_the_reader_read_the_scopes_it_judged(self):
        judged = _judge(FIXTURES)
        stating = [rel for rel, (scopes, _why) in judged.items() if scopes]
        unreadable = [rel for rel, (_scopes, why) in judged.items() if why]
        self.assertGreaterEqual(len(judged), 150, f"the walk found only {len(judged)} markdown fixtures: the tree moved or the walk is wrong")
        self.assertGreaterEqual(len(stating), 100, f"only {len(stating)} fixtures stated a scope the reader could see: a first test that "
                                                   f"reads nothing passes for the wrong reason")
        self.assertEqual(unreadable, [], f"fixtures whose scope the build's reader cannot read (Step 10.0 refuses these too): {unreadable[:5]}")

    def test_the_same_reader_does_name_a_private_fixture(self):
        """The mirror: plant one private fixture in a scratch copy and the same two calls name it."""
        scratch = Path(tempfile.mkdtemp(prefix="people-fixture-private-")).resolve()
        try:
            source = next(p for p in sorted(FIXTURES.rglob("*.md")) if builder.source_extraction_scopes(p)[0])
            planted = scratch / "planted.md"
            text = source.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            at = next(i for i, line in enumerate(lines) if line.startswith("extraction_scope:"))
            lines[at] = "extraction_scope: argo-private\n"
            planted.write_text("".join(lines), encoding="utf-8")
            self.assertEqual(_private(_judge(scratch)), ["planted.md (argo-private)"],
                             "the build's reader and private-word pattern did not name a fixture planted as argo-private")
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
