#!/usr/bin/env python3
"""f015d2d0d7a7 — `tropo-commit.py --push` learns where origin is BEFORE it commits.

The defect, 2026-10-04 (twice): --push committed by pathspec, then fetched, and refused the push
because origin had moved. The commit already existed, so the shared primary was left AHEAD of origin
and BEHIND it at once, and every other agent's fast-forward and every --push in that tree failed until
someone merged by hand. A third shape, found reading tropo-lineage's cure (f01562c7263e): a neighbour's
UNPUSHED commit on main would be published by this agent's push, with exit 0.

The cure, mirrored from tropo-lineage's commit_and_push: with --push, on main, before anything is
staged: fetch; BEHIND fast-forwards, and when git refuses (a local edit is in the way) nothing is
committed and the file is named. AHEAD of origin (A218, evt 3478: refuse the PUSH, not the commit):
the commit lands locally, nothing is pushed, and the earlier commits that would have ridden along are
named, because only the push publishes a neighbour's work and refusing the commit would block
offline work after one commit. The fetch decides nothing: offline, the same checks run against the
last-known origin/main. Part 2 of R5 (rebase the one commit after a refused push) is NOT built (A218),
and the recovery hint is generic: this module ships to every Studio, so it names no crew path. Without --push,
behavior is unchanged. Real tests: the CLI, a bare origin and a second clone that moves it.

WHAT TURNS EACH TEST RED (the controls live in mutate_tropo_commit_integrate_f015d2d0d7a7.py):
  test_origin_moved_and_integrable_*        -> remove the integrate call from tropo-commit.py main()
                                               (the old commit-first order: the task's own control)
  test_origin_moved_with_a_dirty_file_*     -> ignore a failed fast-forward, or use `reset --hard`
  test_a_neighbours_unpushed_commit_*       -> push anyway when ahead (the old behavior: publishes it)
  test_diverged_*                           -> push anyway when ahead, or refuse the commit
  test_the_recovery_hint_is_generic_*       -> name a crew helper script in the hint (A218's gate refused that)
  test_the_shipped_files_name_no_crew_path_* -> a crew path anywhere in lib/scoped_commit.py or tropo-commit.py
  test_offline_and_ahead_*                  -> run the checks only when the fetch worked (G1's mistake),
                                               or refuse the commit instead of the push
  test_without_push_*                       -> integrate without --push
  PINS (green at the base, kept green): test_origin_unmoved_*, and the no-push half of test_without_push_*.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TOOLS))
import git_env  # noqa: E402
from lib import scoped_commit as sc  # noqa: E402

CLI = TOOLS / 'tropo-commit.py'

REFUSED = 10
NOT_PUSHED = 13
#: Where an earlier cut of this change looked for a crew helper script. A decoy is put there; nothing may use it.
OLD_CREW_SCRIPT_REL = Path('agents/talos/.tropo-capsule/workspace/t118/tools/push-rebase.sh')


class Studio:
    """A bare origin, the Studio tree under test (on main, in step with origin), and a second
    clone that stands for every other machine: it moves origin while this tree is not looking."""

    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.origin = self.tmp / 'origin.git'
        git_env.git_run('init', '-q', '--bare', str(self.origin), cwd=self.tmp)
        self.root = git_env.init_repo(self.tmp / 'studio')
        for name in ('mine.txt', 'theirs.txt', 'keep.txt'):
            self.write(name, f'{name} v1\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'base')
        self.git('remote', 'add', 'origin', str(self.origin))
        self.git('push', '-q', 'origin', 'HEAD:main')
        self.base = self.head()
        self.other = self.tmp / 'other'
        git_env.git_run('clone', '-q', '-b', 'main', str(self.origin), str(self.other), cwd=self.tmp)
        git_env.git_run('config', 'user.name', 'Other', cwd=self.other)
        git_env.git_run('config', 'user.email', 'other@example.invalid', cwd=self.other)

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def read(self, rel):
        return (self.root / rel).read_text()

    def git(self, *args, check=True):
        return git_env.git_run(*args, cwd=self.root, check=check)

    def head(self):
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def tracking(self):
        """This tree's own last-known origin/main: moves only when this tree fetches."""
        return self.git('rev-parse', 'refs/remotes/origin/main').stdout.strip()

    def origin_main(self):
        return git_env.git_run('rev-parse', 'main', cwd=self.origin).stdout.strip()

    def elsewhere(self, rel, text, message='elsewhere'):
        """Another machine commits and pushes to origin. This tree has not fetched."""
        git_env.git_run('pull', '-q', '--ff-only', 'origin', 'main', cwd=self.other)
        (self.other / rel).write_text(text)
        git_env.git_run('add', '--', rel, cwd=self.other)
        git_env.git_run('commit', '-q', '-m', message, cwd=self.other)
        git_env.git_run('push', '-q', 'origin', 'HEAD:main', cwd=self.other)
        return git_env.git_run('rev-parse', 'HEAD', cwd=self.other).stdout.strip()

    def neighbour_commits_unpushed(self, rel='theirs.txt', subject='neighbours unpushed work'):
        """A neighbour in this tree committed on main and has not pushed."""
        self.write(rel, f'{subject}\n')                # the text follows the subject, so repeated calls each commit
        self.git('add', '--', rel)
        self.git('commit', '-q', '-m', subject)
        return self.head()

    def neighbour_stages(self, rel='theirs.txt'):
        self.write(rel, 'staged by a neighbour\n')
        self.git('add', '--', rel)

    def go_offline(self):
        self.git('remote', 'set-url', 'origin', str(self.tmp / 'no-such-origin.git'))

    def run(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=str(self.root),
                              env=git_env.scrubbed_env(), capture_output=True, text=True, timeout=120)


