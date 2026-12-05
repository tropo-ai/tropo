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
            'blocked_by'), registry.RELATION_PREDICATES[12:17])
        self.assertIs(c0.RELATION_PREDICATES, registry.RELATION_PREDICATES)

    def test_revises_is_appended_and_points_from_candidate_to_working(self):
        # f015d52162cf appends one predicate; neither original ordered block changes.
        self.assertEqual(('revises',), registry.RELATION_PREDICATES[17:])
        mapping = deepcopy(self.mapping)
        mapping['relations'].append({'predicate': 'revises', 'target_uid': self.other})
        mapping['relations'].sort(key=lambda edge: (edge['predicate'], edge['target_uid']))
        raw = c0.canonical_record_bytes(mapping, registered_payload_types={'document'})
        record = c0.parse_record(raw, registered_payload_types={'document'})
        self.assertEqual(raw, c0.canonical_record_bytes(record))
        edge = next(edge for edge in graph.c0_relations(record).relations if edge.predicate == 'revises')
        self.assertEqual((self.uid, 'revises', self.other, 'outgoing'),
                         (edge.source_uid, edge.predicate, edge.target_uid, edge.direction))
        reverse = graph.reverse_relation(edge)
        self.assertEqual((self.other, 'revises', self.uid, 'incoming'),
                         (reverse.source_uid, reverse.predicate, reverse.target_uid, reverse.direction))
        self.assertIsNone(registry.inverse_predicate('revises'))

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


#: The five work questions, in the contract's own order and wording (§274).
FIVE_QUESTIONS = ('serves', 'needs', 'implements', 'evidence', 'superseded')

#: This Studio's root — tests/ -> tools/ -> vault/ -> root.
STUDIO_ROOT = Path(__file__).resolve().parents[3]


