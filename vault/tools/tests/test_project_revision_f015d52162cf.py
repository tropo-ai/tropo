"""Revision decisions and isolated real-drop classification; CLI/bring integration remains due."""
from tests.test_project_milestone_f015d8ac0dc6 import MilestoneCase
from tests import test_project_inbox_on_activation as fixture
from lib import import_pair
from lib.project_inbox import _tool
from unittest import mock
from lib import project_revisions
import json
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote
import io
import zipfile
import os
import subprocess
import sys


class RevisionClassification(MilestoneCase):
    """Real loose files and ordinary activation; no planted candidate metadata."""

    def setUp(self):
        super().setUp()
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.working.read_bytes())) as source, zipfile.ZipFile(output, 'w') as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == 'docProps/core.xml':
                    data = data.replace(b'</cp:coreProperties>',
                        b'<dc:identifier>synthetic-returned-deck</dc:identifier></cp:coreProperties>')
                target.writestr(item, data)
        self.working.write_bytes(output.getvalue())
        self.activate('R1stable')
        self.assertEqual(fixture.front(self.companion)['hash_function'], 'stable-id')

    def working_surfaces(self):
        return (self.working.read_bytes(), self.companion.read_bytes(),
                import_pair.entry_path(self.root, self.uid).read_bytes(), self.jsonl_rows(self.uid),
                self.sql('SELECT fm_json FROM entries WHERE uid=?', self.uid))

    def project_record(self):
        return import_pair.entry_path(self.root, fixture.PROJECT)

    def returned_deck(self, name='Returned deck.pptx', words='Colleague revision'):
        path = self.project / '01-inbox' / name
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.working.read_bytes())) as source, zipfile.ZipFile(out, 'w') as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == 'ppt/slides/slide1.xml':
                    self.assertIn(b'</a:t>', data)
                    data = data.replace(b'</a:t>', b' ' + words.encode() + b'</a:t>', 1)
                target.writestr(item, data)
        path.write_bytes(out.getvalue())
        return path

    def test_candidate_genuine_return_files_once_during_ordinary_activation(self):
        before = self.working_surfaces()
        returned = self.returned_deck()
        self.assertFalse(self.companion_of(returned).exists())
        self.activate('R2')
        candidate = fixture.front(self.companion_of(returned))
        self.assertNotEqual(candidate['uid'], self.uid)
        self.assertEqual(candidate.get('revision_state'), 'candidate')
        self.assertEqual(candidate['relations'], [{'rel': 'revises', 'to': self.uid}])
        record = fixture.front(import_pair.entry_path(self.root, candidate['uid']))
        indexed = self.jsonl_rows(candidate['uid'])
        sql = [json.loads(row[0]) for row in self.sql('SELECT fm_json FROM entries WHERE uid=?', candidate['uid'])]
        self.assertEqual((len(indexed), len(sql)), (1, 1))
        for surface in (record, indexed[0], sql[0]):
            self.assertEqual(surface['revision_state'], 'candidate')
            self.assertEqual(surface['relations'], candidate['relations'])
        self.assertEqual(self.sql("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='revises'", candidate['uid']),
                         [(self.uid,)])
        self.assertEqual(self.working_surfaces(), before)
        journal = self.project / '.tropo-studio/move-journal.jsonl'
        operations = [json.loads(line) for line in journal.read_text().splitlines()]
        starts = [op for op in operations if op.get('uid') == candidate['uid']]
        self.assertEqual(len(starts), 1)
        self.assertTrue(starts[0]['copy'])
        self.assertEqual(starts[0]['revision_state'], 'candidate')
        self.assertEqual(starts[0]['relations'], candidate['relations'])
        self.activate('R3')
        self.assertEqual(fixture.front(self.companion_of(returned))['uid'], candidate['uid'])
        self.assertEqual(len(self.jsonl_rows(candidate['uid'])), 1)
        self.assertEqual(self.working_surfaces(), before)

    def test_explicit_mark_refuses_self_milestone_version_chosen_and_other_project(self):
        from lib import pair_move
        milestone_uid = json.loads(self.milestone())['uid']
        returned = self.returned_deck()
        self.activate('R2returned')
        chosen_uid = fixture.front(self.companion_of(returned))['uid']
        promoted = project_revisions.decide(self.root, 'current', self.uid,
                                           candidate_uid=chosen_uid, slug='researcher')
        walker = _tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(self.root)
        other = self.sibling / '01-inbox/Summer speaker.pptx'
        folder, action = walker._ensure_import_folder(self.root, other.parent, owner='researcher')
        walker._create_import_pair(self.root, other, self.companion_of(other), folder, action,
                                   owner='researcher', work_project=fixture.SIBLING)
        other_uid = fixture.front(self.companion_of(other))['uid']
        for label, uid in [('self', self.uid), ('milestone', milestone_uid),
                           ('version', promoted['version_uid']), ('chosen', chosen_uid), ('other', other_uid)]:
            with self.subTest(label=label):
                before = fixture.snapshot(self.projects)
                with self.assertRaises(ValueError):
                    pair_move.mark_revision(self.root, uid, self.uid, actor='researcher')
                self.assertEqual(fixture.snapshot(self.projects), before)

    def test_candidate_filing_interruption_replays_same_copy_uid(self):
        from lib import pair_move, project_inbox
        returned = self.returned_deck()
        real = pair_move.append
        def interrupted(path, value):
            if path.name == 'move-journal.jsonl' and value.get('done'):
                raise RuntimeError('pair filed before closing the copy operation')
            return real(path, value)
        with mock.patch.object(pair_move, 'append', interrupted):
            with self.assertRaises(RuntimeError):
                project_inbox.file_drops(self.root, 'researcher', 'candidate-fault')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        journal = self.project / '.tropo-studio/move-journal.jsonl'
        operations = pair_move.open_operations(journal)
        self.assertEqual([op['uid'] for op in operations.values()], [candidate_uid])
        # Simulate the derived projection missing after authoritative sidecar
        # placement. Replay must restore its state, not mint or downgrade it.
        import_pair.entry_path(self.root, candidate_uid).unlink()
        self.activate('R3retry')
        self.assertFalse(pair_move.open_operations(journal))
        self.assertEqual(fixture.front(self.companion_of(returned))['uid'], candidate_uid)
        self.assertEqual(len(self.jsonl_rows(candidate_uid)), 1)
        recovered = fixture.front(import_pair.entry_path(self.root, candidate_uid))
        self.assertEqual(recovered['revision_state'], 'candidate')
        self.assertEqual(recovered['relations'], [{'rel': 'revises', 'to': self.uid}])

    def test_candidate_same_name_markdown_uses_disk_bytes(self):
        self.working = self.project / 'Notes.md'
        self.working.write_text('The working notes')
        self.activate('R2notes')
        self.companion = self.companion_of(self.working)
        self.uid = fixture.front(self.companion)['uid']
        before = self.working_surfaces()
        returned = self.project / '01-inbox/Notes.md'
        returned.write_text('The revised notes')
        self.activate('R3notes')
        candidate = fixture.front(self.companion_of(returned))
        self.assertEqual(candidate['revision_state'], 'candidate')
        self.assertEqual(candidate['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertEqual(self.working_surfaces(), before)

    def test_explicit_identical_return_is_still_a_copy(self):
        before = self.working_surfaces()
        returned = self.project / '01-inbox/Identical return.pptx'
        shutil.copyfile(self.working, returned)
        self.activate('R2copy')
        copied = fixture.front(self.companion_of(returned))
        self.assertNotIn('revision_state', copied)
        self.assertEqual(copied['relations'], [{'rel': 'copy_of', 'to': self.uid}])
        self.assertEqual(self.working_surfaces(), before)

    def test_candidate_ignores_milestone_version_and_chosen_candidate(self):
        milestone = json.loads(self.milestone())
        first = self.returned_deck()
        self.activate('R2first')
        self.assertEqual(fixture.front(self.companion_of(first)).get('revision_state'), 'candidate')
        first_uid = fixture.front(self.companion_of(first))['uid']
        result = project_revisions.decide(self.root, 'current', self.uid, candidate_uid=first_uid, slug='researcher')
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, result['version_uid']))['version_role'], 'version')
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, milestone['uid']))['version_role'], 'milestone')
        before = self.working_surfaces()
        second = self.returned_deck()
        self.activate('R3second')
        candidate = fixture.front(self.companion_of(second))
        self.assertNotEqual(candidate['uid'], first_uid)
        self.assertEqual(candidate['revision_state'], 'candidate')
        self.assertEqual(candidate['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertEqual(self.working_surfaces(), before)

    def test_explicit_unchanged_copy_then_edited_return_waits_for_choice(self):
        from lib import pair_move
        original = self.working.read_bytes()
        second = self.project / '01-inbox/Second working.pptx'
        shutil.copyfile(self.working, second)
        self.activate('R2duplicate')
        copied = fixture.front(self.companion_of(second))
        second_uid = copied['uid']
        self.assertEqual(copied['relations'], [{'rel': 'copy_of', 'to': self.uid}])
        self.assertNotIn('revision_state', copied)
        self.assertEqual(second.read_bytes(), original)
        returned = self.returned_deck()
        returned_bytes = returned.read_bytes()
        receipt = self.activate('R3ambiguous')
        candidate = fixture.front(self.companion_of(returned))
        self.assertNotIn('revision_state', candidate)
        self.assertEqual(candidate.get('relations', []), [])
        line = next(line for line in receipt.splitlines() if 'may revise' in line)
        self.assertIn(self.uid, line)
        self.assertIn(second_uid, line)
        self.assertIn(' revision ', line)
        self.assertNotIn(' relink ', line)
        self.assertEqual(self.working.read_bytes(), original)
        self.assertEqual(second.read_bytes(), original)
        pair_move.mark_revision(self.root, candidate['uid'], self.uid, actor='researcher')
        self.assertEqual(fixture.front(self.companion_of(returned))['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertEqual(self.working.read_bytes(), original)
        self.assertEqual(second.read_bytes(), original)
        project_revisions.decide(self.root, 'current', self.uid, candidate_uid=candidate['uid'], slug='researcher')
        self.assertEqual(self.working.read_bytes(), returned_bytes)
        self.assertEqual(second.read_bytes(), original)

    def test_explicit_independently_edited_copy_remains_a_working_choice(self):
        second = self.project / '01-inbox/Second working.pptx'
        shutil.copyfile(self.working, second)
        self.activate('R2copy')
        second_uid = fixture.front(self.companion_of(second))['uid']
        self.returned_deck(second.name, words='Independent working edit')
        self.activate('R3independent')
        self.assertNotEqual(second.read_bytes(), self.working.read_bytes())
        self.assertEqual(fixture.front(self.companion_of(second))['relations'], [{'rel': 'copy_of', 'to': self.uid}])
        returned = self.returned_deck(words='A different colleague edit')
        receipt = self.activate('R4ambiguous')
        metadata = fixture.front(self.companion_of(returned))
        self.assertNotIn('revision_state', metadata)
        self.assertEqual(metadata.get('relations', []), [])
        line = next(line for line in receipt.splitlines() if 'may revise' in line)
        self.assertIn(self.uid, line)
        self.assertIn(second_uid, line)

    def test_explicit_mark_refuses_to_strand_a_waiting_revision(self):
        from lib import pair_move
        returned = self.returned_deck()
        alternative = self.project / '01-inbox/Independent.txt'
        alternative.write_text('Independent working file')
        self.activate('R2waiting')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        target_uid = fixture.front(self.companion_of(alternative))['uid']
        before = (fixture.snapshot(self.project), fixture.snapshot(self.studio.files), self.working_surfaces())
        with self.assertRaisesRegex(ValueError, 'already has revisions'):
            pair_move.mark_revision(self.root, self.uid, target_uid, actor='researcher')
        self.assertEqual((fixture.snapshot(self.project), fixture.snapshot(self.studio.files), self.working_surfaces()), before)
        self.assertEqual(fixture.front(self.companion_of(returned))['relations'], [{'rel': 'revises', 'to': self.uid}])
        project_revisions.decide(self.root, 'current', self.uid, candidate_uid=candidate_uid, slug='researcher')

    def test_explicit_ambiguity_counts_hidden_working_match_without_naming_it(self):
        from tests.test_project_milestone_f015d8ac0dc6 import TwoReaders, PRIVILEGED, ORDINARY, RESEARCHER
        from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
        hidden = self.project / '01-inbox/Private working.pptx'
        shutil.copyfile(self.working, hidden)
        self.activate('R2hidden')
        hidden_uid = fixture.front(self.companion_of(hidden))['uid']
        TwoReaders.share_the_project(self)
        TwoReaders.install_two_readers(self)
        import_pair.patch_location(import_pair.entry_path(self.root, self.uid), {'extraction_scope': 'ship'})
        _install_on_disk(self.root, [_group('deadbeef', 'private', members=[PRIVILEGED], owner=PRIVILEGED)],
                         [_claim(PRIVILEGED), _claim(ORDINARY), _claim(RESEARCHER)], private_uid='deadbeef')
        _tool('tropo-project')._freshen(self.root, self.uid)
        _tool('tropo-project')._freshen(self.root, fixture.PROJECT)
        from lib import pair_move
        seen = pair_move.visible(self.root, 'researcher', pair_move.indexed_pairs(self.root))
        self.assertIn(self.uid, seen)
        self.assertNotIn(hidden_uid, seen)
        returned = self.returned_deck()
        receipt = self.activate('R3hidden')
        metadata = fixture.front(self.companion_of(returned))
        self.assertNotIn('revision_state', metadata)
        self.assertEqual(metadata.get('relations', []), [])
        line = next(line for line in receipt.splitlines() if 'may revise' in line)
        self.assertIn(self.uid, line)
        self.assertNotIn(hidden_uid, line)
        self.assertNotIn(' relink ', line)

    def test_explicit_mark_ordinary_draft_through_unregistered_entry(self):
        from lib import pair_move
        draft = self.project / '01-inbox/Renamed draft.txt'
        draft.write_text('Person explicitly identifies this revision')
        self.activate('R2draft')
        uid = fixture.front(self.companion_of(draft))['uid']
        before = self.working_surfaces()
        result = pair_move.mark_revision(self.root, uid, self.uid, actor='researcher')
        self.assertEqual(result['revision_state'], 'candidate')
        for path in (self.companion_of(draft), import_pair.entry_path(self.root, uid)):
            metadata = fixture.front(path)
            self.assertEqual(metadata['revision_state'], 'candidate')
            self.assertEqual(metadata['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertEqual(self.working_surfaces(), before)
class Decisions(MilestoneCase):
    def setUp(self):
        super().setUp()
        self.candidate = self.project / '01-inbox/Returned.txt'
        self.candidate.write_text('The returned revision')
        self.activate('R2')
        self.candidate_sidecar = self.companion_of(self.candidate)
        self.candidate_uid = fixture.front(self.candidate_sidecar)['uid']
        cli = _tool('tropo-project')
        for path in (self.candidate_sidecar, import_pair.entry_path(self.root, self.candidate_uid)):
            import_pair.patch_location(path, {'revision_state': 'candidate',
                'relations': [{'rel': 'revises', 'to': self.uid}]})
        cli._freshen(self.root, self.candidate_uid)

    def decide(self, verb='current', **kwargs):
        from lib import project_revisions
        return project_revisions.decide(self.root, verb, self.uid if verb == 'current' else self.candidate_uid,
            candidate_uid=self.candidate_uid if verb == 'current' else None, slug='researcher', **kwargs)

    def test_current_preserves_prior_bytes_and_moves_candidate(self):
        before = self.working.read_bytes()
        old_folder = fixture.front(self.candidate_sidecar)['member_of'][0]
        receipt = self.decide()
        self.assertEqual(receipt['working'], self.working.relative_to(self.root).as_posix())
        self.assertEqual(self.working.read_bytes(), b'The returned revision')
        self.assertEqual((self.root / receipt['version']).read_bytes(), before)
        self.assertFalse(self.candidate.exists())
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, self.candidate_uid))['revision_state'], 'chosen')
        self.assertEqual(fixture.front(self.companion)['uid'], self.uid)
        moved = fixture.front(import_pair.entry_path(self.root, self.candidate_uid))
        self.assertEqual(moved['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertIn(fixture.PROJECT, moved['member_of'])
        self.assertNotIn(old_folder, moved['member_of'])
        self.assertNotIn(self.candidate_uid, import_pair.entry_path(self.root, old_folder).read_text())
        self.assertIn(self.candidate_uid, self.project_record().read_text())

    def test_decline_changes_only_state(self):
        before = self.working.read_bytes()
        self.decide('decline')
        self.assertEqual(self.working.read_bytes(), before)
        self.assertTrue(self.candidate.exists())
        self.assertEqual(fixture.front(self.candidate_sidecar)['revision_state'], 'declined')

    def test_fault_each_journal_boundary_resumes(self):
        for point in ('version', 'swap', 'chosen', 'move', 'move-record'):
            with self.subTest(point=point):
                with mock.patch.object(project_revisions, '_fault', side_effect=lambda p: (_ for _ in ()).throw(RuntimeError(p)) if p == point else None):
                    with self.assertRaises(RuntimeError):
                        self.decide()
        receipt = self.decide()
        self.assertEqual(self.working.read_bytes(), b'The returned revision')
        self.assertFalse(self.candidate.exists())
        self.assertEqual((self.root / receipt['candidate']).read_bytes(), self.working.read_bytes())

    def test_refuse_declined_without_writes(self):
        self.decide('decline')
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'declined'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_refuse_no_authority_even_with_audience_flag(self):
        before = fixture.snapshot(self.project)
        with self.assertRaises(ValueError):
            project_revisions.decide(self.root, 'current', self.uid, candidate_uid=self.candidate_uid,
                                     slug=fixture.PROJECT, confirm_audience=True)
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_frozen_version_refuses_refresh(self):
        receipt = self.decide()
        version = self.root / receipt['version']
        version.write_bytes(b'changed preserved version')
        from lib.import_apply import refresh_source, MilestoneChanged
        with self.assertRaisesRegex(MilestoneChanged, 'earlier version changed'):
            refresh_source(self.root, version, _tool('tropo-import-walker'), lambda *a: 0, actor='researcher')

    def test_current_keeps_presented_milestone_and_later_working_edits(self):
        marked = json.loads(self.milestone())
        presented = self.working.read_bytes()
        self.working.write_bytes(b'Working edits after presentation')
        receipt = self.decide()
        self.assertEqual((self.root / marked['milestone']).read_bytes(), presented)
        self.assertEqual((self.root / receipt['version']).read_bytes(), b'Working edits after presentation')

    def test_same_day_second_return_preserves_both_versions(self):
        original = self.working.read_bytes()
        def promote():
            try:
                return self.decide()
            except Exception as exc:
                self.fail(f'ordinary promotion failed: {exc}')
        with mock.patch.object(project_revisions, 'datetime') as clock:
            clock.now.return_value.strftime.return_value = '2026-12-03 1200'
            first = promote()
            self.candidate.write_text('Second returned revision')
            self.activate('R3')
            self.candidate_uid = fixture.front(self.candidate_sidecar)['uid']
            for path in (self.candidate_sidecar, import_pair.entry_path(self.root, self.candidate_uid)):
                import_pair.patch_location(path, {'revision_state': 'candidate',
                    'relations': [{'rel': 'revises', 'to': self.uid}]})
            _tool('tropo-project')._freshen(self.root, self.candidate_uid)
            second = promote()
        self.assertNotEqual(first['version_uid'], second['version_uid'])
        self.assertNotEqual(first['candidate'], second['candidate'])
        self.assertIn('(2)', second['version'])
        self.assertEqual((self.root / first['version']).read_bytes(), original)
        self.assertEqual((self.root / second['version']).read_bytes(), b'The returned revision')
        self.assertEqual(self.working.read_bytes(), b'Second returned revision')

    def test_fault_third_digest_refuses_without_overwrite(self):
        with mock.patch.object(project_revisions, '_fault', side_effect=RuntimeError('stop')):
            with self.assertRaises(RuntimeError):
                self.decide()
        self.working.write_bytes(b'A third value')
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'revision remains open.*explicit recovery review'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))
        self.assertTrue(project_revisions.open_targets(self.project, self.root))

    def test_refuse_locked_project(self):
        import_pair.patch_location(import_pair.entry_path(self.root, fixture.PROJECT), {'status': 'locked'})
        before = fixture.snapshot(self.project)
        with self.assertRaises(ValueError):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_board_waiting_then_earlier_version_apart_from_milestone(self):
        renderer = _tool('81e168d6')
        renderer.render_local_board(self.root, fixture.PROJECT)
        board = self.project / (self.project.name + '-board.md')
        self.assertIn('Waiting candidate:', board.read_text())
        self.decide()
        renderer.render_local_board(self.root, fixture.PROJECT)
        self.assertNotIn('Waiting candidate:', board.read_text())
        self.assertIn('Earlier version:', board.read_text())
        self.assertNotIn('— milestone', board.read_text())

    def test_audience_private_candidate_needs_acknowledgement_not_permission(self):
        from tests.test_project_milestone_f015d8ac0dc6 import TwoReaders
        TwoReaders.share_the_project(self)
        TwoReaders.install_two_readers(self)
        import_pair.patch_location(import_pair.entry_path(self.root, self.uid), {'extraction_scope': 'ship'})
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'confirm audience'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))
        result = self.decide(confirm_audience=True)
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, result['version_uid']))['extraction_scope'], 'ship')

    def project_record(self):
        return self.studio.files / f'{fixture.PROJECT}.md'

    def interrupt_at(self, point):
        with mock.patch.object(project_revisions, '_fault', side_effect=lambda p:
                (_ for _ in ()).throw(RuntimeError(p)) if p == point else None):
            with self.assertRaises(RuntimeError):
                self.decide()

    def test_fault_after_working_companion_before_record(self):
        real = import_pair.patch_location
        def interrupted(path, updates, **kwargs):
            real(path, updates, **kwargs)
            if path == self.companion and 'content_sha256' in updates:
                raise RuntimeError('companion placed')
        with mock.patch.object(import_pair, 'patch_location', side_effect=interrupted):
            with self.assertRaises(RuntimeError):
                self.decide()
        receipt = self.decide()
        for uid, path in ((self.uid, self.working), (receipt['version_uid'], self.root / receipt['version']),
                          (self.candidate_uid, self.root / receipt['candidate'])):
            self.assert_surfaces(uid, path)

    def assert_surfaces(self, uid, path):
        front = fixture.front(self.companion_of(path))
        record = fixture.front(import_pair.entry_path(self.root, uid))
        rows = self.jsonl_rows(uid)
        sql = [json.loads(row[0]) for row in self.sql('SELECT fm_json FROM entries WHERE uid=?', uid)]
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(sql), 1)
        for surface in (front, record, rows[0], sql[0]):
            self.assertEqual(surface['uid'], uid)
            self.assertEqual(surface['original_path'], path.relative_to(self.root).as_posix())
            self.assertEqual(surface['content_sha256'], project_revisions._digest(path))

    def test_fault_retry_rechecks_project_lock_and_other_holds(self):
        self.interrupt_at('swap')
        project_record = self.project_record()
        import_pair.patch_location(project_record, {'status': 'locked'})
        before = fixture.snapshot(self.project)
        with self.assertRaises(ValueError):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))
        import_pair.patch_location(project_record, {'status': 'active'})
        from lib import held_paths
        def another(home, root, actor):
            return {self.working.relative_to(root).as_posix(): 'another operation'}
        with mock.patch.object(held_paths, '_sources', return_value=(another,)):
            with self.assertRaisesRegex(ValueError, 'held'):
                self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))
        self.decide()

    def test_fault_retry_finder_rename_uses_current_uid_path(self):
        self.interrupt_at('version')
        renamed = self.working.with_name('Renamed working.pptx')
        renamed_companion = self.companion_of(renamed)
        self.working.rename(renamed)
        self.companion.rename(renamed_companion)
        self.activate('R3')
        self.working, self.companion = renamed, renamed_companion
        receipt = self.decide()
        self.assert_surfaces(self.uid, renamed)
        self.assertEqual(renamed.read_bytes(), b'The returned revision')
        self.assertIn('Guest speaker — before', receipt['version'])

    def test_refuse_wrong_working_relation(self):
        for path in (self.candidate_sidecar, import_pair.entry_path(self.root, self.candidate_uid)):
            import_pair.patch_location(path, {'relations': [{'rel': 'revises', 'to': fixture.PROJECT}]})
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'does not revise'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_current_taken_names_use_next_and_keep_stranger_bytes(self):
        with mock.patch.object(project_revisions, 'datetime') as clock:
            clock.now.return_value.strftime.return_value = '2026-12-03 1200'
            occupied = self.project / 'Guest speaker — before 2026-12-03 1200.pptx'
            occupied.write_bytes(b'A stranger')
            returned = self.project / 'Returned — returned 2026-12-03 1200.txt'
            returned.write_bytes(b'Another stranger')
            receipt = self.decide()
        self.assertIn('(2)', receipt['version'])
        self.assertIn('(2)', receipt['candidate'])
        self.assertEqual(occupied.read_bytes(), b'A stranger')
        self.assertEqual(returned.read_bytes(), b'Another stranger')

    def test_fault_retry_rechecks_binding(self):
        self.interrupt_at('chosen')
        for path in (self.studio.files / 'aaaa00000043.md', self.root / 'vault/agents/aaaa00000044.md'):
            import_pair.patch_location(path, {'member_of': ['aaaa00000043']})
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'bound writable'):
            self.decide(confirm_audience=True)
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_fault_retry_visibility_loss_refuses_without_candidate_name(self):
        self.interrupt_at('swap')
        from tests.test_project_milestone_f015d8ac0dc6 import TwoReaders, PRIVILEGED, ORDINARY, RESEARCHER
        from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
        TwoReaders.share_the_project(self)
        TwoReaders.install_two_readers(self)
        import_pair.patch_location(import_pair.entry_path(self.root, self.uid), {'extraction_scope': 'ship'})
        _install_on_disk(self.root, [_group('deadbeef', 'private', members=[PRIVILEGED], owner=PRIVILEGED)],
                         [_claim(PRIVILEGED), _claim(ORDINARY), _claim(RESEARCHER)], private_uid='deadbeef')
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, '^file is unavailable to this actor$'):
            self.decide(confirm_audience=True)
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_board_hides_candidate_outside_project_audience(self):
        from tests.test_project_milestone_f015d8ac0dc6 import TwoReaders
        TwoReaders.share_the_project(self)
        TwoReaders.install_two_readers(self)
        import_pair.patch_location(import_pair.entry_path(self.root, self.uid), {'extraction_scope': 'ship'})
        _tool('81e168d6').render_local_board(self.root, fixture.PROJECT)
        board = (self.project / (self.project.name + '-board.md')).read_text()
        self.assertNotIn('Waiting candidate:', board)
        self.assertNotIn('Returned.txt', board)

    def test_candidate_writer_and_full_render_keep_state(self):
        walker = _tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(self.root)
        source = self.project / '01-inbox/Another return.txt'
        source.write_text('Another return')
        sidecar = self.companion_of(source)
        walker._create_import_pair(self.root, source, sidecar, fixture.front(self.candidate_sidecar)['member_of'][0],
            'existing', owner='researcher', work_project=fixture.PROJECT,
            relations=[{'rel': 'revises', 'to': self.uid}], revision_state='candidate')
        from lib.import_apply import milestone_fields
        front = fixture.front(sidecar)
        self.assertEqual(front['revision_state'], 'candidate')
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, front['uid']))['revision_state'], 'candidate')
        self.assertEqual(milestone_fields(front)['revision_state'], 'candidate')
        preserved = dict(front, version_role='version', derived_from=self.uid)
        self.assertEqual(milestone_fields(preserved)['version_role'], 'version')

    def test_frozen_version_is_not_a_milestone(self):
        receipt = self.decide()
        cli = _tool('tropo-project')
        from lib import project_milestones
        index = _tool('81e168d6').source_index(self.root)
        actor, slug = cli.actor_identity(self.root, 'researcher', index)
        with self.assertRaisesRegex(ValueError, 'not a milestone'):
            project_milestones.verify(self.root, receipt['version_uid'], actor, index)
        with self.assertRaisesRegex(ValueError, 'frozen'):
            project_milestones.mark(self.root, receipt['version_uid'], 'presented', actor, slug, index,
                                    require_writable=cli.require_writable, freshen=cli._freshen)

    def test_audience_partly_overlapping_groups_are_narrower(self):
        from tests.test_b4a_audience_integration import _claim, _group, _install_on_disk
        from lib.viewer_projection import ViewerProjection, SourceGraphSource
        readers = ['aaaa00000044', 'aaaa00000244', 'bbbb00000044']
        _install_on_disk(self.root, [
            _group('deadbeef', 'private', members=readers[:2], owner=readers[0]),
            _group('feedface', 'reviewers', members=[readers[0], readers[2]], owner=readers[0])],
            [_claim(uid) for uid in readers], private_uid='deadbeef')
        projection = ViewerProjection.from_repo_root(self.root, graph=SourceGraphSource(self.root))
        # Synthetic segment assignment isolates the subset question while the
        # installed signed group authority performs the real reader comparison.
        with mock.patch.object(ViewerProjection, 'from_repo_root', return_value=projection), \
             mock.patch.object(projection, '_segment_of', side_effect=['deadbeef', 'feedface']):
            self.assertTrue(project_revisions._narrower(self.root, {'uid': self.uid}, {'uid': self.candidate_uid}))

    def test_current_outside_inbox_keeps_versions_beside_working_file(self):
        target = self.project / self.working.name
        target_companion = self.companion_of(target)
        self.working.rename(target)
        self.companion.rename(target_companion)
        self.activate('R3')
        self.working, self.companion = target, target_companion
        result = self.decide()
        self.assertEqual((self.root / result['version']).parent, target.parent)
        self.assertEqual((self.root / result['candidate']).parent, target.parent)
        self.assert_surfaces(self.uid, target)

    def test_refuse_chosen_candidate_before_writes(self):
        self.decide()
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'chosen'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_refuse_mounted_working_file_before_writes(self):
        for path in (self.companion, import_pair.entry_path(self.root, self.uid)):
            import_pair.patch_location(path, {'mount_uid': 'aaaa00000099'})
        before = fixture.snapshot(self.project)
        with self.assertRaises(ValueError):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_board_links_resolve_after_whole_studio_move(self):
        self.milestone()
        self.decide()
        _tool('81e168d6').render_local_board(self.root, fixture.PROJECT)
        board = self.project / (self.project.name + '-board.md')
        with tempfile.TemporaryDirectory() as scratch:
            moved = Path(scratch) / 'moved studio'
            shutil.copytree(self.root, moved)
            relocated = moved / board.relative_to(self.root)
            links = re.findall(r'\]\(([^)]+)\)', relocated.read_text())
            self.assertTrue(links)
            for link in links:
                self.assertTrue((relocated.parent / unquote(link)).is_file(), link)

    def test_decline_recovers_after_authoritative_sidecar_write(self):
        real = import_pair.patch_location
        def interrupted(path, updates, **kwargs):
            real(path, updates, **kwargs)
            if path == self.candidate_sidecar and updates.get('revision_state') == 'declined':
                raise RuntimeError('declined sidecar placed')
        with mock.patch.object(import_pair, 'patch_location', side_effect=interrupted):
            with self.assertRaises(RuntimeError):
                self.decide('decline')
        self.decide('decline')
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, self.candidate_uid))['revision_state'], 'declined')
        self.assertEqual(self.jsonl_rows(self.candidate_uid)[0]['revision_state'], 'declined')

    def test_fault_move_after_original_unlink_removes_only_owned_companion(self):
        real = Path.unlink
        def interrupted(path, *args, **kwargs):
            real(path, *args, **kwargs)
            if path == self.candidate:
                raise RuntimeError('old original removed')
        with mock.patch.object(Path, 'unlink', interrupted):
            with self.assertRaises(RuntimeError):
                self.decide()
        self.assertTrue(self.candidate_sidecar.exists())
        receipt = self.decide()
        self.assertFalse(self.candidate_sidecar.exists())
        self.assert_surfaces(self.candidate_uid, self.root / receipt['candidate'])

    def test_refuse_milestone_or_version_as_working_file(self):
        from lib import project_milestones
        for role in ('milestone', 'version'):
            with self.subTest(role=role):
                for path in (self.companion, import_pair.entry_path(self.root, self.uid)):
                    import_pair.patch_location(path, {'version_role': role})
                before = fixture.snapshot(self.project)
                with self.assertRaisesRegex(ValueError, 'not a working file'):
                    self.decide()
                self.assertEqual(before, fixture.snapshot(self.project))

    def test_decline_refuses_an_ordinary_working_file_without_writes(self):
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'not a waiting revision candidate'):
            project_revisions.decide(self.root, 'decline', self.uid, slug='researcher')
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_board_candidates_and_versions_are_not_duplicate_top_level_records(self):
        renderer = _tool('81e168d6')
        board = self.project / (self.project.name + '-board.md')
        renderer.render_local_board(self.root, fixture.PROJECT)
        self.assertEqual(sum('Returned.txt]' in line for line in board.read_text().splitlines()), 1)
        receipt = self.decide()
        renderer.render_local_board(self.root, fixture.PROJECT)
        title = (self.root / receipt['version']).name
        lines = [line for line in board.read_text().splitlines() if title + ']' in line]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('  - Earlier version:'))

    def test_refuse_archived_project(self):
        import_pair.patch_location(self.project_record(), {'state': 'archived'})
        before = fixture.snapshot(self.project)
        with self.assertRaises(ValueError):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))

    def test_fault_before_swap_replace_cleans_only_own_staged_files(self):
        real = project_revisions.os.replace
        stranger = self.working.with_name('.' + self.working.name + '.someone-elses.tmp')
        stranger.write_bytes(b'Leave this alone')
        def crash(src, dst, *args, **kwargs):
            if Path(dst) == self.working:
                raise RuntimeError('before swap replace')
            return real(src, dst, *args, **kwargs)
        with mock.patch.object(project_revisions.os, 'replace', crash):
            with self.assertRaises(RuntimeError):
                self.decide()
        self.decide()
        litter = [p for p in self.working.parent.iterdir() if p.name.startswith('.' + self.working.name + '.')]
        self.assertEqual(litter, [stranger])
        self.assertEqual(stranger.read_bytes(), b'Leave this alone')

    def test_refusal_before_version_placement_withdraws_new_reservation(self):
        from lib import project_milestones, pair_move
        real = project_milestones._copy
        occupied = []
        def taken(target, data, operation, *, withdraw, taken):
            target.write_bytes(b'Appeared meanwhile')
            occupied.append(target)
            return real(target, data, operation, withdraw=withdraw, taken=taken)
        with mock.patch.object(project_milestones, '_copy', taken):
            with self.assertRaisesRegex(ValueError, 'taken'):
                self.decide()
        journal = self.project / '.tropo-studio' / project_revisions.JOURNAL_NAME
        self.assertEqual(pair_move.open_operations(journal), {})
        self.assertEqual(occupied[0].read_bytes(), b'Appeared meanwhile')
        self.decide()

    def test_current_does_not_take_another_open_operations_reserved_names(self):
        from lib import pair_move
        journal = self.project / '.tropo-studio' / project_revisions.JOURNAL_NAME
        relative = self.project.relative_to(self.root).as_posix()
        pair_move.append(journal, dict(id='other-operation', uid='aaaa00000999', source_uid='aaaa00000998',
            candidate_uid='aaaa00000997', working_path=relative + '/Other.txt',
            candidate_path=relative + '/01-inbox/Other.txt',
            target=relative + '/Guest speaker — before 2026-12-03 1200.pptx',
            returned=relative + '/Returned — returned 2026-12-03 1200.txt'))
        with mock.patch.object(project_revisions, 'datetime') as clock:
            clock.now.return_value.strftime.return_value = '2026-12-03 1200'
            receipt = self.decide()
        self.assertIn('(2)', receipt['version'])
        self.assertIn('(2)', receipt['candidate'])

    def test_fault_third_digest_after_swap_remains_open_for_explicit_recovery(self):
        self.interrupt_at('swap')
        self.working.write_bytes(b'Person edited the newly current file')
        before = fixture.snapshot(self.project)
        with self.assertRaisesRegex(ValueError, 'revision remains open.*not automatic repair'):
            self.decide()
        self.assertEqual(before, fixture.snapshot(self.project))
        self.assertEqual(self.working.read_bytes(), b'Person edited the newly current file')
        self.assertTrue(project_revisions.open_targets(self.project, self.root))

    def test_fault_inside_copy_after_link_keeps_ownership_and_retries_once(self):
        from lib import project_milestones, pair_move
        original = self.working.read_bytes()
        candidate = self.candidate.read_bytes()
        real = project_milestones.os.link
        placed = []
        def interrupted(src, dst, *args, **kwargs):
            result = real(src, dst, *args, **kwargs)
            if ' — before ' in Path(dst).name:
                placed.append(Path(dst))
                raise KeyboardInterrupt('interrupt delivered after exclusive copy placement')
            return result
        with mock.patch.object(project_milestones.os, 'link', interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.decide()
        self.assertEqual(self.working.read_bytes(), original)
        self.assertEqual(self.candidate.read_bytes(), candidate)
        self.assertEqual(placed[0].read_bytes(), original)
        journal = self.project / '.tropo-studio' / project_revisions.JOURNAL_NAME
        operations = pair_move.open_operations(journal)
        self.assertEqual(len(operations), 1, 'an owned placed copy must retain its operation')
        reserved = next(iter(operations.values()))['uid']
        result = self.decide()
        self.assertEqual(result['version_uid'], reserved)
        self.assertEqual(self.root / result['version'], placed[0])
        self.assertEqual(list(self.project.glob('* — before *')), placed)
        self.assert_surfaces(reserved, placed[0])

    def test_milestone_copy_interrupt_keeps_its_existing_retry_contract(self):
        from lib import project_milestones, pair_move
        cli = _tool('tropo-project')
        index = _tool('81e168d6').source_index(self.root)
        actor, slug = cli.actor_identity(self.root, 'researcher', index)
        def mark():
            return project_milestones.mark(self.root, self.uid, 'presented', actor, slug, index,
                require_writable=cli.require_writable, freshen=cli._freshen)
        real = project_milestones.os.link
        def interrupted(src, dst, *args, **kwargs):
            result = real(src, dst, *args, **kwargs)
            if Path(dst).name == self.working.stem + ' — presented' + self.working.suffix:
                raise KeyboardInterrupt('interrupt after milestone placement')
            return result
        with mock.patch.object(project_milestones.os, 'link', interrupted):
            with self.assertRaises(KeyboardInterrupt):
                mark()
        journal = self.project / '.tropo-studio' / project_milestones.JOURNAL_NAME
        reserved = next(iter(pair_move.open_operations(journal).values()))['uid']
        result = mark()
        self.assertEqual(result['uid'], reserved)
        self.assertEqual((self.root / result['milestone']).read_bytes(), self.working.read_bytes())
        self.assertFalse(pair_move.open_operations(journal))


    def test_fault_current_uses_one_complete_atomic_replace(self):
        original = self.working.read_bytes()
        chosen = self.candidate.read_bytes()
        replace = project_revisions.os.replace
        swaps = []
        def observe(source, destination):
            if Path(destination) == self.working:
                self.assertEqual(Path(source).parent, self.working.parent)
                self.assertEqual(Path(source).read_bytes(), chosen)
                self.assertEqual(self.working.read_bytes(), original)
                swaps.append(Path(source))
            return replace(source, destination)
        with mock.patch.object(project_revisions.os, 'replace', observe):
            self.decide()
        self.assertEqual(len(swaps), 1, 'the working bytes change through exactly one atomic replacement')


class PublicCLICase(RevisionClassification):
    """Install the actual runtime into the synthetic Studio; invoke its local commands."""
    assert_surfaces = Decisions.assert_surfaces

    def setUp(self):
        super().setUp()
        self.installed_tools = self.root / 'vault/tools'
        shutil.copytree(fixture.TOOLS, self.installed_tools,
                        ignore=shutil.ignore_patterns('tests', '__pycache__', '.pytest_cache'))
        shutil.copytree(fixture.TOOLS.parent / 'templates', self.root / 'vault/templates', dirs_exist_ok=True)
        shutil.copytree(fixture.TOOLS.parent / 'capsules', self.root / 'vault/capsules', dirs_exist_ok=True)
        shutil.copytree(fixture.TOOLS.parents[1] / '.tropo/scripts', self.root / '.tropo/scripts', dirs_exist_ok=True)
        # Installation changes the semantic derivation inputs. Use the real
        # rebuild preview and apply, rather than bypassing the index seal.
        rebuild = [sys.executable, '-B', str(self.installed_tools / 'tropo-rebuild-index.py'),
                   '--vault-path', str(self.root), '--skip-rehydrate']
        preview = subprocess.run(rebuild, cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertIn('[PURGE-LIST] empty', preview.stdout)
        applied = subprocess.run([*rebuild, '--apply'], cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)

    def cli(self, *arguments, actor='researcher', expected=0):
        command = [sys.executable, '-B', str(self.installed_tools / 'tropo-project.py'), '--studio', str(self.root)]
        if actor is not None:
            command += ['--as', actor]
        process = subprocess.run([*command, *arguments], cwd=self.root, capture_output=True, text=True, timeout=120,
            env=dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / '.tropo-studio/telemetry')))
        self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
        return json.loads(process.stdout) if expected == 0 else process.stdout + process.stderr

    def installed_activate(self, generation):
        process = subprocess.run([sys.executable, '-B', str(self.installed_tools / 'tropo-boot-run.py'),
            '--studio', str(self.root), 'open', '--agent', 'researcher', '--generation', generation],
            cwd=self.root, capture_output=True, text=True, timeout=120,
            env=dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / '.tropo-studio/telemetry')))
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        return process.stdout + process.stderr

    def interrupted_current(self, candidate_uid, point):
        # Inject only a crash boundary; execute the installed public __main__.
        bootstrap = '''import runpy, sys
from pathlib import Path
tools, root, working, candidate, point = sys.argv[1:]
sys.path.insert(0, tools)
from lib import project_milestones, project_revisions
def stop(*args, **kwargs):
    raise RuntimeError('CLI test interruption: ' + point)
if point == 'version-copy':
    project_milestones.preserve_pair = stop
else:
    def fault(boundary):
        if boundary == point:
            stop()
    project_revisions._fault = fault
sys.argv = [str(Path(tools) / 'tropo-project.py'), '--studio', root, '--as', 'researcher',
            'current', working, '--from', candidate]
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        process = subprocess.run([sys.executable, '-B', '-c', bootstrap, str(self.installed_tools), str(self.root),
                                  self.uid, candidate_uid, point], cwd=self.root, capture_output=True, text=True,
                                 timeout=120, env=dict(os.environ, TROPO_TELEMETRY_ROOT=str(self.root / '.tropo-studio/telemetry')))
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        self.assertIn('CLI test interruption', process.stderr)

    def records_at(self, relative):
        from lib.pruning_contract import parse_markdown_bytes
        return [str(front['uid']) for path in self.studio.files.glob('*.md')
                if (front := parse_markdown_bytes(path.read_bytes()).frontmatter).get('original_path') == relative
                and front.get('status') != 'archived']


for _name in [name for name in dir(RevisionClassification) if name.startswith('test_')]:
    setattr(PublicCLICase, _name, None)


class PublicRevisionCLI(PublicCLICase):
    def test_current_installed_genuine_drop_chooses_under_working_uid(self):
        before = self.working_surfaces()
        returned = self.returned_deck()
        returned_bytes = returned.read_bytes()
        self.installed_activate('CLI-return')
        candidate = fixture.front(self.companion_of(returned))
        self.assertEqual(candidate['revision_state'], 'candidate')
        self.assertEqual(self.working_surfaces(), before)
        result = self.cli('current', self.uid, '--from', candidate['uid'])
        self.assertEqual(result['uid'], self.uid)
        self.assertEqual(result['persistence'], 'uncommitted')
        self.assertEqual(self.working.read_bytes(), returned_bytes)
        self.assertEqual((self.root / result['version']).read_bytes(), before[0])
        self.assertEqual((self.root / result['version']).parent, self.project)
        self.assertFalse((self.root / result['candidate']).is_relative_to(self.project / '01-inbox'))
        self.assertFalse(returned.exists())
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, candidate['uid']))['revision_state'], 'chosen')
        for uid, path in ((self.uid, self.working), (result['version_uid'], self.root / result['version']),
                          (candidate['uid'], self.root / result['candidate'])):
            self.assert_surfaces(uid, path)

    def test_explicit_cli_revision_and_decline_keep_working_bytes(self):
        draft = self.project / '01-inbox/Renamed draft.txt'
        draft.write_text('An explicitly identified revision')
        self.installed_activate('CLI-draft')
        uid = fixture.front(self.companion_of(draft))['uid']
        before = self.working_surfaces()
        marked = self.cli('revision', uid, '--of', self.uid)
        self.assertEqual(marked['revises'], self.uid)
        self.assertEqual(marked['revision_state'], 'candidate')
        result = self.cli('decline', uid)
        self.assertEqual(result['revision_state'], 'declined')
        self.assertEqual(self.working_surfaces(), before)
        self.assertEqual(draft.read_text(), 'An explicitly identified revision')
        for path in (self.companion_of(draft), import_pair.entry_path(self.root, uid)):
            self.assertEqual(fixture.front(path)['revision_state'], 'declined')

    def test_audience_cli_flag_does_not_grant_write_authority(self):
        returned = self.returned_deck()
        self.installed_activate('CLI-authority')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        before = fixture.snapshot(self.project), fixture.snapshot(self.studio.files)
        output = self.cli('current', self.uid, '--from', candidate_uid, '--confirm-audience',
                          actor=fixture.PROJECT, expected=1)
        self.assertIn('bound writable project home', output)
        self.assertEqual((fixture.snapshot(self.project), fixture.snapshot(self.studio.files)), before)

    def test_fault_cli_third_digest_keeps_open_journal_and_person_bytes(self):
        returned = self.returned_deck()
        self.installed_activate('CLI-third-digest')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        self.interrupted_current(candidate_uid, 'swap')
        self.working.write_bytes(b'Person edits after interrupted promotion')
        before = fixture.snapshot(self.project), fixture.snapshot(self.studio.files)
        output = self.cli('current', self.uid, '--from', candidate_uid, expected=1)
        self.assertIn('revision remains open', output)
        self.assertIn('not automatic repair', output)
        self.assertEqual((fixture.snapshot(self.project), fixture.snapshot(self.studio.files)), before)


    def test_explicit_cli_resolves_unchanged_copy_then_edited_return(self):
        original = self.working.read_bytes()
        copy = self.project / '01-inbox/Unchanged return.pptx'
        shutil.copyfile(self.working, copy)
        self.installed_activate('CLI-copy')
        returned = self.returned_deck()
        edited = returned.read_bytes()
        receipt = self.installed_activate('CLI-ambiguous')
        candidate = fixture.front(self.companion_of(returned))
        self.assertNotIn('revision_state', candidate)
        self.assertIn('may revise', receipt)
        self.cli('revision', candidate['uid'], '--of', self.uid)
        self.cli('current', self.uid, '--from', candidate['uid'])
        self.assertEqual(self.working.read_bytes(), edited)
        self.assertEqual(copy.read_bytes(), original)

    def test_audience_cli_requires_and_honors_disclosure_confirmation(self):
        from tests.test_project_milestone_f015d8ac0dc6 import TwoReaders
        returned = self.returned_deck()
        self.installed_activate('CLI-private')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        TwoReaders.share_the_project(self)
        TwoReaders.install_two_readers(self)
        import_pair.patch_location(import_pair.entry_path(self.root, self.uid), {'extraction_scope': 'ship'})
        _tool('tropo-project')._freshen(self.root, self.uid)
        _tool('tropo-project')._freshen(self.root, fixture.PROJECT)
        before = fixture.snapshot(self.project), fixture.snapshot(self.studio.files)
        refused = self.cli('current', self.uid, '--from', candidate_uid, expected=1)
        self.assertIn('confirm audience', refused)
        self.assertEqual((fixture.snapshot(self.project), fixture.snapshot(self.studio.files)), before)
        chosen = self.cli('current', self.uid, '--from', candidate_uid, '--confirm-audience')
        self.assertEqual(fixture.front(import_pair.entry_path(self.root, chosen['version_uid']))['extraction_scope'], 'ship')


class RevisionHeldPathCLI(PublicCLICase):
    """Formerly open p7/p8 regressions, protected by the real held-path provider.

    The locked acceptance file and its -k fault selector collect both public-CLI
    p7/p8 journeys. No skip or hold-provider mock can satisfy them.
    """
    def test_fault_p7_activation_between_version_copy_and_record_then_public_retry(self):
        returned = self.returned_deck()
        self.installed_activate('CLI-p7-file')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        self.interrupted_current(candidate_uid, 'version-copy')
        self.installed_activate('CLI-p7-between')
        result = self.cli('current', self.uid, '--from', candidate_uid)
        self.assertEqual(self.records_at(result['version']), [result['version_uid']])

    def test_fault_p8_activation_between_move_link_and_record_then_public_retry(self):
        returned = self.returned_deck()
        self.installed_activate('CLI-p8-file')
        candidate_uid = fixture.front(self.companion_of(returned))['uid']
        self.interrupted_current(candidate_uid, 'move')
        self.installed_activate('CLI-p8-between')
        result = self.cli('current', self.uid, '--from', candidate_uid)
        self.assertEqual(self.records_at(result['candidate']), [candidate_uid])
        self.assert_surfaces(candidate_uid, self.root / result['candidate'])


class NamedRevisionCLI(PublicCLICase):
    def authorized_return(self, mode):
        loose = self.root / 'loose-returns'
        loose.mkdir(exist_ok=True)
        if mode == 'office':
            working = self.project / self.working.name
            self.working.rename(working)
            self.companion.rename(self.companion_of(working))
            self.working, self.companion = working, self.companion_of(working)
            self.installed_activate('bring-working-home')
            source = self.returned_deck(self.working.name)
            target = loose / source.name
            source.rename(target)
        else:
            self.working = self.project / 'Notes.md'
            self.working.write_text('Original working notes')
            self.installed_activate('bring-working-notes')
            self.companion = self.companion_of(self.working)
            self.uid = fixture.front(self.companion)['uid']
            target = loose / self.working.name
            target.write_text('Returned edited notes')
        return target

    def assert_brought_candidate(self, mode, confirmed=False):
        source = self.authorized_return(mode)
        relative = source.relative_to(self.root).as_posix()
        expected = source.read_bytes()
        before = self.working_surfaces()
        if confirmed:
            project_before = fixture.snapshot(self.project)
            preview = self.cli('bring', fixture.PROJECT, '--inferred', relative, '--json')
            self.assertTrue(source.is_file())
            self.assertEqual(fixture.snapshot(self.project), project_before)
            self.assertEqual(self.working_surfaces(), before)
            result = self.cli('bring', fixture.PROJECT, '--confirm', preview['token'], relative, '--json')
        else:
            result = self.cli('bring', fixture.PROJECT, '--named', relative, '--json')
        line = next(line for line in result['lines'] if line['source'] == relative)
        candidate_uid = line['uid']
        destination = self.root / line['destination']
        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), expected)
        self.assertEqual(self.working_surfaces(), before)
        for meta in (fixture.front(self.companion_of(destination)), fixture.front(import_pair.entry_path(self.root, candidate_uid))):
            self.assertEqual(meta['revision_state'], 'candidate')
            self.assertEqual(meta['relations'], [{'rel': 'revises', 'to': self.uid}])
        self.assertEqual(line['revision_state'], 'candidate')
        self.assertEqual(line['revises'], self.uid)
        self.assertTrue(any('revision candidate' in text and self.uid in text for text in result['relay']))
        self.assert_surfaces(candidate_uid, destination)

    def test_bring_named_stable_id_return_is_a_candidate(self):
        self.assert_brought_candidate('office')

    def test_bring_named_same_name_return_is_a_candidate(self):
        self.assert_brought_candidate('markdown')

    def test_bring_confirmed_stable_id_return_is_a_candidate(self):
        self.assert_brought_candidate('office', confirmed=True)

    def test_bring_confirmed_same_name_return_is_a_candidate(self):
        self.assert_brought_candidate('markdown', confirmed=True)

    def test_bring_of_an_ambiguous_return_says_what_activation_says(self):
        uids = []
        for relative in ('Notes.md', 'Sub/Notes.md'):
            path = self.project / relative
            path.parent.mkdir(exist_ok=True)
            path.write_text('Original ' + relative)
        self.installed_activate('bring-two-notes')
        for relative in ('Notes.md', 'Sub/Notes.md'):
            uids.append(fixture.front(self.companion_of(self.project / relative))['uid'])
        loose = self.root / 'loose-returns'
        loose.mkdir()
        (loose / 'Notes.md').write_text('Returned edited notes')
        result = self.cli('bring', fixture.PROJECT, '--named', 'loose-returns/Notes.md', '--json')
        line = result['lines'][0]
        self.assertNotIn('revision_state', fixture.front(import_pair.entry_path(self.root, line['uid'])))
        said = '\n'.join(result['relay'])
        self.assertIn('may revise', said)
        for uid in uids:
            self.assertIn(uid, said)
        self.assertIn('tropo-project.py revision ' + line['uid'] + ' --of <working-uid>', said)

    def test_bring_of_an_unrelated_new_file_says_nothing_about_revisions(self):
        self.authorized_return('markdown')
        other = self.root / 'loose-returns/Unrelated.md'
        other.write_text('Something else entirely')
        result = self.cli('bring', fixture.PROJECT, '--named', 'loose-returns/Unrelated.md', '--json')
        self.assertNotIn('revise', '\n'.join(result['relay']))
        self.assertNotIn('intake', result['lines'][0])

    def test_bring_authorized_subset_leaves_loose_return_and_finder_pair_untouched(self):
        source = self.authorized_return('office')
        folder = self.project / 'Outside batch'
        folder.mkdir()
        other = folder / 'Other.txt'
        other.write_text('An unrelated governed file')
        self.installed_activate('bring-scope-existing')
        other_uid = fixture.front(self.companion_of(other))['uid']
        folder_uid = fixture.front(folder / '.tropo-studio/.tropo-folder.md')['uid']
        moved = self.project / 'Renamed outside batch'
        folder.rename(moved)  # a real Finder-style move of original and companions
        unselected = self.returned_deck('Unselected return.pptx', words='Not in this bring batch')
        before = (fixture.snapshot(moved), import_pair.entry_path(self.root, other_uid).read_bytes(),
                  import_pair.entry_path(self.root, folder_uid).read_bytes(), self.jsonl_rows(other_uid),
                  self.jsonl_rows(folder_uid), unselected.read_bytes())
        relative = source.relative_to(self.root).as_posix()
        result = self.cli('bring', fixture.PROJECT, '--named', relative, '--json')
        self.assertEqual([line['source'] for line in result['lines']], [relative])
        self.assertEqual(result['lines'][0]['revision_state'], 'candidate')
        self.assertFalse(self.companion_of(unselected).exists())
        after = (fixture.snapshot(moved), import_pair.entry_path(self.root, other_uid).read_bytes(),
                 import_pair.entry_path(self.root, folder_uid).read_bytes(), self.jsonl_rows(other_uid),
                 self.jsonl_rows(folder_uid), unselected.read_bytes())
        self.assertEqual(after, before)
        repeated = self.cli('bring', fixture.PROJECT, '--named', relative, '--json')
        self.assertEqual(repeated['lines'][0]['uid'], result['lines'][0]['uid'])
        self.assertEqual(repeated['lines'][0]['revision_state'], 'candidate')
        self.assertEqual(len(self.jsonl_rows(result['lines'][0]['uid'])), 1)
        self.assertFalse(self.companion_of(unselected).exists())


# AC9's published a–o slips only. No hidden inputs and no product test modes.
import pytest

_MUTATIONS = json.loads((Path(__file__).parent / 'fixtures/revision-mutations-f015d52162cf.json').read_text())


@pytest.fixture(scope='module')
def revision_mutation_copy(tmp_path_factory):
    root = tmp_path_factory.mktemp('revision-public-mutations')
    ignored = shutil.ignore_patterns('__pycache__', '*.pyc', '.pytest_cache')
    for source, target in (
            (fixture.TOOLS, root / 'vault/tools'),
            (fixture.TOOLS.parent / 'templates', root / 'vault/templates'),
            (fixture.TOOLS.parent / 'capsules', root / 'vault/capsules'),
            (fixture.TOOLS.parents[1] / '.tropo', root / '.tropo')):
        shutil.copytree(source, target, ignore=ignored)
    return root


@pytest.mark.parametrize('case', _MUTATIONS, ids=[case['id'] for case in _MUTATIONS])
def test_mutation_each_locked_part_is_load_bearing(revision_mutation_copy, case):
    import hashlib
    root = revision_mutation_copy
    path = root / 'vault/tools' / case['path']
    original = path.read_bytes()
    changed = original.decode()
    for before, after in case['edits']:
        assert changed.count(before) == 1, f"{case['id']}: mutation anchor drifted"
        changed = changed.replace(before, after, 1)
    compile(changed, str(path), 'exec')  # syntax errors are not a killed slip
    command = [sys.executable, '-B', '-m', 'pytest',
               str(root / 'vault/tools/tests/test_project_revision_f015d52162cf.py') + '::' + case['test'],
               '-q', '--tb=short', '-p', 'no:cacheprovider']
    def run():
        return subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=240,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
    baseline = run()
    assert baseline.returncode == 0, baseline.stdout + baseline.stderr
    try:
        path.write_text(changed)
        red = run()
    finally:
        path.write_bytes(original)
    assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(original).digest()
    restored = run()
    assert restored.returncode == 0, restored.stdout + restored.stderr
    output = red.stdout + red.stderr
    assert red.returncode == 1 and 'AssertionError' in output and 'FAILED ' in output, (
        case['slip'] + '\n' + output)
