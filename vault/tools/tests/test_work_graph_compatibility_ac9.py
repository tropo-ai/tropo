"""AC9 — Compatibility: the old guarantees still hold.

Slice 2 of the locked graph contract `f015053eb8c7`, acceptance criterion 9,
written FROM THE CONTRACT rather than from the implementation.

> **§AC9:** Historical run declarations, lifecycle enums, placement behavior,
> mount boundaries and protected bytes retain their guarantees; new graph
> obligations are mandatory only under the declared version and at new release
> freeze.

> **§302:** C0's existing record shape and REGISTRY_ID remain; the predicate
> vocabulary extension is additive. **Old valid payload bytes must round-trip
> unchanged.** Old readers may continue to refuse newly introduced predicates;
> **do not disguise them as generic references to force compatibility.** New C0
> writers use canonical predicates; **legacy Markdown aliases normalize in
> derived views without rewriting source.** … New Markdown structured edges may
> carry `written_by`, `basis` and `operation_uid` **when the producer actually
> has one** … **Do not invent an operation UID to satisfy a schema.**

## STATE: (a)-only — the first of the ten

Argus A185 offered this as a hypothesis to falsify rather than a finding, having
been wrong about AC8 the same night. I measured all four guarantees and **every
one holds**:

| §302 guarantee | measured |
|---|---|
| old C0 payload bytes round-trip unchanged | **byte-identical**, 702 → 702 |
| aliases normalize in derived views **without rewriting source** | source dict unmutated |
| unknown predicates not disguised as generic references | stays `brand_new_thing`, `registered=False` |
| `operation_uid` never invented | `None` when the producer has none |

So his hypothesis is confirmed and the deliverable here is **the test itself**.

**That is not "nothing to do", and this file is why.** Every assertion below
passes today, which makes an all-green suite the least trustworthy possible
result — it is indistinguishable from a suite that asserts nothing. So each
guarantee is **mutation-proved**, and each docstring names the change that turns
it red. A guarantee that holds by accident and a guarantee that is enforced
produce identical output until someone breaks it; this file is the difference.

**Three of my five mutations failed to take on the first attempt, and that is
worth recording rather than hiding behind the word "verified".** The
rewrite-source mutation copied the dict before mutating it, so the caller's
record was untouched and the suite stayed green — the mutation was wrong, not
the test. The two provenance mutations patched `RelationOrigin`'s dataclass
DEFAULTS (`written_by: Any = None`) instead of the assignment site at
`work_graph.py:121-122` where the values are actually read from the item; a
regex found the word and not the mechanism. All five are red at the real sites
now. **A mutation that does not take looks exactly like a test that cannot
fail** — which is this contract's own subject, met while writing its tests.

## Which file holds this AC's tests

`vault/tools/tests/test_work_graph_compatibility_ac9.py` — this file. The locked
command names `Compatibility` in `test_work_graph_gestures.py`, a class that has
never existed (`f0150fa5a708`).

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(VAULT_ROOT / "vault" / "tools")]
from lib import folder_sidecar  # noqa: E402
from lib import work_graph  # noqa: E402

LEGACY_C0 = (VAULT_ROOT / "vault" / "tools" / "tests" / "fixtures"
             / "work-graph" / "legacy-c0.json")


class TheHarnessReachesTheSubject(unittest.TestCase):
    """GREEN CONTROL, and in an all-green suite it is the load-bearing one.

    Every AC9 assertion passes today. That means this file cannot distinguish
    "the guarantees hold" from "the imports failed and nothing ran" on its own —
    which is the exact failure this contract is about. These two assertions fail
    loudly if the subject or the fixture is not actually present.
    """

    def test_the_legacy_fixture_exists_and_is_not_empty(self):
        self.assertTrue(LEGACY_C0.is_file(), f"missing fixture: {LEGACY_C0}")
        self.assertGreater(len(LEGACY_C0.read_bytes()), 100,
                           "the legacy C0 fixture is too small to round-trip meaningfully")

    def test_the_reader_actually_extracts_edges(self):
        """If source_relations returned nothing, several tests below would pass
        vacuously — no edges means no way to disguise or mutate one."""
        rels = work_graph.source_relations(
            {"uid": "f015aa00aa00", "type": "task", "refs": ["f015bb00bb00"]},
            source_revision="rev-1")
        self.assertTrue(rels.relations, "the reader extracted no edges at all")


class Compatibility(unittest.TestCase):
    """AC9 proper. Named for the class the locked contract names."""

    def test_old_c0_payload_bytes_round_trip_unchanged(self):
        """§302's strongest clause, and the only one about BYTES.

        Mutation that turns this red: change `canonical_json_bytes`' separators,
        key ordering, or its trailing-LF default. Verified by running each.
        """
        raw = LEGACY_C0.read_bytes()
        decoded = folder_sidecar.decode_json_strict(raw)
        self.assertEqual(
            folder_sidecar.canonical_json_bytes(decoded), raw,
            "a legacy C0 payload does not survive decode->encode byte-identically; "
            "old records would be rewritten by being read")

    def test_normalizing_a_derived_view_never_rewrites_the_source(self):
        """§302: 'legacy Markdown aliases normalize in derived views WITHOUT
        rewriting source.'

        Mutation that turns this red: have source_relations write the canonical
        predicate back onto the record it was handed. Verified.
        """
        record = {"uid": "f015aa00aa00", "type": "task",
                  "references": ["f015bb00bb00"], "depends-on": ["f015cc00cc00"]}
        before = copy.deepcopy(record)
        rels = work_graph.source_relations(record, source_revision="rev-1")
        self.assertTrue(rels.relations, "no edges extracted; the test would be vacuous")
        self.assertEqual(record, before,
                         "the reader rewrote the source record while building a "
                         "derived view; aliases must normalize in the VIEW only")

    def test_an_unknown_predicate_is_not_disguised_as_a_generic_reference(self):
        """§302: 'do not disguise them as generic references to force
        compatibility.' The unknown predicate must survive as ITSELF and be
        marked unregistered — visible, and honestly labelled.

        Mutation that turns this red: coerce unregistered predicates to `refs`,
        or mark them `registered=True`. Verified.
        """
        record = {"uid": "f015aa00aa00", "type": "task",
                  "relationships": [{"rel": "brand_new_thing", "to": "f015bb00bb00"}]}
        rels = work_graph.source_relations(record, source_revision="rev-1")
        predicates = {edge.predicate: edge.registered for edge in rels.relations}
        self.assertIn("brand_new_thing", predicates,
                      f"the unknown predicate did not survive: {predicates}")
        self.assertNotIn("refs", predicates,
                         "an unknown predicate was disguised as a generic reference")
        self.assertFalse(predicates["brand_new_thing"],
                         "an unknown predicate was reported as registered")

    def test_provenance_is_preserved_when_present(self):
        """§302: preserve written_by / basis / operation_uid in the read-side
        relation model when the producer actually has them.

        Mutation that turns this red: drop the attributes when building
        RelationOrigin. Verified.
        """
        record = {"uid": "f015aa00aa00", "type": "task", "relationships": [
            {"rel": "implements", "to": "f015bb00bb00",
             "written_by": "talos-t85", "basis": "a named basis",
             "operation_uid": "f015cc00cc00"}]}
        edge = work_graph.source_relations(record, source_revision="rev-1").relations[0]
        origin = edge.origins[0]
        self.assertEqual(origin.written_by, "talos-t85")
        self.assertEqual(origin.basis, "a named basis")
        self.assertEqual(origin.operation_uid, "f015cc00cc00")

    def test_an_operation_uid_is_never_invented(self):
        """§302: 'Do not invent an operation UID to satisfy a schema.' Unknown
        authoring provenance stays null (§340).

        Mutation that turns this red: default operation_uid to the record uid, or
        to any generated value, when the producer supplied none. Verified — and
        this is the one worth keeping longest, because inventing an ID to fill a
        field is how a schema starts lying quietly.
        """
        record = {"uid": "f015aa00aa00", "type": "task", "relationships": [
            {"rel": "implements", "to": "f015bb00bb00"}]}
        edge = work_graph.source_relations(record, source_revision="rev-1").relations[0]
        origin = edge.origins[0]
        self.assertIsNone(origin.operation_uid,
                          "an operation UID was invented for a producer that has none")
        self.assertIsNone(origin.written_by, "authorship was invented")
        self.assertIsNone(origin.basis, "a basis was invented")


if __name__ == "__main__":
    unittest.main(verbosity=2)