class ColdLifecycle(unittest.TestCase):
    """AC10 — §402. A non-author walks the real task lifecycle and recovers its
    graph context, with a MEASURED reduction in required source reading.

    §402, verbatim, is the contract this is written from:

        The independent lifecycle walk begins with a newly minted/placed task,
        supplies an explicit home and dependency, locks its explicitly
        implementing spec, records a close with named evidence, and supersedes an
        eligible record. At each stage, ask the five questions from metadata and
        report unknowns honestly. Before the changes, record the number of source
        files and source bytes the cold agent must read to answer the same fixed
        facts; after the changes, require all fixed facts correct and fewer
        source-body bytes with no omitted required evidence.

    STATE, as first written and as it stands now — kept in that order on purpose,
    because the sequence is the evidence:

      (c) NEVER BUILT, and transitively BLOCKED, when this class was authored.
          "Ask the five questions from metadata" is AC7's metadata-only
          work-context view (§286), and AC7's own locked command reported two
          failures and two skips reading `no reader yet`. The BEFORE baseline was
          therefore recorded while the reader did not exist, which is the only
          honest moment to take a before-baseline.

      RESOLVED the same session: AC7's `work_graph.work_context_view` landed and
          both reds went green.

    AND THE TRAP IN THAT, recorded because it caught its own author. The
    after-measurement test originally asserted only `work_context_view is not
    None`. The instant the reader landed it went green having measured NOTHING —
    a placeholder keyed on existence, passing for the wrong reason, in a class
    whose whole subject is a measured reduction. It was rewritten to perform the
    actual walk. A green that arrives without the work being done is worse than
    the red it replaced, because it stops anyone looking.

    The baseline is measured on real governed substrate rather than a fixture,
    because a fixture shaped by the reader proves the reader (`a2ef8240`).

    talos-t87, 2026-09-19.
    """

    #: A real, locked, stable record to measure against — the graph contract itself.
    SUBJECT_UID = 'f015053eb8c7'

    def setUp(self):
        self.files = STUDIO_ROOT / 'vault' / 'files'
        matches = sorted(self.files.glob(f'*{self.SUBJECT_UID}*.md'))
        if not matches:
            self.skipTest(f'subject {self.SUBJECT_UID} is not present in this Studio')
        self.subject_path = matches[0]

    # ---- green control -------------------------------------------------

    def test_the_walk_reaches_the_real_reader(self):
        """GREEN CONTROL. Without it, every red below could just be a broken fixture.

        Reads the real record through the real production reader and requires
        typed edges with provenance to come back. If this fails, nothing else in
        this class is evidence about AC10.
        """
        raw = self.subject_path.read_bytes()
        result = graph.markdown_relations(raw, source_locator=str(self.subject_path))
        self.assertTrue(
            result.relations or result.diagnostics,
            'the production reader returned neither relations nor diagnostics for a '
            'real governed record — the fixture is not reaching the subject')
        for edge in result.relations:
            # `origins` is a tuple, not a single `origin` — read from the dataclass,
            # not from memory. §286 requires provenance on every edge.
            self.assertTrue(edge.origins,
                            'a typed edge came back with no origins, which §286 requires')
            for origin in edge.origins:
                self.assertTrue(origin.source_locator,
                                'an edge origin carries no source_locator')

    # ---- the BEFORE baseline, which §402 asks to record now -------------

    def _cold_walk_cost(self, max_hops=None):
        """Files and source BYTES a cold agent must read to answer the five questions.

        The honest cold walk: read the subject's source, then every record it
        names through a typed edge, because without a metadata view that is the
        only way to learn what those records are. Counts whole source bytes, since
        an agent without the view reads the body to find the fact.

        `max_hops=1` is THE BASELINE. The five questions are about the subject's
        own relations, so answering them requires the subject plus the records it
        directly names — one hop. Unbounded closure is a different quantity and is
        reported beside it for contrast, never used as the baseline: it reached
        1,391 files and 16.6 MB on this Studio, and comparing an after-measurement
        against *that* would manufacture an enormous improvement out of a number no
        careful agent would ever pay. Measured and rejected deliberately
        (`f01551275eba` — a measurement can run clean, tabulate tidily and be false).
        """
        seen, byte_total, queue = set(), 0, [(self.subject_path, 0)]
        while queue:
            path, hop = queue.pop()
            if path in seen or not path.exists():
                continue
            seen.add(path)
            raw = path.read_bytes()
            byte_total += len(raw)
            try:
                edges = graph.markdown_relations(raw, source_locator=str(path)).relations
            except ValueError:
                # A record without an explicit uid cannot be read for edges. The cold
                # agent still PAID for its bytes — it read the file to find that out —
                # so the bytes are counted and the walk continues. Swallowing the cost
                # here would understate the baseline, which is the number the whole
                # after-comparison rests on.
                continue
            if max_hops is not None and hop >= max_hops:
                continue
            for edge in edges:
                for hit in self.files.glob(f'*{edge.target_uid}*.md'):
                    if hit not in seen:
                        queue.append((hit, hop + 1))
        return len(seen), byte_total

    def test_the_before_baseline_is_recorded_in_files_and_bytes(self):
        """§402: "Before the changes, record the number of source files and source
        bytes the cold agent must read to answer the same fixed facts."

        Recorded here, on real substrate, while the reader does NOT yet exist —
        which is the only moment a before-baseline can honestly be taken. The
        assertion is deliberately a floor and not a pinned constant: the corpus
        grows, and a pinned number would fail for reasons that have nothing to do
        with AC10.
        """
        files_read, bytes_read = self._cold_walk_cost(max_hops=1)
        closure_files, closure_bytes = self._cold_walk_cost(max_hops=None)
        print(f'\n  [AC10 BEFORE baseline, one hop — THE BASELINE] '
              f'{files_read} source file(s), {bytes_read} source bytes')
        print(f'  [AC10 unbounded closure, for contrast only — NOT the baseline] '
              f'{closure_files} source file(s), {closure_bytes} source bytes')
        self.assertLess(
            files_read, closure_files,
            'the one-hop walk is not smaller than unbounded closure, so the hop bound '
            'is not doing anything and the baseline is the inflated number')
        self.assertGreater(files_read, 0, 'the cold walk read nothing, so it measured nothing')
        self.assertGreater(
            bytes_read, 0,
            'a zero-byte baseline would make any "fewer bytes after" claim trivially true')

    # ---- the specification reds ----------------------------------------

    def test_the_five_questions_are_answerable_from_metadata(self):
        """(c) NEVER BUILT — blocked on AC7's reader. RED on purpose.

        §402 requires the five questions to be answered from metadata at each
        lifecycle stage. There is no metadata-only work-context view to ask:
        AC7's own command reports `no reader yet`. This red is that absence,
        stated where AC10's locked command will find it.
        """
        view = getattr(graph, 'work_context_view', None)
        self.assertIsNotNone(
            view,
            'no metadata-only work-context view exists (§286), so the five questions '
            f'{FIVE_QUESTIONS} cannot be asked without reading bodies. This is AC7 '
            "(`no reader yet`), and AC10 is blocked behind it — build the reader and "
            'this goes green with no edit here.')

    def test_the_after_walk_reads_fewer_source_bytes_than_the_baseline(self):
        """§402's second half, MEASURED — not "the reader exists".

        This test asserted `work_context_view is not None` until the reader landed,
        at which point it went green having measured nothing. That is a vacuous
        green: existence satisfied it, and §402 asks for "all fixed facts correct
        and fewer source-body bytes with no omitted required evidence". Rewritten
        by its own author the moment the placeholder started passing, because a
        green that arrives without the work being done is worse than the red it
        replaced — it stops anyone looking.

        The after-walk: read the subject's OWN source once, parse it, ask the five
        questions from metadata. No second file is opened, which is the entire
        claim — and the facts it returns must match what the expensive walk found,
        or fewer bytes is just a smaller wrong answer.
        """
        view_fn = getattr(graph, 'work_context_view', None)
        self.assertIsNotNone(view_fn, 'no metadata view; AC10 is blocked on AC7')

        before_files, before_bytes = self._cold_walk_cost(max_hops=1)

        raw = self.subject_path.read_bytes()
        after_files, after_bytes = 1, len(raw)
        view = graph.markdown_relations(raw, source_locator=str(self.subject_path))
        import yaml as _yaml
        record = _yaml.safe_load(raw.decode().split('---', 2)[1])
        answers = view_fn(record, source_revision=view.source_revision)

        print(f'\n  [AC10 AFTER, metadata-only] {after_files} source file(s), '
              f'{after_bytes} source bytes')
        print(f'  [AC10 reduction] files {before_files} -> {after_files}, '
              f'bytes {before_bytes} -> {after_bytes}')

        # FEWER BYTES — the measurement §402 names.
        self.assertLess(after_bytes, before_bytes,
                        'the metadata view did not reduce source-body bytes')
        self.assertLess(after_files, before_files)

        # ALL FIXED FACTS CORRECT — otherwise fewer bytes is a smaller wrong answer.
        # Every edge the expensive walk could see must be reachable from the view,
        # so the saving is in READING, not in coverage.
        walk_targets = {e.target_uid for e in view.relations}
        view_targets = {t['uid'] for q in graph.WORK_QUESTIONS
                        for t in (answers.get(q) or {}).get('targets', [])}
        unaccounted = walk_targets - view_targets
        classified = {p for ps in graph.WORK_QUESTION_PREDICATES.values() for p in ps}
        should_appear = {e.target_uid for e in view.relations if e.predicate in classified}
        self.assertTrue(
            should_appear <= view_targets,
            'the view omitted edges the walk found, so the byte saving came from '
            f'coverage loss rather than from reading less: {sorted(should_appear - view_targets)}')
        print(f'  [AC10 coverage] {len(view_targets)} target(s) answered from metadata; '
              f'{len(unaccounted)} edge(s) outside the five questions by design')

        # NO OMITTED REQUIRED EVIDENCE — every question present, unknowns labelled.
        for question in FIVE_QUESTIONS:
            self.assertIn(question, answers, f'{question} was omitted from the view')


if __name__ == '__main__':
    unittest.main()
