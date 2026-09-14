#!/usr/bin/env python3
"""Two simultaneous titled births map by declared identity, never by order.

R1 development contract `f015bc9a82a5` §3. `_freshen_many_locked` previously
paired a brand-new UID to its create-only staged path only when there was
exactly one of each. One roadmap gesture births a task AND a roadmap, stages
two, and the old rule silently declined to pair either -- both then fell back
to the bare `<uid>.md` name while their writer had already chosen
`slug-<uid>.md`. That two-readers-disagree shape is what refused every titled
mint before it, so making the pairing wrong in a new way was the live risk.

The contract's binding sentence for this seam: "Never zip unrelated list order
or infer identity from a filename." Both are tested here as controls, because
both are the obvious lazy implementation and both pass a naive happy-path test.

Refusals asserted, all named by the contract: duplicate identities, conflicting
paths, missing/malformed identity, path escape, existing-source substitution.
Every one must refuse BEFORE any write.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location(
    "tropo_rebuild_index_bijection", TOOLS / "tropo-rebuild-index.py"
)
rebuild = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rebuild)

UID_A = "aaaa11112222"
UID_B = "bbbb33334444"


def _source(uid: str, title: str = "Fixture") -> bytes:
    return (
        f"---\nuid: '{uid}'\ntype: task\ntitle: \"{title}\"\n"
        f"status: new\nstate: active\n---\n\n# {title}\n"
    ).encode("utf-8")


class Bijection(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.files = Path(self.tmp.name) / "vault" / "files"
        self.files.mkdir(parents=True)

    def _pair(self, new_uids, staged):
        return rebuild._pair_new_uids_to_staged_paths(
            list(new_uids), set(staged), dict(staged), self.files
        )

    # --- the new capability -------------------------------------------------

    def test_two_simultaneous_titled_births_pair_correctly(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        pb = self.files / "beta-bbbb33334444.md"
        staged = {pa: _source(UID_A), pb: _source(UID_B)}
        pairing = self._pair([UID_A, UID_B], staged)
        self.assertEqual(pairing, {UID_A: pa, UID_B: pb})

    def test_reversed_input_order_gives_the_same_pairing(self) -> None:
        """Order is not identity. A zip-based implementation dies here."""
        pa = self.files / "alpha-aaaa11112222.md"
        pb = self.files / "beta-bbbb33334444.md"
        staged = {pa: _source(UID_A), pb: _source(UID_B)}
        forward = self._pair([UID_A, UID_B], staged)
        reverse = self._pair([UID_B, UID_A], staged)
        self.assertEqual(forward, reverse)
        self.assertEqual(forward, {UID_A: pa, UID_B: pb})

    def test_identity_comes_from_frontmatter_not_the_filename(self) -> None:
        """Filenames deliberately name the OTHER record's uid.

        A filename-derived implementation pairs these backwards and would
        write each record's bytes to the other's path.
        """
        misleading_a = self.files / f"alpha-{UID_B}.md"   # contains UID_A
        misleading_b = self.files / f"beta-{UID_A}.md"    # contains UID_B
        staged = {misleading_a: _source(UID_A), misleading_b: _source(UID_B)}
        pairing = self._pair([UID_A, UID_B], staged)
        self.assertEqual(pairing, {UID_A: misleading_a, UID_B: misleading_b})

    def test_single_birth_still_pairs(self) -> None:
        """The pre-existing behaviour, preserved and now verified."""
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertEqual(self._pair([UID_A], {pa: _source(UID_A)}), {UID_A: pa})

    def test_no_new_uids_or_no_staged_paths_is_a_quiet_no_op(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertEqual(self._pair([], {pa: _source(UID_A)}), {})
        self.assertEqual(self._pair([UID_A], {}), {})

    # --- the refusals the contract names ------------------------------------

    def test_missing_identity_refuses(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertIsNone(self._pair([UID_A], {pa: b"no frontmatter here\n"}))

    def test_malformed_identity_refuses(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        bad = b"---\nuid: 'NOT-A-UID'\ntype: task\n---\n"
        self.assertIsNone(self._pair([UID_A], {pa: bad}))

    def test_duplicate_identity_across_two_paths_refuses(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        pb = self.files / "beta-bbbb33334444.md"
        staged = {pa: _source(UID_A), pb: _source(UID_A)}   # both claim A
        self.assertIsNone(self._pair([UID_A, UID_B], staged))

    def test_an_unrequested_identity_refuses(self) -> None:
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertIsNone(self._pair([UID_B], {pa: _source(UID_A)}))

    def test_path_escape_refuses(self) -> None:
        outside = Path(self.tmp.name) / "elsewhere.md"
        self.assertIsNone(self._pair([UID_A], {outside: _source(UID_A)}))

    def test_existing_source_substitution_refuses(self) -> None:
        """A create-only path may not stand in for a record that exists."""
        (self.files / f"{UID_A}.md").write_text(
            f"---\nuid: '{UID_A}'\ntype: task\n---\n", encoding="utf-8")
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertIsNone(self._pair([UID_A], {pa: _source(UID_A)}))

    def test_a_partial_pairing_refuses_rather_than_writing_some(self) -> None:
        """Two new UIDs, one staged path: refuse, never half-birth."""
        pa = self.files / "alpha-aaaa11112222.md"
        self.assertIsNone(self._pair([UID_A, UID_B], {pa: _source(UID_A)}))


class FrontmatterUidReader(unittest.TestCase):
    def test_reads_both_governed_uid_shapes(self) -> None:
        self.assertEqual(
            rebuild._staged_frontmatter_uid(_source("aaaa1111")), "aaaa1111")
        self.assertEqual(
            rebuild._staged_frontmatter_uid(_source(UID_A)), UID_A)

    def test_returns_none_rather_than_raising_on_junk(self) -> None:
        for raw in (b"", b"not markdown", b"---\nnope\n---\n",
                    b"\xff\xfe binary", b"---\nuid: \n---\n"):
            with self.subTest(raw=raw[:12]):
                self.assertIsNone(rebuild._staged_frontmatter_uid(raw))


if __name__ == "__main__":
    unittest.main()
