#!/usr/bin/env python3
"""f015b3316723 — the night job's own clone recovers a lost push race and starts each run current; the shared primary is unchanged.

THE DEFECT. R7(b) moved the 04:00 job out of argo-os/ into its own clone, `.crew/fleet-ops-night`. The job pushed directly and, when origin
had moved, left its commit local "for the morning session". No session ever opens that clone, and the clone sync refuses a clone that
holds an unpushed commit, so ONE lost race froze it for good: every later night committed on a stale base, every push was refused, and
the job ran frozen tools.

WHAT IS PROVED, THROUGH THE REAL ENTRY POINT. Every test runs `main()` of the real tool against a scratch bare origin. The race is injected
the way it really happens: a stand-in for the commit backstop makes ANOTHER clone push to origin in the middle of the sweep, after the job
has started and before it pushes. The census and the backstop are stand-ins (the real census removes things; the real backstop commits a
Studio), so no test here can touch this machine's tree or temp folders; HOME is the fixture's and every GIT_* variable is scrubbed.

  - a lost race in the job's own clone is recovered (rebased, pushed once more, linear history);
  - the same race in a shared primary is left exactly as before (commit local, nothing rebased, nothing pushed);
  - a conflict aborts the rebase cleanly and pushes nothing;
  - a commit the job did not make is never rebased, at the start or at the push;
  - the retry is once, not forever (the origin rejects every push; exactly two are attempted);
  - the clone is fast-forwarded before the legs run, and a commit stranded by an earlier night is rebased at the start;
  - the primary is NOT fast-forwarded at the start (the gate runs both ways).

Controls: mutate_night_own_clone_f015b3316723.py.
"""
import contextlib
import importlib.util
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import git_env  # noqa: E402

SCRIPT = TESTS.parent / 'tropo-fleet-ops-night.py'

CENSUS_STUB = '''#!/usr/bin/env python3
"""Fixture stand-in for tropo-disk-census.py: it removes nothing. It records, once, whether the tree it ran in already held the file
another clone pushed (that is how a test sees a fast-forward at the start of a run)."""
import os
seen = os.environ.get('NIGHT_TEST_SEEN')
if seen and not os.path.exists(seen):
    with open(seen, 'w') as f:
        f.write('1' if os.path.exists('other.txt') else '0')
print('{}')
'''

BACKSTOP_STUB = '''#!/usr/bin/env python3
"""Fixture stand-in for tropo-vault-git-commit.py. When the test asks for a race, ANOTHER clone pushes to origin NOW, in the middle of
the sweep: exactly when the real job loses its race."""
import os
import subprocess
race, other = os.environ.get('NIGHT_TEST_RACE', ''), os.environ.get('NIGHT_TEST_OTHER', '')


def git(*args):
    subprocess.run(['git', '-C', other] + list(args), check=True, capture_output=True, text=True)


if race and other:
    if race == 'conflict':
        rel = os.environ['NIGHT_TEST_SHARD']
        path = os.path.join(other, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('{"someone": "else"}\\n')
        git('add', rel)
    else:
        with open(os.path.join(other, 'raced.txt'), 'w') as f:
            f.write('raced\\n')
        git('add', 'raced.txt')
    git('commit', '-q', '-m', 'someone else landed first')
    git('push', '-q', 'origin', 'HEAD:main')
'''


