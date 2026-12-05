#!/usr/bin/env python3
"""f015b5c18eb4: tropo-sync fast-forwards over uncommitted files that already equal origin.

The defect (argus-a208, 2026-10-04): a tree holds uncommitted files whose bytes already equal what origin
now holds (an agent wrote them here, then published them from another clone, or two clones rendered the
same derived file). `git merge --ff-only` refuses, and the tool's answer was "git stash && git pull
--ff-only && git stash pop", which races a live writer. The cure, done by hand twice and verified:
for each path git is blocked on, compare the working-tree bytes with the incoming blob; when EVERY one
is equal, stage exactly those paths, retry the fast-forward once, and say so; when any differs or the
retry refuses, unstage exactly those paths and print today's message plus a line naming what differs.
Never stage a path git did not name. Never stash.

The comparison is git's own (`hash-object --path` against the incoming blob), not raw bytes: governed
files go through clean and smudge filters, and a CRLF working copy of an `eol=lf` file equals its blob.

Real fixtures: test_tropo_sync_f015e595b56b's bare remote, author clone and reader clone, and the real tool.
A race is injected by the same `mutation` hook that suite uses.

WHAT TURNS EACH TEST RED (the controls: mutate_tropo_sync_identical_f015b5c18eb4.py):
  test_identical_*                          -> remove the retry (A208's own control: reports NOT fast-forwarded)
  test_one_byte_different_*                 -> stage without comparing; or skip the unstage after a refusal
  test_a_mix_*                              -> stage the equal ones when another differs (all-or-nothing)
  test_a_file_changed_after_the_check_*     -> skip the unstage after a refused retry
  test_an_untracked_*                       -> handle tracked paths only
  test_unrelated_state_*                    -> `git add -A`, or an unscoped reset
  test_a_crlf_*                             -> compare raw bytes
"""
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import test_tropo_sync_f015e595b56b as base  # noqa: E402  (only Fixture, git and sync are used from it)

git, sync, Fixture = base.git, base.sync, base.Fixture

SHARED = 'shared line\nsecond line\n'

#: Run in the tool's process after import: say every `git merge` the tool makes. The end state cannot tell
#: "never staged" from "staged, refused, unstaged", so the number of merge attempts is what proves the retry
#: ran exactly when it should (once over equal files, never when any path differs).
COUNT_MERGES = (
    "real = ts._git\n"
    "def counting(root, *a, **k):\n"
    "    if 'merge' in a:\n"
    "        print('MERGE CALL', file=sys.stderr)\n"
    "    return real(root, *a, **k)\n"
    "ts._git = counting\n")


