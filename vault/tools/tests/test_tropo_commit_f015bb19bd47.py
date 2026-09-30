"""f015bb19bd47 — tropo-commit: commit exactly the named paths in a tree other agents share.

THE INCIDENT, 2026-09-23 ~17:45Z. argus-a193 staged nine boot files; metis-g145, working
live in the same tree, staged four of hers and ran a bare `git commit`. A bare commit takes
the whole shared index, so her commit 6a84f219c carried his files under her name. Every
commit site in the Studio used the same shape (scoped add, bare commit), including the
retirement close whose docstring says PATHSPEC ONLY. lib/scoped_commit.py has the rest.

WHAT TURNS EACH TEST RED (a negative test must change verdict when its mechanism goes):

  test_a_bare_commit_takes_a_neighbours_staged_file -> THE KNOWN-POSITIVE CONTROL. It runs
        the old shape and REQUIRES the sweep. If it ever goes red, the fixture can no longer
        show the defect and every other test in this file proves nothing.
  test_scoped_commit_leaves_a_neighbours_staged_file -> make _run_commit a bare commit.
  test_a_marked_new_file_cannot_ride_a_bare_commit -> mark with a plain `git add` in
        _mark_intent_to_add, or run on a git that sweeps intent-to-add entries.
  test_the_scope_check_refuses_a_bare_commit -> THE CHECK'S OWN CONTROL: delete the
        `outside` comparison in commit_paths(). The check can fail, and here it must.
  test_the_receipt_is_read_from_our_commit -> read the sha from `rev-parse HEAD` after
        committing instead of from git's own commit line.
  test_a_typo_refuses_the_whole_call -> drop the `missing` refusal in _plan. (Measured:
        git itself then refuses the pathspec at commit time, AFTER new files were marked,
        and the call reports failed instead of refusing before touching anything.)
  test_a_refused_commit_takes_back_its_marks -> drop _unmark() from the failure branch.
  LandedDeletions (P1 f01510831290, argus-a202 item 1): a typo matching a long-deleted path
        -> give the relaxation to every caller again; a deletion on another branch -> read
        the deletion from --all instead of HEAD; the flagged positive -> drop the NOTE.
  test_a_named_directory_with_nothing_to_commit_does_not_sink_the_call -> hand _run_commit
        the paths as named instead of the planned files. (This was the shipped first
        version: the retirement close committed nothing. metis-g145 found it by running
        the CALLERS' suites, which this file's first version never named.)
  test_a_lock_held_past_the_budget_is_reported_and_left -> remove the deadline in
        _retrying (hangs), or delete the lock (the test sees it gone).
  test_the_retirement_close_... / test_the_backstop_... / test_the_night_landing_...
        -> restore the caller's old `git add` + bare `git commit`. Each was red before
        this change: the three callers that used to sweep, each pinned by its own case.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TESTS), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import git_env  # noqa: E402
from lib import scoped_commit as sc  # noqa: E402

CLI = TOOLS / 'tropo-commit.py'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Repo:
    """A contained fixture repository with one base commit and a neighbour to share it."""

    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = git_env.init_repo(self.tmp / 'studio')
        for name in ('mine.txt', 'theirs.txt', 'keep.txt'):
            self.write(name, f'{name} v1\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'base')

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def git(self, *args, check=True):
        return git_env.git_run(*args, cwd=self.root, check=check)

    def lines(self, *args):
        return {line for line in self.git(*args).stdout.splitlines() if line}

    def head(self):
        return self.git('rev-parse', 'HEAD').stdout.strip()

    def staged(self):
        return self.lines('diff', '--cached', '--name-only')

    def untracked(self):
        return self.lines('ls-files', '--others', '--exclude-standard')

    def files_in(self, rev='HEAD'):
        return self.lines('diff-tree', '--root', '-r', '--no-commit-id', '--name-only', rev)

    def neighbour_stages(self, rel='theirs.txt'):
        """A co-resident agent stages its own work and has not committed it yet."""
        self.write(rel, 'staged by a neighbour\n')
        self.git('add', '--', rel)


class TheDefectAndTheCure(unittest.TestCase):

    def test_a_bare_commit_takes_a_neighbours_staged_file(self):
        """KNOWN-POSITIVE CONTROL: the old shape sweeps. This must stay true of the fixture."""
        r = Repo(self)
        r.neighbour_stages()
        r.write('mine.txt', 'mine v2\n')
        r.git('add', '--', 'mine.txt')        # the scoped add every commit site used...
        r.git('commit', '-q', '-m', 'mine')    # ...and the bare commit after it
        self.assertEqual({'mine.txt', 'theirs.txt'}, r.files_in())

    def test_scoped_commit_leaves_a_neighbours_staged_file(self):
        r = Repo(self)
        r.neighbour_stages()
        staged_blob = r.git('rev-parse', ':theirs.txt').stdout.strip()
        r.write('mine.txt', 'mine v2\n')
        done = sc.commit_paths(r.root, ['mine.txt'], 'mine')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual({'mine.txt'}, r.files_in())
        self.assertEqual([('M', 'mine.txt')], done.changes)
        self.assertEqual({'theirs.txt'}, r.staged(), 'the neighbour\'s work must still be staged')
        self.assertEqual(staged_blob, r.git('rev-parse', ':theirs.txt').stdout.strip())
        self.assertEqual(['theirs.txt'], done.others_staged)
        self.assertEqual(r.head(), done.sha)

    def test_a_marked_new_file_cannot_ride_a_bare_commit(self):
        """The window between marking and committing: a neighbour's bare commit skips the mark."""
        r = Repo(self)
        r.write('new.txt', 'mine, new\n')
        cp, timed_out = sc._mark_intent_to_add(r.root, ['new.txt'], time.monotonic() + 5)
        self.assertEqual(0, cp.returncode, cp.stderr)
        self.assertFalse(timed_out)
        r.neighbour_stages()
        r.git('commit', '-q', '-m', 'theirs, bare')
        self.assertEqual({'theirs.txt'}, r.files_in(), 'a marked file rode a neighbour\'s bare commit')
        done = sc.commit_paths(r.root, ['new.txt'], 'mine')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual([('A', 'new.txt')], done.changes)

    def test_the_scope_check_refuses_a_bare_commit(self):
        """The post-commit check is a gate; a gate must be able to fail. Swap in the old shape."""
        r = Repo(self)
        r.neighbour_stages()
        r.write('mine.txt', 'mine v2\n')

        def regressed(root, message, scope):
            sc._git(root, 'add', '--', *scope)
            return sc._git(root, 'commit', '-m', message)

        with mock.patch.object(sc, '_run_commit', regressed):
            done = sc.commit_paths(r.root, ['mine.txt'], 'regressed')
        self.assertEqual(sc.SCOPE_VIOLATION, done.status, done.detail)
        self.assertIn('theirs.txt', done.detail)
        self.assertFalse(done.ok)

    def test_the_receipt_is_read_from_our_commit(self):
        """A neighbour commits a moment after us: the receipt still names OUR commit."""
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        real = sc._run_commit

        def then_a_neighbour(root, message, scope):
            cp = real(root, message, scope)
            r.neighbour_stages()
            r.git('commit', '-q', '-m', 'theirs, a moment later')
            return cp

        with mock.patch.object(sc, '_run_commit', then_a_neighbour):
            done = sc.commit_paths(r.root, ['mine.txt'], 'mine')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual(r.git('rev-parse', 'HEAD~1').stdout.strip(), done.sha)
        self.assertNotEqual(r.head(), done.sha)
        self.assertEqual([('M', 'mine.txt')], done.changes)


