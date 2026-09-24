#!/usr/bin/env python3
"""The shared ownership predicate for f01577646714 — two blocks, one resolver.

    python3 -B vault/tools/tests/test_open_work_ownership_f01577646714.py -v

WHAT IT GUARDS. `lib/open_work.identities` and `in_scope`: the one answer to
"whose work is this?", called by BOTH the boot packet (`lib/orient_boot_current.py`)
and `tropo-studio-status.py`.

WHY IT EXISTS. Measured at talos-t88's boot on 2026-09-20: the packet returned 38
items and the agent's own p1 assigned task was not among them. The packet read
`owner:` and never `assigned_to:`; studio-status read either. They already shared
`is_open` from this module and so AGREED about status, and had no shared answer for
ownership and so DISAGREED about it. argus-a191 confirmed it in code and ruled: two
blocks, additive, and — the part that is not cosmetic — THE PREDICATE MUST BE
SHARED, or a third number appears somewhere else next month.

THE TWO CONTROLS ARE THE POINT, and the second one is Argus's:

  COLLIDING STATE (talos-t88). A corpus where every record names the same agent in
  BOTH fields is one in which an owner-only reader and an assigned-only reader
  produce IDENTICAL output. A test that cannot tell them apart there is measuring
  its fixture, not the reader.

  THE INVERSE (argus-a191). A record whose `owner` and `assigned_to` are DIFFERENT
  agents must appear in EXACTLY ONE block for each of them — never both, never
  neither. Without this half, a resolver that returns everything to everyone
  passes the first control.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib" / "open_work.py"
_spec = importlib.util.spec_from_file_location("open_work_under_test", LIB)
ow = importlib.util.module_from_spec(_spec)
sys.modules["open_work_under_test"] = ow
_spec.loader.exec_module(ow)

TALOS = ow.identities("talos", party_uid="34cf0f1c", generations=["T87", "T88"])
ARGUS = ow.identities("argus", party_uid="cdf9b3ad", generations=["A190", "A191"])


class TheScopeIsExplicit(unittest.TestCase):
    def test_an_unknown_scope_raises_rather_than_guessing(self):
        with self.assertRaises(ValueError):
            ow.in_scope({"owner": "talos"}, TALOS, "whatever")

    def test_the_three_scopes_are_declared(self):
        self.assertEqual(set(ow.SCOPES), {ow.OWNER, ow.ASSIGNED, ow.EITHER})


class TheCollidingStateControl(unittest.TestCase):
    """talos-t88's half: a corpus in which owner-only and assigned-only readers
    produce identical output. The resolver must still tell the scopes apart."""

    SAME_IN_BOTH = [
        {"owner": "talos", "assigned_to": "talos", "uid": "a"},
        {"owner": "talos-T88", "assigned_to": "talos-T88", "uid": "b"},
        {"owner": "34cf0f1c", "assigned_to": "34cf0f1c", "uid": "c"},
    ]

    def test_the_fixture_really_is_a_colliding_corpus(self):
        # If this fails, the control below proves nothing — it is asserting that
        # the trap is actually set before asserting the reader escapes it.
        owner_hits = [r["uid"] for r in self.SAME_IN_BOTH if ow.in_scope(r, TALOS, ow.OWNER)]
        assigned_hits = [r["uid"] for r in self.SAME_IN_BOTH if ow.in_scope(r, TALOS, ow.ASSIGNED)]
        self.assertEqual(owner_hits, assigned_hits)
        self.assertEqual(len(owner_hits), 3)

    def test_the_scopes_are_still_distinguishable_on_a_record_that_differs(self):
        # The escape: add ONE record where the fields differ, and the two scopes
        # must immediately separate. A reader that ignores `scope` cannot do this.
        corpus = self.SAME_IN_BOTH + [{"owner": "argus", "assigned_to": "talos", "uid": "d"}]
        owner_hits = {r["uid"] for r in corpus if ow.in_scope(r, TALOS, ow.OWNER)}
        assigned_hits = {r["uid"] for r in corpus if ow.in_scope(r, TALOS, ow.ASSIGNED)}
        self.assertNotEqual(owner_hits, assigned_hits)
        self.assertNotIn("d", owner_hits)
        self.assertIn("d", assigned_hits)


class TheInverseControl(unittest.TestCase):
    """argus-a191's half: a record whose two fields name DIFFERENT agents must
    land in exactly one block for each of them — never both, never neither.

    Without this, a resolver returning everything to everyone passes the
    colliding-state control above."""

    RECORD = {"owner": "argus", "assigned_to": "talos", "uid": "f0152c17aaf0"}

    def test_exactly_one_block_for_the_assignee(self):
        blocks = [ow.in_scope(self.RECORD, TALOS, ow.OWNER),
                  ow.in_scope(self.RECORD, TALOS, ow.ASSIGNED)]
        self.assertEqual(blocks.count(True), 1, "never both, never neither")
        self.assertTrue(blocks[1], "the assignee sees it as work to build")

    def test_exactly_one_block_for_the_owner(self):
        blocks = [ow.in_scope(self.RECORD, ARGUS, ow.OWNER),
                  ow.in_scope(self.RECORD, ARGUS, ow.ASSIGNED)]
        self.assertEqual(blocks.count(True), 1, "never both, never neither")
        self.assertTrue(blocks[0], "the requester sees it as something they asked for")

    def test_a_third_agent_sees_it_in_neither_block(self):
        vela = ow.identities("vela", generations=["V84"])
        self.assertFalse(ow.in_scope(self.RECORD, vela, ow.EITHER))

    def test_either_scope_holds_both_perspectives(self):
        self.assertTrue(ow.in_scope(self.RECORD, TALOS, ow.EITHER))
        self.assertTrue(ow.in_scope(self.RECORD, ARGUS, ow.EITHER))


class TheIdentitySet(unittest.TestCase):
    """Enumeration is kept because it is the strategy that can say NO."""

    def test_a_generation_that_never_existed_does_not_match(self):
        # The whole reason enumeration beat split-on-'-'. studio-status's old
        # normalizer matched `talos-anything`; this names only real births.
        self.assertFalse(ow.in_scope({"owner": "talos-t999"}, TALOS, ow.OWNER))

    def test_a_real_generation_matches(self):
        self.assertTrue(ow.in_scope({"owner": "talos-T88"}, TALOS, ow.OWNER))

    def test_matching_is_case_insensitive_on_both_sides(self):
        self.assertTrue(ow.in_scope({"owner": "TALOS-t88"}, TALOS, ow.OWNER))
        self.assertTrue(ow.in_scope({"owner": "Talos"}, TALOS, ow.OWNER))

    def test_the_party_uid_matches(self):
        # One live record carries a bare party UID as its owner. The packet
        # matched it and studio-status's split did not: the mirror of the
        # generation case, and the reason the resolver owns normalization.
        self.assertTrue(ow.in_scope({"owner": "34cf0f1c"}, TALOS, ow.OWNER))

    def test_another_agent_is_not_this_agent(self):
        self.assertFalse(ow.in_scope({"owner": "argus"}, TALOS, ow.OWNER))

    def test_a_prefix_is_not_a_match(self):
        # `talosaurus` shares a prefix and is a different name. Exact membership,
        # never startswith.
        self.assertFalse(ow.in_scope({"owner": "talosaurus"}, TALOS, ow.OWNER))


class TheMissingFieldCases(unittest.TestCase):
    """Absent and empty must not read as a match — a blank field naming nobody
    must never hand every unattributed record to whoever asks."""

    def test_absent_fields_match_nobody(self):
        self.assertFalse(ow.in_scope({}, TALOS, ow.EITHER))

    def test_empty_and_whitespace_match_nobody(self):
        for value in ("", "   ", None):
            with self.subTest(value=value):
                self.assertFalse(ow.in_scope({"owner": value, "assigned_to": value},
                                             TALOS, ow.EITHER))

    def test_an_empty_identity_set_matches_nothing(self):
        # The empty-input control (f015d7e90844): point it at nothing and the
        # verdict must change. An identities() that returned everything would
        # pass every other test here.
        self.assertFalse(ow.in_scope({"owner": "talos"}, frozenset(), ow.OWNER))


if __name__ == "__main__":
    unittest.main(verbosity=2)
