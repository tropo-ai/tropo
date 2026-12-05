"""Approved whole-source metadata policy, using ordinary synthetic role fixtures."""
import json
import hashlib
from pathlib import Path
import shutil
from unittest import mock

from tests import test_evidence_route_f0150e5461af as evidence
from tests import test_orient_original_access as permissions
from lib.source_disclosure import SourceDisclosure

POLICY = 'e7d000000f91'
HUB = 'e7d000000f92'
MISSING = 'e7d000000f93'
NOTE = 'Synthetic relationship explanation'


def setUpModule():
    evidence.setUpModule()


def tearDownModule():
    evidence.tearDownModule()


class MetadataSources(evidence.RouteCase):
    def plant(self, *, imported=False, target=evidence.R1):
        s = self.copy()
        body = 'Policyfixture ordinary source body.\n'
        fields = dict(relations=[dict(rel='refs', to=target, why=NOTE)])
        if imported:
            raw = '---\nrelations:\n  - rel: refs\n    to: '+target+'\n    why: '+NOTE+'\n---\n'+body
            s.original('originals/policyfixture.txt', raw.encode())
            s.imported(POLICY, 'Policyfixture imported', 'originals/policyfixture.txt', 'Policyfixture wrapper.\n')
        else:
            path = s.write(POLICY, 'Policyfixture owned', body)
            raw = path.read_text()
            self.assertEqual(raw.count('\n---\n'), 1)
            path.write_text(raw.replace('\n---\n', '\nrelations: '+json.dumps(fields['relations'])+'\n---\n', 1))
        s.write(HUB, 'Policy fixture links', 'Find the ordinary source.', refs=[POLICY])
        s.build_index()
        self.assertIn(POLICY, s.visible(evidence.BOB))
        self.assertNotIn(evidence.R1, s.visible(evidence.BOB))
        self.assertIn(evidence.R1, s.visible(evidence.ALICE))
        return s

    def assert_policy(self, s):
        for verb, args in (('read', ('1',)), ('within', ('.',)), ('cite', ('1', '1'))):
            for as_json in (True, False):
                run = s.evidence(evidence.BOB, verb, POLICY, *args, as_json=as_json)
                self.assertEqual(run.code, 1, run.why())
                if as_json:
                    self.assertEqual(run.json['refusal'], 'source-declined')
                    self.assertNotIn('token', run.json)
                    self.assertNotIn('slice_sha256', run.json)
                self.names_nothing(run, evidence.R1, NOTE, 'Policyfixture ordinary source body')
        for verb, args in (('search', ('Policyfixture',)), ('titles', ('^Policyfixture',)), ('edges', (HUB,))):
            run = s.evidence(evidence.BOB, verb, *args)
            rows = [row for row in run.rows if row['uid'] == POLICY]
            self.assertEqual(len(rows), 1, run.why())
            self.assertIsNone(rows[0]['link'])
            self.assertIsNone(rows[0]['path'])
            self.assertEqual(rows[0]['link_note'], 'cannot be opened for this viewer')
            self.names_nothing(run, evidence.R1, NOTE)
            text = s.evidence(evidence.BOB, verb, *args, as_json=False)
            self.assertEqual(text.code, 0, text.why())
            self.assertIn('cannot be opened for this viewer', text.out)
            self.names_nothing(text, evidence.R1, NOTE)
        allowed = self.ok(s.evidence(evidence.ALICE, 'read', POLICY, '1'))
        self.assertTrue(allowed['token'])
        self.assertTrue(allowed['path'])
        self.assertIn(NOTE, json.dumps(allowed))
        raw = Path(allowed['path']).read_bytes()
        self.assertEqual(allowed['source_hash'], hashlib.sha256(raw).hexdigest())
        self.assertEqual([(line['line'], line['text']) for line in allowed['lines']],
                         list(enumerate(raw.decode().splitlines(), 1))[:45])
        cited = self.ok(s.evidence(evidence.ALICE, 'cite', POLICY, '1', '1'))
        self.assertTrue(cited['link'])

    def test_owned_source_declines_whole_for_restricted_viewer(self):
        self.assert_policy(self.plant())

    def test_imported_text_original_uses_the_same_policy(self):
        self.assert_policy(self.plant(imported=True))

    def test_hidden_and_unknown_reference_have_identical_refusal(self):
        s = self.plant()
        requests = (('read', (POLICY, '1')), ('within', (POLICY, '.')), ('cite', (POLICY, '1', '1')),
                    ('search', ('Policyfixture',)), ('titles', ('^Policyfixture',)), ('edges', (HUB,)))
        before = [s.evidence(evidence.BOB, verb, *args).identity for verb, args in requests]
        path = s.file_of(POLICY)
        raw = path.read_text()
        self.assertEqual(raw.count(evidence.R1), 1)
        path.write_text(raw.replace(evidence.R1, MISSING))
        s.build_index()
        after = [s.evidence(evidence.BOB, verb, *args).identity for verb, args in requests]
        self.assertEqual(before, after)

    def test_plain_body_reference_is_not_structured_metadata(self):
        s = self.copy()
        s.write(POLICY, 'Body-only reference', f'Ordinary body text mentions {evidence.R1}.\n')
        s.build_index()
        run = s.evidence(evidence.BOB, 'read', POLICY, '1')
        self.assertEqual(run.code, 0, run.why())


