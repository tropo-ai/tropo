#!/usr/bin/env python3
"""f01540e9c045 (R7(b)): the nightly sweep runs from its own clone and still sweeps argo-os's worktrees.

The nightly job (tropo-fleet-ops-night.py) runs the disk census with the Studio it runs from as `--studio`. Moved from `argo-os/`
into a `.crew/fleet-ops-night` clone, the census's worktree place becomes THAT clone's `.claude/worktrees`, and argo-os's (where
sessions launched in argo-os still create worktrees) would go unswept. A218 (evt_b51c083be28ac6fe_00003493): "root it in the clone
AND add argo-os's worktrees as a census place. The sweep's removal rules stay exactly as today; this only changes where it looks."

The census had no behavioral test at all, so "rules unchanged" is proved here from scratch, by outcome: the same four worktrees
(one per rule) get the same classification and the same removal whether the census runs in the primary or in the clone with the
new `--also-worktrees-of`. A removal also has to go THROUGH GIT (`git worktree remove`, which refuses a dirty tree), which only
happens when the worktree is classed `registered-worktree`, i.e. found in the list of the repository it belongs to.

SAFETY. The census scans places by absolute path (/private/tmp, ~/.codex, the user temp folder, /private/tmp/claude-<uid>) and
resolves release folders from where its code sits. A test that removed things would remove this machine's. So: a COPY of the census
runs from inside the fixture; HOME and TMPDIR point into the fixture; `--tmp-dir` points at an empty folder; the Claude scratch
lookup is switched off by the driver; and every removal run is preceded by a report-only run whose planned removals must ALL lie
inside the fixture, or the test refuses to remove anything (the belt, itself tested below).

WHAT TURNS EACH TEST RED (controls: mutate_disk_census_also_worktrees_f01540e9c045.py): the extra place dropped; the extra
studio's worktree list not merged into `registered`; the same studio named twice; the environment variable ignored; the
`--tmp-dir` seam ignored (caught by the belt, before any removal).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import git_env  # noqa: E402

TOOLS = TESTS.parent

#: Run the census copy under the driver: the real /private/tmp/claude-<uid> is the machine's, never a fixture's.
DRIVER = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('census_under_test', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "m.claude_scratch_root = lambda: None\n"
    "sys.argv = sys.argv[1:]\n"
    "sys.exit(m.main() or 0)\n")

#: name of a worktree under argo-os/.claude/worktrees -> the start of the disposition the census's rules give it.
EXPECTED = {
    'agent-clean-old': 'CANDIDATE (clean+merged, idle/retired',
    'agent-dirty': 'KEEP: dirty',
    'agent-unmerged': 'KEEP: merged=no',
    'agent-fresh': 'KEEP: maker unknown, not yet idle',
}


def plan_stays_inside(root: Path, rows) -> list:
    """The belt: every row the census would REMOVE must lie inside the fixture. Returns the offenders (empty = safe)."""
    inside = str(root) + os.sep
    return [r['path'] for r in rows if str(r.get('disposition', '')).startswith('CANDIDATE')
            and not str(r['path']).startswith(inside)]


class World:
    """A bare origin, a primary Studio ("argo-os") holding four worktrees, and a `.crew/fleet-ops-night` clone of it."""

    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))          # git prints real paths; the census compares strings
        self.home, self.temp, self.empty = self.root / 'home', self.root / 't', self.root / 'empty-tmp'
        for folder in (self.home, self.temp, self.empty):
            folder.mkdir()
        self.origin = self.root / 'origin.git'
        git_env.git_run('init', '-q', '--bare', str(self.origin), cwd=self.root)
        self.primary = self.root / 'studios' / 'argo-os'
        shutil.copytree(TOOLS, self.primary / 'vault' / 'tools',
                        ignore=shutil.ignore_patterns('tests', '__pycache__', '*.pyc'))
        (self.primary / '.tropo').mkdir()
        (self.primary / 'STUDIO.md').write_text('# fixture studio\n')
        (self.primary / 'agents' / 'talos').mkdir(parents=True)
        (self.primary / 'agents' / 'talos' / 'lineage.jsonl').write_text(json.dumps({'t': 'born', 'gen': 'T9'}) + '\n')
        git_env.init_repo(self.primary)
        self.git(self.primary, 'add', '-A')
        self.git(self.primary, 'commit', '-q', '-m', 'base')
        self.git(self.primary, 'branch', '-M', 'main')
        self.git(self.primary, 'remote', 'add', 'origin', str(self.origin))
        self.git(self.primary, 'push', '-q', 'origin', 'main')
        self.clone = self.root / 'studios' / '.crew' / 'fleet-ops-night'
        self.clone.parent.mkdir(parents=True)
        git_env.git_run('clone', '-q', str(self.origin), str(self.clone), cwd=self.root)
        self.worktrees = self.primary / '.claude' / 'worktrees'
        self.worktrees.mkdir(parents=True)
        for name in EXPECTED:
            self.git(self.primary, 'worktree', 'add', '-q', str(self.worktrees / name), '-b', name, 'HEAD')
        (self.worktrees / 'agent-dirty' / 'STUDIO.md').write_text('# edited, never committed\n')
        unmerged = self.worktrees / 'agent-unmerged'
        (unmerged / 'unmerged.txt').write_text('a commit origin does not have\n')
        self.git(unmerged, 'add', '-A')
        self.git(unmerged, 'commit', '-q', '-m', 'unpublished')
        long_ago = time.time() - 30 * 86400
        os.utime(self.worktrees / 'agent-clean-old', (long_ago, long_ago))     # set last: git operations touch mtimes

    def git(self, where, *args):
        return git_env.git_run(*args, cwd=where)

    def env(self, **extra):
        # Built explicitly. git_env.scrubbed_env() applies its overlay only to keys the real environment does not
        # already hold, so a HOME or TMPDIR given to it is SILENTLY IGNORED: the first run of this file planned a
        # removal in this machine's real temp folder (the belt refused it). test_the_fixtures_environment_is_the_
        # one_the_process_sees below keeps that from coming back unnoticed.
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'TROPO_CENSUS_ALSO_WORKTREES_OF'}
        env.update({'HOME': str(self.home), 'TMPDIR': str(self.temp), 'GIT_OPTIONAL_LOCKS': '0',
                    'TROPO_TELEMETRY_ROOT': str(self.root / 'telemetry'), 'TROPO_ORIGIN': 'test'})
        env.update(extra)
        return env

    def census(self, studio: Path, *flags, env=None):
        cmd = [sys.executable, '-I', '-c', DRIVER, str(studio / 'vault' / 'tools' / 'tropo-disk-census.py'),
               '--studio', str(studio), '--json', '--tmp-dir', str(self.empty), *flags]
        return subprocess.run(cmd, env=env or self.env(), capture_output=True, text=True, timeout=300)

    def rows(self, studio: Path, *flags, env=None) -> dict:
        """name -> row, for the rows under argo-os/.claude/worktrees."""
        cp = self.census(studio, *flags, env=env)
        assert cp.returncode == 0, (cp.returncode, cp.stdout[-600:], cp.stderr[-600:])
        report = json.loads(cp.stdout[cp.stdout.index('{'):])
        prefix = str(self.worktrees) + os.sep
        found = {}
        for row in report['rows']:
            if str(row['path']).startswith(prefix):
                assert row['path'] not in [r['path'] for r in found.values()], 'a path was reported twice: ' + row['path']
                found[os.path.basename(row['path'])] = row
        return found, report

    def registered(self) -> set:
        out = self.git(self.primary, 'worktree', 'list', '--porcelain').stdout
        return {os.path.basename(line.split(' ', 1)[1]) for line in out.splitlines() if line.startswith('worktree ')}


def shape(row):
    return (row['git'], row['clean'], row['merged'], row['disposition'].split(' — ')[0])


class AlsoWorktreesOf(unittest.TestCase):

    def test_the_fixtures_environment_is_the_one_the_process_sees(self):
        """The premise of every removal below: the census copy sees the FIXTURE's home and temp folders, not the machine's."""
        w = World(self)
        cp = subprocess.run([sys.executable, '-I', '-c',
                             "import os, sys, tempfile; sys.path.insert(0, sys.argv[1]); import importlib.util as u; "
                             "s = u.spec_from_file_location('c', sys.argv[2]); m = u.module_from_spec(s); s.loader.exec_module(m); "
                             "print(os.path.expanduser('~')); print(m.user_temp_dir())",
                             str(w.primary / 'vault' / 'tools'), str(w.primary / 'vault' / 'tools' / 'tropo-disk-census.py')],
                            env=w.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(0, cp.returncode, cp.stderr[-300:])
        home, temp = cp.stdout.split()[:2]
        self.assertTrue(os.path.realpath(home).startswith(str(w.root)), 'HOME is the machine\'s: ' + home)
        self.assertTrue(os.path.realpath(temp).startswith(str(w.root)), 'the user temp folder is the machine\'s: ' + temp)

    def test_the_rules_as_they_are_today_in_the_primary(self):
        """Ground truth, written by hand, for the path that does not change: census run IN the primary."""
        w = World(self)
        found, _ = w.rows(w.primary)
        self.assertEqual(set(EXPECTED), set(found), 'the fixture did not produce the four worktrees')
        for name, prefix in EXPECTED.items():
            self.assertTrue(found[name]['disposition'].startswith(prefix), f'{name}: {found[name]["disposition"]}')
            self.assertEqual('registered-worktree', found[name]['git'], name)

    def test_rooted_in_the_clone_the_primarys_worktrees_are_not_seen_without_the_flag(self):
        """The gap A218 approved closing, and the premise guard for every test below: without the flag they are invisible."""
        w = World(self)
        found, _ = w.rows(w.clone)
        self.assertEqual({}, found, 'the clone already sees the primary worktrees, so the flag would prove nothing')

    def test_the_flag_gives_the_same_rows_as_running_in_the_primary(self):
        w = World(self)
        in_primary, _ = w.rows(w.primary)
        in_clone, _ = w.rows(w.clone, '--also-worktrees-of', str(w.primary))
        self.assertEqual(set(EXPECTED), set(in_clone), 'the flag did not add argo-os\'s worktrees')
        self.assertEqual({n: shape(r) for n, r in in_primary.items()}, {n: shape(r) for n, r in in_clone.items()},
                         'a worktree is classified differently when the census runs from the clone')
        for name, row in in_clone.items():
            self.assertEqual('registered-worktree', row['git'],
                             f'{name} is classed {row["git"]}: removal would be rm -rf, not git worktree remove')

    def test_the_environment_variable_does_the_same_as_the_flag(self):
        w = World(self)
        by_flag, _ = w.rows(w.clone, '--also-worktrees-of', str(w.primary))
        by_env, _ = w.rows(w.clone, env=w.env(TROPO_CENSUS_ALSO_WORKTREES_OF=str(w.primary)))
        self.assertEqual({n: shape(r) for n, r in by_flag.items()}, {n: shape(r) for n, r in by_env.items()})
        self.assertEqual(set(EXPECTED), set(by_env))

    def test_naming_the_studio_itself_adds_no_second_copy_of_its_rows(self):
        """The Studio run from is the PRIMARY here, because only it has worktrees to duplicate: naming the clone proved nothing
        (its own folder is empty), which the first mutation run caught."""
        w = World(self)
        found, plain = w.rows(w.primary)
        self.assertEqual(set(EXPECTED), set(found), 'nothing to duplicate: the premise of this test is gone')
        named_found, named = w.rows(w.primary, '--also-worktrees-of', str(w.primary))      # w.rows also refuses a repeated path
        self.assertEqual(sorted(str(r['path']) for r in plain['rows']), sorted(str(r['path']) for r in named['rows']))
        self.assertEqual(set(EXPECTED), set(named_found))

    def test_a_studio_that_is_not_there_is_named_and_the_census_still_runs(self):
        w = World(self)
        gone = w.root / 'no-such-studio'
        cp = w.census(w.clone, '--also-worktrees-of', str(gone))
        self.assertEqual(0, cp.returncode, cp.stdout[-400:] + cp.stderr[-400:])
        self.assertIn(str(gone), cp.stdout, 'the missing place must be named, not skipped')

    # --- removal: the rule is the same, and it goes through git ------------------------------------------

    def _remove(self, w, studio, *flags):
        report_only, report = w.rows(studio, *flags)
        outside = plan_stays_inside(w.root, report['rows'])
        if outside:
            self.fail('REFUSING to run a removal: it would touch paths outside the fixture: %s' % outside[:3])
        cp = w.census(studio, '--remove-candidates', *flags)
        self.assertEqual(0, cp.returncode, cp.stdout[-500:] + cp.stderr[-500:])
        return json.loads(cp.stdout[cp.stdout.index('{'):])

    def test_removal_from_the_clone_takes_what_removal_from_the_primary_takes_and_through_git(self):
        primary_world = World(self)
        from_primary = self._remove(primary_world, primary_world.primary)
        clone_world = World(self)
        from_clone = self._remove(clone_world, clone_world.clone, '--also-worktrees-of', str(clone_world.primary))

        def names(report, world):
            prefix = str(world.worktrees) + os.sep
            return sorted(os.path.basename(e.split(' ')[0]) for e in report['removed'] if e.startswith(prefix))

        self.assertEqual(['agent-clean-old'], names(from_primary, primary_world), 'the control world removed the wrong set')
        self.assertEqual(names(from_primary, primary_world), names(from_clone, clone_world),
                         'removing from the clone took a different set than removing from the primary')
        entry = next(e for e in from_clone['removed'] if 'agent-clean-old' in e)
        self.assertIn('worktree-remove', entry, 'the worktree was removed with rm -rf, not through git: ' + entry)
        self.assertEqual({'agent-dirty', 'agent-unmerged', 'agent-fresh'}, clone_world.registered() - {'argo-os'},
                         'git still lists the removed worktree, or lost one that was kept')
        for kept in ('agent-dirty', 'agent-unmerged', 'agent-fresh'):
            self.assertTrue((clone_world.worktrees / kept).is_dir(), kept + ' was removed')
        self.assertFalse((clone_world.worktrees / 'agent-clean-old').exists())
        listing = clone_world.git(clone_world.primary, 'worktree', 'list', '--porcelain').stdout
        self.assertNotIn('prunable', listing, 'a stale registration was left behind (rm -rf, not git worktree remove)')

    def test_tmp_dir_is_the_place_that_is_scanned_not_the_machines(self):
        """The seam every removal test leans on: a copy left in --tmp-dir is reported, and the census is not reading /private/tmp."""
        w = World(self)
        (w.empty / 'plain-copy').mkdir()
        _, report = w.rows(w.primary)
        paths = [str(r['path']) for r in report['rows']]
        self.assertIn(str(w.empty / 'plain-copy'), paths, '--tmp-dir was not the folder scanned')
        self.assertEqual([], [p for p in paths if p.startswith('/private/tmp/') and not p.startswith(str(w.root))
                              and os.path.dirname(p) == '/private/tmp'],
                         'rows from the real /private/tmp appeared although --tmp-dir named another folder')

    def test_the_belt_refuses_a_plan_that_reaches_outside_the_fixture(self):
        """The control for the safety belt itself: a planned removal elsewhere on the machine must be reported."""
        root = Path(os.path.realpath(tempfile.gettempdir())) / 'fixture-root'
        rows = [{'path': str(root / 'inside'), 'disposition': 'CANDIDATE (x)'},
                {'path': '/private/tmp/somebody-elses', 'disposition': 'CANDIDATE (x)'},
                {'path': '/elsewhere/kept', 'disposition': 'KEEP: dirty'}]
        self.assertEqual(['/private/tmp/somebody-elses'], plan_stays_inside(root, rows))


if __name__ == '__main__':
    unittest.main()
