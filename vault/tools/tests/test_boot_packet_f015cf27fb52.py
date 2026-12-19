"""f015cf27fb52: the boot packet is not all-or-nothing, finds the actual letter, and has a readable view.

The three Verification checks of the task, each with a negative that changes
verdict when its cure is removed, plus the source cure for c99ca0ee (a docs/
folder marker indexed as a project whose source no reader can resolve).
"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from vault.tools.tests.test_orient_adoption import BootFixture

TOOLS = Path(__file__).resolve().parents[1]
BOUND = 200_000  # "fits a normal read": well under 200 KB (Argus ruling on f015cf27fb52)


def _without_skip(diagnostics, uid, stage, error):
    """The cure removed: a failing record raises again and stops the inventory."""
    raise error


class OneBadRecordDoesNotWithholdTheRest(BootFixture):
    """Verification 1: a duplicate front-matter key in scope still delivers open work."""

    def setUp(self):
        super().setUp()
        self.bad = self.root/'vault/files/abcd0002.md'
        self.bad.write_text('---\nuid: abcd0002\ntitle: Duplicate key work\ntype: task\nstatus: active\n'
                            'state: active\nowner: sage\nmodified_by: one\nmodified_by: two\n---\nDuplicate key body.\n')
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')

    def test_real_command_delivers_open_work_and_names_the_record(self):
        boot = self.boot()['evidence']['current_boot']
        self.assertEqual(['abcd0001'], [row['uid'] for row in boot['open_work']], boot)
        self.assertEqual('partial', boot['current_inventory_status'])
        named = [d for d in boot['diagnostics'] if 'abcd0002' in d]
        self.assertTrue(named, boot['diagnostics'])
        self.assertIn('duplicate', named[0].lower())
        self.assertNotEqual('complete', boot['endpoint'].get('status'))

    def test_negative_without_the_skip_returns_no_open_work(self):
        from lib import orient_boot_current as boot
        with patch.object(boot, '_skipped', _without_skip):
            result = boot.orient_current_boot(self.root, agent='sage', generation='G1').evidence['current_boot']
        self.assertEqual([], result['open_work'])
        self.assertEqual('unavailable', result['current_inventory_status'])
        # Same fixture, cure present: the verdict changes.
        cured = boot.orient_current_boot(self.root, agent='sage', generation='G1').evidence['current_boot']
        self.assertEqual(['abcd0001'], [row['uid'] for row in cured['open_work']])

    def test_unparseable_relationships_withhold_dependencies_not_the_owned_work(self):
        # Real case: metis-owned 62266628 carries `uid: 62266628` unquoted (a YAML int),
        # which the relation normalizer refuses. The work is still hers and still open.
        (self.root/'vault/files/12340001.md').write_text(
            '---\nuid: 12340001\ntitle: Numeric uid work\ntype: task\nstatus: active\nstate: active\nowner: sage\n---\nNumeric.\n')
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')
        boot = self.boot()['evidence']['current_boot']
        self.assertEqual(['12340001', 'abcd0001'], sorted(row['uid'] for row in boot['open_work']), boot['diagnostics'])
        self.assertIn('record 12340001 dependencies withheld', str(boot['diagnostics']))
        self.assertEqual('partial', boot['current_inventory_status'])

    def test_every_skip_is_named_and_listed_in_the_baseline(self):
        from lib import orient_boot_current as boot
        inventory = boot.capture_inventory(self.root, 'sage', '7b921d17')
        self.assertEqual('partial', inventory['status'])
        self.assertEqual(['abcd0001'], inventory['roots'])
        self.assertNotIn('abcd0002', inventory['sources'])
        self.assertEqual(1, len(inventory['diagnostics']), inventory['diagnostics'])
        letter = self.root/'agents/sage/transfers/G1.md'
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        result = boot.capture_retirement_baseline(self.root, 'sage', 'G1', 'agents/sage/transfers/G1.md')
        self.assertEqual('captured', result['status'], result)
        written = json.loads((self.root/result['path']).read_text())['inventory']
        self.assertEqual(['abcd0002'], list(written['withheld']))

    def test_an_unnamed_gap_never_writes_a_baseline(self):
        from lib import orient_boot_current as boot
        (self.root/'vault/files/12340001.md').write_text(
            '---\nuid: 12340001\ntitle: Numeric uid work\ntype: task\nstatus: active\nstate: active\nowner: sage\n---\nNumeric.\n')
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')
        letter = self.root/'agents/sage/transfers/G1.md'
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        result = boot.capture_retirement_baseline(self.root, 'sage', 'G1', 'agents/sage/transfers/G1.md')
        self.assertEqual('unavailable', result['status'])
        self.assertIn('12340001 dependencies withheld', result['reason'])
        self.assertFalse((self.root/'agents/sage/.tropo-capsule/boot-baselines/G1.json').exists())


class IndexAndSourceNormalFormsAgree(BootFixture):
    """Surfaced once c99ca0ee stopped hiding it: `member_of:` empty and an unquoted
    numeric UID in refs read as "scoped metadata changed; rebuild" forever."""

    def setUp(self):
        super().setUp()
        (self.root/'vault/files/abcd0003.md').write_text(
            '---\nuid: abcd0003\ntitle: Dependency note\ntype: note\nstatus: active\nowner: other\n'
            'member_of:\nrefs:\n  - 12345678\n---\nDependency note body.\n')
        # 8adbfb1bfe (whole-source disclosure) declines a source whose structured
        # reference targets are not in the index or not visible to the viewer, so
        # the numeric ref must name a real, visible record for the normal-form
        # check below to reach the comparison it is about.
        (self.root/'vault/files/12345678.md').write_text(
            '---\nuid: 12345678\ntitle: Numeric ref target\ntype: note\nstatus: active\nowner: sage\n---\nTarget body.\n')
        self.work.write_text(self.work.read_text().replace('owner: sage', 'owner: sage\ndepends_on: [abcd0003]'))
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')

    def test_dependency_is_captured_not_reported_changed(self):
        from lib import orient_boot_current as boot
        inventory = boot.capture_inventory(self.root, 'sage', '7b921d17')
        self.assertEqual('complete', inventory['status'], inventory.get('diagnostics'))
        self.assertEqual(['abcd0001', 'abcd0003'], sorted(inventory['sources']))

    def test_negative_raw_comparison_withholds_the_dependency(self):
        from lib import orient_boot_current as boot
        with patch.object(boot, '_scoped_value', lambda field, value: value):
            inventory = boot.capture_inventory(self.root, 'sage', '7b921d17')
        self.assertEqual('partial', inventory['status'])
        self.assertNotIn('abcd0003', inventory['sources'])
        self.assertIn('record abcd0003 skipped at inventory source', str(inventory['diagnostics']))
        self.assertIn('scoped metadata changed', str(inventory['diagnostics']))


class LetterWithoutLineageField(BootFixture):
    """Verification 2: a predecessor that closed without --letter but left transfers/<GEN>.md."""

    def setUp(self):
        super().setUp()
        self.letter = self.root/'agents/sage/transfers/G1.md'
        self.letter.parent.mkdir(parents=True)
        self.letter.write_text('# Handoff\nAuthored in place; closed without --letter.\n')
        self.lineage('retire', '--generation', 'G1')
        rows = [json.loads(line) for line in (self.root/'agents/sage/lineage.jsonl').read_text().splitlines()]
        self.assertNotIn('letter', next(row for row in rows if row['t'] == 'retired'))
        self.lineage('born', '--by', 'fixture')

    def test_real_command_delivers_the_transfers_letter(self):
        boot = self.boot('G2')['evidence']['current_boot']
        self.assertEqual('G1', boot['predecessor_generation'])
        self.assertEqual('available', boot['letter']['status'], boot['letter'])
        self.assertEqual('transfers-file', boot['letter']['basis'])
        self.assertEqual('agents/sage/transfers/G1.md', boot['letter']['path'])
        self.assertIn('closed without --letter', boot['letter']['text'])
        # Honest about the endpoint: the retirement wrote no baseline without a letter.
        self.assertEqual('unavailable', boot['endpoint']['status'])
        self.assertIn('baseline', boot['endpoint']['reason'])

    def test_negative_without_the_fallback_the_letter_is_unavailable(self):
        from lib import orient_boot_current as boot
        original = boot._letter_candidates
        field_only = lambda *args: [c for c in original(*args) if c[0] != 'transfers-file']
        with patch.object(boot, '_letter_candidates', field_only):
            result = boot.orient_current_boot(self.root, agent='sage', generation='G2').evidence['current_boot']
        self.assertEqual('unavailable', result['letter']['status'])
        self.assertEqual('predecessor letter unavailable; the baseline is bound to it', result['endpoint']['reason'])
        cured = boot.orient_current_boot(self.root, agent='sage', generation='G2').evidence['current_boot']
        self.assertEqual('available', cured['letter']['status'])

    def test_missing_transfers_file_names_both_places_looked(self):
        self.letter.unlink()
        letter = self.boot('G2')['evidence']['current_boot']['letter']
        self.assertEqual('unavailable', letter['status'])
        self.assertIn('carries no letter', letter['reason'])
        self.assertIn('agents/sage/transfers/G1.md does not exist', letter['reason'])


class BoundedBootView(BootFixture):
    """Verification 3: the boot section an agent is told to read fits a normal read."""

    def setUp(self):
        super().setUp()
        rows = []
        for seq in range(1, 1201):
            uid = 'evt_bbbbbbbbbbbbbbbb_' + str(seq).zfill(8)
            rows.append(dict(specversion='1.0', id=uid, event_uid=uid, type='tropo.message.sent',
                source='/agents/sender', source_uid='12345678', lifecycle='evergreen',
                time='2099-01-01T00:%02d:%02dZ' % (seq // 60 % 60, seq % 60), subject='7b921d17',
                data={'body': 'addressed activity %d ' % seq + 'x' * 1500, 'reply_required': seq <= 30}))
        folder = self.root/'vault/events/streams'
        folder.mkdir(parents=True, exist_ok=True)
        (folder/'bbbbbbbbbbbbbbbb.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))

    RANKING_TIME = ('--ranking-time', '2099-02-01T00:00:00Z')  # one reference so both outputs compare exactly

    def bounded(self):
        result = self.command('tropo-orient.py', '--root', str(self.root), '--boot', '--as', 'sage',
                              '--generation', 'G1', '--packet', '--bounded', *self.RANKING_TIME)
        return result.stdout

    def test_bounded_view_fits_and_carries_current_boot_and_the_window(self):
        raw = self.bounded()
        self.assertLess(len(raw.encode()), BOUND)
        view = json.loads(raw)
        boot = view['evidence']['current_boot']
        self.assertEqual(['abcd0001'], [row['uid'] for row in boot['open_work']])
        activity = view['evidence']['activity']
        self.assertEqual(1200, activity['total_count'])
        self.assertEqual(30, activity['window']['pending_count'])
        self.assertEqual(20, len(activity['pending']))
        self.assertEqual(30, len(activity['recent']))
        self.assertEqual('evt_bbbbbbbbbbbbbbbb_00001200', activity['recent'][0]['event_id'])
        self.assertEqual(1500 + len('addressed activity 1200 '), activity['recent'][0]['content_truncated_from_chars']['body'])
        self.assertEqual(1200 - 50, view['view']['omitted']['activity_events'])
        self.assertEqual(1, view['view']['current_boot']['open_work_total'])
        self.assertEqual(0, view['view']['omitted']['open_work_rows'])
        self.assertIsNotNone(view['observations']['request_id'])
        # Delivery is recorded exactly as for the full packet (boot-read-report's reader).
        self.assertTrue((self.root/'agents/sage/.tropo-capsule/boot-delivery/G1.json').is_file())

    def test_negative_the_full_packet_does_not_fit_and_keeps_every_field(self):
        full_raw = self.command('tropo-orient.py', '--root', str(self.root), '--boot', '--as', 'sage',
                                '--generation', 'G1', '--packet', *self.RANKING_TIME).stdout
        self.assertGreater(len(full_raw.encode()), BOUND)
        full = json.loads(full_raw)
        self.assertEqual(1200, len(full['evidence']['activity']['events']))
        for field in ('inventory', 'blocks', 'pruning', 'snapshot', 'chunk_mapping'):
            self.assertIn(field, full['evidence'])
        view = json.loads(self.bounded())
        from lib import orient_boot_current as boot
        whole, lean = full['evidence']['current_boot'], view['evidence']['current_boot']
        # One fact, two readers: every current_boot field agrees; open-work rows, the letter and the
        # working position (v1.102 slice f015ead18727: its rows without their two basis tokens) are the
        # named projections (the letter's is held in test_boot_packet_f015f142e521.py, view /2).
        projected = ('open_work', 'letter', 'working_position')
        self.assertEqual({k: v for k, v in whole.items() if k not in projected},
                         {k: v for k, v in lean.items() if k not in projected})
        self.assertEqual([boot._lean_work(row, self.root) for row in whole['open_work']], lean['open_work'])
        self.assertEqual(boot._lean_position(whole['working_position'], 500), lean['working_position'])
        self.assertIn('feature_evidence', whole['open_work'][0])
        self.assertNotIn('feature_evidence', lean['open_work'][0])

    def test_bounded_requires_boot_packet(self):
        refused = self.command('tropo-orient.py', '--root', str(self.root), '--task', 'abcd0001', '--as', 'sage',
                               '--packet', '--bounded', expected=2)
        self.assertIn('--bounded is the boot view; it requires --boot --packet', refused.stderr)


def _rebuild_module():
    spec = importlib.util.spec_from_file_location('rbi_f015cf27fb52', TOOLS/'tropo-rebuild-index.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocsFolderMarkerIsNotIndexed(unittest.TestCase):
    """c99ca0ee's root cause: docs/ enumerated folder chrome that carries uid frontmatter."""

    def setUp(self):
        self.rbi = _rebuild_module()
        self.tmp = tempfile.TemporaryDirectory(prefix='docs-folder-chrome-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        marker = self.root/'docs/.tropo-studio/.tropo-folder.md'
        marker.parent.mkdir(parents=True)
        marker.write_text('---\nuid: c99ca0ee\ntype: project\nstatus: active\ntitle: "docs"\n---\n# docs marker\n')
        (self.root/'docs/.tropo-studio/map.md.tropo.md').write_text('---\nuid: abcd0009\ntype: sidecar\n---\n')
        (self.root/'docs/map.md').write_text('---\nuid: abcd0008\ntype: kb-article\ntitle: Map\n---\n# Map\n')

    def test_collector_and_enumeration_skip_chrome_but_keep_documents(self):
        uids = {row['uid'] for row in self.rbi.collect_docs_records(self.root, None)}
        self.assertEqual({'abcd0008'}, uids)
        self.assertFalse(self.rbi._is_canonical_index_source(Path('docs/.tropo-studio/.tropo-folder.md')))
        self.assertTrue(self.rbi._is_canonical_index_source(Path('docs/map.md')))
        on_disk = {p.relative_to(self.root).as_posix() for p in self.rbi._canonical_source_paths_on_disk(self.root)}
        self.assertIn('docs/map.md', on_disk)
        self.assertNotIn('docs/.tropo-studio/.tropo-folder.md', on_disk)

    def test_negative_without_the_chrome_rule_the_marker_is_indexed(self):
        with patch.object(self.rbi, '_is_docs_folder_chrome', return_value=False):
            uids = {row['uid'] for row in self.rbi.collect_docs_records(self.root, None)}
            self.assertTrue(self.rbi._is_canonical_index_source(Path('docs/.tropo-studio/.tropo-folder.md')))
        self.assertIn('c99ca0ee', uids)


if __name__ == '__main__':
    unittest.main()
