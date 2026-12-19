"""f01559e62309: one withheld record no longer switches off the retirement baseline and the comparison.

Both are written and compared over the records that could be read, with each withheld one named
and left out of both sides. A gap with no name still means no comparison.
"""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[1])]
from vault.tools.tests.test_orient_adoption import BootFixture

PRINCIPAL = '7b921d17'
LETTER = 'agents/sage/transfers/G1.md'


def _record(uid, title, kind='task', extra='', body='Body.'):
    return (f'---\nuid: {uid}\ntitle: {title}\ntype: {kind}\nstatus: active\nstate: active\nowner: sage\n'
            f'{extra}---\n{body}\n')


class Withheld(BootFixture):
    def put(self, uid, text, rebuild=True):
        (self.root/'vault/files'/(uid + '.md')).write_text(text)
        if rebuild:
            self.rebuild()

    def rebuild(self):
        self.command('tropo-rebuild-index.py', '--vault-path', str(self.root), '--apply', '--skip-rehydrate')

    def break_record(self, uid):
        """A duplicate front-matter key: indexed, and unreadable to the strict reader."""
        path = self.root/'vault/files'/(uid + '.md')
        path.write_text(path.read_text().replace('owner: sage\n', 'owner: sage\nmodified_by: a\nmodified_by: b\n'))
        self.rebuild()

    def repair(self, uid):
        path = self.root/'vault/files'/(uid + '.md')
        path.write_text(path.read_text().replace('modified_by: a\nmodified_by: b\n', ''))
        self.rebuild()

    def retire_to_successor(self):
        row = self.retire()
        self.lineage('born', '--by', 'fixture')
        return row

    def baseline(self):
        return json.loads((self.root/'agents/sage/.tropo-capsule/boot-baselines/G1.json').read_text())['inventory']

    def endpoint(self):
        return self.boot('G2')['evidence']['current_boot']['endpoint']

    def in_process_endpoint(self):
        from lib import orient_boot_current as boot
        return boot.orient_current_boot(self.root, agent='sage', generation='G2').evidence['current_boot']['endpoint']


class ARetirementRecordsOverTheRest(Withheld):
    def setUp(self):
        super().setUp()
        self.put('abcd0002', _record('abcd0002', 'Will not parse'))
        self.put('abcd0004', _record('abcd0004', 'Stays'))
        self.put('abcd0005', _record('abcd0005', 'Leaves'))
        self.break_record('abcd0002')

    def test_the_baseline_is_written_and_lists_what_it_withheld_and_why(self):
        row = self.retire()
        self.assertEqual('captured', row['boot_baseline']['status'], row)
        inventory = self.baseline()
        self.assertEqual(['abcd0002'], list(inventory['withheld']))
        self.assertIn('duplicate', inventory['withheld']['abcd0002'].lower())
        self.assertEqual([], inventory['gaps'])
        self.assertNotIn('abcd0002', inventory['sources'])

    def test_the_successor_compares_the_rest_exactly_and_names_the_withheld_record(self):
        self.retire_to_successor()
        self.put('abcd0004', _record('abcd0004', 'Stays', body='Changed body.'), rebuild=False)
        self.put('abcd0006', _record('abcd0006', 'Arrives'), rebuild=False)
        self.put('abcd0005', _record('abcd0005', 'Leaves').replace('status: active', 'status: done'))
        endpoint = self.endpoint()
        self.assertEqual('partial', endpoint['status'], endpoint)
        self.assertEqual(['abcd0002'], endpoint['withheld'])
        self.assertIn('partial: 1 withheld (named)', endpoint['reason'])
        self.assertEqual((['abcd0006'], ['abcd0005'], ['abcd0004']),
                         (endpoint['entered_scope'], endpoint['left_scope'], endpoint['changed']))

    def test_a_whole_inventory_still_reads_complete_and_names_nothing(self):
        self.repair('abcd0002')
        self.retire_to_successor()
        endpoint = self.endpoint()
        self.assertEqual('complete', endpoint['status'], endpoint)
        self.assertNotIn('withheld', endpoint)

    def test_the_orphan_baseline_of_an_interrupted_close_is_accepted_again(self):
        from lib import orient_boot_current as boot
        letter = self.root/LETTER
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        first = boot.capture_retirement_baseline(self.root, 'sage', 'G1', LETTER)
        second = boot.capture_retirement_baseline(self.root, 'sage', 'G1', LETTER)
        self.assertEqual(('captured', 'captured'), (first['status'], second['status']), second)


