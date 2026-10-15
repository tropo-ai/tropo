#!/usr/bin/env python3
"""f015fc659ed0: the boot import scanner stops reporting the Studio's own standing root as orphans at every boot.

THE DEFECT (MindBridge, observed on v1.102.0). At activation Step 3.4.5 the scanner returned `anomaly_detected: true`
for twelve root entries: `.DS_Store`, `.gitignore`, `00-crew-brief.md`, `04-external-work/`, `CLONE-SETUP.md`,
`RELEASE-NOTES.md`, `groups/`, `knowledgebases/`, `library/`, `principals.json`, `projects/`, `tropo-app/`, and
recommended commissioning a reconciler. They are the Studio's standing layout, so the same answer follows at every boot
of every agent, and a signal that is always true teaches agents to read past it, so the real case, a new unreconciled
drop, is missed.

THE THREE CURES, each with a control that must keep its old answer:
  1. OS file-manager litter (`.DS_Store`, `Thumbs.db`, `desktop.ini`) is never source material. A lookalike
     (`.DS_Store.bak`) is.
  2. A root file that carries a `uid` AND whose index row says it lives at that root path is governed. A uid the index
     does not hold, a uid the index holds for a different path (a copy), or no uid at all, is still an orphan.
  3. A Studio names its standing root entries once, in `.tropo-studio/standing-root` (one exact name per line, `#`
     comments). The names are reported as `standing_root`, never silently dropped; a name that is not listed, a glob,
     and a path are not matched; a genuinely new entry still raises the anomaly and is the only one named.

Every case goes through the real CLI (`--studio-root`, `--json`), as the boot step runs it. Reds at the red commit are
ASSERTION reds: the tool reads none of the three yet.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tropo-scan-import-state.py'

STANDING_FILES = ('CLONE-SETUP.md', 'RELEASE-NOTES.md', 'principals.json')   # .gitignore is ignored by default, never standing
STANDING_FOLDERS = ('04-external-work', 'groups', 'knowledgebases', 'library', 'projects', 'tropo-app')
CREW_BRIEF_UID = '2b04c840'


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tropo-scan-standing-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / '.tropo').mkdir()

    def scan(self):
        proc = subprocess.run([sys.executable, str(TOOL), '--studio-root', str(self.root), '--json'],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def write(self, name: str, text: str = 'x\n') -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def standing(self, *names: str, comment: bool = True) -> None:
        lines = (['# the names this Studio has always had at its root', ''] if comment else []) + list(names)
        self.write('.tropo-studio/standing-root', '\n'.join(lines) + '\n')

    def index_jsonl(self, *rows: dict) -> None:
        self.write('vault/00-index.jsonl', ''.join(json.dumps(r) + '\n' for r in rows))

    def index_sqlite(self, *rows: dict) -> None:
        path = self.root / 'vault' / '00-index.sqlite'
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE entries (uid TEXT PRIMARY KEY, type TEXT, title TEXT, fm_json TEXT)')
        for row in rows:
            db.execute('INSERT INTO entries (uid,type,title,fm_json) VALUES (?,?,?,?)',
                       (row['uid'], row.get('type'), row.get('title'), json.dumps(row)))
        db.commit()
        db.close()

    def brief(self, uid: str = CREW_BRIEF_UID, name: str = '00-crew-brief.md') -> Path:
        return self.write(name, f'---\nuid: {uid}\ntype: note\ntitle: Crew brief\n---\n\nbody\n')


class OsLitterIsNotSource(Fixture):
    def test_file_manager_litter_is_quiet(self):
        for name in ('.DS_Store', 'Thumbs.db', 'desktop.ini'):
            self.write(name, '\x00binary\n')
        result = self.scan()
        self.assertFalse(result['anomaly_detected'], result['orphan_paths'])

    def test_a_lookalike_is_still_source(self):
        """The never-list is exact-name: a customer file merely named like litter still shows."""
        self.write('.DS_Store')
        self.assertFalse(self.scan()['anomaly_detected'])
        for lookalike in ('.DS_Store.bak', 'Thumbs.db.orig', 'my-desktop.ini', 'DS_Store'):
            self.write(lookalike)
        result = self.scan()
        self.assertTrue(result['anomaly_detected'])
        self.assertEqual(sorted(result['orphan_paths']), ['.DS_Store.bak', 'DS_Store', 'Thumbs.db.orig', 'my-desktop.ini'])


class AGovernedRootFileIsGoverned(Fixture):
    def test_a_uid_that_the_index_holds_for_this_path_is_governed_whichever_index_form(self):
        for form in ('jsonl', 'sqlite'):
            with self.subTest(index=form):
                (self.root / 'vault').mkdir(exist_ok=True)
                for stale in ('00-index.jsonl', '00-index.sqlite'):
                    (self.root / 'vault' / stale).unlink(missing_ok=True)
                self.brief()
                row = {'uid': CREW_BRIEF_UID, 'type': 'note', 'title': 'Crew brief', 'path': '00-crew-brief.md'}
                (self.index_jsonl if form == 'jsonl' else self.index_sqlite)(row)
                result = self.scan()
                self.assertFalse(result['anomaly_detected'], result['orphan_paths'])
                self.assertEqual(result['categories']['governed_files_at_root'], 1)

    def test_the_boundaries_each_stay_an_orphan(self):
        self.index_jsonl({'uid': CREW_BRIEF_UID, 'type': 'note', 'title': 'Crew brief', 'path': '00-crew-brief.md'})
        self.brief()                                                       # the control: governed
        self.assertFalse(self.scan()['anomaly_detected'])
        self.brief(uid='9f9f9f9f', name='not-in-the-index.md')              # a uid the index does not hold
        self.brief(name='a-copy.md')                                        # the same uid, a different path: a copy
        self.write('no-uid.md', '---\ntitle: no uid here\n---\n\nbody\n')   # frontmatter without a uid
        self.write('no-frontmatter.md', 'just text\n')
        self.write('binary.bin', '\x00\x01\x02')
        result = self.scan()
        self.assertTrue(result['anomaly_detected'])
        self.assertEqual(sorted(result['orphan_paths']),
                         ['a-copy.md', 'binary.bin', 'no-frontmatter.md', 'no-uid.md', 'not-in-the-index.md'])

    def test_a_copy_carrying_the_same_uid_is_an_orphan_with_a_sqlite_index_too(self):
        """The path comparison lives in two readers, one per index form; each needs its own copy case."""
        self.index_sqlite({'uid': CREW_BRIEF_UID, 'type': 'note', 'title': 'Crew brief', 'path': '00-crew-brief.md'})
        self.brief()
        self.assertFalse(self.scan()['anomaly_detected'])
        self.brief(name='a-copy.md')
        result = self.scan()
        self.assertTrue(result['anomaly_detected'])
        self.assertEqual(result['orphan_paths'], ['a-copy.md'])

    def test_with_no_index_at_all_nothing_is_confirmed(self):
        """A Studio that has not built its index cannot say a file is governed: the answer stays orphan."""
        self.brief()
        result = self.scan()
        self.assertTrue(result['anomaly_detected'])
        self.assertEqual(result['orphan_paths'], ['00-crew-brief.md'])


class TheScanNeverBlocksOnWhatIsAtTheRoot(Fixture):
    def test_a_named_pipe_at_the_root_does_not_hang_the_boot(self):
        """The uid reader opens root files: opening a FIFO with no writer blocks forever, and the boot step waits on
        this scan. Only regular files are read; the pipe is simply an orphan."""
        import os
        os.mkfifo(self.root / 'pipe')
        proc = subprocess.run([sys.executable, str(TOOL), '--studio-root', str(self.root), '--json'],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['orphan_paths'], ['pipe'])


class AStudioNamesItsStandingRoot(Fixture):
    def test_a_listed_name_that_is_also_governed_counts_as_governed(self):
        self.write('notes.md')
        self.write('.tropo-studio/notes.md.tropo.md', '---\ntype: external-artifact\n---\n')
        self.standing('notes.md')
        result = self.scan()
        self.assertEqual(result['categories']['governed_files_at_root'], 1)
        self.assertEqual(result['categories']['standing_root'], 0)
        self.assertEqual(result['standing_paths'], [])

    def test_named_entries_are_quiet_and_reported_not_dropped(self):
        for name in STANDING_FILES:
            self.write(name)
        for name in STANDING_FOLDERS:
            (self.root / name).mkdir()
            self.write(f'{name}/content.md')
        self.assertTrue(self.scan()['anomaly_detected'])                      # before it is named
        self.standing(*STANDING_FILES, *(f'{n}/' for n in STANDING_FOLDERS))
        result = self.scan()
        self.assertFalse(result['anomaly_detected'], result['orphan_paths'])
        self.assertEqual(result['categories']['standing_root'], len(STANDING_FILES) + len(STANDING_FOLDERS))
        self.assertEqual(sorted(result['standing_paths']),
                         sorted([*STANDING_FILES, *(f'{n}/' for n in STANDING_FOLDERS)]))

    def test_a_genuinely_new_entry_is_the_only_one_named(self):
        for name in STANDING_FILES:
            self.write(name)
        for name in STANDING_FOLDERS:
            (self.root / name).mkdir()
        self.standing(*STANDING_FILES, *STANDING_FOLDERS)
        self.assertFalse(self.scan()['anomaly_detected'])
        (self.root / 'client-drop-2026-10').mkdir()
        self.write('client-drop-2026-10/brief.docx', 'docx')
        result = self.scan()
        self.assertTrue(result['anomaly_detected'])
        self.assertEqual(result['orphan_paths'], ['client-drop-2026-10/'])
        self.assertEqual(result['categories']['orphan_folders'], 1)
        self.assertEqual(result['categories']['orphan_files'], 0)

    def test_names_match_exactly_and_never_as_patterns_or_paths(self):
        self.write('notes.md')
        self.write('other.md')
        (self.root / 'sub').mkdir()
        for hostile in ('*', '*.md', '**', '.', '..', '/', '/notes.md', './notes.md', 'sub/notes.md', 'NOTES.MD', 'notes.m?'):
            with self.subTest(entry=hostile):
                self.standing(hostile)
                result = self.scan()
                self.assertTrue(result['anomaly_detected'], f'{hostile!r} silenced the scan')
                self.assertEqual(sorted(result['orphan_paths']), ['notes.md', 'other.md', 'sub/'])

    def test_comments_blank_lines_whitespace_and_unknown_names_are_harmless(self):
        self.write('notes.md')
        self.write('other.md')
        self.write('.tropo-studio/standing-root', '# a comment\n\n   \n  notes.md  \nnot-here.md\n#other.md\n')
        result = self.scan()
        self.assertEqual(result['orphan_paths'], ['other.md'])
        self.assertEqual(result['standing_paths'], ['notes.md'])

    def test_the_file_may_be_missing_or_unreadable_without_breaking_the_scan(self):
        self.write('notes.md')
        self.assertEqual(self.scan()['orphan_paths'], ['notes.md'])           # no .tropo-studio at all
        (self.root / '.tropo-studio' / 'standing-root').mkdir(parents=True)   # a directory where the file should be
        self.assertEqual(self.scan()['orphan_paths'], ['notes.md'])

    def test_the_report_names_the_cure_when_there_is_an_anomaly_and_not_when_there_is_none(self):
        self.write('notes.md')
        result = self.scan()
        self.assertIn('.tropo-studio/standing-root', result['anomaly_summary'])
        self.write('.tropo-studio/standing-root', 'notes.md\n')
        self.assertNotIn('standing-root', self.scan()['anomaly_summary'])


class TheTasksOwnFixture(Fixture):
    """The task's verification, as written: the twelve MindBridge entries report no anomaly once the Studio has named
    its layout, and one new unreconciled folder reports true naming only that folder."""

    def build_twelve(self):
        self.write('.DS_Store', '\x00')
        self.write('.gitignore')
        self.brief()
        self.index_jsonl({'uid': CREW_BRIEF_UID, 'type': 'note', 'title': 'Crew brief', 'path': '00-crew-brief.md'})
        for name in ('CLONE-SETUP.md', 'RELEASE-NOTES.md', 'principals.json'):
            self.write(name)
        for name in ('04-external-work', 'groups', 'knowledgebases', 'library', 'projects', 'tropo-app'):
            self.write(f'{name}/content.md')

    def test_the_twelve_are_quiet_once_named_and_a_new_drop_is_the_only_one_named(self):
        self.build_twelve()
        before = self.scan()
        self.assertTrue(before['anomaly_detected'])
        self.assertEqual(sorted(before['orphan_paths']), ['04-external-work/', 'CLONE-SETUP.md', 'RELEASE-NOTES.md', 'groups/',
                                                          'knowledgebases/', 'library/', 'principals.json', 'projects/', 'tropo-app/'])
        self.standing('CLONE-SETUP.md', 'RELEASE-NOTES.md', 'principals.json', '04-external-work', 'groups', 'knowledgebases',
                      'library', 'projects', 'tropo-app')
        quiet = self.scan()
        self.assertFalse(quiet['anomaly_detected'], quiet['orphan_paths'])
        self.assertEqual(quiet['trigger_recommendation'], 'no-action')
        (self.root / 'new-client-drop').mkdir()
        self.write('new-client-drop/a.docx')
        loud = self.scan()
        self.assertTrue(loud['anomaly_detected'])
        self.assertEqual(loud['orphan_paths'], ['new-client-drop/'])


if __name__ == '__main__':
    unittest.main()
