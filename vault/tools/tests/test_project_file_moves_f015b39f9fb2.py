"""Move identity at the ordinary activation boundary (f015b39f9fb2)."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import os
import subprocess
import zipfile
import tempfile
import sqlite3
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_project_inbox_on_activation import ProjectInboxActivation, front, snapshot, PROJECT
from lib.project_inbox import _tool
is_project_board = _tool('tropo-import-walker').is_project_board


class FileMoves(ProjectInboxActivation):
    def original_bytes(self):
        return {str(p.relative_to(self.projects)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.projects.rglob('*') if p.is_file() and not p.is_symlink()
                and '.tropo-studio' not in p.parts and not is_project_board(p, self.root)}

    def activate(self, *args, **kwargs):
        original = self.original_bytes()
        output = super().activate(*args, **kwargs)
        self.assertEqual(self.original_bytes(), original)
        if not os.environ.get('TROPO_PAIR_MOVE_FAULT'):
            self.assertNotIn('[WARN] project inbox:', output)
        return output

    def sc(self, path):
        return path.parent / '.tropo-studio' / (path.name + '.tropo.md')

    def relink(self, path, *choice):
        original = self.original_bytes()
        result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'tropo-import-walker.py'),
                                 '--studio-root', str(self.root), 'relink', str(path),
                                 '--executive', 'researcher', *choice], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.original_bytes(), original)
        return result.stdout

    def assert_unique(self):
        seen = {}
        for marker in self.projects.rglob('.tropo-folder.md'):
            uid = front(marker)['uid']
            self.assertNotIn(uid, seen)
            seen[uid] = marker
        sidecars = {}
        for path in self.projects.rglob('*.tropo.md'):
            uid = front(path)['uid']
            self.assertNotIn(uid, seen, (path, seen.get(uid)))
            seen[uid] = path
            sidecars[uid] = path
        rows = [json.loads(line) for line in self.studio.current_surface.read_bytes().splitlines()]
        for uid, path in sidecars.items():
            self.assertEqual(len([r for r in rows if r['uid'] == uid]), 1)
            self.assertEqual(front(self.studio.files / f'{uid}.md')['uid'], uid)
            with sqlite3.connect(self.root / 'vault/00-index.sqlite') as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM entries WHERE uid=?', (uid,)).fetchone()[0], 1)

    def tearDown(self):
        self.assert_unique()

    def test_removed_folder_does_not_stop_other_filings(self):
        self.activate('G1')
        uid = front(self.companion)['uid']
        shutil.rmtree(self.drop.parent)
        fresh = self.project / 'new.txt'
        fresh.write_text('unrelated work')
        self.activate('G2')
        self.assertEqual(front(self.studio.files / f'{uid}.md')['availability'], 'unavailable')
        self.assertTrue(self.sc(fresh).exists())
        self.activate('G3')

    def test_carried_into_ordinary_archive_folder(self):
        self.activate('G1')
        uid = front(self.companion)['uid']
        destination = self.project / 'archive/drafts'
        destination.parent.mkdir()
        self.drop.parent.rename(destination)
        self.activate('G2')
        self.assertEqual(front(self.sc(destination / self.drop.name))['uid'], uid)
        self.assertEqual(front(self.studio.files / f'{uid}.md')['original_path'], str((destination / self.drop.name).relative_to(self.root)))
        for name in ['templates', 'shared', 'context', 'boards', 'playbooks']:
            path = self.project / name / 'ordinary.txt'
            path.parent.mkdir()
            path.write_text(name)
        self.activate('G3')
        for name in ['templates', 'shared', 'context', 'boards', 'playbooks']:
            self.assertTrue(self.sc(self.project / name / 'ordinary.txt').exists())

    def test_missing_sidecar_is_not_a_copy_of_itself(self):
        self.activate('G1')
        uid = front(self.companion)['uid']
        self.companion.unlink()
        output = self.activate('G2')
        self.assertIn('governed file missing its sidecar', output)
        self.assertFalse(self.companion.exists())
        self.relink(self.drop, '--uid', uid)
        self.assertEqual(front(self.companion)['uid'], uid)

    def test_ambiguous_one_candidate_two_orphans(self):
        first, second = self.project / 'first.txt', self.project / 'second.txt'
        first.write_text('same bytes')
        second.write_text('same bytes')
        self.activate('G1')
        uids = [front(self.sc(p))['uid'] for p in [first, second]]
        target = self.project / 'destination.txt'
        first.rename(target)
        second.unlink()
        output = self.activate('G2')
        self.assertFalse(self.sc(target).exists())
        for uid in uids:
            self.assertIn(uid, output)

    def test_relink_leaves_other_pending_orphans_unchanged(self):
        paths = [self.project / name for name in ['one.txt', 'two.txt']]
        for path in paths:
            path.write_text(path.name)
        self.activate('G1')
        uids = [front(self.sc(p))['uid'] for p in paths]
        targets = []
        for path in paths:
            target = self.project / 'drafts' / path.name
            target.parent.mkdir(exist_ok=True)
            path.rename(target)
            target.write_text('edited ' + path.name)
            targets.append(target)
        self.activate('G2')
        other_record = self.studio.files / f'{uids[1]}.md'
        before = other_record.read_bytes(), self.sc(paths[1]).read_bytes()
        self.relink(targets[0], '--uid', uids[0])
        self.assertEqual(before, (other_record.read_bytes(), self.sc(paths[1]).read_bytes()))

    def test_finder_move_keeps_line_reader_format(self):
        from lib import import_pair, project_inbox
        self.activate('G1')
        uid = front(self.companion)['uid']
        record = self.studio.files / f'{uid}.md'
        description = 'An intentionally long description ' * 12
        # Use the existing writer's scalar spelling, not the relocation helper.
        for path in [record, self.companion]:
            text = path.read_text()
            import re
            text = re.sub(r'^description:.*$', 'description: ' + json.dumps(description), text, flags=re.MULTILINE)
            path.write_text(text)
        target = self.project / 'moved.pptx'
        self.drop.rename(target)
        self.activate('G2')
        for path in [record, self.sc(target)]:
            self.assertIn('description: ' + json.dumps(description) + '\n', path.read_text())
            self.assertIn('member_of:\n  - ', path.read_text())
        walker = project_inbox._tool('tropo-import-walker')
        self.assertEqual(walker.parse_frontmatter(self.sc(target))['description'], description)

    def test_carried_reused_old_folder_name_keeps_identity(self):
        self.activate('G1')
        folder_uid = front(self.drop.parent / '.tropo-studio/.tropo-folder.md')['uid']
        target = self.project / 'moved-inbox'
        self.drop.parent.rename(target)
        self.drop.parent.mkdir()
        self.activate('G2')
        self.assertEqual(front(target / '.tropo-studio/.tropo-folder.md')['uid'], folder_uid)

    def test_ambiguous_carried_receipt_relink_is_executable(self):
        a, b = self.project / 'a.txt', self.project / 'b.txt'
        a.write_text('identical')
        b.write_text('identical')
        self.activate('C1')
        uid = front(self.sc(a))['uid']
        target = self.project / 'carried.txt'
        other = self.project / 'bare.txt'
        a.rename(target)
        self.sc(a).rename(self.sc(target))
        b.rename(other)
        output = self.activate('C2')
        self.assertIn('--uid ' + uid, output)
        self.relink(target, '--uid', uid)
        self.assertEqual(front(self.sc(target))['original_path'], str(target.relative_to(self.root)))

    def test_fault_torn_tail_is_retained_and_retry_completes(self):
        self.activate('T1')
        uid = front(self.companion)['uid']
        target = self.project / 'moved.pptx'
        self.drop.rename(target)
        with patch.dict(os.environ, TROPO_PAIR_MOVE_FAULT='after-journal'):
            self.activate('T2')
        journal = self.project / '.tropo-studio/move-journal.jsonl'
        with journal.open('ab') as handle:
            handle.write(b'{"id":"interrupted-tail')
        torn = journal.read_bytes()
        self.activate('T2')
        self.assertTrue(journal.read_bytes().startswith(torn))
        self.assertEqual(front(self.sc(target))['uid'], uid)
        stable = snapshot(self.project)
        self.activate('T3')
        self.assertEqual(snapshot(self.project), stable)

    def test_fault_intervening_move_can_abandon_retry_without_losing_uid(self):
        self.activate('A1')
        uid = front(self.companion)['uid']
        target = self.project / 'first-destination.pptx'
        final = self.project / 'second-destination.pptx'
        self.drop.rename(target)
        with patch.dict(os.environ, TROPO_PAIR_MOVE_FAULT='after-sidecar-rename'):
            self.activate('A2')
        target.rename(final)
        output = super().activate('A2')
        self.assertIn('--abandon-move', output)
        journal = self.project / '.tropo-studio/move-journal.jsonl'
        operation = json.loads(journal.read_text().splitlines()[-1])
        self.relink(target, '--abandon-move', operation['id'])
        self.activate('A3')
        self.assertEqual(front(self.sc(final))['uid'], uid)
        self.assertFalse(self.sc(target).exists())

    def test_fault_copy_sidecar_without_projection_resumes_same_uid(self):
        self.activate('P1')
        target = self.project / 'copy.pptx'
        shutil.copyfile(self.drop, target)
        self.activate('P2')
        uid = front(self.sc(target))['uid']
        journal = self.project / '.tropo-studio/move-journal.jsonl'
        events = [json.loads(line) for line in journal.read_text().splitlines()]
        operation = next(item for item in events if item.get('copy'))
        # Model process death at the sidecar/record boundary of this pinned copy.
        (self.studio.files / f'{uid}.md').unlink()
        with journal.open('a') as handle:
            handle.write(json.dumps(operation) + '\n')
        before = self.sc(target).read_bytes()
        self.activate('P3')
        self.assertEqual(self.sc(target).read_bytes(), before)
        self.assertEqual(front(self.studio.files / f'{uid}.md')['uid'], uid)

    def test_benchmark_500_files_with_move_copy_and_noop(self):
        for number in range(499):
            (self.project / f'bench-{number:04d}.txt').write_text(f'distinct original {number}')
        tools = Path(__file__).resolve().parents[1]
        timings = []
        def ordinary(generation):
            command = [sys.executable, '-B', str(tools / 'tropo-boot-run.py'), '--studio', str(self.root),
                       'open', '--agent', 'researcher', '--generation', generation]
            before = self.original_bytes()
            start = time.perf_counter()
            result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=240)
            elapsed = time.perf_counter() - start
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('[WARN] project inbox', result.stdout + result.stderr)
            self.assertEqual(self.original_bytes(), before)
            timings.append({'generation': generation, 'seconds': elapsed, 'exit': result.returncode,
                            'bound_project_source_file_count': sum(name.startswith(self.project.name + '/') for name in before),
                            'all_fixture_home_source_file_count': len(before), 'command': command,
                            'output_sha256': hashlib.sha256((result.stdout + result.stderr).encode()).hexdigest()})
        ordinary('B500-1')
        source = self.project / 'bench-0000.txt'
        uid = front(self.sc(source))['uid']
        copied_source = self.project / 'bench-0001.txt'
        copied_uid = front(self.sc(copied_source))['uid']
        moved = self.project / 'archive/renamed.txt'
        copied = self.project / 'templates/copied.txt'
        moved.parent.mkdir()
        copied.parent.mkdir()
        source.rename(moved)
        shutil.copyfile(copied_source, copied)
        ordinary('B500-2')
        self.assertEqual(front(self.sc(moved))['uid'], uid)
        self.assertNotEqual(front(self.sc(copied))['uid'], copied_uid)
        self.assertEqual(front(self.sc(copied))['relations'], [{'rel': 'copy_of', 'to': copied_uid}])
        stable = snapshot(self.project), self.studio.current_surface.read_bytes()
        ordinary('B500-3')
        self.assertEqual(stable, (snapshot(self.project), self.studio.current_surface.read_bytes()))
        receipt = {'purpose': '500-file ordinary activation, then real move/copy, then no-op',
                   'timings': timings, 'uid_before': uid, 'uid_after': front(self.sc(moved))['uid'],
                   'copied_from': copied_uid, 'copy_uid': front(self.sc(copied))['uid'],
                   'source_bytes_unchanged': True, 'repeat_project_and_index_unchanged': True,
                   'source_sha256': {name: hashlib.sha256((tools / name).read_bytes()).hexdigest()
                                     for name in ['lib/pair_move.py', 'lib/import_pair.py', 'lib/project_inbox.py',
                                                  'tropo-import-walker.py', 'tests/test_project_file_moves_f015b39f9fb2.py']}}
        if os.environ.get('TROPO_MOVE_BENCHMARK_RECEIPT'):
            Path(os.environ['TROPO_MOVE_BENCHMARK_RECEIPT']).write_text(json.dumps(receipt, indent=2) + '\n')
        print(json.dumps(receipt))

    # Reuse fixture and activation helpers, without inheriting the inbox-only assertions.
    def test_finder_move(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        before_index = next(json.loads(line) for line in self.studio.current_surface.read_bytes().splitlines()
                            if json.loads(line)['uid'] == uid)
        before = self.drop.read_bytes()
        destination = self.project / 'slides' / self.drop.name
        destination.parent.mkdir()
        self.drop.rename(destination)
        output = self.activate('M2')
        sidecar = destination.parent / '.tropo-studio' / (destination.name + '.tropo.md')
        self.assertTrue(sidecar.exists(), output)
        self.assertEqual(front(sidecar)['uid'], uid)
        self.assertFalse(self.companion.exists())
        record = front(self.studio.files / f'{uid}.md')
        self.assertEqual(record['original_path'], str(destination.relative_to(self.root)))
        folder = front(sidecar.parent / '.tropo-folder.md')['uid']
        self.assert_sql_membership([(uid, [folder, PROJECT])])
        self.assertEqual(before, destination.read_bytes())
        self.assertEqual(snapshot(self.sibling), self.sibling_before)
        old_folder = front(self.companion.parent / '.tropo-folder.md')['uid']
        self.assertNotIn(uid, (self.studio.files / f'{old_folder}.md').read_text().split('## Members')[1])
        self.assertIn(uid, (self.studio.files / f'{folder}.md').read_text().split('## Members')[1])
        self.assert_unique()
        stable = snapshot(self.project), snapshot(self.studio.files), self.studio.current_surface.read_bytes()
        self.activate('M3')
        self.assertEqual(stable, (snapshot(self.project), snapshot(self.studio.files), self.studio.current_surface.read_bytes()))
        after_index = next(json.loads(line) for line in self.studio.current_surface.read_bytes().splitlines()
                           if json.loads(line)['uid'] == uid)
        print(dict(uid_before=uid, uid_after=front(sidecar)['uid'], index_before=before_index,
                   index_after=after_index, original_sha256=hashlib.sha256(before).hexdigest()))

    def test_rename(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        destination = self.project / 'renamed.pptx'
        self.drop.rename(destination)
        output = self.activate('M2')
        sidecar = destination.parent / '.tropo-studio' / (destination.name + '.tropo.md')
        self.assertTrue(sidecar.exists(), output)
        self.assertEqual(front(sidecar)['uid'], uid)

    def test_rename_all_fingerprints(self):
        for name, identifier in [('stable.pptx', '<dc:identifier>unique-document</dc:identifier>'), ('content.pptx', '')]:
            path = self.drop.parent / name
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('docProps/core.xml', '<cp:coreProperties xmlns:cp="urn:cp" xmlns:dc="http://purl.org/dc/elements/1.1/">' + identifier + '</cp:coreProperties>')
                archive.writestr('ppt/slides/slide1.xml', name)
        (self.drop.parent / 'plain.txt').write_text('plain unique bytes')
        self.activate('M1')
        for name, method in [('stable.pptx', 'stable-id'), ('content.pptx', 'content-aware'), ('plain.txt', 'sha256')]:
            path = self.drop.parent / name
            before = front(self.sc(path))
            self.assertEqual(before['hash_function'], method)
            destination = self.project / ('renamed-' + name)
            path.rename(destination)
            self.activate('rename-' + name)
            after = front(self.sc(destination))
            self.assertEqual(before['uid'], after['uid'])
            if method == 'stable-id':
                self.assertNotEqual(before['source_hash'], after['source_hash'])
                self.assertEqual(after['source_hash'], hashlib.sha256(('unique-document:' + destination.name).encode()).hexdigest())
            elif method == 'sha256':
                self.assertEqual(after['source_hash'], hashlib.sha256(destination.read_bytes()).hexdigest())
            else:
                self.assertEqual(before['source_hash'], after['source_hash'])
        self.assert_unique()

    def test_ambiguous_two_orphans_and_explicit_relink(self):
        other = self.drop.parent / 'second.txt'
        first = self.drop.parent / 'first.txt'
        first.write_text('identical')
        other.write_text('identical')
        self.activate('M1')
        uids = [front(self.sc(p))['uid'] for p in [first, other]]
        destination = self.project / 'moved'
        destination.mkdir()
        targets = [destination / p.name for p in [first, other]]
        for old, new in zip([first, other], targets):
            old.rename(new)
        output = self.activate('M2')
        for path in targets:
            self.assertFalse(self.sc(path).exists())
            self.assertIn(str(path.relative_to(self.root)), output)
        for uid in uids:
            self.assertIn(uid, output)
        for path, uid in zip(targets, uids):
            self.relink(path, '--uid', uid)
            self.assertEqual(front(self.sc(path))['uid'], uid)
        self.assert_unique()

    def test_ambiguous_one_orphan_two_candidates(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        first = self.project / self.drop.name
        second = self.project / 'copy.pptx'
        self.drop.rename(first)
        shutil.copyfile(first, second)
        output = self.activate('M2')
        self.assertIn('Pending', output)
        for path in [first, second]:
            self.assertFalse(self.sc(path).exists())
        self.relink(first, '--uid', uid)
        self.relink(second, '--as-new')
        self.assertNotEqual(front(self.sc(second))['uid'], uid)
        self.assert_unique()

    def test_copy_single_and_multiple_live(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        copy = self.project / 'copy.pptx'
        shutil.copyfile(self.drop, copy)
        self.activate('M2')
        meta = front(self.sc(copy))
        self.assertNotEqual(meta['uid'], uid)
        self.assertEqual(meta['relations'], [{'rel': 'copy_of', 'to': uid}])
        third = self.project / 'third.pptx'
        shutil.copyfile(self.drop, third)
        output = self.activate('M3')
        self.assertIn('one of 2 identical files', output)
        self.assertFalse(front(self.sc(third)).get('relations'))
        with sqlite3.connect(self.root / 'vault/00-index.sqlite') as db:
            self.assertEqual(db.execute("SELECT dst_uid FROM edges WHERE src_uid=? AND rel='copy_of'",
                                         (front(self.sc(third))['uid'],)).fetchall(), [])
        self.assert_unique()

    def test_carried_file_and_folder(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        destination = self.project / 'carried'
        destination.mkdir()
        (destination / '.tropo-studio').mkdir()
        target = destination / self.drop.name
        self.drop.rename(target)
        self.companion.rename(self.sc(target))
        self.activate('M2')
        self.assertEqual(front(self.sc(target))['uid'], uid)
        folder_uid = front(destination / '.tropo-studio/.tropo-folder.md')['uid']
        renamed = self.project / 'renamed-folder'
        destination.rename(renamed)
        self.activate('M3')
        self.assertEqual(front(renamed / '.tropo-studio/.tropo-folder.md')['uid'], folder_uid)
        self.assertEqual(front(renamed / '.tropo-studio/.tropo-folder.md')['original_path'], str(renamed.relative_to(self.root)))
        self.assertEqual(front(self.sc(renamed / target.name))['uid'], uid)
        self.assert_unique()

    def test_copy_carried_folder(self):
        self.activate('M1')
        old_uid = front(self.companion)['uid']
        old_folder = front(self.drop.parent / '.tropo-studio/.tropo-folder.md')['uid']
        destination = self.project / 'copied-folder'
        shutil.copytree(self.drop.parent, destination)
        self.activate('M2')
        new = front(self.sc(destination / self.drop.name))
        folder = front(destination / '.tropo-studio/.tropo-folder.md')
        self.assertNotEqual(folder['uid'], old_folder)
        self.assertNotEqual(new['uid'], old_uid)
        self.assertEqual(new['relations'], [{'rel': 'copy_of', 'to': old_uid}])
        self.assertEqual(folder['relationships'], [{'rel': 'copy_of', 'to': old_folder}])
        self.assert_unique()

    def test_carried_inbox_folder_itself(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        folder_uid = front(self.drop.parent / '.tropo-studio/.tropo-folder.md')['uid']
        destination = self.project / 'filed-inbox'
        self.drop.parent.rename(destination)
        output = self.activate('M2')
        self.assertIn('project inbox:', output)
        self.assertEqual(front(self.sc(destination / self.drop.name))['uid'], uid)
        self.assertEqual(front(destination / '.tropo-studio/.tropo-folder.md')['uid'], folder_uid)
        self.assertEqual(front(self.studio.files / f'{uid}.md')['original_path'],
                         str((destination / self.drop.name).relative_to(self.root)))

    def test_drift_resolutions(self):
        path = self.drop.parent / 'draft.txt'
        path.write_text('original')
        self.activate('M1')
        uid = front(self.sc(path))['uid']
        destination = self.project / path.name
        path.rename(destination)
        destination.write_text('edited')
        self.assertIn('Pending', self.activate('M2'))
        self.assertFalse(self.sc(destination).exists())
        self.relink(destination, '--uid', uid)
        self.assertEqual(front(self.sc(destination))['uid'], uid)
        second = self.drop.parent / destination.name
        destination.rename(second)
        second.write_text('edited again')
        self.assertIn('Pending', self.activate('M3'))
        self.relink(second, '--as-new')
        new = front(self.sc(second))
        self.assertNotEqual(new['uid'], uid)
        self.assertEqual(new['relations'], [{'rel': 'possibly_moved_from', 'to': uid}])
        self.assert_unique()

    def test_removed_and_returned(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        record = self.studio.files / f'{uid}.md'
        parents = front(record)['member_of']
        original = self.drop.read_bytes()
        self.drop.unlink()
        self.activate('M2')
        self.assertEqual(front(self.companion)['availability'], 'unavailable')
        self.assertEqual(front(record)['availability'], 'unavailable')
        self.assert_sql_membership([(uid, parents)])
        self.assertIn('source_removed_at', front(self.companion))
        self.drop.write_bytes(original)
        self.activate('M3')
        self.assertEqual(front(self.companion)['uid'], uid)
        self.assertEqual(front(self.companion)['availability'], 'available')
        self.assertNotIn('source_removed_at', front(self.companion))
        self.assertEqual(front(record)['availability'], 'available')
        self.assertNotIn('source_removed_at', front(record))
        self.assert_sql_membership([(uid, parents)])
        self.assert_unique()

    def test_fault_retry_each_boundary(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        source = self.drop
        for number, point in enumerate(['after-journal', 'after-sidecar-rename', 'after-record-rewrite', 'before-index-refresh']):
            old_folder = front(self.sc(source))['member_of'][0]
            target = self.project / f'step-{number}' / source.name
            target.parent.mkdir()
            original = source.read_bytes()
            source.rename(target)
            with patch.dict(os.environ, TROPO_PAIR_MOVE_FAULT=point):
                self.assertIn('[WARN] project inbox:', self.activate(f'F{number}'))
            self.assert_unique()
            authorities = [p for p in self.projects.rglob('*.tropo.md') if front(p)['uid'] == uid]
            self.assertEqual(len(authorities), 1)
            self.assertEqual(target.read_bytes(), original)
            self.activate(f'F{number}')
            self.assertEqual(front(self.sc(target))['uid'], uid)
            self.assertEqual(front(self.studio.files / f'{uid}.md')['original_path'], str(target.relative_to(self.root)))
            new_folder = front(self.sc(target))['member_of'][0]
            self.assert_sql_membership([(uid, [new_folder, PROJECT])])
            row = next(json.loads(line) for line in self.studio.current_surface.read_bytes().splitlines()
                       if json.loads(line)['uid'] == uid)
            self.assertEqual(row['member_of'], [new_folder, PROJECT])
            self.assertNotIn(uid, (self.studio.files / f'{old_folder}.md').read_text().split('## Members')[1])
            self.assertIn(uid, (self.studio.files / f'{new_folder}.md').read_text().split('## Members')[1])
            self.assertFalse(front(self.sc(target)).get('relations'))
            self.assert_unique()
            source = target
        stable = snapshot(self.project), snapshot(self.studio.files), self.studio.current_surface.read_bytes()
        self.activate('F-repeat')
        self.assertEqual(stable, (snapshot(self.project), snapshot(self.studio.files), self.studio.current_surface.read_bytes()))

    def test_scope_user_material_only(self):
        (self.project / '.tropo-studio/internal.txt').write_text('hidden')
        (self.project / (self.project.name + '-board.md')).write_text('generated board')
        (self.project / (self.project.name + '-board.html')).write_text('generated board')
        (self.project / 'index.html').write_text('real user content')
        (self.project / 'board.html').write_text('also real user content')
        (self.root / '.tropoignore').write_text('ignored.txt\nignored-dir/\n')
        (self.project / 'ignored.txt').write_text('ignore')
        (self.project / 'ignored-dir').mkdir()
        (self.project / 'ignored-dir/hidden.txt').write_text('ignore')
        (self.project / 'linked.txt').symlink_to(self.sibling / '01-inbox/Summer speaker.pptx')
        (self.project / 'linked-folder').symlink_to(self.sibling, target_is_directory=True)
        nested = self.project / 'nested'
        (nested / '.tropo-studio').mkdir(parents=True)
        nested_meta = f'---\nuid: aaaa00000077\ntype: project\noriginal_path: {nested.relative_to(self.root)}\n---\n'
        (nested / '.tropo-studio/.tropo-folder.md').write_text(nested_meta)
        (self.studio.files / 'aaaa00000077.md').write_text(nested_meta)
        (nested / '01-inbox/.tropo-studio').mkdir(parents=True)
        (nested / '01-inbox/.tropo-studio/.tropo-folder.md').write_text('---\nuid: aaaa00000078\ntype: project\nmember_of: [aaaa00000077]\n---\n')
        (nested / 'private.txt').write_text('nested content')
        before = snapshot(nested)
        output = self.activate('M1')
        self.assertTrue(self.sc(self.project / 'index.html').exists())
        self.assertTrue(self.sc(self.project / 'board.html').exists())
        self.assertEqual(snapshot(nested), before)
        for name in ['ignored.txt', 'ignored-dir/hidden.txt', 'linked.txt', self.project.name + '-board.md', self.project.name + '-board.html']:
            self.assertFalse(self.sc(self.project / name).exists())
            self.assertNotIn(name, output)
        self.assertEqual(snapshot(self.sibling), self.sibling_before)

    def test_copy_folder_with_inbox_child_is_user_material(self):
        folder = self.project / 'drafts'
        (folder / '01-inbox').mkdir(parents=True)
        (folder / 'notes.txt').write_text('notes')
        (folder / '01-inbox/item.txt').write_text('item')
        self.activate('N1')
        copied = self.project / 'slides'
        shutil.copytree(folder, copied)
        self.activate('N2')
        for name in ['notes.txt', '01-inbox/item.txt']:
            old = front(self.sc(folder / name))
            new = front(self.sc(copied / name))
            self.assertNotEqual(old['uid'], new['uid'])
            self.assertEqual(new['relations'], [{'rel': 'copy_of', 'to': old['uid']}])

    def test_finder_move_preserves_extra_membership_and_metadata(self):
        from lib import import_pair, project_inbox
        self.activate('M1')
        uid = front(self.companion)['uid']
        record = self.studio.files / f'{uid}.md'
        extra = 'aaaa00000043'  # A deliberate nonphysical project relation.
        metadata = dict(owner='researcher', description='do not discard', tags=['intentional'],
                        member_of=[*front(record)['member_of'], extra])
        for path in [record, self.companion]:
            import_pair.patch_location(path, metadata)
        project_inbox._tool('tropo-rebuild-index').freshen_many({uid}, self.root)
        extra_record = self.studio.files / f'{extra}.md'
        before_extra = extra_record.read_bytes()
        destination = self.project / 'moved.pptx'
        self.drop.rename(destination)
        self.activate('M2')
        after = front(record)
        self.assertEqual(after['member_of'], [PROJECT, extra])
        for key in ['owner', 'description', 'tags']:
            self.assertEqual(after[key], metadata[key])
        self.assertEqual(extra_record.read_bytes(), before_extra)
        from urllib.parse import unquote
        import re
        link = re.search(r'\*\*Source:\*\* \[.*?\]\((.*?)\)', record.read_text()).group(1)
        self.assertEqual((record.parent / unquote(link)).resolve(), destination)

    def test_finder_move_historical_scalar_membership(self):
        from lib import import_pair, project_inbox
        self.activate('M1')
        uid = front(self.companion)['uid']
        record = self.studio.files / f'{uid}.md'
        parent = front(record)['member_of'][0]
        for path in [record, self.companion]:
            import_pair.patch_location(path, {'member_of': parent})
        project_inbox._tool('tropo-rebuild-index').freshen_many({uid}, self.root)
        destination = self.project / 'moved.pptx'
        self.drop.rename(destination)
        self.activate('M2')
        self.assertEqual(front(record)['member_of'], [PROJECT])
        self.assertEqual(front(self.sc(destination))['uid'], uid)

    def test_fault_retry_refuses_intervening_edit(self):
        self.activate('M1')
        uid = front(self.companion)['uid']
        destination = self.project / self.drop.name
        self.drop.rename(destination)
        with patch.dict(os.environ, TROPO_PAIR_MOVE_FAULT='after-journal'):
            self.activate('M2')
        record = self.studio.files / f'{uid}.md'
        record.write_text(record.read_text() + '\nIntervening authored note.\n')
        authored = record.read_bytes()
        # A conflict is an honest warning, never a success or an overwrite.
        output = super().activate('M2')
        self.assertIn('move retry conflict', output)
        self.assertEqual(record.read_bytes(), authored)
        self.assertTrue(self.companion.exists())
        self.assertFalse(self.sc(destination).exists())

    def test_fault_retry_refuses_different_destination_bytes(self):
        self.activate('M1')
        destination = self.project / self.drop.name
        self.drop.rename(destination)
        with patch.dict(os.environ, TROPO_PAIR_MOVE_FAULT='after-journal'):
            self.activate('M2')
        destination.write_bytes(b'a replacement document')
        output = super().activate('M2')
        self.assertIn('move retry conflict', output)
        self.assertEqual(destination.read_bytes(), b'a replacement document')
        self.assertTrue(self.companion.exists())

    def sibling_pair(self):
        # Seed the sibling using its bound actor's ordinary activation.
        self.activate('M0')
        actor = self.root / 'agents/summer'
        actor.mkdir()
        (actor / 'summer-activation.md').write_text('---\nagent: summer\nagent_root_uid: aaaa00000042\n---\n')
        self.activate('S1', agent='summer')
        path = self.sibling / '01-inbox/Summer speaker.pptx'
        return path, front(self.sc(path))['uid']

    def test_sibling_out_of_scope_is_pending(self):
        source, uid = self.sibling_pair()
        destination = self.project / 'summer.pptx'
        source.rename(destination)
        before = snapshot(self.sibling)
        output = self.activate('M1')
        self.assertIn('Pending', output)
        self.assertIn(uid, output)
        self.assertNotIn('tropo-import-walker.py relink', output)
        self.assertIn('writable access to both', output)
        self.assertFalse(self.sc(destination).exists())
        self.assertEqual(snapshot(self.sibling), before)
        self.assert_unique()
        print('sibling bytes unchanged; out-of-scope identity retained pending', uid)

    def test_sibling_allowed_two_home_move(self):
        from lib import project_inbox, pair_move
        source, uid = self.sibling_pair()
        destination = self.project / 'summer.pptx'
        source.rename(destination)
        # Ordinary destination activation demonstrates the same pending path;
        # the locked spec explicitly supplies two homes through the library.
        self.activate('M1')
        sibling_before = snapshot(self.sibling)
        vault_before = snapshot(self.studio.files)
        old_parents = front(self.studio.files / f'{uid}.md')['member_of']
        walker = project_inbox._tool('tropo-import-walker')
        walker._mint_mod_iw.set_studio_root(self.root)
        with project_inbox.index_surfaces.index_write_lock(self.root):
            pair_move.apply(self.root, self.project, walker, project_inbox._tool('tropo-rebuild-index').freshen_many,
                            actor='researcher', writable_homes=[self.project, self.sibling])
        self.assertEqual(front(self.sc(destination))['uid'], uid)
        self.assert_sql_membership([(uid, [PROJECT])])
        sibling_before.pop(self.sc(source).relative_to(self.sibling))
        self.assertEqual(snapshot(self.sibling), sibling_before)
        allowed_records = {Path(f'{member}.md') for member in [uid, PROJECT, *old_parents]}
        vault_after = snapshot(self.studio.files)
        self.assertTrue(all(vault_after[name] == data for name, data in vault_before.items() if name not in allowed_records))
        self.assertNotIn(uid, (self.studio.files / f'{old_parents[0]}.md').read_text().split('## Members')[1])
        self.assertIn(uid, (self.studio.files / f'{PROJECT}.md').read_text().split('## Members')[1])
        self.assert_unique()
        print('allowed cross-home move', uid, 'from sibling folder/project to', [PROJECT])

    def test_ambiguous_hidden_candidate_is_redacted(self):
        source, uid = self.sibling_pair()
        destination = self.project / 'candidate.pptx'
        source.rename(destination)
        before = snapshot(self.sibling)
        output = self.hidden_activation()
        self.assertIn('a match outside your access', output)
        for secret in [uid, source.name, str(source.relative_to(self.root))]:
            self.assertNotIn(secret, output)
        self.assertFalse(self.sc(destination).exists())
        self.assertEqual(snapshot(self.sibling), before)

    def test_ambiguous_unique_hidden_orphan_in_writable_home(self):
        self.activate('H0')
        uid = front(self.companion)['uid']
        target = self.project / 'candidate.pptx'
        self.drop.rename(target)
        output = self.hidden_activation()
        self.assertIn('Pending', output)
        self.assertIn('a match outside your access', output)
        self.assertNotIn('[WARN] project inbox:', output)
        for secret in [uid, self.drop.name, str(self.drop.relative_to(self.root))]:
            self.assertNotIn(secret, output)
        self.assertFalse(self.sc(target).exists())

    def hidden_activation(self):
        pointer = self.root / 'agents/researcher/researcher-activation.md'
        pointer.write_text(pointer.read_text().replace('aaaa00000044', 'a1a1a1a1'))
        tools = Path(__file__).resolve().parents[1]
        # Inject a real B4a fixture resolver at the production constructor
        # boundary; the real projection, graph, boot command and intake run.
        script = '''import sys, runpy
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lib.viewer_projection import ViewerProjection, SqliteGraphSource
from tests.test_viewer_projection import base_resolver, base_context
ViewerProjection.from_repo_root = classmethod(lambda cls, root: cls.from_resolver(
    SqliteGraphSource(Path(root) / 'vault/00-index.sqlite', Path(root)),
    base_resolver(), audience_context=base_context()))
tool = str(Path(sys.argv[1]) / 'tropo-boot-run.py')
sys.argv = [tool, '--studio', sys.argv[2], 'open', '--agent', 'researcher', '--generation', 'H1']
runpy.run_path(tool, run_name='__main__')
'''
        result = subprocess.run([sys.executable, '-c', script, str(tools), str(self.root)],
                                capture_output=True, text=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        return output

    def test_mutation_person_shaped_slips(self):
        tools = Path(__file__).resolve().parents[1]
        mutations = [
            ('one-to-one', 'lib/pair_move.py',
             "len(choices) == 1 and counts[choices[0]['uid']] == 1", "bool(choices)",
             'test_ambiguous_one_orphan_two_candidates'),
            ('delete-before-rename', 'lib/pair_move.py',
             'os.replace(previous, destination)', "previous.unlink()\n        fault('after-sidecar-rename')\n        os.replace(previous, destination)",
             'test_fault_retry_each_boundary'),
            ('new-name-hash', 'lib/pair_move.py',
             "meta.get('source_filename') if method == 'stable-id' else None", 'path.name',
             'test_rename_all_fingerprints'),
            ('trust-carried-copy', 'lib/pair_move.py',
             "kind, choices = 'copy', [carried]", "kind, choices = 'in place', [carried]",
             'test_copy_carried_folder'),
            ('omit-writable-scope', 'lib/pair_move.py',
             "not inside(studio / choices[0]['original_path'], writable_homes)", 'False',
             'test_sibling_out_of_scope_is_pending'),
            ('copy-edge-for-any-match', 'lib/pair_move.py',
             "len(choices) == 1 and choices[0]['uid'] in visibility", "bool(choices) and choices[0]['uid'] in visibility",
             'test_copy_single_and_multiple_live'),
            ('omit-candidate-uniqueness', 'lib/pair_move.py',
             "len(choices) == 1 and counts[choices[0]['uid']] == 1", "counts[choices[0]['uid']] == 1",
             'test_ambiguous_one_candidate_two_orphans'),
            ('omit-visibility-only', 'lib/pair_move.py',
             "(visible_uids is not None and choices[0]['uid'] not in visible_uids)", 'False',
             'test_ambiguous_unique_hidden_orphan_in_writable_home'),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / 'vault/tools'
            shutil.copytree(tools, copied, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            shutil.copytree(tools.parents[1] / '.tropo/scripts', Path(temporary) / '.tropo/scripts',
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            suite = copied / 'tests/test_project_file_moves_f015b39f9fb2.py'
            for name, relative, original, replacement, test in mutations:
                with self.subTest(mutation=name):
                    path = copied / relative
                    source = path.read_text()
                    self.assertEqual(source.count(original), 1)
                    path.write_text(source.replace(original, replacement))
                    command = [sys.executable, '-m', 'pytest', str(suite), '-q', '-k', test]
                    red = subprocess.run(command, cwd=temporary, capture_output=True, text=True)
                    self.assertNotEqual(red.returncode, 0, name + ': mutation survived')
                    self.assertIn('FAILED', red.stdout, red.stdout + red.stderr)
                    path.write_text(source)
                    green = subprocess.run(command, cwd=temporary, capture_output=True, text=True)
                    self.assertEqual(green.returncode, 0, green.stdout + green.stderr)
                    print(name, 'red under slip, green after restore')


# The old suite remains independently runnable; only the new behavior belongs here.
for _name in list(ProjectInboxActivation.__dict__):
    if _name.startswith('test_') and _name not in FileMoves.__dict__:
        setattr(FileMoves, _name, None)
del ProjectInboxActivation