class IntegrateBeforeCommitting(unittest.TestCase):

    def _nothing_was_committed(self, s, head, cp):
        self.assertEqual(head, s.head(), 'a commit was made:\n' + cp.stdout + cp.stderr)
        self.assertNotIn('Traceback', cp.stderr)
        self.assertIn('Nothing was staged or committed', cp.stderr)

    def test_origin_moved_and_integrable_fast_forwards_commits_and_pushes(self):
        s = Studio(self)
        theirs = s.elsewhere('keep.txt', 'from elsewhere\n')
        s.neighbour_stages()                       # a neighbour's staged file must survive the fast-forward
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('fast-forwarded 1 commit(s)', cp.stdout, 'the integration branch must say it ran')
        self.assertIn('PUSHED', cp.stdout)
        self.assertEqual(s.origin_main(), s.head(), 'local does not equal origin')
        self.assertEqual(theirs, s.git('rev-parse', 'HEAD~1').stdout.strip(),
                         'my commit is not directly on top of the commit that moved origin (a merge or a rebase?)')
        self.assertEqual('from elsewhere\n', s.read('keep.txt'), 'the incoming file did not arrive')
        self.assertEqual('theirs.txt', s.git('diff', '--cached', '--name-only').stdout.strip(),
                         "the neighbour's staged file was lost")

    def test_origin_moved_with_a_dirty_file_in_the_way_commits_nothing_and_names_it(self):
        s = Studio(self)
        theirs = s.elsewhere('keep.txt', 'from elsewhere\n')
        s.write('keep.txt', 'my local edit, not committed\n')      # the file git cannot fast-forward over
        s.write('mine.txt', 'mine v2\n')
        head = s.head()
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(REFUSED, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('REFUSED', cp.stderr)
        self.assertIn('cannot fast-forward', cp.stderr)
        self.assertIn('keep.txt', cp.stderr, 'the file in the way must be named')
        self.assertIn('git pull --ff-only', cp.stderr, 'and the way to integrate')
        self._nothing_was_committed(s, head, cp)
        self.assertEqual('my local edit, not committed\n', s.read('keep.txt'), 'a local edit was overwritten')
        self.assertEqual('mine v2\n', s.read('mine.txt'))
        self.assertEqual(theirs, s.origin_main(), 'origin was written')
        # The task's own claim: no diverged commit is left, so the tree can still fast-forward.
        s.git('checkout', '-q', '--', 'keep.txt')
        merged = s.git('merge', '--ff-only', 'origin/main', check=False)
        self.assertEqual(0, merged.returncode, 'the tree can no longer fast-forward: ' + merged.stderr)
        self.assertEqual(theirs, s.head())

    def _committed_locally_and_not_pushed(self, s, unpushed, cp):
        """A218, evt 3478: when ahead, refuse the PUSH, not the commit. Mine lands on top of the earlier
        commit, nothing reaches origin, and the earlier commit is named by sha and subject."""
        self.assertEqual(NOT_PUSHED, cp.returncode, cp.stdout + cp.stderr)
        self.assertNotIn('Traceback', cp.stderr)
        self.assertIn('COMMITTED', cp.stdout, 'the commit itself must still be made')
        self.assertIn('NOT PUSHED', cp.stderr)
        self.assertIn('ahead of origin/main', cp.stderr)
        self.assertIn(unpushed[:9], cp.stderr, 'the earlier commit must be named by sha')
        self.assertIn('neighbours unpushed work', cp.stderr, 'and by subject')
        self.assertIn('This commit is local only', cp.stderr)
        self.assertEqual(unpushed, s.git('rev-parse', 'HEAD~1').stdout.strip(), 'my commit is not on top of the earlier one')
        self.assertNotEqual(unpushed, s.head())
        self.assertEqual('mine v2\n', s.git('show', 'HEAD:mine.txt').stdout)

    def test_a_neighbours_unpushed_commit_is_named_and_never_published_but_my_commit_lands(self):
        s = Studio(self)
        unpushed = s.neighbour_commits_unpushed()
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self._committed_locally_and_not_pushed(s, unpushed, cp)
        self.assertEqual(s.base, s.origin_main(), "the neighbour's commit reached origin")
        self.assertNotIn('diverged', cp.stderr, 'origin did not move: this is not a diverged tree')

    def test_diverged_commits_locally_publishes_nothing_and_says_diverged(self):
        s = Studio(self)
        unpushed = s.neighbour_commits_unpushed()
        theirs = s.elsewhere('keep.txt', 'from elsewhere\n')
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self._committed_locally_and_not_pushed(s, unpushed, cp)
        self.assertIn('diverged', cp.stderr)
        self.assertEqual(theirs, s.origin_main(), 'origin was written')

    def test_the_recovery_hint_is_generic_and_names_no_crew_path_even_when_a_script_sits_at_the_old_place(self):
        """A218's gate (evt 3487): lib/scoped_commit.py ships to customers, so the hint names no crew
        path and no helper script. A decoy at the place an earlier cut looked must change nothing."""
        s = Studio(self)
        unpushed = s.neighbour_commits_unpushed()
        s.elsewhere('keep.txt', 'from elsewhere\n')
        decoy = s.root / OLD_CREW_SCRIPT_REL
        decoy.parent.mkdir(parents=True, exist_ok=True)
        decoy.write_text('#!/bin/bash\nexit 0\n')
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self._committed_locally_and_not_pushed(s, unpushed, cp)
        self.assertIn('only when every unpushed commit is yours', cp.stderr)
        self.assertIn('git pull --rebase', cp.stderr, 'the generic cure must be given')
        for crew in ('push-rebase', '.tropo-capsule', 'agents/'):
            self.assertNotIn(crew, cp.stderr, f'a crew path ({crew}) reached a customer-facing message')

    def test_the_shipped_files_name_no_crew_path_at_all(self):
        """The finding itself, as a check on the source: these two files ship."""
        for shipped in (TOOLS / 'lib' / 'scoped_commit.py', CLI):
            text = shipped.read_text()
            for crew in ('push-rebase', '.tropo-capsule', 'agents/talos', 'workspace/t1'):
                # assertTrue, not assertNotIn: assertNotIn would put the whole file in the failure text.
                self.assertTrue(crew not in text, f'{shipped.name} names a crew path: {crew}')

    def test_offline_and_not_ahead_still_commits_locally_and_says_the_fetch_failed(self):
        s = Studio(self)
        s.go_offline()
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(NOT_PUSHED, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('COMMITTED', cp.stdout)
        self.assertIn('could not fetch', cp.stdout + cp.stderr, 'the failed fetch must be said')
        self.assertIn('NOT PUSHED', cp.stderr)
        self.assertEqual(s.base, s.git('rev-parse', 'HEAD~1').stdout.strip(), 'the local commit is the old behavior')

    def test_offline_and_ahead_commits_a_second_time_but_names_the_first_because_the_fetch_decides_nothing(self):
        """A218's case 6: refusing the COMMIT would block offline work after one commit. The check still runs
        offline, against the last-known origin/main, so the earlier commit is still named at the push."""
        s = Studio(self)
        unpushed = s.neighbour_commits_unpushed()
        s.go_offline()
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self._committed_locally_and_not_pushed(s, unpushed, cp)
        self.assertIn('could not fetch', cp.stdout + cp.stderr)
        s.write('keep.txt', 'a second offline commit\n')
        again = s.run('--push', '-m', 'second', '--', 'keep.txt')
        self.assertEqual(NOT_PUSHED, again.returncode, again.stdout + again.stderr)
        self.assertEqual('a second offline commit\n', s.git('show', 'HEAD:keep.txt').stdout,
                         'offline work was blocked after one commit')
        self.assertEqual(s.base, s.origin_main())

    def test_without_push_nothing_is_fetched_integrated_or_refused(self):
        s = Studio(self)
        s.elsewhere('keep.txt', 'from elsewhere\n')
        unpushed = s.neighbour_commits_unpushed()          # ahead AND behind: --push would refuse
        s.write('mine.txt', 'mine v2\n')
        tracking = s.tracking()
        cp = s.run('-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('COMMITTED', cp.stdout)
        self.assertNotIn('fast-forwarded', cp.stdout + cp.stderr)
        self.assertEqual(unpushed, s.git('rev-parse', 'HEAD~1').stdout.strip(), 'the commit landed where the tree was')
        self.assertEqual(tracking, s.tracking(), 'a commit without --push fetched')

    def test_dry_run_with_push_touches_nothing_and_says_it_did_not_integrate(self):
        s = Studio(self)
        s.elsewhere('keep.txt', 'from elsewhere\n')
        s.write('mine.txt', 'mine v2\n')
        head, tracking = s.head(), s.tracking()
        cp = s.run('--dry-run', '--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('DRY RUN', cp.stdout)
        self.assertIn('did not fetch or integrate', cp.stdout, 'the skip must be said')
        self.assertEqual(head, s.head())
        self.assertEqual(tracking, s.tracking(), 'a dry run fetched')

    def test_origin_unmoved_is_the_plain_push_with_no_integration_noise(self):
        """A PIN: green before the cure and after it."""
        s = Studio(self)
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('PUSHED', cp.stdout)
        self.assertNotIn('fast-forwarded', cp.stdout + cp.stderr)
        self.assertNotIn('could not fetch', cp.stdout + cp.stderr)
        self.assertEqual(s.origin_main(), s.head())
        self.assertEqual(s.base, s.git('rev-parse', 'HEAD~1').stdout.strip())


    # --- the paths a builder does not imagine: exceptions, non-zero exits, caps, a tree with no origin -----------

    def test_a_tree_that_never_saw_origin_commits_locally_and_does_not_invent_a_comparison(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        solo = git_env.init_repo(Path(tmp.name) / 'solo')
        (solo / 'a.txt').write_text('a v1\n')
        git_env.git_run('add', '-A', cwd=solo)
        git_env.git_run('commit', '-q', '-m', 'base', cwd=solo)
        (solo / 'a.txt').write_text('a v2\n')
        cp = subprocess.run([sys.executable, str(CLI), '--push', '-m', 'mine', '--', 'a.txt'], cwd=str(solo),
                            env=git_env.scrubbed_env(), capture_output=True, text=True, timeout=120)
        self.assertEqual(NOT_PUSHED, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('COMMITTED', cp.stdout)
        self.assertIn('could not fetch', cp.stdout + cp.stderr)
        self.assertNotIn('could not compare', cp.stdout + cp.stderr, 'a comparison with a ref that does not exist was tried')
        self.assertNotIn('Traceback', cp.stderr)

    def test_a_hung_fetch_is_said_and_never_escapes_and_the_ahead_check_still_runs(self):
        s = Studio(self)
        s.neighbour_commits_unpushed()
        real = sc._git

        def hung(root, *args, **kwargs):
            if args and args[0] == 'fetch':
                raise subprocess.TimeoutExpired('git fetch', 1)
            return real(root, *args, **kwargs)

        with mock.patch.object(sc, '_git', hung):
            try:
                got = sc.integrate_before_commit(s.root)
            except Exception as error:  # noqa: BLE001 - the assertion IS that nothing escapes
                self.fail(f'a hung fetch escaped integrate_before_commit as {type(error).__name__}')
        self.assertTrue(got.ok)
        self.assertEqual(1, got.ahead, 'the ahead check did not run after a failed fetch')
        self.assertIn('TimeoutExpired', ' '.join(got.notes))

    def test_a_failed_comparison_is_said_and_integrates_nothing(self):
        s = Studio(self)
        s.elsewhere('keep.txt', 'from elsewhere\n')
        real = sc._git
        head = s.head()

        def broken(root, *args, **kwargs):
            if args and args[0] == 'rev-list':
                return subprocess.CompletedProcess(args, 128, '', 'fatal: bad revision')
            return real(root, *args, **kwargs)

        with mock.patch.object(sc, '_git', broken):
            try:
                got = sc.integrate_before_commit(s.root)
            except Exception as error:  # noqa: BLE001
                self.fail(f'a failed comparison escaped as {type(error).__name__}')
        self.assertTrue(got.ok, 'a comparison that could not be made must not block the commit')
        self.assertIn('could not compare', ' '.join(got.notes))
        self.assertEqual(head, s.head(), 'something was fast-forwarded on a comparison that never happened')

    def test_more_than_five_unpushed_commits_are_capped_counted_and_newest_first(self):
        s = Studio(self)
        for number in range(1, 7):
            s.neighbour_commits_unpushed(rel=f'n{number}.txt', subject=f'unpushed-{number}')
        s.write('mine.txt', 'mine v2\n')
        cp = s.run('--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(NOT_PUSHED, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('6 commit(s) ahead of origin/main', cp.stderr)
        self.assertIn('and 1 more', cp.stderr)
        self.assertIn('unpushed-6', cp.stderr)
        self.assertIn('unpushed-2', cp.stderr)
        self.assertNotIn('unpushed-1', cp.stderr, 'the list is longer than five')

    def test_the_generic_recovery_hint_is_in_the_push_time_refusal_when_origin_moves_after_the_commit(self):
        """The residual window: the fast-forward worked, then origin moved before the push. The refusal says
        what to do, generically, and names no crew path."""
        s = Studio(self)
        s.write('mine.txt', 'mine v2\n')
        sc.commit_paths(s.root, ['mine.txt'], 'mine')
        s.elsewhere('keep.txt', 'from elsewhere\n')
        pushed, detail = sc.push_fast_forward(s.root)
        self.assertFalse(pushed)
        self.assertIn('lacks', detail)
        self.assertIn('git pull --rebase', detail)
        self.assertNotIn('push-rebase', detail)


if __name__ == '__main__':
    unittest.main()