class WhatItCommits(unittest.TestCase):

    def test_new_modified_deleted_and_directory_paths_land_together(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        (r.root / 'keep.txt').unlink()
        r.write('run/a.jsonl', 'a\n')
        r.write('run/sub/b.jsonl', 'b\n')
        done = sc.commit_paths(r.root, ['mine.txt', 'keep.txt', 'run'], 'three kinds')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual([('D', 'keep.txt'), ('M', 'mine.txt'), ('A', 'run/a.jsonl'),
                          ('A', 'run/sub/b.jsonl')], done.changes)
        self.assertEqual(['run/a.jsonl', 'run/sub/b.jsonl'], done.marked_new)
        self.assertEqual('', r.git('status', '--porcelain').stdout)

    def test_a_named_directory_with_nothing_to_commit_does_not_sink_the_call(self):
        """The one-call retirement close names `vault/agents` and `vault/events`, and either
        can hold nothing committable. `git commit --only` refuses the WHOLE commit over a
        pathspec that matches nothing it knows, so the first version committed nothing at
        all there. Found by metis-g145's non-author run of the callers' suites, 2026-09-23."""
        r = Repo(self)
        r.write('.gitignore', '*.sqlite\n')
        r.git('add', '.gitignore')
        r.git('commit', '-q', '-m', 'ignore sqlite')
        (r.root / 'vault' / 'agents').mkdir(parents=True)          # empty
        r.write('vault/events/00-events-index.sqlite', 'derived')    # only an ignored file
        r.write('agents/x/lineage.jsonl', '{"t": "retired"}\n')
        done = sc.commit_paths(r.root, ['agents/x/lineage.jsonl', 'vault/agents', 'vault/events'], 'close')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual({'agents/x/lineage.jsonl'}, r.files_in())

    def test_an_absolute_path_inside_the_repository_is_accepted(self):
        r = Repo(self)
        target = r.write('mine.txt', 'mine v2\n')
        done = sc.commit_paths(r.root, [str(target)], 'absolute')
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual({'mine.txt'}, r.files_in())

    def test_an_unchanged_path_commits_nothing_and_touches_nothing(self):
        r = Repo(self)
        head = r.head()
        done = sc.commit_paths(r.root, ['mine.txt'], 'noop')
        self.assertEqual(sc.NOTHING, done.status, done.detail)
        self.assertTrue(done.ok)
        self.assertEqual(head, r.head())
        self.assertEqual(set(), r.staged())

    def test_a_dry_run_plans_and_touches_nothing(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'new\n')
        head = r.head()
        done = sc.commit_paths(r.root, ['mine.txt', 'new.txt'], '', dry_run=True)
        self.assertEqual(sc.PLANNED, done.status, done.detail)
        self.assertEqual([('M', 'mine.txt'), ('A', 'new.txt')], done.changes)
        self.assertEqual(head, r.head())
        self.assertIn('new.txt', r.untracked(), 'a dry run marked a file')


class WhatItRefuses(unittest.TestCase):

    def test_a_typo_refuses_the_whole_call(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'new\n')
        head = r.head()
        done = sc.commit_paths(r.root, ['mine.txt', 'new.txt', 'mine.tx'], 'typo')
        self.assertEqual(sc.REFUSED, done.status, done.detail)
        self.assertIn('mine.tx', done.detail)
        self.assertEqual(head, r.head())
        self.assertIn('new.txt', r.untracked(), 'a refused call marked a file')
        self.assertEqual(set(), r.staged())

    def test_an_ignored_file_is_refused_and_never_forced(self):
        r = Repo(self)
        r.write('.gitignore', '*.log\n')
        r.git('add', '.gitignore')
        r.git('commit', '-q', '-m', 'ignore logs')
        r.write('debug.log', 'noise\n')
        done = sc.commit_paths(r.root, ['debug.log'], 'forced?')
        self.assertEqual(sc.REFUSED, done.status, done.detail)
        self.assertIn('ignored', done.detail)

    def test_the_whole_repository_and_outside_paths_are_refused(self):
        r = Repo(self)
        outside = r.tmp / 'elsewhere.txt'
        outside.write_text('x\n')
        for bad in ('.', '../elsewhere.txt', str(outside), ''):
            with self.subTest(path=bad):
                done = sc.commit_paths(r.root, [bad], 'bad')
                self.assertEqual(sc.REFUSED, done.status, done.detail)

    def test_a_message_is_required(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        self.assertEqual(sc.REFUSED, sc.commit_paths(r.root, ['mine.txt'], '  ').status)


class LandedDeletions(unittest.TestCase):
    """A recycle's printed commit step, run a second time, names a source whose deletion has
    already landed. It asks for the relaxation by name (`--landed-deletion`); every other
    caller keeps the typo guard exactly as it was (P1 f01510831290, argus-a202 item 1)."""

    def _delete_and_land(self, r, rel='mine.txt'):
        (r.root / rel).unlink()
        r.git('commit', '-q', '-m', f'delete {rel}', '--', rel)
        return r.git('rev-parse', '--short', 'HEAD').stdout.strip()

    def test_a_landed_deletion_named_with_the_flag_is_reported_not_refused(self):
        r = Repo(self)
        sha = self._delete_and_land(r)
        r.write('new.txt', 'new\n')
        done = sc.commit_paths(r.root, ['mine.txt', 'new.txt'], 'the printed step, again',
                               landed_deletions=['mine.txt'])
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual({'new.txt'}, r.files_in())
        self.assertIn(f'already landed (deleted in {sha}): mine.txt', done.notes)
        again = sc.commit_paths(r.root, ['mine.txt'], 'and once more', landed_deletions=['mine.txt'])
        self.assertEqual(sc.NOTHING, again.status, again.detail)
        self.assertIn(f'already landed (deleted in {sha}): mine.txt', again.notes)
        cp = TheCommand._run(self, r.root, '-m', 'by the command', '--landed-deletion', 'mine.txt',
                             '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn(f'NOTE: already landed (deleted in {sha}): mine.txt', cp.stdout)

    def test_a_typo_matching_a_long_deleted_path_refuses_without_the_flag(self):
        """The default is main's, byte for byte: a deletion somewhere in history does not
        turn a typo into a partial commit with a note."""
        r = Repo(self)
        self._delete_and_land(r)
        r.write('keep.txt', 'keep v2\n')
        r.git('commit', '-q', '-am', 'later work')
        r.write('new.txt', 'new\n')
        head = r.head()
        done = sc.commit_paths(r.root, ['new.txt', 'mine.txt'], 'a typo that was a file once')
        self.assertEqual(sc.REFUSED, done.status, done.detail)
        self.assertIn('mine.txt', done.detail)
        self.assertEqual(head, r.head())
        self.assertIn('new.txt', r.untracked(), 'a refused call marked a file')
        cp = TheCommand._run(self, r.root, '-m', 'typo', '--', 'new.txt', 'mine.txt')
        self.assertEqual(10, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual(head, r.head())

    def test_a_deletion_on_another_branch_is_not_a_landed_deletion(self):
        """Only HEAD's history counts: a path deleted on some other ref never landed here."""
        r = Repo(self)
        main = r.git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()
        r.git('checkout', '-q', '-b', 'side')
        r.write('side.txt', 'only on side\n')
        r.git('add', '--', 'side.txt')
        r.git('commit', '-q', '-m', 'side adds')
        self._delete_and_land(r, 'side.txt')
        r.git('checkout', '-q', main)
        head = r.head()
        done = sc.commit_paths(r.root, ['side.txt'], 'never here', landed_deletions=['side.txt'])
        self.assertEqual(sc.REFUSED, done.status, done.detail)
        self.assertIn('side.txt', done.detail)
        self.assertEqual(head, r.head())

    def test_a_landed_deletion_must_also_be_named(self):
        r = Repo(self)
        self._delete_and_land(r)
        r.write('new.txt', 'new\n')
        done = sc.commit_paths(r.root, ['new.txt'], 'flag without the path', landed_deletions=['mine.txt'])
        self.assertEqual(sc.REFUSED, done.status, done.detail)
        self.assertIn('must also be named', done.detail)


class Contention(unittest.TestCase):

    def test_a_neighbours_lock_is_waited_out(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'new\n')
        lock = r.root / '.git' / 'index.lock'
        lock.write_text('')
        timer = threading.Timer(0.6, lock.unlink)
        timer.start()
        self.addCleanup(timer.cancel)
        done = sc.commit_paths(r.root, ['mine.txt', 'new.txt'], 'waited', lock_wait=20)
        timer.join()
        self.assertEqual(sc.COMMITTED, done.status, done.detail)
        self.assertEqual({'mine.txt', 'new.txt'}, r.files_in())

    def test_a_lock_held_past_the_budget_is_reported_and_left(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'new\n')
        head = r.head()
        lock = r.root / '.git' / 'index.lock'
        lock.write_text('')
        started = time.monotonic()
        done = sc.commit_paths(r.root, ['mine.txt', 'new.txt'], 'blocked', lock_wait=0.6)
        self.assertLess(time.monotonic() - started, 15, 'the budget was not honoured')
        self.assertEqual(sc.LOCK_TIMEOUT, done.status, done.detail)
        self.assertIn('index.lock', done.detail)
        self.assertTrue(lock.exists(), 'the tool deleted a lock it did not own')
        lock.unlink()
        self.assertEqual(head, r.head())
        self.assertIn('new.txt', r.untracked())

    def test_a_refused_commit_takes_back_its_marks(self):
        r = Repo(self)
        hooks = Path(r.git('config', 'core.hooksPath').stdout.strip())
        hook = hooks / 'pre-commit'
        hook.write_text('#!/bin/sh\necho "pre-commit says no" >&2\nexit 1\n')
        hook.chmod(0o755)
        r.neighbour_stages()
        r.write('new.txt', 'new\n')
        head = r.head()
        done = sc.commit_paths(r.root, ['new.txt'], 'refused by a hook')
        self.assertEqual(sc.FAILED, done.status, done.detail)
        self.assertIn('pre-commit says no', done.detail)
        self.assertEqual(head, r.head())
        self.assertIn('new.txt', r.untracked(), 'the intent-to-add mark was left behind')
        self.assertEqual({'theirs.txt'}, r.staged())


class Push(unittest.TestCase):

    def _with_origin(self):
        r = Repo(self)
        origin = r.tmp / 'origin.git'
        git_env.git_run('init', '-q', '--bare', str(origin), cwd=r.tmp)
        r.git('remote', 'add', 'origin', str(origin))
        r.git('push', '-q', 'origin', 'HEAD:main')
        return r, origin

    def test_push_is_a_fast_forward(self):
        r, origin = self._with_origin()
        r.write('mine.txt', 'mine v2\n')
        done = sc.commit_paths(r.root, ['mine.txt'], 'mine')
        pushed, detail = sc.push_fast_forward(r.root)
        self.assertTrue(pushed, detail)
        remote_main = git_env.git_run('rev-parse', 'main', cwd=origin).stdout.strip()
        self.assertEqual(done.sha, remote_main)

    def test_push_refuses_when_origin_has_commits_this_tree_lacks(self):
        r, origin = self._with_origin()
        other = r.tmp / 'other'
        git_env.git_run('clone', '-q', '-b', 'main', str(origin), str(other), cwd=r.tmp)
        git_env.git_run('config', 'user.name', 'Other', cwd=other)
        git_env.git_run('config', 'user.email', 'other@example.invalid', cwd=other)
        (other / 'keep.txt').write_text('from another machine\n')
        git_env.git_run('commit', '-q', '-am', 'elsewhere', cwd=other)
        git_env.git_run('push', '-q', 'origin', 'HEAD:main', cwd=other)
        theirs = git_env.git_run('rev-parse', 'HEAD', cwd=other).stdout.strip()

        r.write('mine.txt', 'mine v2\n')
        sc.commit_paths(r.root, ['mine.txt'], 'mine')
        pushed, detail = sc.push_fast_forward(r.root)
        self.assertFalse(pushed)
        self.assertIn('lacks', detail)
        self.assertEqual(theirs, git_env.git_run('rev-parse', 'main', cwd=origin).stdout.strip(),
                         'origin was rewritten')


class TheCommand(unittest.TestCase):

    def _run(self, cwd, *args):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=str(cwd), env=git_env.scrubbed_env(),
                              capture_output=True, text=True, timeout=120)

    def test_the_command_commits_cwd_relative_paths_and_prints_the_receipt(self):
        r = Repo(self)
        r.neighbour_stages()
        r.write('sub/mine.md', 'mine\n')
        cp = self._run(r.root / 'sub', '-m', 'subject line', '-m', 'Co-Authored-By: Someone <x@example.invalid>',
                       '--', 'mine.md')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('COMMITTED', cp.stdout)
        self.assertIn('A sub/mine.md', cp.stdout)
        self.assertIn('Left alone: 1 path(s)', cp.stdout)
        self.assertEqual({'sub/mine.md'}, r.files_in())
        self.assertEqual('subject line\n\nCo-Authored-By: Someone <x@example.invalid>',
                         r.git('log', '-1', '--format=%B').stdout.strip())

    def test_a_refusal_has_its_own_exit_code(self):
        """10, not 1: this test's first run passed an exit-code-1 check on a SyntaxError."""
        r = Repo(self)
        cp = self._run(r.root, '-m', 'typo', '--', 'nope.txt')
        self.assertEqual(10, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('REFUSED', cp.stderr)
        self.assertNotIn('Traceback', cp.stderr)


class TheCallersThatUsedToSweep(unittest.TestCase):
    """Each of these was red before 2026-09-23: the caller took the neighbour's staged file."""

    def test_the_retirement_close_commits_only_its_own_paths(self):
        """Fed the SHAPES the real close passes (tropo-lineage.py cmd_retire), directories
        included. The first version of this test fed one invented file and passed while the
        real close committed nothing; test_one_call_retirement.py is the caller's own proof."""
        lineage = _load('tropo_lineage_under_test_f015bb19bd47', TOOLS / 'tropo-lineage.py')
        r = Repo(self)
        r.neighbour_stages()
        r.write('agents/x/lineage.jsonl', '{"t": "retired"}\n')
        r.write('agents/x/transfers/X2.md', '# letter\n')
        (r.root / 'vault' / 'agents').mkdir(parents=True)
        (r.root / 'vault' / 'events').mkdir(parents=True)
        with mock.patch.dict(os.environ, git_env.scrubbed_env(), clear=True):
            report = lineage.commit_and_push(
                r.root, ['agents/x/lineage.jsonl', 'agents/x/transfers/X2.md', '00-crew-brief.md',
                         'vault/events', 'vault/agents'], 'x retired')
        self.assertIn(report['status'], ('committed-not-pushed', 'pushed'), report)
        self.assertEqual({'agents/x/lineage.jsonl', 'agents/x/transfers/X2.md'}, r.files_in())
        self.assertEqual({'theirs.txt'}, r.staged())

    def test_the_backstop_leaves_a_young_staged_file_alone(self):
        r = Repo(self)
        drift = r.write('mine.txt', 'drift, untouched for two hours\n')
        past = time.time() - 7200
        os.utime(drift, (past, past))
        r.neighbour_stages()  # young and staged: in-flight work the backstop promises to keep
        cp = subprocess.run([sys.executable, str(TOOLS / 'tropo-vault-git-commit.py'),
                             '--vault-root', str(r.root), '--quiescent-hours', '1'],
                            env=git_env.scrubbed_env(), capture_output=True, text=True, timeout=120)
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('COMMITTED', cp.stdout)
        self.assertEqual({'mine.txt'}, r.files_in())
        self.assertEqual({'theirs.txt'}, r.staged())
        self.assertIn('  - mine.txt', r.git('log', '-1', '--format=%B').stdout)
        self.assertNotIn('theirs.txt', r.git('log', '-1', '--format=%B').stdout)

    def test_the_night_landing_commits_only_the_ops_log(self):
        r = Repo(self)
        shard = r.write('vault/studio-ops/logs/shard.jsonl', '{"n": 1}\n')
        r.git('add', '-A')
        r.git('commit', '-q', '-m', 'ops log')
        shard.write_text('{"n": 1}\n{"n": 2}\n')
        r.neighbour_stages()
        with mock.patch.dict(os.environ, {**git_env.scrubbed_env(), 'TROPO_NIGHT_STUDIO': str(r.root)},
                             clear=True):
            night = _load('tropo_fleet_ops_night_under_test_f015bb19bd47', TOOLS / 'tropo-fleet-ops-night.py')
            done = night.land_bookkeeping(str(r.root), live=[])
        self.assertEqual('committed', done.status, done.detail)
        self.assertEqual({'vault/studio-ops/logs/shard.jsonl'}, r.files_in())
        self.assertEqual({'theirs.txt'}, r.staged())


if __name__ == '__main__':
    unittest.main()
