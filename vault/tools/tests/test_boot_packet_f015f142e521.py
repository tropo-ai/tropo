"""f015f142e521: the boot packet delivers when the Studio moves under it, and its view is what an agent reads.

Task f015f142e521, taken by metis-g138 at Mike's word ("Let's improve our boot
packet"). Measured on the real Studio, 2026-09-19: three of eight runs in one
hour returned `ok: false` after 44 to 148 seconds, two because another agent
held the index lock at the re-check and one because a record in scope was saved
while the packet assembled. In a folder several agents share those are ordinary
moments, so the packet is delivered and says what it could not certify.

The second half is the view's size: 90 KB for 66 open-work rows, past what one
Read call returns, a quarter of it chunk uids and an eighth a second copy of a
letter the boot had already read from its file.

The per-UID listing that made the run slow is held in test_governed_path.py
(GovernedListingTests); the parse held across the four scope walks is here.
"""
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from vault.tools.tests.test_orient_adoption import BootFixture

PRINCIPAL = '7b921d17'


class _HeldIndexLock:
    """Another writer: a thread of this process holding the real index lock."""

    def __init__(self, root):
        from lib import index_surfaces
        self._surfaces, self._root = index_surfaces, root
        self._held, self._release = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._hold, daemon=True)

    def _hold(self):
        with self._surfaces.index_write_lock(self._root):
            self._held.set()
            self._release.wait(30)

    def __enter__(self):
        self._thread.start()
        assert self._held.wait(10), 'the fixture writer never got the lock'
        return self

    def __exit__(self, *exc):
        self._release.set()
        self._thread.join(10)