def load_subject():
    spec = importlib.util.spec_from_file_location('night_own_clone_subject', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Fixture:
    """A bare origin, a seed that put two stand-in tools on it, another clone that races, and the Studio the night job runs in:
    by default `studios/.crew/fleet-ops-night` (the job's own clone), or `studios/argo-os` (a shared primary) when `parts` says so."""

    def __init__(self, case: unittest.TestCase, parts=('.crew', 'fleet-ops-night')):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / 'home'
        self.home.mkdir()
        self.hooks = self.root / 'no-hooks'
        self.hooks.mkdir()
        self.origin = self.root / 'origin.git'
        self.git(self.root, 'init', '-q', '--bare', str(self.origin))
        self.git(self.origin, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        seed = self.root / 'seed'
        git_env.init_repo(seed)
        tools = seed / 'vault' / 'tools'
        tools.mkdir(parents=True)
        (tools / 'tropo-disk-census.py').write_text(CENSUS_STUB)
        (tools / 'tropo-vault-git-commit.py').write_text(BACKSTOP_STUB)
        (seed / 'agents' / 'talos').mkdir(parents=True)
        (seed / 'agents' / 'talos' / 'lineage.jsonl').write_text('{"t": "born", "gen": "T9"}\n{"t": "retired", "gen": "T9"}\n')
        self.git(seed, 'add', '-A')
        self.git(seed, 'commit', '-q', '-m', 'seed')
        self.git(seed, 'remote', 'add', 'origin', str(self.origin))
        self.git(seed, 'push', '-q', 'origin', 'main')
        self.studio = self.root / 'studios' / Path(*parts)
        self.studio.parent.mkdir(parents=True)
        self.clone(self.studio)
        # f0155e5606f1 (talos-t135, 2026-12-16): the job in its own clone is told which Studio it serves by its launch
        # settings, so the fixture has that primary beside `.crew/`.
        self.primary = self.root / 'studios' / 'argo-os'
        if parts[0] == '.crew':
            self.clone(self.primary)
        self.other = self.root / 'other'
        self.clone(self.other)
        self.seen = self.root / 'seen.txt'
        self.pushes = self.root / 'pushes.txt'
        self.base = self.git(self.studio, 'rev-parse', 'HEAD')
        self.shard_rel = None

    @staticmethod
    def git(path, *args, check=True):
        cp = git_env.git_run(*args, cwd=path, check=check)
        return cp.stdout.strip()

    def clone(self, path: Path):
        git_env.git_run('clone', '-q', str(self.origin), str(path), cwd=self.root)
        for key, value in (('user.name', 'Fixture'), ('user.email', 'fixture@example.invalid'),
                           ('commit.gpgSign', 'false'), ('core.hooksPath', str(self.hooks))):
            self.git(path, 'config', key, value)

    def commit_in(self, path: Path, name: str, subject: str, content='x\n', push=False):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(content)
        self.git(path, 'add', name)
        self.git(path, 'commit', '-q', '-m', subject)
        if push:
            self.git(path, 'push', '-q', 'origin', 'HEAD:main')

    def other_pushes(self, name='other.txt'):
        self.git(self.other, 'pull', '-q', '--ff-only', 'origin', 'main')
        self.commit_in(self.other, name, 'someone else landed first', push=True)

    def reject_every_push(self):
        hook = self.origin / 'hooks' / 'pre-receive'
        hook.write_text('#!/bin/sh\necho x >> "$NIGHT_TEST_PUSHES"\necho "rejected by the fixture" >&2\nexit 1\n')
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)

    def learn_shard(self):
        """The path the job's own log shard will have in this clone, so a test can make another clone write the same file."""
        env = git_env.scrubbed_env()
        env.update({'HOME': str(self.home)})
        with mock.patch.dict(os.environ, env, clear=True):
            sys.path.insert(0, str(TESTS.parent))
            try:
                from lib import ops_log
                self.shard_rel = str(ops_log.shard_path(self.studio).relative_to(self.studio))
            finally:
                sys.path.pop(0)

    def run_night(self, race=''):
        env = git_env.scrubbed_env()
        env.update({'HOME': str(self.home), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                    'TROPO_NIGHT_STUDIO': str(self.studio), 'NIGHT_TEST_RACE': race, 'NIGHT_TEST_OTHER': str(self.other),
                    'NIGHT_TEST_SEEN': str(self.seen), 'NIGHT_TEST_PUSHES': str(self.pushes),
                    'NIGHT_TEST_SHARD': self.shard_rel or ''})
        env.pop('TROPO_BOOT_READ_ROOT', None)  # a launchd job has no harness session
        env['TROPO_STUDIO_PRIMARY'] = str(self.primary)
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, 'argv', [str(SCRIPT)]):
            night = load_subject()
            night.lock_state = lambda *a, **k: 'absent'          # the lock is a file under /tmp: not under test, and not the machine's
            night.LOCK = str(self.root / 'night.lock')
            with contextlib.redirect_stdout(out):
                code = night.main()
        return code, out.getvalue()

    def rebase_in_progress(self):
        git_dir = self.studio / '.git'
        return (git_dir / 'rebase-merge').exists() or (git_dir / 'rebase-apply').exists()

    def head(self, ref='HEAD'):
        return self.git(self.studio, 'rev-parse', ref)

    def origin_tip(self):
        return self.git(self.origin, 'rev-parse', 'main')

    def origin_subjects(self):
        return self.git(self.origin, 'log', '--format=%s', 'main').splitlines()

    def last_local_result(self):
        """The same, from this clone's own shard: for a run whose push did not land, so origin has no row."""
        import json
        return json.loads((self.studio / self.shard_rel).read_text().strip().splitlines()[-1])['result']

    def last_ops_result(self):
        """The `result` text of the newest row the run stamped, read from origin's copy of the shard."""
        import json
        text = self.git(self.origin, 'show', 'main:' + self.shard_rel)
        return json.loads(text.strip().splitlines()[-1])['result']