class OrientMetadata(permissions.OriginalPermissions):
    def test_owned_task_metadata_withholds_body_and_locator(self):
        from tests.test_orient_original_access import OWNER
        from tests.test_orient_completion import TASK
        self.plant()
        path = self.root/next(r['path'] for r in self.records if r['uid'] == TASK)
        path.write_text(f'---\nuid: {TASK}\ntype: task\nrefs: [{OWNER}] # {NOTE}\n---\nOwned body not to deliver.\n')
        result = self.cli('--task', TASK, '--packet')
        encoded = json.dumps(result)
        self.assertNotIn(OWNER, encoded)
        self.assertNotIn(NOTE, encoded)
        self.assertNotIn('Owned body not to deliver.', encoded)
        row = next(r for r in result['evidence']['inventory'] if r['uid'] == TASK)
        self.assertIsNone(row['locator'])
        self.assertEqual(row['source_home_status'], 'withheld')
        self.assertIn('SOURCE_DECLINED', encoded)
        from tests.test_orient_completion import cli_module, legacy
        cli = cli_module()
        with mock.patch.object(cli, 'ROOT', self.root), mock.patch.object(cli, 'FILES', self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection, 'from_repo_root', return_value=self.projection):
            preview = cli.prepare_read(TASK, 'Task', [{'uid': TASK}], records={r['uid']:r for r in self.records},
                                       principal=legacy.BOB)
        self.assertEqual(preview.uids, ())
        self.assertEqual(preview.dropped[0]['where'], '')
        self.assertNotIn(OWNER, json.dumps(preview.preview))

    def test_indexer_scalar_list_and_structured_relationship_forms(self):
        from tests.test_orient_original_access import OWNER
        from tests.test_orient_completion import TASK, legacy, stage
        from lib.original_access import for_viewer
        records = self.plant()
        path = self.root/records[TASK]['path']
        declarations = (f'refs: [{OWNER}]', f'member_of:\n  - {OWNER}', f'governed_by: {OWNER}',
                        f'relationships: [{{predicate: refs, target_uid: {OWNER}, why: "{NOTE}"}}]')
        for declaration in declarations:
            path.write_text(f'---\nuid: {TASK}\ntype: task\n{declaration}\n---\nOrdinary source body.\n')
            for principal, viewer, denied in ((legacy.BOB, legacy.bob(), True), (legacy.ALICE, legacy.alice(), False)):
                reader = stage.StudioBodyReader(self.root, self.root/'vault/files', records,
                    original_access=for_viewer(self.root, self.projection, viewer))
                if denied:
                    with self.assertRaisesRegex(stage.BodySourceError, 'SOURCE_DECLINED'):
                        reader(TASK)
                else:
                    self.assertIn(b'Ordinary source body.', reader(TASK))

    def test_cached_owned_body_rechecks_metadata_before_return(self):
        from tests.test_orient_original_access import OWNER
        from tests.test_orient_completion import TASK, stage, legacy
        from lib.original_access import for_viewer
        records = self.plant()
        reader = stage.StudioBodyReader(self.root, self.root/'vault/files', records,
            original_access=for_viewer(self.root, self.projection, legacy.bob()))
        reader(TASK)
        path = self.root/records[TASK]['path']
        path.write_text(f'---\nuid: {TASK}\ntype: task\nrefs: [{OWNER}]\n---\nUpdated source.\n')
        with self.assertRaisesRegex(stage.BodySourceError, 'SOURCE_DECLINED'):
            reader(TASK)


class PolicyRemovalControls(evidence.RouteCase):
    def catches(self, old, new):
        tools = self.scratch()/'tools'
        shutil.copytree(evidence.SOURCE_TOOLS, tools, ignore=shutil.ignore_patterns('tests', '__pycache__'))
        path = tools/'tropo-evidence.py'
        original = path.read_text()
        self.assertEqual(original.count(old), 1)
        named = ('MetadataSources', 'test_owned_source_declines_whole_for_restricted_viewer')
        with mock.patch.object(evidence, 'TEST_FILE', Path(__file__).resolve()):
            before = evidence.MutationsAreCaught.run_named(self, tools, [named])[named[1]]
            self.assertEqual(before[0], 'passed', before[1])
            path.write_text(original.replace(old, new))
            failed = evidence.MutationsAreCaught.run_named(self, tools, [named])[named[1]]
            self.assertEqual(failed[0], 'failure', failed[1])
            self.assertTrue(failed[1].startswith('AssertionError'), failed[1])
            self.assertNotIn('FIXTURE DID NOT PLANT', failed[1])
            path.write_text(original)
            restored = evidence.MutationsAreCaught.run_named(self, tools, [named])[named[1]]
            self.assertEqual(restored[0], 'passed', restored[1])

    def test_removing_read_refusal_fails_the_role_assertion(self):
        self.catches('        if self.source_declined(uid, row):\n            raise Refusal("source-declined", DECLINED_MESSAGE)',
                     '        if False:\n            raise Refusal("source-declined", DECLINED_MESSAGE)')

    def test_retaining_unsafe_link_fails_the_role_assertion(self):
        self.catches('        if self.source_declined(uid, row):\n            return evidence_link.source_declined()',
                     '        if False:\n            return evidence_link.source_declined()')