class APacketIsDeliveredWhenTheStudioMovesUnderIt(BootFixture):
    """Item 3, and its sibling found on 2026-09-19: refuse nothing an agent can still read."""

    def orient(self):
        from lib import orient_boot_current as boot
        return boot.orient_current_boot(self.root, agent='sage', generation='G1').evidence['current_boot']

    def test_control_a_quiet_studio_is_complete_and_says_nothing(self):
        result = self.orient()
        self.assertEqual('complete', result['current_inventory_status'], result['diagnostics'])
        self.assertEqual([], result['diagnostics'])
        self.assertEqual((1, 1), (result['inventory_scope']['roots'], result['inventory_scope']['sources']))

    def test_an_empty_inventory_and_a_whole_one_both_read_complete_and_the_counts_tell_them_apart(self):
        """What other state prints `complete`? An agent with nothing open. The scope's counts say so."""
        from lib import orient_boot_current as boot
        self.work.write_text(self.work.read_text().replace('status: active', 'status: closed'))
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')
        empty = boot.orient_current_boot(self.root, agent='sage', generation='G1').evidence['current_boot']
        self.assertEqual('complete', empty['current_inventory_status'])
        self.assertEqual([], empty['open_work'])
        self.assertEqual((0, 0), (empty['inventory_scope']['roots'], empty['inventory_scope']['sources']))

    def test_a_record_saved_while_the_packet_assembles_is_delivered_unverified(self):
        from lib import orient_boot_current as boot
        assemble = boot.oc.assemble_packet

        def another_agent_saves_during_assembly(*args, **kwargs):
            packet = assemble(*args, **kwargs)
            self.work.write_text(self.work.read_text() + 'Saved by a colleague mid-assembly.\n')
            return packet

        with patch.object(boot.oc, 'assemble_packet', another_agent_saves_during_assembly):
            result = self.orient()
        self.assertEqual(['abcd0001'], [row['uid'] for row in result['open_work']],
                         'the open work is what the agent came for; a colleague saving a file must not cost it')
        self.assertEqual('unverified', result['current_inventory_status'])
        self.assertIn('inventory changed while the packet was assembled (sources)', str(result['diagnostics']))
        self.assertEqual('no-predecessor', result['endpoint']['status'])

    def test_an_unverified_inventory_never_answers_the_endpoint(self):
        from lib import orient_boot_current as boot
        self.retire()
        self.lineage('born', '--by', 'fixture')
        assemble = boot.oc.assemble_packet

        def another_agent_saves_during_assembly(*args, **kwargs):
            packet = assemble(*args, **kwargs)
            self.work.write_text(self.work.read_text() + 'Saved mid-assembly.\n')
            return packet

        with patch.object(boot.oc, 'assemble_packet', another_agent_saves_during_assembly):
            result = boot.orient_current_boot(self.root, agent='sage', generation='G2').evidence['current_boot']
        self.assertEqual('unverified', result['current_inventory_status'])
        self.assertEqual('unavailable', result['endpoint']['status'])
        self.assertIn('unverified', result['endpoint']['reason'])

    def test_a_writer_holding_the_lock_at_the_recheck_is_named_and_the_packet_delivered(self):
        from lib import orient_boot_current as boot
        capture, calls = boot.capture_inventory, []

        def the_recheck_meets_a_writer(*args, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                return capture(*args, **kwargs)
            with _HeldIndexLock(self.root):
                return capture(*args, **{**kwargs, 'wait_seconds': 0.3})

        with patch.object(boot, 'capture_inventory', the_recheck_meets_a_writer):
            result = self.orient()
        self.assertEqual(2, len(calls))
        self.assertEqual(['abcd0001'], [row['uid'] for row in result['open_work']])
        self.assertEqual('unverified', result['current_inventory_status'])
        said = str(result['diagnostics'])
        self.assertIn('could not be re-checked before delivery', said)
        self.assertIn(f'the lock file names pid {os.getpid()}', said, 'a wait that gives up names who it waited for')

    def test_the_first_capture_waits_longer_than_the_recheck(self):
        """The open work comes from the first capture, so it outwaits an ordinary index write."""
        from lib import orient_boot_current as boot
        capture, waits = boot.capture_inventory, []

        def recording(*args, **kwargs):
            waits.append(kwargs.get('wait_seconds', 3))
            return capture(*args, **kwargs)

        with patch.object(boot, 'capture_inventory', recording):
            self.orient()
        self.assertEqual(2, len(waits))
        self.assertGreaterEqual(waits[0], 20)
        self.assertLessEqual(waits[1], 3)

    def test_the_retirement_baseline_waits_as_long_as_a_boot_does(self):
        """Written once and create-only: a colleague booting in the same minute must not cost it."""
        from lib import orient_boot_current as boot
        capture, waits = boot.capture_inventory, []

        def recording(*args, **kwargs):
            waits.append(kwargs.get('wait_seconds', 3))
            return capture(*args, **kwargs)

        letter = self.root/'agents/sage/transfers/G1.md'
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        with patch.object(boot, 'capture_inventory', recording):
            result = boot.capture_retirement_baseline(self.root, 'sage', 'G1', 'agents/sage/transfers/G1.md')
        self.assertEqual('captured', result['status'], result)
        self.assertEqual([20], waits)

    def test_the_delivery_receipt_says_when_the_inventory_was_unverified(self):
        from lib import orient_boot_current as boot
        assemble = boot.oc.assemble_packet

        def another_agent_saves_during_assembly(*args, **kwargs):
            packet = assemble(*args, **kwargs)
            self.work.write_text(self.work.read_text() + 'Saved mid-assembly.\n')
            return packet

        with patch.object(boot.oc, 'assemble_packet', another_agent_saves_during_assembly):
            packet = boot.orient_current_boot(self.root, agent='sage', generation='G1')
        receipt = boot.record_boot_delivery(self.root, packet)
        self.assertEqual('unverified', receipt['inventory_status'])
        on_disk = json.loads((self.root/'agents/sage/.tropo-capsule/boot-delivery/G1.json').read_text())
        self.assertEqual('unverified', on_disk['inventory_status'])

    def test_a_capture_that_gives_up_names_the_holder(self):
        from lib import index_surfaces, orient_boot_current as boot
        with _HeldIndexLock(self.root):
            with self.assertRaises(index_surfaces.IndexLockTimeout) as refused:
                boot.capture_inventory(self.root, 'sage', PRINCIPAL, wait_seconds=0.3)
        self.assertIn(f'the lock file names pid {os.getpid()}', str(refused.exception))


class TheInventoryFollowsEdgesOnlyIntoWork(BootFixture):
    """Item 4, ruled by Argus A184 as director: kernel files, documents, tool scripts and memory
    entries are not inventory dependencies; the exclusion is declared, never silent; a broken WORK
    dependency is still loud; and the endpoint comparison is proven to run."""

    def setUp(self):
        super().setUp()
        # A studio memory entry: governed, indexed, read by name at boot, and outside every home the
        # body reader resolves. Five of the twelve records that kept metis-g138's inventory partial
        # on 2026-09-19 were exactly this; the rest were kernel files, a canonical document and a tool.
        pin = self.root/'.tropo-studio/memory/entries/abcd0777.md'
        pin.parent.mkdir(parents=True)
        pin.write_text('---\nuid: abcd0777\ntitle: A crew pin read by name at boot\ntype: memory\nstatus: active\nstate: active\n---\nPin.\n')
        (self.root/'vault/files/abcd0888.md').write_text(
            '---\nuid: abcd0888\ntitle: A work note the task leans on\ntype: note\nstatus: active\nstate: active\n---\nNote body.\n')
        self.work.write_text('---\nuid: abcd0001\ntitle: Scoped quartz work\ntype: task\nstatus: active\nstate: active\n'
                             'owner: sage\nrefs:\n  - abcd0777\n  - abcd0888\n---\nQuartz current complete body.\n')
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')

    def capture(self):
        from lib import orient_boot_current as boot
        return boot.capture_inventory(self.root, 'sage', PRINCIPAL)

    def test_a_memory_entry_is_not_followed_and_the_inventory_says_so(self):
        inventory = self.capture()
        self.assertEqual('complete', inventory['status'], inventory['diagnostics'])
        self.assertIn('abcd0888', inventory['sources'], 'a work dependency is still followed')
        self.assertNotIn('abcd0777', inventory['sources'])
        declared = inventory['excluded_by_design']
        self.assertEqual(1, declared['count'])
        self.assertEqual({'abcd0777': 'studio config or memory entry'}, declared['uids'])
        self.assertIn('not inventoried', declared['rule'])

    def test_every_class_the_ruling_names_and_nothing_that_is_work(self):
        from lib import orient_boot_current as boot
        for path, expected in (('.tropo/boot-digest.md', 'kernel file'), ('docs/tropo-studio-map.md', 'canonical document'),
                               ('vault/tools/tropo-lock-dev-spec.py', 'tool script'),
                               ('.tropo-studio/memory/entries/deb77758.md', 'studio config or memory entry'),
                               ('TROPO-CAPABILITIES.md', 'root document'),
                               ('vault/files/a-brief-abcd0001.md', None), ('vault/playbooks/91d8f2c5.md', None),
                               ('docs/a-task-filed-in-the-wrong-place.md', 'canonical document'),
                               ('vault/capsules/tropo-task.capsule.md', None),
                               ('agents/metis/.tropo-capsule/memory/entries/x.md', None), ('', None)):
            with self.subTest(path=path):
                self.assertEqual(expected, boot._excluded_class({'path': path, 'type': 'note'}))
        for path in ('docs/a-task-filed-in-the-wrong-place.md', 'TROPO-CAPABILITIES.md', '.tropo/x.md', 'vault/tools/x.py'):
            with self.subTest(path=path, type='task'):
                self.assertIsNone(boot._excluded_class({'path': path, 'type': 'task'}),
                                  'work is followed wherever it is filed; the type decides before the path')

    def test_negative_without_the_ruling_the_same_studio_reads_partial(self):
        """The fixture really carries the defect: the cure removed, the kernel file withholds completeness."""
        from lib import orient_boot_current as boot
        with patch.object(boot, '_excluded_class', lambda row: None):
            inventory = self.capture()
        self.assertEqual('partial', inventory['status'])
        self.assertIn('abcd0777', str(inventory['diagnostics']))
        self.assertIn('GOVERNED_SOURCE_UNRESOLVED', str(inventory['diagnostics']))

    def test_complete_with_nothing_excluded_and_complete_with_something_excluded_read_differently(self):
        """What other state prints `complete`? A narrowed scope. The count tells them apart."""
        narrowed = self.capture()
        self.work.write_text(self.work.read_text().replace('  - abcd0777\n', ''))
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')
        whole = self.capture()
        self.assertEqual(('complete', 'complete'), (narrowed['status'], whole['status']))
        self.assertEqual((1, 0), (narrowed['excluded_by_design']['count'], whole['excluded_by_design']['count']))

    def test_a_broken_work_dependency_is_still_loud(self):
        """The exclusion must not absorb real defects: a work record that cannot be read is named."""
        (self.root/'vault/files/abcd0888.md').write_text(
            '---\nuid: abcd0888\ntitle: A work note\ntype: note\nstatus: active\nstatus: closed\n---\nTwo statuses.\n')
        inventory = self.capture()
        self.assertEqual('partial', inventory['status'])
        self.assertIn('abcd0888', str(inventory['diagnostics']))
        self.assertEqual({'abcd0777': 'studio config or memory entry'}, inventory['excluded_by_design']['uids'])

    def test_an_explicit_include_is_followed_whatever_its_class(self):
        from lib import orient_boot_current as boot
        inventory = boot.capture_inventory(self.root, 'sage', PRINCIPAL, include_uids=('abcd0777',))
        self.assertEqual('partial', inventory['status'], 'asked for by name, so it is looked for, and its missing home is said')
        self.assertIn('abcd0777', str(inventory['diagnostics']))
        self.assertEqual({}, inventory['excluded_by_design']['uids'], 'what is followed is not also listed as left out')

    def test_the_endpoint_comparison_runs_for_an_agent_whose_work_cites_a_crew_pin(self):
        """The acceptance the ruling owes: not `complete` and still no comparison, but a comparison with content."""
        from lib import orient_boot_current as boot
        record = self.retire()
        self.assertEqual('captured', record['boot_baseline']['status'], record)
        self.lineage('born', '--by', 'fixture')
        (self.root/'vault/files/abcd0888.md').write_text(
            '---\nuid: abcd0888\ntitle: A work note the task leans on\ntype: note\nstatus: active\nstate: active\n---\nNote body, changed after the retirement.\n')
        result = self.boot('G2')['evidence']['current_boot']
        self.assertEqual('complete', result['current_inventory_status'], result['diagnostics'])
        self.assertEqual('complete', result['endpoint']['status'], result['endpoint'])
        self.assertIn('abcd0888', json.dumps(result['endpoint']), 'the comparison has content: the note that changed is named')
        self.assertEqual(1, result['inventory_scope']['excluded_by_design']['count'])

    def test_negative_without_the_ruling_the_kernel_file_is_listed_as_withheld(self):
        from lib import orient_boot_current as boot
        with patch.object(boot, '_excluded_class', lambda row: None):
            result = boot.capture_retirement_baseline(self.root, 'sage', 'G1', self._letter())
        self.assertEqual('captured', result['status'], result)
        written = json.loads((self.root/result['path']).read_text())['inventory']
        self.assertEqual(['abcd0777'], list(written['withheld']))

    def _letter(self):
        letter = self.root/'agents/sage/transfers/G1.md'
        letter.parent.mkdir(parents=True, exist_ok=True)
        letter.write_text('# Handoff\nA real letter.\n')
        return 'agents/sage/transfers/G1.md'


class TheScopeIsParsedOncePerDistinctFile(BootFixture):
    """One boot walks its scope four times; the strict parser is paid once per distinct content."""

    def test_the_same_bytes_are_parsed_once_and_changed_bytes_again(self):
        from lib import orient_boot_current as boot
        boot._FRONTMATTER_BY_DIGEST.clear()
        parse, parsed = boot.pc.parse_markdown_bytes, []

        def counting(raw, *args, **kwargs):
            parsed.append(raw)
            return parse(raw, *args, **kwargs)

        raw = self.work.read_bytes()
        changed = raw.replace(b'Scoped quartz work', b'Retitled quartz work')
        with patch.object(boot.pc, 'parse_markdown_bytes', counting):
            answers = [boot._frontmatter(raw) for _ in range(4)]
            self.assertEqual('Retitled quartz work', boot._frontmatter(changed)['title'])
            boot._frontmatter(changed)
        self.assertEqual([raw, changed], parsed, 'four walks over the same bytes pay for one parse; changed bytes for one more')
        self.assertTrue(all(answer == answers[0] for answer in answers))

    def test_every_walk_of_a_capture_reads_through_the_held_parse(self):
        """Two scope walks and the inventory: three reads of the owned record, none of them a bare parse."""
        from lib import orient_boot_current as boot
        held, reads = boot._frontmatter, []

        def recording(raw):
            reads.append(raw)
            return held(raw)

        with patch.object(boot, '_frontmatter', recording):
            inventory = boot.capture_inventory(self.root, 'sage', PRINCIPAL)
        self.assertEqual('complete', inventory['status'])
        self.assertEqual(3, reads.count(self.work.read_bytes()))

    def test_a_record_that_does_not_parse_fails_the_same_way_every_walk(self):
        from lib import orient_boot_current as boot
        broken = b'---\nuid: abcd0009\nowner: one\nowner: two\n---\nbody\n'
        for _ in range(2):
            with self.assertRaises(boot.pc.PruningContractError):
                boot._frontmatter(broken)

    def test_a_held_parse_is_not_shared_by_reference(self):
        from lib import orient_boot_current as boot
        raw = self.work.read_bytes()
        first = boot._frontmatter(raw)
        first['owner'] = 'someone-else'
        self.assertEqual('sage', boot._frontmatter(raw)['owner'])


class TheBoundedViewIsWhatAnAgentReads(BootFixture):
    """The size half: what it is, where it is, and a stated count of everything withheld."""

    def setUp(self):
        super().setUp()
        self.letter = self.root/'agents/sage/transfers/G1.md'
        self.letter.parent.mkdir(parents=True)
        self.letter.write_text('# Handoff\n' + 'A long letter the boot has already read from its file. ' * 40 + '\n')
        self.lineage('retire', '--generation', 'G1')
        self.lineage('born', '--by', 'fixture')

    RANKING_TIME = ('--ranking-time', '2099-02-01T00:00:00Z')

    def packet(self, *flags):
        result = self.command('tropo-orient.py', '--root', str(self.root), '--boot', '--as', 'sage',
                              '--generation', 'G2', '--packet', *flags, *self.RANKING_TIME)
        return json.loads(result.stdout)

    def test_the_letter_is_its_path_and_digest_and_the_text_stays_in_the_full_packet(self):
        full, view = self.packet(), self.packet('--bounded')
        whole, lean = full['evidence']['current_boot']['letter'], view['evidence']['current_boot']['letter']
        self.assertIn('already read from its file', whole['text'])
        self.assertNotIn('text', lean)
        self.assertEqual({k: v for k, v in whole.items() if k != 'text'},
                         {k: v for k, v in lean.items() if k != 'text_withheld'})
        self.assertEqual('agents/sage/transfers/G1.md', lean['path'])
        self.assertEqual(len(whole['text']), view['view']['omitted']['letter_text_chars'])
        self.assertIn('read the file at `path`', lean['text_withheld'])

    def test_an_open_work_row_is_what_it_is_and_where_it_is(self):
        full, view = self.packet(), self.packet('--bounded')
        row = view['evidence']['current_boot']['open_work'][0]
        self.assertEqual({'uid': 'abcd0001', 'title': 'Scoped quartz work', 'type': 'task', 'status': 'active',
                          'path': 'vault/files/abcd0001.md'}, row)
        self.assertTrue((self.root/row['path']).is_file(), 'the path opens from the Studio root')
        whole = full['evidence']['current_boot']['open_work'][0]
        for field in ('rank', 'relation', 'source', 'feature_evidence'):
            self.assertIn(field, whole, 'the full packet keeps what the view withholds')
        described = view['view']['current_boot']
        self.assertEqual(['uid', 'title', 'type', 'status', 'path'], described['open_work_fields'])
        self.assertIn('source', described['open_work_withheld'])

    def test_an_unresolved_source_home_is_said_and_a_resolved_one_is_not_repeated(self):
        from lib import orient_boot_current as boot
        resolved = boot._lean_work(dict(uid='u1', title='t', type='task', status='new',
                                        locator=str(self.root/'vault/files/u1.md'), source_home_status='resolved'), self.root)
        self.assertNotIn('source_home_status', resolved)
        lost = boot._lean_work(dict(uid='u2', title='t', type='task', status='new', locator=None,
                                    source_home_status='unresolved'), self.root)
        self.assertEqual('unresolved', lost['source_home_status'])
        self.assertIsNone(lost['path'])
        outside = boot._lean_work(dict(uid='u3', title='t', type='task', status='new', locator='/elsewhere/u3.md'), self.root)
        self.assertEqual('/elsewhere/u3.md', outside['path'])

    def test_the_view_names_all_four_inventory_statuses_and_their_causes(self):
        """argus-a185's condition: a reader is told which cause yields which value, in the packet itself."""
        from lib import orient_boot_current as boot
        view = self.packet('--bounded')
        meanings = view['view']['current_boot']['inventory_status_meanings']
        self.assertEqual({'complete', 'partial', 'unavailable', 'unverified'}, set(meanings))
        self.assertIn('lock was held past the wait', meanings['unavailable'])
        self.assertIn('source changed while the packet assembled', meanings['unverified'])
        self.assertEqual(view['evidence']['current_boot']['current_inventory_status'], view['view']['current_boot']['inventory_status'])
        self.assertEqual(set(meanings), set(boot.INVENTORY_STATUS_MEANINGS))

    def test_chunk_uid_lists_become_counts_and_delivery_facts_stay(self):
        from lib import orient_boot_current as boot
        observations = dict(request_id='r-1', duration_seconds=1.5, usage_feedback=dict(
            status='unavailable', request_id='r-1', governed_chunk_uids=['a', 'b', 'c'], external_chunk_uids=[]))
        lean, withheld = boot._lean_observations(observations)
        self.assertEqual(3, withheld)
        self.assertEqual(dict(status='unavailable', request_id='r-1', governed_chunk_count=3, external_chunk_count=0),
                         lean['usage_feedback'])
        self.assertEqual('r-1', lean['request_id'])
        self.assertEqual(['a', 'b', 'c'], observations['usage_feedback']['governed_chunk_uids'],
                         'the full packet is projected, never edited')
        view = self.packet('--bounded')
        self.assertIsNotNone(view['observations']['request_id'])
        self.assertNotIn('governed_chunk_uids', view['observations'].get('usage_feedback') or {})
        self.assertEqual('orient-boot-bounded/2', view['view']['kind'])


if __name__ == '__main__':
    unittest.main()