class OwnClone(unittest.TestCase):
    def test_the_predicate_is_the_clone_the_installer_makes_and_nothing_else(self):
        night = load_subject()
        for path in ('/s/.crew/fleet-ops-night', '/s/.crew/fleet-ops-night/', 'rel/.crew/fleet-ops-night'):
            self.assertTrue(night.is_own_clone(path), path)
        for path in ('/s/argo-os', '/s/.crew/talos', '/s/.crew/fleet-ops-night-copy', '/s/fleet-ops-night',
                     '/s/.crew/x/fleet-ops-night', '/s/crew/fleet-ops-night', '/s/.crew'):
            self.assertFalse(night.is_own_clone(path), path)

    def test_a_lost_race_in_the_jobs_own_clone_is_recovered(self):
        w = Fixture(self)
        code, out = w.run_night(race='disjoint')
        self.assertEqual(code, 0, out)
        self.assertIn('pushed (after rebasing 1 commit(s) onto origin/main)', out)
        self.assertEqual(w.head(), w.origin_tip(), 'the clone must end level with origin, not ahead of it')
        subjects = w.origin_subjects()
        self.assertIn('someone else landed first', subjects)
        self.assertTrue(any(s.startswith('fleet-ops-night:') for s in subjects), subjects)
        self.assertEqual(w.git(w.studio, 'rev-list', '--merges', '--count', 'HEAD'), '0', 'history stays linear')
        self.assertFalse(w.rebase_in_progress())

    def test_the_same_race_in_a_shared_primary_is_left_exactly_as_before(self):
        w = Fixture(self, parts=('argo-os',))
        code, out = w.run_night(race='disjoint')
        self.assertEqual(code, 0, out)
        self.assertIn('push: origin raced (left local for the morning session', out)
        self.assertEqual(w.head('HEAD~1'), w.base, 'a primary is never rebased: the commit still sits on the old base')
        self.assertNotEqual(w.head(), w.origin_tip())
        self.assertEqual(w.git(w.origin, 'log', '-1', '--format=%s', 'main'), 'someone else landed first', 'nothing was pushed')
        self.assertFalse(w.rebase_in_progress())

    def test_a_conflict_aborts_the_rebase_cleanly_and_pushes_nothing(self):
        w = Fixture(self)
        w.learn_shard()
        code, out = w.run_night(race='conflict')
        self.assertEqual(code, 0, out)
        self.assertIn('conflict', out)
        self.assertFalse(w.rebase_in_progress(), 'an aborted rebase must not leave the clone mid-rebase')
        self.assertEqual(w.head('HEAD~1'), w.base, 'the commit is as the run left it')
        self.assertEqual(w.git(w.origin, 'log', '-1', '--format=%s', 'main'), 'someone else landed first')
        self.assertNotIn('UU', w.git(w.studio, 'status', '--porcelain'))

    def test_a_commit_the_job_did_not_make_is_never_rebased_at_the_push(self):
        w = Fixture(self)
        w.commit_in(w.studio, 'mine.txt', 'wip: a person was here')
        person = w.head()
        code, out = w.run_night(race='disjoint')
        self.assertEqual(code, 0, out)
        self.assertIn('did not make', out)
        self.assertEqual(w.head('HEAD~1'), person, 'the person\'s commit was not rebased away from its base')
        self.assertEqual(w.git(w.origin, 'log', '-1', '--format=%s', 'main'), 'someone else landed first')
        self.assertFalse(w.rebase_in_progress())

    def test_a_commit_the_job_did_not_make_is_not_rebased_at_the_start_either(self):
        w = Fixture(self)
        w.commit_in(w.studio, 'mine.txt', 'wip: a person was here')
        person = w.head()
        w.other_pushes()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual(w.seen.read_text(), '0', 'the tree was not rebased before the legs ran')
        self.assertEqual(w.head('HEAD~1'), person)
        self.assertIn('did not make', out)

    def test_a_person_commit_on_top_of_a_stranded_job_commit_is_refused_at_the_push(self):
        """Argus A219's gate of f015b3316723 found this by a mutant that survived: a check that looks only at the OLDEST unpushed
        commit passes a person's commit that sits on top of a commit the job stranded on an earlier night. The oldest is the job's
        own, the newest is tonight's own, and the person's is in the middle, so a check of either end misses it."""
        w = Fixture(self)
        w.commit_in(w.studio, 'vault/studio-ops/logs/stranded.jsonl',
                    'fleet-ops-night: quiet-hours sweep (census) — standing order 2026-09-16')
        stranded = w.head()
        w.commit_in(w.studio, 'mine.txt', 'wip: a person was here')
        person = w.head()
        code, out = w.run_night(race='disjoint')
        self.assertEqual(code, 0, out)
        self.assertIn('did not make', out)
        self.assertEqual(w.head('HEAD~2'), stranded, 'the stranded commit was not moved')
        self.assertEqual(w.head('HEAD~1'), person, 'the person\'s commit was not moved')
        subjects = w.origin_subjects()
        self.assertNotIn('wip: a person was here', subjects, 'the person\'s commit must never be published by the job')
        self.assertFalse(any(s.startswith('fleet-ops-night:') for s in subjects), 'nothing of the clone was published: %s' % subjects)
        self.assertEqual(w.git(w.origin, 'log', '-1', '--format=%s', 'main'), 'someone else landed first')
        self.assertFalse(w.rebase_in_progress())

    def test_a_person_commit_on_top_of_a_stranded_job_commit_is_not_rebased_at_the_start_either(self):
        w = Fixture(self)
        w.commit_in(w.studio, 'vault/studio-ops/logs/stranded.jsonl',
                    'fleet-ops-night: quiet-hours sweep (census) — standing order 2026-09-16')
        stranded = w.head()
        w.commit_in(w.studio, 'mine.txt', 'wip: a person was here')
        person = w.head()
        w.other_pushes()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual(w.seen.read_text(), '0', 'the tree was not rebased before the legs ran')
        self.assertIn('did not make', out)
        self.assertEqual(w.head('HEAD~2'), stranded)
        self.assertEqual(w.head('HEAD~1'), person)
        self.assertNotIn('wip: a person was here', w.origin_subjects(), 'the person\'s commit must never be published by the job')
        self.assertFalse(w.rebase_in_progress())

    def test_both_of_a_nights_commits_are_replayed(self):
        """A real night makes two: the backstop's and the bookkeeping's. A recovery that knows only one of them refuses the other."""
        w = Fixture(self)
        w.commit_in(w.studio, 'vault/swept.txt', 'tropo: vault-maintenance commit backstop\n\ntrigger: vault-maintenance-loop')
        code, out = w.run_night(race='disjoint')
        self.assertEqual(code, 0, out)
        self.assertIn('pushed (after rebasing 2 commit(s) onto origin/main)', out)
        self.assertEqual(w.head(), w.origin_tip())
        subjects = w.origin_subjects()
        self.assertIn('tropo: vault-maintenance commit backstop', subjects)
        self.assertEqual(w.git(w.studio, 'rev-list', '--merges', '--count', 'HEAD'), '0')

    def test_a_dirty_tree_is_named_and_the_edit_survives(self):
        """The residual case, pinned for what must hold even when recovery cannot run: a tracked file with an uncommitted edit that
        origin has also changed blocks the fast-forward and the rebase. Nothing is stashed, reset or lost, and the line says so."""
        w = Fixture(self)
        w.learn_shard()
        lineage = 'agents/talos/lineage.jsonl'
        w.git(w.other, 'pull', '-q', '--ff-only', 'origin', 'main')
        (w.other / lineage).write_text('{"t": "born", "gen": "T10"}\n')
        w.git(w.other, 'add', lineage)
        w.git(w.other, 'commit', '-q', '-m', 'someone else landed first')
        w.git(w.other, 'push', '-q', 'origin', 'HEAD:main')
        edit = 'a person edited this and has not committed it\n'
        (w.studio / lineage).write_text(edit)
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual((w.studio / lineage).read_text(), edit, 'an uncommitted edit must survive the run')
        self.assertFalse(w.rebase_in_progress())
        self.assertEqual(w.head('HEAD~1'), w.base, 'the job\'s commit stays on the old base, local')
        self.assertTrue(out.splitlines()[0].startswith('push:'), 'the outcome is named, not silent: ' + out)
        self.assertEqual(w.git(w.studio, 'stash', 'list'), '', 'nothing was stashed')
        row = w.last_local_result()
        self.assertIn('cannot fast-forward', row)
        self.assertIn('census:', row, 'the clone note must not crowd the census result out of the 400-character row')

    def test_an_unreachable_origin_is_named_and_not_fatal(self):
        w = Fixture(self)
        w.learn_shard()
        # both, as when a server is down: the clone and its primary still name the same origin (f0155e5606f1)
        for folder in (w.studio, w.primary):
            w.git(folder, 'remote', 'set-url', 'origin', str(w.root / 'nowhere.git'))
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertIn('fetch failed', out)
        self.assertEqual(w.head('HEAD~1'), w.base)
        self.assertFalse(w.rebase_in_progress())
        row = w.last_local_result()
        self.assertIn('could not fetch origin', row)
        self.assertNotIn('\n', row, 'git\'s several lines of stderr must not become several lines of log')
        self.assertIn('census:', row, 'the clone note must not crowd the census result out of the 400-character row')

    def test_the_retry_is_once_not_forever(self):
        w = Fixture(self)
        w.reject_every_push()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertIn('refused twice', out)
        self.assertEqual(len(w.pushes.read_text().split()), 2, 'one push and one retry, then it stops')
        self.assertEqual(w.head('HEAD~1'), w.base, 'the commit is kept, local')

    def test_the_clone_is_fast_forwarded_before_the_legs_run(self):
        w = Fixture(self)
        w.learn_shard()
        w.other_pushes()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual(w.seen.read_text(), '1', 'the census must run on a tree that already holds origin')
        self.assertEqual(out.splitlines()[0], 'pushed')
        self.assertIn('clone: fast-forwarded', w.last_ops_result())

    def test_a_shared_primary_is_not_fast_forwarded_at_the_start(self):
        w = Fixture(self, parts=('argo-os',))
        w.other_pushes()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual(w.seen.read_text(), '0', 'the primary is Mike\'s shared tree: the job never moves it')
        self.assertIn('push: origin raced', out)

    def test_a_commit_stranded_by_an_earlier_night_is_rebased_at_the_start(self):
        w = Fixture(self)
        w.learn_shard()
        w.commit_in(w.studio, 'vault/studio-ops/logs/stranded.jsonl',
                    'fleet-ops-night: quiet-hours sweep (census) — standing order 2026-09-16')
        w.other_pushes()
        code, out = w.run_night()
        self.assertEqual(code, 0, out)
        self.assertEqual(w.seen.read_text(), '1', 'rebased before the legs ran')
        self.assertEqual(out.splitlines()[0], 'pushed')
        subjects = w.origin_subjects()
        self.assertEqual(sum(s.startswith('fleet-ops-night:') for s in subjects), 2, subjects)
        self.assertEqual(w.head(), w.origin_tip())
        self.assertIn('clone: rebased 1', w.last_ops_result())


if __name__ == '__main__':
    unittest.main()
