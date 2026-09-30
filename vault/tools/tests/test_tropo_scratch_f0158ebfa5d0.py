"""f0158ebfa5d0 — tropo-scratch: list an agent's own scratch on disk, and only its own.

Task f0158eb7bc6f. Every test runs the production entry point (`python3 tropo-scratch.py
--json`) against a real fixture: a bare origin, a primary Studio inside a parent named
`tropo-studios` (as on the machine this was built on), a .crew folder holding clones and
worktrees, a hidden .talos-t83 folder like the one T83 left, a registration whose folder was
deleted, other agents' scratch, a hex session id, a version-named release worktree, and six
agents whose generation letters collide (Metis and Stratus share G, Talos and Tropo share T).

Two defects found by the first live run are pinned here (every tree read DIRTY from tool-log
shards; a uuid's `-a205-` read as argus A205), and the five Argus A196 found as non-author at
225c4ae7b: C1 `v1.101-candidate` read as Vela V1; C2 Stratus claiming Metis's
`metis-g146/final`; C3 `tropo` claiming everything under `tropo-studios`; C4 a worktree of the
agent's own clone left out; C5 an unreadable clone or registry read as nothing.

WHAT TURNS EACH TEST RED (mutate_tropo_scratch_f0158ebfa5d0.py makes each edit):

  test_it_lists_clones_worktrees_hidden_folders_and_gone_registrations
        -> skip the worktree pass, or skip the hidden-folder pass.
  test_tool_log_changes_alone_read_clean -> count tool-log paths as real changes.
  test_a_hex_session_id_is_not_a_generation_tag -> match generation tags anywhere in the path.
  test_another_agents_scratch_is_not_listed -> list every .crew folder.
  test_on_origin_tells_pushed_from_local -> report every HEAD as on origin.
  test_a_version_is_not_a_generation_but_a_real_tag_is -> drop the version lookahead (C1).
  test_a_shared_letter_does_not_hand_one_agents_place_to_another -> ignore other lineages (C2).
  test_the_parent_folder_name_claims_nothing -> match the name against the whole path (C3).
  test_every_worktree_of_the_agents_own_clone_counts -> filter the clone's worktrees too (C4).
  test_a_clone_git_cannot_read_is_unreadable_and_exits_3 -> drop the git-status error (C5).
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / 'tropo-scratch.py'
PY = sys.executable
#: Real collisions, or the collision tests prove nothing: Argus's lineage holds A205, so the
#: uuid segment `-a205-` IS one of his tags and only the folder-name rule protects it; Vela's
#: holds V1, so `v1.101` IS a tag of hers and only the version rule protects it.
LINEAGES = {'talos': ['T93'], 'argus': ['A195', 'A205'], 'vela': ['V1', 'V84'], 'metis': ['G1', 'G146'],
            'stratus': ['G1'], 'tropo': ['T1']}


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'TROPO_TOOL_PARENT'}


def _git(repo, *args):
    cp = subprocess.run(['git', '-C', str(repo), '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                         *args], capture_output=True, text=True, env=_env(), timeout=60)
    if cp.returncode != 0:
        raise AssertionError(f'fixture git {args} failed: {cp.stderr}')
    return cp.stdout.strip()


def _studio(tmp):
    """A bare origin and a primary Studio inside tmp/tropo-studios, with six lineages."""
    parent = tmp / 'tropo-studios'
    parent.mkdir()
    origin = tmp / 'origin.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], env=_env(), check=True)
    seed = tmp / 'seed'
    subprocess.run(['git', 'clone', '-q', str(origin), str(seed)], env=_env(), check=True, capture_output=True)
    _git(seed, 'checkout', '-q', '-b', 'main')
    for slug, gens in LINEAGES.items():
        (seed / 'agents' / slug).mkdir(parents=True)
        (seed / 'agents' / slug / 'lineage.jsonl').write_text(
            ''.join(json.dumps({'gen': g, 't': 'born'}) + '\n' for g in gens))
    (seed / 'README.md').write_text('fixture studio\n')
    _git(seed, 'add', '-A')
    _git(seed, 'commit', '-q', '-m', 'seed')
    _git(seed, 'push', '-q', 'origin', 'main')
    primary = parent / 'primary'
    subprocess.run(['git', 'clone', '-q', str(origin), str(primary)], env=_env(), check=True, capture_output=True)
    (parent / '.crew').mkdir()
    return origin, parent, primary


class _Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='tropo-scratch-test-'))
        origin, parent, cls.primary = _studio(cls.tmp)
        cls.parent = parent
        crew = parent / '.crew'
        talos = crew / 'talos'
        subprocess.run(['git', 'clone', '-q', str(origin), str(talos)], env=_env(), check=True, capture_output=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(crew / 'argus')], env=_env(), check=True, capture_output=True)
        # A worktree of the clone with real unsaved work, on a local-only commit.
        _git(talos, 'worktree', 'add', '-q', '-b', 'talos-t99/work', str(crew / 'talos-wt'), 'origin/main')
        (crew / 'talos-wt' / 'local.txt').write_text('committed locally, never pushed\n')
        _git(crew / 'talos-wt', 'add', 'local.txt')
        _git(crew / 'talos-wt', 'commit', '-q', '-m', 'local only')
        (crew / 'talos-wt' / 'unsaved.txt').write_text('unsaved\n')
        # A worktree whose only change is tool-log telemetry.
        _git(talos, 'worktree', 'add', '-q', '--detach', str(crew / 'talos-logged'), 'origin/main')
        log = crew / 'talos-logged' / '.tropo-studio' / 'tool-log' / 'abcd'
        log.mkdir(parents=True)
        (log / 'session.jsonl').write_text('{}\n')
        # A registration whose folder is gone.
        _git(talos, 'worktree', 'add', '-q', '--detach', str(crew / 'talos-gone'), 'origin/main')
        shutil.rmtree(crew / 'talos-gone')
        # C4: a worktree of the agent's own clone whose path and branch do not name it.
        _git(talos, 'worktree', 'add', '-q', '-b', 'feature/x', str(crew / 'misc-wt'), 'origin/main')
        # T83's shape: a hidden folder beside the Studio holding worktrees of the primary.
        _git(cls.primary, 'worktree', 'add', '-q', '--detach', str(parent / '.talos-t83' / 'base'), 'origin/main')
        # Another agent's worktree of the primary, by branch name.
        _git(cls.primary, 'worktree', 'add', '-q', '-b', 'argus-a1/review', str(cls.tmp / 'elsewhere-review'), 'origin/main')
        # A scratchpad path with a hex session id whose segment looks like argus A205.
        _git(cls.primary, 'worktree', 'add', '-q', '--detach',
             str(cls.tmp / 'b37ab664-a205-4054-be70-9ecd2ac72e01' / 'pre'), 'origin/main')
        # And one whose own folder name carries argus's tag.
        _git(cls.primary, 'worktree', 'add', '-q', '--detach', str(cls.tmp / 'a195-check'), 'origin/main')
        # C1: a release worktree named by version, and Vela's own hidden folder.
        _git(cls.primary, 'worktree', 'add', '-q', '-b', 'v1.101-release', str(parent / 'v1.101-candidate'), 'origin/main')
        (parent / '.vela-v84').mkdir()
        # C2: Metis and Stratus share G. Metis's worktree by branch name; a tag only Metis
        # holds (g146); a tag both hold (g1), which is nobody's by tag alone.
        _git(cls.primary, 'worktree', 'add', '-q', '-b', 'metis-g146/final', str(cls.tmp / 'elsewhere-final'), 'origin/main')
        _git(cls.primary, 'worktree', 'add', '-q', '--detach', str(cls.tmp / 'g146-check'), 'origin/main')
        _git(cls.primary, 'worktree', 'add', '-q', '--detach', str(cls.tmp / 'g1-check'), 'origin/main')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def scratch(cls, agent, *extra):
        env = _env()
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(cls.tmp / 'telemetry'))
        return subprocess.run([PY, str(TOOL), '--agent', agent, '--studio', str(cls.primary), '--no-size', *extra],
                              capture_output=True, text=True, env=env, timeout=120)

    def places(self, agent, expect_rc=0):
        cp = self.scratch(agent, '--json')
        self.assertEqual(cp.returncode, expect_rc, cp.stdout + cp.stderr)
        return {p['path']: p for p in json.loads(cp.stdout)['places']}


class WhatItLists(_Fixture):
    def test_it_lists_clones_worktrees_hidden_folders_and_gone_registrations(self):
        got = {path: p['kind'] for path, p in self.places('talos').items()}
        self.assertEqual(got, {
            '.crew/talos': 'clone',
            '.crew/talos-wt': 'worktree',
            '.crew/talos-logged': 'worktree',
            '.crew/talos-gone': 'prunable',
            '.crew/misc-wt': 'worktree',
            '.talos-t83': 'hidden-folder',
            '.talos-t83/base': 'worktree',
        })

    def test_another_agents_scratch_is_not_listed(self):
        talos = self.places('talos')
        self.assertNotIn('.crew/argus', talos)
        self.assertFalse([p for p in talos if 'review' in p])
        argus = self.places('argus')
        self.assertIn('.crew/argus', argus)
        self.assertTrue([p for p in argus if p.endswith('elsewhere-review')], argus)

    def test_a_hex_session_id_is_not_a_generation_tag(self):
        argus = self.places('argus')
        self.assertFalse([p for p in argus if p.endswith('/pre')], 'a uuid segment was read as argus A205')
        self.assertTrue([p for p in argus if p.endswith('a195-check')], 'a tag in the folder name must still count')

    def test_a_version_is_not_a_generation_but_a_real_tag_is(self):
        vela = self.places('vela')
        self.assertNotIn('v1.101-candidate', vela, 'a version string was read as Vela V1 (C1)')
        self.assertIn('.vela-v84', vela)

    def test_a_shared_letter_does_not_hand_one_agents_place_to_another(self):
        stratus = self.places('stratus')
        self.assertFalse([p for p in stratus if p.endswith(('elsewhere-final', 'g146-check', 'g1-check'))],
                         f'Stratus claimed another agent\'s place (C2): {sorted(stratus)}')
        metis = self.places('metis')
        self.assertTrue([p for p in metis if p.endswith('elsewhere-final')], 'Metis\'s own branch-named worktree')
        self.assertTrue([p for p in metis if p.endswith('g146-check')], 'a tag only Metis\'s lineage holds')
        self.assertFalse([p for p in metis if p.endswith('g1-check')], 'g1 is shared with Stratus: nobody\'s by tag alone')

    def test_the_parent_folder_name_claims_nothing(self):
        self.assertEqual(self.places('tropo'), {}, 'the parent is named tropo-studios; nothing is Tropo\'s (C3)')

    def test_every_worktree_of_the_agents_own_clone_counts(self):
        places = self.places('talos')
        self.assertIn('.crew/misc-wt', places,
                      'a worktree registered to the agent\'s own clone must be listed, named or not (C4)')
        self.assertEqual(places['.crew/misc-wt']['kind'], 'worktree')

    def test_an_agent_with_no_scratch_says_so(self):
        cp = self.scratch('stratus')
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn('nothing: no clone, hidden folder or registered worktree names this agent', cp.stdout)

    def test_an_unknown_agent_is_an_error(self):
        cp = self.scratch('nobody')
        self.assertEqual(cp.returncode, 2)
        self.assertIn('no agent folder', cp.stderr)


class WhatItSaysAboutEach(_Fixture):
    def test_unsaved_work_reads_dirty(self):
        wt = self.places('talos')['.crew/talos-wt']
        self.assertIs(wt['clean'], False)
        self.assertEqual(wt['changed'], 1)

    def test_tool_log_changes_alone_read_clean(self):
        logged = self.places('talos')['.crew/talos-logged']
        self.assertIs(logged['clean'], True)
        self.assertIs(logged['tool_log_only'], True)

    def test_on_origin_tells_pushed_from_local(self):
        places = self.places('talos')
        self.assertIs(places['.crew/talos']['on_origin'], True)
        self.assertIs(places['.crew/talos-wt']['on_origin'], False)

    def test_paths_under_the_parent_print_relative(self):
        cp = self.scratch('talos', '--json')
        self.assertNotIn(str(self.parent.resolve()) + '/', cp.stdout)


class Unreadable(unittest.TestCase):
    """C5: a place that cannot be read is named as unreadable, and the exit says the list is
    incomplete. A failed read must never read as absence."""

    @classmethod
    def setUpClass(cls):
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            raise unittest.SkipTest('as root, permission bits cannot make a file unreadable')
        cls.tmp = Path(tempfile.mkdtemp(prefix='tropo-scratch-unreadable-'))
        origin, parent, cls.primary = _studio(cls.tmp)
        crew = parent / '.crew'
        broken = crew / 'talos-broken'
        subprocess.run(['git', 'clone', '-q', str(origin), str(broken)], env=_env(), check=True, capture_output=True)
        locked = crew / 'talos-locked'
        subprocess.run(['git', 'clone', '-q', str(origin), str(locked)], env=_env(), check=True, capture_output=True)
        _git(locked, 'worktree', 'add', '-q', '--detach', str(crew / 'talos-locked-wt'), 'origin/main')
        cls.head = broken / '.git' / 'HEAD'
        cls.registry = locked / '.git' / 'worktrees'
        cls.head.chmod(0)
        cls.registry.chmod(0)

    @classmethod
    def tearDownClass(cls):
        cls.head.chmod(stat.S_IRUSR | stat.S_IWUSR)
        cls.registry.chmod(stat.S_IRWXU)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_json(self):
        env = _env()
        env.update(TROPO_ORIGIN='test', TROPO_TELEMETRY_ROOT=str(self.tmp / 'telemetry'))
        cp = subprocess.run([PY, str(TOOL), '--agent', 'talos', '--studio', str(self.primary), '--no-size', '--json'],
                            capture_output=True, text=True, env=env, timeout=120)
        return cp, {p['path']: p for p in json.loads(cp.stdout)['places']}

    def test_a_clone_git_cannot_read_is_unreadable_and_exits_3(self):
        cp, places = self.run_json()
        self.assertEqual(cp.returncode, 3, cp.stdout + cp.stderr)
        self.assertTrue(places['.crew/talos-broken']['error'], 'an unreadable clone read as a quiet row')

    def test_an_unreadable_worktree_registry_is_named_not_skipped(self):
        cp, places = self.run_json()
        rows = [p for path, p in places.items() if p['kind'] == 'unreadable']
        self.assertTrue(rows, 'the locked clone\'s worktrees vanished silently')
        self.assertIn('cannot list worktree registrations', rows[0]['error'])


if __name__ == '__main__':
    unittest.main()
