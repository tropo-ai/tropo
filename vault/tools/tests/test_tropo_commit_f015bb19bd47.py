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
  TheOwnershipWarning (f015e1ba1832): the warning on a commit that changes a file the box
        ships. Its own docstring names what turns each of its tests red.
"""
from __future__ import annotations

import importlib.util
import json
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


class TheBranchCheck(unittest.TestCase):
    """f0158609acd0. 2026-09-28 about 20:20Z: the shared tree was on vela-v85's C5 branch and
    argus-a203 ran `tropo-commit.py --push -- <his stream file>`. The commit landed on Vela's
    branch (0547fdfdc) and only THEN did push_fast_forward refuse, "this tree is on vela-v85/...,
    not main": correct, and after the harm. The branch is known before the commit.

    WHAT TURNS EACH TEST RED: delete the early check in tropo-commit.py main() and every
    `--push` refusal below goes red (the old behavior: commit first, refuse at push time);
    delete the banner and the first-line test goes red. Both are in mutate_tropo_commit_*.py."""

    SIDE = 'vela-v85/c5-work-view'

    def _run(self, cwd, *args):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=str(cwd), env=git_env.scrubbed_env(),
                              capture_output=True, text=True, timeout=120)

    def _on_side_branch(self):
        """A neighbour's branch is checked out, with their staged file and a dirty tracked file."""
        r = Repo(self)
        r.git('checkout', '-q', '-b', self.SIDE)
        r.neighbour_stages()
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'a new file of mine\n')
        return r

    def _nothing_was_touched(self, r, head):
        self.assertEqual(head, r.head(), 'a commit was made')
        self.assertEqual({'theirs.txt'}, r.staged(), "someone's staged set changed")
        self.assertIn('new.txt', r.untracked(), 'a new file was marked intent-to-add')
        self.assertEqual('mine.txt v1\n', r.git('show', 'HEAD:mine.txt').stdout)

    def test_head_state_names_a_branch_a_detached_head_and_a_non_repository(self):
        r = Repo(self)
        self.assertEqual(('branch', 'main'), sc.head_state(r.root))
        r.git('checkout', '-q', '-b', self.SIDE)
        self.assertEqual(('branch', self.SIDE), sc.head_state(r.root))
        r.git('checkout', '-q', '--detach')
        self.assertEqual(('detached', None), sc.head_state(r.root))
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.assertEqual(('unknown', None), sc.head_state(plain.name))

    def test_push_from_another_branch_refuses_before_it_commits_anything(self):
        r = self._on_side_branch()
        head = r.head()
        cp = self._run(r.root, '--push', '-m', 'mine', '--', 'mine.txt', 'new.txt')
        self.assertEqual(10, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('REFUSED', cp.stderr)
        self.assertIn(self.SIDE, cp.stderr, 'the refusal must name the branch it found')
        self.assertIn('.crew/', cp.stderr, 'and the cure')
        self.assertNotIn('Traceback', cp.stderr)
        self._nothing_was_touched(r, head)

    def test_push_from_a_detached_head_refuses_before_it_commits_anything(self):
        r = Repo(self)
        r.git('checkout', '-q', '--detach')
        r.neighbour_stages()
        r.write('mine.txt', 'mine v2\n')
        r.write('new.txt', 'a new file of mine\n')
        head = r.head()
        cp = self._run(r.root, '--push', '-m', 'mine', '--', 'mine.txt', 'new.txt')
        self.assertEqual(10, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('a detached HEAD', cp.stderr)
        self._nothing_was_touched(r, head)

    def test_push_from_main_still_commits_and_pushes(self):
        r = Repo(self)
        origin = r.tmp / 'origin.git'
        git_env.git_run('init', '-q', '--bare', str(origin), cwd=r.tmp)
        r.git('remote', 'add', 'origin', str(origin))
        r.git('push', '-q', 'origin', 'HEAD:main')
        r.write('mine.txt', 'mine v2\n')
        cp = self._run(r.root, '--push', '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertTrue(cp.stdout.splitlines()[0].startswith('COMMITTED'), cp.stdout)
        self.assertIn('PUSHED', cp.stdout)
        self.assertEqual(r.head(), git_env.git_run('rev-parse', 'main', cwd=origin).stdout.strip())

    def test_without_push_a_side_branch_commit_still_lands_and_the_first_line_names_the_branch(self):
        r = self._on_side_branch()
        head = r.head()
        cp = self._run(r.root, '-m', 'mine', '--', 'mine.txt', 'new.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        first = cp.stdout.splitlines()[0]
        self.assertIn(self.SIDE, first)
        self.assertIn('not main', first)
        self.assertNotEqual(head, r.head(), 'without --push the commit lands where the tree is, as before')
        self.assertEqual({'mine.txt', 'new.txt'}, r.files_in())
        self.assertEqual({'theirs.txt'}, r.staged(), "the neighbour's staged file was taken")

    def test_on_main_without_push_there_is_no_banner(self):
        r = Repo(self)
        r.write('mine.txt', 'mine v2\n')
        cp = self._run(r.root, '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertTrue(cp.stdout.splitlines()[0].startswith('COMMITTED'), cp.stdout)
        self.assertNotIn('not main', cp.stdout)

    def test_a_dry_run_with_push_on_another_branch_touches_nothing_and_says_it_would_refuse(self):
        r = self._on_side_branch()
        head = r.head()
        cp = self._run(r.root, '--push', '--dry-run', '-m', 'mine', '--', 'mine.txt', 'new.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('would be REFUSED', cp.stdout)
        self.assertIn(self.SIDE, cp.stdout)
        self._nothing_was_touched(r, head)

    def test_a_non_repository_is_still_refused_for_its_own_reason(self):
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        (Path(plain.name) / 'a.txt').write_text('x\n')
        cp = self._run(plain.name, '--push', '-m', 'x', '--', 'a.txt')
        self.assertEqual(10, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn('not a git work tree', cp.stderr)
        self.assertNotIn('Traceback', cp.stderr)


class TheOwnershipWarning(unittest.TestCase):
    """f015e1ba1832. MindBridge's v1.102.0 apply replaced their locally fixed importer and two
    folder READMEs with the shipped copies, and nothing had told the agent who changed those
    files that the box owned them. Mike, 2026-10-04: upgrades stay lift-and-replace at copy
    speed with no hashing; make it clear which files are Tropo's, and warn the agent at the
    moment it takes one on. So tropo-commit looks each committed path up in the Studio's
    tropo-image-manifest.json and warns on stderr. It never refuses: the exit code and the
    receipt on stdout are exactly what they were.

    WHAT TURNS EACH TEST RED (each is a mutation in mutate_tropo_commit_*.py):
      the shipped-path test      -> drop the warning call in main().
      the never-replaced test    -> drop the never-touch filter: STUDIO.md is in the manifest,
                                    but an upgrade never replaces it, so a warning is false.
      the no-manifest test       -> drop the guard for a missing manifest: a note appears in a
                                    Studio with no box (Argo's own), where nothing appeared before.
      the unreadable test        -> let a manifest error escape: the commit crashes."""

    SHIPPED = 'vault/tools/shipped-tool.py'
    MANIFEST = 'tropo-image-manifest.json'

    def _run(self, cwd, *args):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=str(cwd), env=git_env.scrubbed_env(),
                              capture_output=True, text=True, timeout=120)

    @staticmethod
    def receipt(cp):
        """stdout without the tool-call log's carry lines, which depend on where this run's
        telemetry root is (a temp root outside the fixture prints `tool-log: skipped`)."""
        return ''.join(line for line in cp.stdout.splitlines(keepends=True)
                       if not line.startswith(('  tool-log: ', '  CARRIED tool-call log: ')))

    def _studio(self, manifest=True):
        """A Studio installed from a box: three shipped files, the box's manifest at the root
        (manifest=True), none (None) or these raw bytes (a str), and the Studio's own files,
        which no manifest lists (mine.txt, theirs.txt, keep.txt)."""
        r = Repo(self)
        r.write(self.SHIPPED, 'shipped v1\n')
        r.write('vault/README.md', 'shipped folder readme\n')
        r.write('STUDIO.md', 'the box ships it, and an upgrade never replaces it\n')
        if manifest is True:
            listed = (self.SHIPPED, 'vault/README.md', 'STUDIO.md')
            r.write(self.MANIFEST, json.dumps({
                'schema': 'tropo.image-manifest/v1', 'version': '9.9.9', 'file_count': len(listed),
                'files': {path: {'sha256': '0' * 64, 'bytes': 1} for path in listed}}, indent=1))
        elif manifest is not None:
            r.write(self.MANIFEST, manifest)
        r.git('add', '-A')
        r.git('commit', '-q', '-m', 'installed from a box')
        return r

    def test_a_commit_to_shipped_paths_warns_on_stderr_naming_each_one(self):
        r = self._studio()
        r.write(self.SHIPPED, 'shipped v1, with a local fix\n')
        (r.root / 'vault' / 'README.md').unlink()
        r.write('notes/mine.md', "the Studio's own\n")
        cp = self._run(r.root, '-m', 'local fix', '--', self.SHIPPED, 'vault/README.md', 'notes/mine.md')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual({self.SHIPPED, 'vault/README.md', 'notes/mine.md'}, r.files_in(),
                         'a warning never refuses: every named path is committed')
        self.assertEqual(f'COMMITTED {r.head()[:12]}: 3 path(s), all of them named\n'
                         '  A notes/mine.md\n'
                         '  D vault/README.md\n'
                         f'  M {self.SHIPPED}\n'
                         '  (1 new file(s) were marked intent-to-add, which stages no content)\n',
                         self.receipt(cp), 'the receipt on stdout must be exactly what it was')
        self.assertIn('WARNING', cp.stderr)
        self.assertIn('Tropo-governed', cp.stderr)
        self.assertIn(f'{self.SHIPPED}: the next upgrade will overwrite it', cp.stderr)
        self.assertIn('vault/README.md: the next upgrade will restore it', cp.stderr)
        self.assertIn('upstream', cp.stderr)
        self.assertNotIn('notes/mine.md', cp.stderr, "a Studio-owned file was named as Tropo's")
        self.assertNotIn('Traceback', cp.stderr)

    def test_a_studio_owned_file_prints_nothing(self):
        """THE CONTROL: the same Studio, the same manifest, a file the box does not ship."""
        r = self._studio()
        r.write('mine.txt', 'mine v2\n')
        cp = self._run(r.root, '-m', 'mine', '--', 'mine.txt')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual('', cp.stderr)
        self.assertEqual(f'COMMITTED {r.head()[:12]}: 1 path(s), all of them named\n  M mine.txt\n',
                         self.receipt(cp))

    def test_a_near_name_of_a_shipped_path_is_the_studios_own_and_is_not_warned(self):
        """Argus A209's wave-1 gate (2026-10-06): a path that merely STARTS like a manifest entry is not that entry.
        Only `vault/tools/shipped-tool.py` is listed; its editor leftovers and a folder named after it are the Studio's."""
        r = self._studio()
        near = ('vault/tools/shipped-tool.py.orig', 'vault/tools/shipped-tool.pyc', 'vault/tools/shipped-tool.py.bak/x.txt')
        for rel in near:
            r.write(rel, "the Studio's own\n")
        cp = self._run(r.root, '-m', 'near names', '--', *near)
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual(set(near), r.files_in(), 'a warning never refuses: every named path is committed')
        self.assertEqual('', cp.stderr, 'a near name was warned as Tropo-governed')

    def test_a_shipped_file_an_upgrade_never_replaces_gets_no_warning(self):
        """STUDIO.md is in the box and in its manifest, and apply skips it as the Studio's own.
        Warning that the next upgrade overwrites it would be false."""
        r = self._studio()
        r.write('STUDIO.md', 'our organization defaults\n')
        cp = self._run(r.root, '-m', 'ours', '--', 'STUDIO.md')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual({'STUDIO.md'}, r.files_in())
        self.assertEqual('', cp.stderr)

    def test_without_a_manifest_the_commit_is_exactly_as_before(self):
        """Argo's own Studio has no box manifest: no warning, no note, the same receipt."""
        r = self._studio(manifest=None)
        r.write(self.SHIPPED, 'shipped v1, with a local fix\n')
        cp = self._run(r.root, '-m', 'fix', '--', self.SHIPPED)
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual('', cp.stderr)
        self.assertEqual(f'COMMITTED {r.head()[:12]}: 1 path(s), all of them named\n  M {self.SHIPPED}\n',
                         self.receipt(cp))

    def test_an_unreadable_manifest_never_breaks_a_commit(self):
        for raw in ('{"files": {"vault/tools/shipped-tool.py": {', '[]', '{"files": 7}'):
            with self.subTest(manifest=raw):
                r = self._studio(manifest=raw)
                head = r.head()
                r.write(self.SHIPPED, 'shipped v1, with a local fix\n')
                cp = self._run(r.root, '-m', 'fix', '--', self.SHIPPED)
                self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
                self.assertNotEqual(head, r.head(), 'the commit did not land')
                self.assertEqual({self.SHIPPED}, r.files_in())
                self.assertTrue(cp.stdout.startswith('COMMITTED'), cp.stdout)
                self.assertNotIn('Traceback', cp.stderr)
                self.assertNotIn('WARNING', cp.stderr)
                self.assertIn(self.MANIFEST, cp.stderr, 'a skipped check must say it was skipped')

    def test_a_dry_run_names_the_shipped_file_it_would_change(self):
        r = self._studio()
        head = r.head()
        r.write(self.SHIPPED, 'shipped v1, with a local fix\n')
        cp = self._run(r.root, '--dry-run', '--', self.SHIPPED)
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertEqual(head, r.head())
        self.assertIn('would change', cp.stderr)
        self.assertIn(f'{self.SHIPPED}: the next upgrade will overwrite it', cp.stderr)

    def test_from_a_subdirectory_the_manifest_at_the_studio_root_still_counts(self):
        r = self._studio()
        r.write(self.SHIPPED, 'shipped v1, with a local fix\n')
        cp = self._run(r.root / 'vault' / 'tools', '-m', 'fix', '--', 'shipped-tool.py')
        self.assertEqual(0, cp.returncode, cp.stdout + cp.stderr)
        self.assertIn(f'{self.SHIPPED}: the next upgrade will overwrite it', cp.stderr)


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