class AnOrphanBaselineIsReusedOnlyWhileItStillSaysTheSame(Withheld):
    """An interrupted close finds its own baseline on disk. It is never rewritten."""
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Leaned on', kind='note'), rebuild=False)
        self.put('abcd0004', _record('abcd0004', 'Leans', extra='depends_on: [abcd0003]\n'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Will not parse'))
        self.break_record('abcd0002')
        letter = self.root/LETTER
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        self.path = self.root/'agents/sage/.tropo-capsule/boot-baselines/G1.json'
        self.assertEqual('captured', self.capture()['status'])

    def capture(self):
        from lib import orient_boot_current as boot
        return boot.capture_retirement_baseline(self.root, 'sage', 'G1', LETTER)

    def retry_is(self, status):
        before = self.path.read_bytes()
        result = self.capture()
        self.assertEqual(status, result['status'], result)
        self.assertEqual(before, self.path.read_bytes())

    def stored(self, change):
        record = json.loads(self.path.read_text())
        change(record['inventory'])
        self.path.write_text(json.dumps(record))

    def test_unchanged_it_is_reused(self):
        self.retry_is('captured')

    def test_a_new_unnamed_gap_with_the_same_sources_refuses_it(self):
        from lib import orient_boot_current as boot
        relations = boot.work_graph.markdown_relations

        def unreadable(raw, source_locator):
            if source_locator.endswith('abcd0001.md'):
                raise ValueError('relationships cannot be read')
            return relations(raw, source_locator=source_locator)
        with patch.object(boot.work_graph, 'markdown_relations', unreadable):
            current = boot.capture_inventory(self.root, 'sage', PRINCIPAL)
            stored = json.loads(self.path.read_text())['inventory']
            self.assertEqual((stored['sources'], list(stored['withheld'])), (current['sources'], list(current['withheld'])))
            self.assertTrue(current['gaps'])
            self.retry_is('unavailable')

    def test_a_record_withheld_at_the_other_stage_refuses_it(self):
        self.stored(lambda inventory: inventory['withheld'].update(abcd0002='skipped at inventory source: other'))
        self.retry_is('unavailable')

    def test_a_different_wording_at_the_same_stage_does_not(self):
        self.stored(lambda inventory: inventory['withheld'].update(abcd0002='skipped at scope source: reworded'))
        self.retry_is('captured')

    def test_a_different_assignment_refuses_it(self):
        self.stored(lambda inventory: inventory.update(assigned_roots=['abcd0004']))
        self.retry_is('unavailable')

    def test_a_different_path_to_a_dependency_refuses_it(self):
        self.stored(lambda inventory: inventory.update(followed={'abcd0003': ['abcd0001']}))
        self.retry_is('unavailable')

    def test_an_older_complete_baseline_of_a_whole_inventory_is_still_reused(self):
        self.repair('abcd0002')
        self.path.unlink()
        self.assertEqual('captured', self.capture()['status'])
        self.stored(lambda inventory: [inventory.pop(key) for key in ('followed', 'withheld', 'gaps', 'assigned_roots')])
        self.retry_is('captured')


class NeitherSidesWithheldRecordReadsAsAChange(Withheld):
    def setUp(self):
        super().setUp()
        self.put('abcd0002', _record('abcd0002', 'Breaks later'))

    def test_readable_at_retirement_and_broken_at_boot_is_not_left_scope(self):
        self.retire_to_successor()
        self.break_record('abcd0002')
        endpoint = self.endpoint()
        self.assertEqual(('partial', [], []), (endpoint['status'], endpoint['left_scope'], endpoint['changed']), endpoint)
        self.assertEqual(['abcd0002'], endpoint['withheld'])

    def test_broken_at_retirement_and_repaired_at_boot_is_not_entered_scope(self):
        self.break_record('abcd0002')
        self.retire_to_successor()
        self.repair('abcd0002')
        endpoint = self.endpoint()
        self.assertEqual(('partial', [], []), (endpoint['status'], endpoint['entered_scope'], endpoint['changed']), endpoint)
        self.assertEqual(['abcd0002'], endpoint['withheld'])


class AWithheldRecordTheViewerCanNoLongerSee(Withheld):
    def test_it_leaves_no_trace_not_even_a_count(self):
        self.put('abcd0002', _record('abcd0002', 'Breaks, then goes'))
        self.put('abcd0004', _record('abcd0004', 'Stays'))
        for filler in range(8):  # enough rows that losing one is under the index's shrink guard
            self.put(f'abcd01{filler:02d}', _record(f'abcd01{filler:02d}', f'Filler {filler}'), rebuild=False)
        self.rebuild()
        self.break_record('abcd0002')
        self.retire_to_successor()
        (self.root/'vault/files/abcd0002.md').unlink()
        self.rebuild()
        endpoint = self.endpoint()
        self.assertEqual(('complete', []), (endpoint['status'], endpoint['left_scope']), endpoint)
        self.assertNotIn('withheld', endpoint)
        self.assertNotIn('abcd0002', json.dumps(endpoint))


class ARecordSkippedAtCaptureIsWithheldTheSameWay(Withheld):
    """The other stage: a followed note whose index row is behind its source."""
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Leaned on', kind='note'), rebuild=False)
        self.put('abcd0001', self.work.read_text().replace('owner: sage\n', 'owner: sage\ndepends_on: [abcd0003]\n'))
        self.retire_to_successor()
        path = self.root/'vault/files/abcd0003.md'
        path.write_text(path.read_text().replace('status: active', 'status: blocked'))

    def test_it_is_named_and_not_called_left(self):
        endpoint = self.endpoint()
        self.assertEqual(('partial', [], []), (endpoint['status'], endpoint['left_scope'], endpoint['changed']), endpoint)
        self.assertEqual(['abcd0003'], endpoint['withheld'])

    def test_control_without_the_exclusion_it_reads_as_removed(self):
        from lib import orient_boot_current as boot
        with patch.object(boot, '_withheld_endpoints', lambda old, current: (set(), set(), set())):
            endpoint = self.in_process_endpoint()
        self.assertEqual(['abcd0003'], endpoint.get('left_scope'), endpoint)


class ADependencyOfAWithheldRecordIsNotCalledLeft(Withheld):
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Leaned on', kind='note'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Leans', extra='depends_on: [abcd0003]\n'))

    def test_the_dependency_is_excluded_and_said(self):
        self.retire_to_successor()
        self.assertEqual(['abcd0002'], self.baseline()['followed']['abcd0003'])
        self.break_record('abcd0002')
        endpoint = self.endpoint()
        self.assertEqual(('partial', []), (endpoint['status'], endpoint['left_scope']), endpoint)
        self.assertEqual(['abcd0003'], endpoint['followed_only_through_withheld'])

    def test_and_not_called_entered_when_its_record_is_repaired(self):
        self.break_record('abcd0002')
        self.retire_to_successor()
        self.repair('abcd0002')
        endpoint = self.endpoint()
        self.assertEqual(('partial', []), (endpoint['status'], endpoint['entered_scope']), endpoint)
        self.assertEqual(['abcd0003'], endpoint['followed_only_through_withheld'])

    def test_control_a_dependency_really_dropped_still_reads_as_left(self):
        """Nothing withheld on the edge that went: the exclusion must not swallow a real removal."""
        self.put('abcd0007', _record('abcd0007', 'Unrelated, will not parse'))
        self.break_record('abcd0007')
        self.retire_to_successor()
        self.put('abcd0002', _record('abcd0002', 'Leans'))
        endpoint = self.endpoint()
        self.assertEqual(['abcd0003'], endpoint['left_scope'], endpoint)
        self.assertEqual([], endpoint['followed_only_through_withheld'])

    def test_a_baseline_that_cannot_say_who_led_there_is_not_compared(self):
        from lib import orient_boot_current as boot
        self.retire_to_successor()
        self.break_record('abcd0002')
        current = boot.capture_inventory(self.root, 'sage', PRINCIPAL)
        old = {key: value for key, value in self.baseline().items() if key not in ('followed', 'withheld', 'gaps')}
        with self.assertRaisesRegex(ValueError, 'does not say which'):
            boot._withheld_endpoints(old, current)


