"""Ordinary synthetic owner permissions across the shared reader and Orient callers."""
import contextlib
import hashlib
import json
import sqlite3
from unittest import mock

from tests.test_orient_completion import RecallFixture, cli_module, legacy, stage, TOOLS, TASK
from tests import test_orient_completion as completion
from lib.original_access import OriginalAccess, for_viewer
from lib import orient_boot_current as boot

OWNER = 'abcde101'
IMPORT = 'abcde102'
WORD = 'marigoldforecast'


class OriginalPermissions(RecallFixture):
    def test_no_import_fast_path_never_builds_ownership_map(self):
        with mock.patch('lib.original_access.index_rows', side_effect=AssertionError('unneeded ownership index read')), \
             mock.patch.object(OriginalAccess, 'same_file', side_effect=AssertionError('unneeded ownership map')):
            self.assertTrue(self.packet().evidence['inventory'])

    def build(self):
        super().build()
        # The ownership reader uses the same current JSONL/indexer as an installed Studio.
        (self.root / 'vault/00-index.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in self.records))
        tools = self.root / 'vault/tools'
        if not tools.exists():
            tools.symlink_to(TOOLS, target_is_directory=True)
        completion.ChunkProvenance.install_authority(self, alice_private=True)

    def plant(self, text=WORD):
        self.records.extend([
            dict(uid=OWNER, title='Owner record', type='note', status='active', hidden=True,
                 path=f'vault/files/{OWNER}.md', body=text),
            dict(uid=IMPORT, title='Shared reference', type='external-artifact', status='active',
                 path=f'vault/files/{IMPORT}.md', source_path=f'vault/files/{OWNER}.md', body='Reference wrapper.')])
        self.build()
        return {r['uid']: r for r in self.records}

    def test_reader_honors_both_wrapper_and_original_owner(self):
        records = self.plant()
        for principal, permitted in ((legacy.ALICE, True), (legacy.BOB, False)):
            access = for_viewer(self.root, self.projection, legacy.vp.Viewer(principal_uid=principal))
            reader = stage.StudioBodyReader(self.root, self.root/'vault/files', records, original_access=access)
            if permitted:
                self.assertIn(WORD.encode(), reader(IMPORT))
            else:
                with self.assertRaisesRegex(stage.BodySourceError, 'original cannot be shown'):
                    reader(IMPORT)
        # The established unscoped maintenance interface is deliberately unchanged.
        self.assertIn(WORD.encode(), stage.StudioBodyReader(self.root, self.root/'vault/files', records)(IMPORT))

    def test_packet_denial_precedes_body_matching_and_counts(self):
        self.plant()
        denied = self.packet(question=WORD, task_uid=None).evidence
        self.assertNotIn(IMPORT, denied['selected_uids'])
        self.assertNotIn(OWNER, json.dumps(denied))
        self.assertNotIn(IMPORT, json.dumps(denied['inventory']))
        self.records[-2]['body'] = 'Different ordinary owner material.'
        self.build()
        changed = self.packet(question=WORD, task_uid=None).evidence
        for key in ('inventory', 'selected_uids', 'body_states', 'blocks'):
            self.assertEqual(denied[key], changed[key], key)
        self.records[-2]['body'] = WORD
        self.build()
        allowed = self.packet(question=WORD, task_uid=None, principal=legacy.ALICE,
                              viewer=legacy.vp.Viewer(principal_uid=legacy.ALICE)).evidence
        self.assertIn(IMPORT, allowed['selected_uids'])

    def test_explicit_task_packet_and_read_preview_withhold_original(self):
        records = self.plant()
        payload = self.cli('--task', IMPORT, '--packet')
        self.assertNotIn(WORD, json.dumps(payload))
        self.assertNotIn(OWNER, json.dumps(payload))
        self.assertIn('ORIGINAL_WITHHELD', json.dumps(payload))
        cli = cli_module()
        with mock.patch.object(cli, 'ROOT', self.root), mock.patch.object(cli, 'FILES', self.root/'vault/files'), \
             mock.patch.object(cli.vp.ViewerProjection, 'from_repo_root', return_value=self.projection):
            preview = cli.prepare_read(TASK, 'Task', [{'uid': IMPORT}], records=records, principal=legacy.BOB)
        self.assertEqual(preview.uids, ())
        self.assertNotIn(OWNER, json.dumps(preview.preview))
        self.assertNotIn(WORD, json.dumps(preview.preview))

    def test_legacy_question_cannot_rank_a_withheld_original(self):
        self.plant()
        # A normal composed FTS index may already carry imported text: current permission still decides.
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE entries_fts SET body=? WHERE uid=?', (WORD, IMPORT))
        cli = cli_module()
        with mock.patch.object(cli.vp.ViewerProjection, 'from_repo_root', return_value=self.projection):
            with self.assertRaises(cli.AnchorResolutionError):
                cli.current_question_anchor(self.root, WORD, legacy.BOB)
            self.assertIn(cli.current_question_anchor(self.root, WORD, legacy.ALICE), (OWNER, IMPORT))

    def test_indexed_mounted_body_does_not_match_before_authorization(self):
        self.plant()
        self.records[-1]['mount_uid'] = 'abcde103'
        self.build()
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE entries_fts SET body=? WHERE uid=?', (WORD, IMPORT))
        ev = self.packet(question=WORD, task_uid=None).evidence
        self.assertNotIn(IMPORT, ev['selected_uids'])
        self.assertNotIn(IMPORT, json.dumps(ev['inventory']))
        self.assertNotIn(OWNER, json.dumps(ev))

    def test_legacy_fts_statistics_exclude_withheld_original_text(self):
        self.plant()
        cli = cli_module()
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE entries_fts SET body=? WHERE uid=?', (WORD, TASK))
        with mock.patch.object(cli.vp.ViewerProjection, 'from_repo_root', return_value=self.projection):
            before = cli.current_question_anchor(self.root, WORD, legacy.BOB, as_result=True)
            with sqlite3.connect(self.db) as conn:
                conn.execute('UPDATE entries_fts SET body=? WHERE uid IN (?,?)',
                             ((WORD+' ')*10000, IMPORT, OWNER))
            after = cli.current_question_anchor(self.root, WORD, legacy.BOB, as_result=True)
        self.assertEqual(before, after)

    def test_extracted_cache_and_cached_return_recheck_owner_permission(self):
        records = self.plant()
        source = self.root/'document.pdf'
        source.write_bytes(b'ordinary synthetic document')
        sidecar = self.root/'.tropo-studio/document.pdf.tropo.md'
        sidecar.parent.mkdir(exist_ok=True)
        sidecar.write_text(f'---\nuid: {OWNER}\n---\n')
        records[IMPORT]['source_path'] = 'document.pdf'
        (self.root/'vault/00-index.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records.values()))
        extractor = stage._extractor_module()
        extractor.cache_write(self.root, IMPORT, dict(uid=IMPORT, content_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            source_filename=source.name, status='ok', chars=len(WORD), text=WORD))
        admitted = {IMPORT, OWNER}
        access = OriginalAccess(self.root, lambda uids: set(uids) & admitted)
        reader = stage.StudioBodyReader(self.root, self.root/'vault/files', records, original_access=access)
        self.assertEqual(reader(IMPORT), WORD.encode())
        admitted.remove(OWNER)
        with self.assertRaisesRegex(stage.BodySourceError, 'original cannot be shown'):
            reader(IMPORT)

    def test_boot_capture_does_not_capture_original_outside_viewer(self):
        records = self.plant()
        scope = ({IMPORT: records[IMPORT]}, [IMPORT], [], [])
        with mock.patch.object(boot, '_scope_records', return_value=scope), \
             mock.patch.object(boot.vp.ViewerProjection, 'from_repo_root', return_value=self.projection):
            result = boot._capture_inventory_locked(self.root, 'synthetic-agent', legacy.BOB,
                                                    projection=self.projection)
        self.assertNotIn(IMPORT, result['sources'])
        self.assertNotIn(OWNER, json.dumps(result))
        self.assertNotIn(WORD, json.dumps(result))
