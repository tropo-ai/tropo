"""Partial AC1 source vocabulary/C0 foundation; no placeholder broader ACs."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import folder_sidecar as c0
from lib import relation_registry as registry
from lib import work_graph as graph

FIXTURES = Path(__file__).parent / 'fixtures' / 'work-graph'


def pairs(result):
    return {(e.predicate, e.target_uid) for e in result.relations}


class VocabularyParity(unittest.TestCase):
    def setUp(self):
        self.raw = (FIXTURES / 'legacy-c0.json').read_bytes()
        self.mapping = json.loads(self.raw)
        self.uid = self.mapping['uid']
        self.target = self.mapping['parent_uid']
        self.other = self.mapping['owner_uid']

    def read(self, mapping):
        return graph.source_relations(mapping, source_revision='fixture-revision', source_locator='fixture')

    def test_original_registry_order_and_id_are_preserved(self):
        self.assertEqual('tropo.relation-registry/c0-v1', registry.REGISTRY_ID)
        self.assertEqual(('member_of', 'refs', 'governed_by', 'composes_with', 'superseded_by',
            'aligned_with', 'calls', 'subsystem_hub', 'depends_on', 'derived_from', 'supersedes',
            'related_to'), registry.RELATION_PREDICATES[:12])
        self.assertEqual(('implements', 'implemented_by', 'completion_record', 'cites_evidence',
            'blocked_by'), registry.RELATION_PREDICATES[12:])
        self.assertIs(c0.RELATION_PREDICATES, registry.RELATION_PREDICATES)

    def test_frozen_old_c0_bytes_roundtrip_through_real_codec(self):
        record = c0.parse_record(self.raw, registered_payload_types={'document'})
        self.assertEqual(self.raw, c0.canonical_record_bytes(record))
        projected = graph.c0_relations(record)
        self.assertEqual({('member_of', self.target)}, pairs(projected))
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), projected.source_revision)
        self.assertEqual('c0', projected.relations[0].origins[0].encoding)
        self.assertEqual(self.raw, c0.canonical_record_bytes(record))

    def test_each_new_predicate_encodes_decodes_and_projects(self):
        for predicate in ('implements', 'implemented_by', 'completion_record', 'cites_evidence', 'blocked_by'):
            with self.subTest(predicate=predicate):
                mapping = deepcopy(self.mapping)
                mapping['relations'].append({'predicate': predicate, 'target_uid': self.other})
                mapping['relations'].sort(key=lambda e: (e['predicate'], e['target_uid']))
                raw = c0.canonical_record_bytes(mapping, registered_payload_types={'document'})
                record = c0.parse_record(raw, registered_payload_types={'document'})
                self.assertEqual(raw, c0.canonical_record_bytes(record))
                self.assertIn((predicate, self.other), pairs(graph.c0_relations(record)))
                for relation in record.to_mapping()['relations']:
                    self.assertEqual({'predicate', 'target_uid'}, set(relation))

    def test_c0_unknown_alias_and_extra_provenance_still_refuse(self):
        for predicate in ('unrecognized-historical', 'validated_by', *registry.RELATION_ALIASES):
            mapping = deepcopy(self.mapping)
            mapping['relations'].append({'predicate': predicate, 'target_uid': self.other})
            mapping['relations'].sort(key=lambda e: (e['predicate'], e['target_uid']))
            with self.subTest(predicate=predicate), self.assertRaises(c0.C0ValidationError) as caught:
                c0.parse_record(c0.canonical_json_bytes(mapping), registered_payload_types={'document'})
            self.assertEqual(c0.C0_RELATION_INVALID, caught.exception.code)
        mapping = deepcopy(self.mapping)
        mapping['relations'][0]['written_by'] = self.other
        with self.assertRaises(c0.C0ValidationError):
            c0.canonical_record_bytes(mapping, registered_payload_types={'document'})

    def test_actual_markdown_scalar_structured_alias_equivalence(self):
        scalar = (FIXTURES / 'scalar-markdown.txt').read_bytes()
        structured = (FIXTURES / 'structured-markdown.txt').read_bytes()
        one = graph.markdown_relations(scalar, source_locator='scalar-markdown.txt')
        two = graph.markdown_relations(structured, source_locator='structured-markdown.txt')
        self.assertEqual(pairs(one), pairs(two))
        self.assertEqual(6, len(one.relations))
        self.assertEqual((), one.diagnostics)
        self.assertEqual((), two.diagnostics)
        self.assertNotEqual(one.source_revision, two.source_revision)
        for edge in two.relations:
            self.assertEqual('outgoing', edge.direction)
            self.assertEqual('structured-markdown.txt', edge.origins[0].source_locator)
        self.assertEqual(scalar, (FIXTURES / 'scalar-markdown.txt').read_bytes())
        self.assertEqual(structured, (FIXTURES / 'structured-markdown.txt').read_bytes())

    def test_all_finite_aliases_and_blocked_dependency_distinction(self):
        expected = {'references': 'refs', 'depends-on': 'depends_on', 'member-of': 'member_of',
            'superseded-by': 'superseded_by', 'derived-from': 'derived_from',
            'derives-from': 'derived_from', 'blocked-by': 'blocked_by'}
        self.assertEqual(expected, dict(registry.RELATION_ALIASES))
        for alias, canonical in expected.items():
            self.assertEqual(canonical, registry.canonical_predicate(alias))
            a = self.read({'uid': self.uid, alias: self.target})
            b = self.read({'uid': self.uid, 'relationships': [{'rel': canonical, 'to': self.target}]})
            self.assertEqual(pairs(a), pairs(b))
        found = self.read({'uid': self.uid, 'depends_on': self.target, 'blocked-by': self.target})
        self.assertEqual({('depends_on', self.target), ('blocked_by', self.target)}, pairs(found))

    def test_scalar_authority_conflicts_empty_and_duplicate_origins(self):
        mapping = {'uid': self.uid, 'member_of': [self.target], 'completion_report_uid': self.other,
            'acceptance_evidence': [], 'superseded_by': self.other,
            'relationships': [{'rel': 'member-of', 'to': self.target, 'basis': 'original-parent'},
                {'rel': 'member_of', 'to': self.other}, {'rel': 'completion_record', 'to': self.target},
                {'rel': 'cites_evidence', 'to': self.target}, {'rel': 'superseded-by', 'to': self.target}]}
        before = deepcopy(mapping)
        found = self.read(mapping)
        self.assertEqual({('member_of', self.target), ('completion_record', self.other),
                         ('superseded_by', self.other)}, pairs(found))
        self.assertEqual(4, len(found.diagnostics))
        self.assertTrue(all(d.code == 'conflicting_structured_relation' for d in found.diagnostics))
        parent = next(e for e in found.relations if e.predicate == 'member_of')
        self.assertEqual(2, len(parent.origins))
        self.assertEqual('original-parent', parent.origins[1].basis)
        self.assertEqual(before, mapping)

    def test_provenance_and_derived_direction_survive(self):
        mapping = {'uid': self.uid, 'relationships': [{'rel': 'implements', 'to': self.target,
            'written_by': self.other, 'basis': {'field': 'implementation_brief_uids'},
            'operation_uid': self.mapping['audience_group_uid']}]}
        edge = self.read(mapping).relations[0]
        inverse = graph.reverse_relation(edge)
        self.assertEqual('implemented_by', inverse.predicate)
        self.assertEqual((self.target, self.uid), (inverse.source_uid, inverse.target_uid))
        self.assertEqual('incoming', inverse.direction)
        self.assertTrue(inverse.derived)
        self.assertEqual(edge.origins, inverse.origins)
        self.assertEqual(self.uid, inverse.origins[0].source_uid)
        self.assertEqual(self.other, inverse.origins[0].written_by)
        self.assertEqual({'field': 'implementation_brief_uids'}, inverse.origins[0].basis)
        for predicate in ('depends_on', 'blocked_by', 'cites_evidence'):
            e = self.read({'uid': self.uid, predicate: self.target}).relations[0]
            reverse = graph.reverse_relation(e)
            self.assertEqual(predicate, reverse.predicate)
            self.assertEqual('incoming', reverse.direction)
        self.assertEqual('supersedes', registry.inverse_predicate('superseded-by'))

    def test_unknown_historical_claims_preserved_without_acceptance(self):
        result = self.read({'uid': self.uid, 'status': 'done', 'verdict': 'pass',
            'completion_report_uid': self.target, 'acceptance_evidence': [self.other],
            'validated_by': self.other,
            'relationships': [{'rel': 'old-special-link', 'to': self.target, 'basis': 'old-note'},
                              {'rel': 'validates', 'to': self.target}]})
        edges = {e.predicate: e for e in result.relations}
        self.assertEqual('close_attestation_pointer', edges['completion_record'].evidence_kind)
        self.assertEqual('supporting_evidence_pointer', edges['cites_evidence'].evidence_kind)
        for p in ('validated_by', 'validates'):
            self.assertFalse(edges[p].registered)
            self.assertEqual('historical_verification_claim', edges[p].evidence_kind)
        self.assertFalse(edges['old-special-link'].registered)
        self.assertEqual('old-note', edges['old-special-link'].origins[0].basis)
        self.assertIsNone(registry.inverse_predicate('old-special-link'))

    def test_planner_writes_canonical_edge_idempotently_preserving_input(self):
        source = {'uid': self.uid, 'title': 'Existing title', 'relationships': [
            {'rel': 'unknown-history', 'to': self.other, 'basis': 'keep'}]}
        original = deepcopy(source)
        plan = graph.plan_relationship(source, 'depends-on', self.target, written_by=self.other, basis='explicit-input')
        self.assertTrue(plan.changed)
        self.assertEqual(original, source)
        self.assertEqual({'rel': 'depends_on', 'to': self.target, 'written_by': self.other,
            'basis': 'explicit-input'}, plan.proposed['relationships'][-1])
        self.assertNotIn('operation_uid', plan.proposed['relationships'][-1])
        self.assertIn(('depends_on', self.target), pairs(self.read(plan.proposed)))
        repeated = graph.plan_relationship(plan.proposed, 'depends_on', self.target, written_by=self.target)
        self.assertFalse(repeated.changed)
        self.assertEqual(plan.proposed, repeated.proposed)
        legacy = {'uid': self.uid, 'relationships': [{'rel': 'depends-on', 'to': self.target, 'basis': 'authored'}]}
        self.assertEqual(legacy, graph.plan_relationship(legacy, 'depends_on', self.target).proposed)

    def test_planner_refuses_duplicate_scalar_home_inverse_or_unknown_write(self):
        source = {'uid': self.uid, 'member_of': self.target}
        self.assertFalse(graph.plan_relationship(source, 'member-of', self.target).changed)
        for predicate in ('member_of', 'completion_record', 'cites_evidence', 'superseded_by',
                          'supersedes', 'implemented_by', 'validated_by', 'unknown'):
            with self.subTest(predicate=predicate), self.assertRaises(ValueError):
                graph.plan_relationship(source, predicate, self.other)
        self.assertEqual({'uid': self.uid, 'member_of': self.target}, source)

    def test_malformed_inputs_report_diagnostics_and_do_not_plan(self):
        for container in (42, [None], [{'rel': 'refs', 'to': []}],
                          [{'rel': 'refs', 'predicate': 'depends_on', 'to': self.target}]):
            source = {'uid': self.uid, 'relationships': container}
            self.assertTrue(self.read(source).diagnostics)
            with self.assertRaises(ValueError):
                graph.plan_relationship(source, 'implements', self.target)


if __name__ == '__main__':
    unittest.main()