class ASharedDependencyStaysComparable(Withheld):
    """abcd0003 has two ways in; abcd0008 only through the record that gets withheld."""
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Shared', kind='note'), rebuild=False)
        self.put('abcd0008', _record('abcd0008', 'Exclusive', kind='note'), rebuild=False)
        self.put('abcd0009', _record('abcd0009', 'Other way in', extra='depends_on: [abcd0003]\n'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Leans on both', extra='depends_on: [abcd0003, abcd0008]\n'))

    def change_notes(self):
        for uid, title in (('abcd0003', 'Shared'), ('abcd0008', 'Exclusive')):
            self.put(uid, _record(uid, title, kind='note', body='Changed.'), rebuild=False)
        self.rebuild()

    def test_readable_then_withheld(self):
        self.retire_to_successor()
        self.break_record('abcd0002')
        self.change_notes()
        endpoint = self.endpoint()
        self.assertEqual((['abcd0003'], [], ['abcd0008']), (
            endpoint['changed'], endpoint['left_scope'], endpoint['followed_only_through_withheld']), endpoint)

    def test_withheld_then_readable(self):
        self.break_record('abcd0002')
        self.retire_to_successor()
        self.repair('abcd0002')
        self.change_notes()
        endpoint = self.endpoint()
        self.assertEqual((['abcd0003'], [], ['abcd0008']), (
            endpoint['changed'], endpoint['entered_scope'], endpoint['followed_only_through_withheld']), endpoint)

    def test_a_shared_one_the_readable_record_dropped_is_reported_and_marked_unsure(self):
        self.retire_to_successor()
        self.break_record('abcd0002')
        self.put('abcd0009', _record('abcd0009', 'Other way in'))
        endpoint = self.endpoint()
        self.assertEqual((['abcd0003'], ['abcd0003']),
                         (endpoint['left_scope'], endpoint['may_also_follow_from_withheld']), endpoint)


class ARootThatClosesWhileItsDependentIsWithheld(Withheld):
    """A record can be both owned work and another's dependency; closing it may not take it out of scope."""
    def setUp(self):
        super().setUp()
        self.put('abcd0011', _record('abcd0011', 'Own work and a dependency'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Depends on it', extra='depends_on: [abcd0011]\n'))

    def close_it(self):
        self.put('abcd0011', _record('abcd0011', 'Own work and a dependency').replace('status: active', 'status: done'))

    def test_the_departure_is_reported_and_marked_unsure(self):
        self.retire_to_successor()
        self.break_record('abcd0002')
        self.close_it()
        endpoint = self.endpoint()
        self.assertEqual((['abcd0011'], ['abcd0011'], []), (
            endpoint['left_scope'], endpoint['may_also_follow_from_withheld'],
            endpoint['followed_only_through_withheld']), endpoint)


class ARecordUnreadOnBothSides(Withheld):
    """Its dependencies were never read, so an arrival or departure may be one of them."""
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Shared', kind='note'), rebuild=False)
        self.put('abcd0009', _record('abcd0009', 'Readable way in', extra='depends_on: [abcd0003]\n'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Never readable', extra='depends_on: [abcd0003]\n'))
        self.break_record('abcd0002')

    def check(self, side):
        endpoint = self.endpoint()
        self.assertEqual((['abcd0003'], ['abcd0003']), (endpoint[side], endpoint['may_also_follow_from_withheld']), endpoint)

    def test_a_dropped_dependency_is_marked_unsure(self):
        self.retire_to_successor()
        self.put('abcd0009', _record('abcd0009', 'Readable way in'))
        self.check('left_scope')

    def test_an_added_dependency_is_marked_unsure(self):
        self.put('abcd0009', _record('abcd0009', 'Readable way in'))
        self.retire_to_successor()
        self.put('abcd0009', _record('abcd0009', 'Readable way in', extra='depends_on: [abcd0003]\n'))
        self.check('entered_scope')


class ARecordHiddenByAudienceIsNeverKept(Withheld):
    def test_no_baseline_is_written_so_its_uid_is_not_persisted(self):
        from lib import orient_boot_current as boot
        self.put('abcd0002', _record('abcd0002', 'Hidden'))
        letter = self.root/LETTER
        letter.parent.mkdir(parents=True)
        letter.write_text('# Handoff\nA real letter.\n')
        derive = boot.segment.derive_segment
        hidden = lambda record, root: 'zz-hidden' if record.get('uid') == 'abcd0002' else derive(record, root)
        with patch.object(boot.segment, 'derive_segment', hidden):
            inventory = boot.capture_inventory(self.root, 'sage', PRINCIPAL)
            result = boot.capture_retirement_baseline(self.root, 'sage', 'G1', LETTER)
        self.assertNotIn('abcd0002', inventory['withheld'])
        self.assertEqual('unavailable', result['status'], result)
        self.assertFalse((self.root/'agents/sage/.tropo-capsule/boot-baselines/G1.json').exists())


class AnOlderCompleteBaseline(Withheld):
    """Written before `followed`, `withheld` and `gaps` existed."""
    def setUp(self):
        super().setUp()
        self.put('abcd0003', _record('abcd0003', 'Leaned on', kind='note'), rebuild=False)
        self.put('abcd0004', _record('abcd0004', 'No dependencies'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Leans', extra='depends_on: [abcd0003]\n'))
        self.retire_to_successor()
        self.make_older()

    def make_older(self):
        import hashlib
        path = self.root/'agents/sage/.tropo-capsule/boot-baselines/G1.json'
        record = json.loads(path.read_text())
        for key in ('followed', 'withheld', 'gaps'):
            record['inventory'].pop(key)
        path.write_text(json.dumps(record))
        lineage = self.root/'agents/sage/lineage.jsonl'
        rows = [json.loads(line) for line in lineage.read_text().splitlines()]
        for row in rows:
            if row.get('t') == 'retired':
                row['boot_baseline']['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        lineage.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_a_whole_inventory_compares_as_before(self):
        self.assertEqual('complete', self.endpoint()['status'])

    def test_a_withheld_record_that_hid_nothing_is_compared_over_the_rest(self):
        self.break_record('abcd0004')
        endpoint = self.endpoint()
        self.assertEqual(('partial', ['abcd0004'], []),
                         (endpoint['status'], endpoint['withheld'], endpoint['left_scope']), endpoint)

    def test_a_withheld_record_that_may_hide_a_dependency_says_it_cannot_compare(self):
        self.break_record('abcd0002')
        endpoint = self.endpoint()
        self.assertEqual('unavailable', endpoint['status'], endpoint)
        self.assertIn('does not say which', endpoint['reason'])


class AnUnnamedGapStillStops(Withheld):
    def numeric_uid_work(self):
        """An unquoted numeric uid: the record is delivered, its dependencies are not known."""
        self.put('12340001', _record('12340001', 'Numeric uid work'))

    def test_no_baseline_and_the_reason_names_the_gap(self):
        self.numeric_uid_work()
        row = self.retire()
        self.assertEqual('unavailable', row['boot_baseline']['status'], row)
        self.assertIn('dependencies withheld', row['boot_baseline']['reason'])

    def test_a_boot_with_an_unnamed_gap_does_not_compare(self):
        self.assertEqual('captured', self.retire_to_successor()['boot_baseline']['status'])
        self.numeric_uid_work()
        endpoint = self.endpoint()
        self.assertEqual('unavailable', endpoint['status'], endpoint)


class AnUnnamedGapBesideANamedOne(Withheld):
    def test_the_named_record_does_not_carry_the_unnamed_gap_through(self):
        self.put('12340001', _record('12340001', 'Numeric uid work'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Will not parse'))
        self.break_record('abcd0002')
        row = self.retire()
        self.assertEqual('unavailable', row['boot_baseline']['status'], row)
        self.assertIn('dependencies withheld', row['boot_baseline']['reason'])


class ARecordSkippedAtCaptureStillHadItsDependenciesRead(Withheld):
    def test_a_dependency_it_really_dropped_reads_as_left(self):
        missing = 'refs: [abcd9999]\n'  # a reference to nothing: the source is declined at capture
        self.put('abcd0003', _record('abcd0003', 'Leaned on', kind='note'), rebuild=False)
        self.put('abcd0002', _record('abcd0002', 'Declined', extra=missing + 'depends_on: [abcd0003]\n'))
        self.retire_to_successor()
        self.assertTrue(self.baseline()['withheld']['abcd0002'].startswith('skipped at inventory source'))
        self.put('abcd0002', _record('abcd0002', 'Declined', extra=missing))
        endpoint = self.endpoint()
        self.assertEqual((['abcd0003'], [], ['abcd0002']), (
            endpoint['left_scope'], endpoint['followed_only_through_withheld'], endpoint['withheld']), endpoint)


class NothingReadableIsStillUnavailable(Withheld):
    def test_every_record_withheld_writes_no_baseline(self):
        self.work.write_text(self.work.read_text().replace('owner: sage\n', 'owner: sage\nmodified_by: a\nmodified_by: b\n'))
        self.rebuild()
        row = self.retire()
        self.assertEqual('unavailable', row['boot_baseline']['status'], row)


if __name__ == '__main__':
    unittest.main()