class IdenticalFilesDoNotBlockTheFastForward(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        Fixture.build_once()

    @classmethod
    def tearDownClass(cls):
        Fixture.drop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.fx = Fixture(Path(self._tmp.name))
        self.reader = self.fx.reader

    def _head(self):
        return git(self.reader, 'rev-parse', 'HEAD').stdout.strip()

    def _origin(self):
        return git(self.reader, 'rev-parse', 'origin/main').stdout.strip()

    def _staged(self):
        return set(git(self.reader, 'diff', '--cached', '--name-only').stdout.split())

    def _read(self, rel):
        return (self.reader / rel).read_text()

    def _line(self, out, start):
        return next((ln for ln in out.stdout.splitlines() if ln.startswith(start)), '')

    # --- A208's four verification cases --------------------------------------------------------------

    def test_identical_uncommitted_file_fast_forwards_names_it_and_leaves_nothing_staged(self):
        self.fx.author_pushes_event(2, 'hello', extra_file=('notes.txt', SHARED))
        (self.reader / 'notes.txt').write_text(SHARED)                 # same bytes, not committed
        out = sync(self.reader, mutation=COUNT_MERGES)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertEqual(2, out.stderr.count('MERGE CALL'), 'the first attempt and exactly one retry')
        said = self._line(out, 'ff-pull: fast-forwarded')
        self.assertIn('fast-forwarded 1 commit(s) over 1 uncommitted file(s) already equal to origin', said,
                      'the retry must say it ran: ' + out.stdout)
        self.assertIn('notes.txt', said)
        self.assertEqual(self._origin(), self._head(), 'the tree did not reach origin')
        self.assertEqual(set(), self._staged(), 'the retry left something staged')
        self.assertEqual('', git(self.reader, 'status', '--porcelain', '--', 'notes.txt').stdout.strip())

    def test_one_byte_different_does_not_fast_forward_and_names_the_path_as_differing(self):
        self.fx.author_pushes_event(2, 'hello', extra_file=('notes.txt', SHARED))
        (self.reader / 'notes.txt').write_text('shared line\nsecond line!\n')
        head = self._head()
        out = sync(self.reader, mutation=COUNT_MERGES)
        self.assertEqual(1, out.returncode, out.stdout + out.stderr)
        self.assertEqual(1, out.stderr.count('MERGE CALL'), 'a retry was attempted over a file that differs')
        self.assertIn('NOT fast-forwarded (a locally modified tracked file', out.stdout, "today's message must stay")
        self.assertIn('ff-pull: git said:', out.stdout)
        self.assertIn('differ from origin', self._line(out, 'ff-pull: these paths'), 'the differing path must be named')
        self.assertIn('notes.txt', self._line(out, 'ff-pull: these paths'))
        self.assertEqual(set(), self._staged(), 'a path was left staged')
        self.assertEqual('shared line\nsecond line!\n', self._read('notes.txt'), 'a local edit was touched')
        self.assertEqual(head, self._head(), 'HEAD moved')

    def test_a_file_changed_after_the_check_is_kept_unstaged_and_the_tree_is_left_behind(self):
        """A208's race case: the bytes change after the equality check and before the retry."""
        self.fx.author_pushes_event(2, 'hello', extra_file=('notes.txt', SHARED))
        (self.reader / 'notes.txt').write_text(SHARED)
        head = self._head()
        racing = (
            "real = ts._git\n"
            "def racing(root, *a, **k):\n"
            "    if 'add' in a:\n"
            "        (root / 'notes.txt').write_text('changed after the check\\n')\n"
            "        print('RACE INJECTED', file=sys.stderr)\n"
            "    return real(root, *a, **k)\n"
            "ts._git = racing\n")
        out = sync(self.reader, mutation=racing)
        self.assertIn('RACE INJECTED', out.stderr, 'the injected race never ran, so this test proved nothing')
        self.assertEqual(1, out.returncode, out.stdout + out.stderr)
        self.assertIn('NOT fast-forwarded', out.stdout)
        self.assertEqual(set(), self._staged(), 'the refused retry left the path staged')
        self.assertEqual('changed after the check\n', self._read('notes.txt'), 'the racing writer lost its bytes')
        self.assertEqual(head, self._head(), 'HEAD moved')

    # --- the cases a careful reader adds --------------------------------------------------------------

    def test_a_mix_of_equal_and_different_files_stages_nothing_at_all(self):
        self.fx.author_pushes_event(2, 'one', extra_file=('notes.txt', SHARED))
        self.fx.author_pushes_event(3, 'two', extra_file=('extra.txt', 'from origin\n'))
        (self.reader / 'notes.txt').write_text(SHARED)                 # equal
        (self.reader / 'extra.txt').write_text('mine, different\n')   # untracked here, a different file there
        head = self._head()
        out = sync(self.reader, mutation=COUNT_MERGES)
        self.assertEqual(1, out.returncode, out.stdout + out.stderr)
        self.assertEqual(1, out.stderr.count('MERGE CALL'), 'the equal file was staged for a retry although another path differs')
        said = self._line(out, 'ff-pull: these paths')
        self.assertIn('extra.txt', said)
        self.assertNotIn('notes.txt', said, 'an equal file was named as differing')
        self.assertEqual(set(), self._staged(), 'the equal file was staged although another path differs')
        self.assertEqual(SHARED, self._read('notes.txt'))
        self.assertEqual('mine, different\n', self._read('extra.txt'))
        self.assertEqual(head, self._head())

    def test_an_untracked_file_that_origin_adds_identically_is_handled_too(self):
        self.fx.author_pushes_event(2, 'hello', extra_file=('new.txt', 'from origin\n'))
        (self.reader / 'new.txt').write_text('from origin\n')
        out = sync(self.reader)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertIn('over 1 uncommitted file(s) already equal to origin', out.stdout)
        self.assertIn('new.txt', self._line(out, 'ff-pull: fast-forwarded'))
        self.assertEqual(self._origin(), self._head())
        self.assertEqual(set(), self._staged())

    def test_unrelated_state_is_never_staged_unstaged_or_touched(self):
        self.fx.author_pushes_event(2, 'hello', extra_file=('notes.txt', SHARED))
        (self.reader / 'notes.txt').write_text(SHARED)
        (self.reader / 'neighbour.txt').write_text('a neighbour staged this\n')
        git(self.reader, 'add', '--', 'neighbour.txt')                 # someone else's staged file
        agent = self.reader / 'vault' / 'agents' / 'aaaa0001.md'
        before = agent.read_text()
        agent.write_text(before + 'local note, never committed\n')     # someone else's dirty tracked file
        out = sync(self.reader)
        self.assertEqual(0, out.returncode, out.stdout + out.stderr)
        self.assertEqual({'neighbour.txt'}, self._staged(), "a neighbour's staged set changed")
        self.assertEqual(before + 'local note, never committed\n', agent.read_text(), 'an unrelated dirty file changed')
        self.assertEqual(self._origin(), self._head())

    def test_a_neighbours_staged_file_stays_staged_when_our_retry_is_refused(self):
        """Only paths WE staged are unstaged. A neighbour staged new.txt (it equals origin's); the retry is then
        refused over notes.txt, which a racing writer changed. Unstaging 'everything we touched' would take
        the neighbour's staging with it."""
        self.fx.author_pushes_event(2, 'one', extra_file=('notes.txt', SHARED))
        self.fx.author_pushes_event(3, 'two', extra_file=('new.txt', 'from origin\n'))
        (self.reader / 'notes.txt').write_text(SHARED)
        (self.reader / 'new.txt').write_text('from origin\n')
        git(self.reader, 'add', '--', 'new.txt')                       # the neighbour's staging
        head = self._head()
        racing = (
            "real = ts._git\n"
            "def racing(root, *a, **k):\n"
            "    if 'add' in a:\n"
            "        (root / 'notes.txt').write_text('changed after the check\\n')\n"
            "        print('RACE INJECTED', file=sys.stderr)\n"
            "    return real(root, *a, **k)\n"
            "ts._git = racing\n")
        out = sync(self.reader, mutation=racing)
        self.assertIn('RACE INJECTED', out.stderr, 'the injected race never ran, so this test proved nothing')
        self.assertEqual(1, out.returncode, out.stdout + out.stderr)
        self.assertEqual({'new.txt'}, self._staged(), "the neighbour's staged file was unstaged, or ours stayed staged")
        self.assertEqual('changed after the check\n', self._read('notes.txt'))
        self.assertEqual(head, self._head())

    def test_a_file_that_differs_only_in_its_mode_is_left_to_todays_message(self):
        """Same bytes, executable here and not upstream: an add would stage the mode change, and the retry
        would be refused. The mode is part of "equal"."""
        self.fx.author_pushes_event(2, 'hello', extra_file=('notes.txt', SHARED))
        path = self.reader / 'notes.txt'
        path.write_text(SHARED)
        path.chmod(0o755)
        out = sync(self.reader, mutation=COUNT_MERGES)
        self.assertEqual(1, out.returncode, out.stdout + out.stderr)
        self.assertEqual(1, out.stderr.count('MERGE CALL'), 'a retry was attempted over a file whose mode differs')
        self.assertIn('notes.txt', self._line(out, 'ff-pull: these paths differ from origin'))
        self.assertEqual(set(), self._staged())

    def test_a_crlf_working_copy_equals_its_lf_blob_because_git_does_the_comparing(self):
        """Governed Markdown goes through clean and smudge filters, so raw bytes are the wrong comparison."""
        self.fx.author_pushes_event(2, 'attrs', extra_file=('.gitattributes', 'crlf.txt text eol=lf\n'))
        self.fx.author_pushes_event(3, 'file', extra_file=('crlf.txt', 'a\n'))
        first = sync(self.reader)
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        self.fx.author_pushes_event(4, 'edit', extra_file=('crlf.txt', 'a\nb\n'))
        (self.reader / 'crlf.txt').write_bytes(b'a\r\nb\r\n')          # the same text, in this machine's line endings
        out = sync(self.reader)
        self.assertEqual(0, out.returncode, 'raw bytes were compared: ' + out.stdout + out.stderr)
        self.assertIn('already equal to origin', out.stdout)
        self.assertEqual(self._origin(), self._head())
        self.assertEqual(set(), self._staged())


if __name__ == '__main__':
    unittest.main()
