#!/usr/bin/env python3
"""f015b3316723 — the disk census keeps the night job's own clone, `.crew/fleet-ops-night`, whichever copy runs the census.

THE DEFECT. The census keeps a clone under `.crew/` only when it is named in STANDING_HOMES (the crew's slugs) or is the Studio the
census runs from. The night job's own clone is neither: run from ANY OTHER copy (the old primary job restored by `--remove`, or a night
run started by hand from an agent's clone), it reads as an idle, clean, merged copy of unknown make, and `age_days` is the top-level
folder's mtime, which a nightly run does not touch. After 7 days the sweep classes it CANDIDATE and removes it; the next 04:00 run then
fails. Nothing is lost (only a clean, merged copy goes), but the job stops.

THE CONTROL IS A PAIR, because a one-sided test cannot fail: a clean, merged, idle `.crew/fleet-ops-night` must be KEEP, and a sibling
clone in the SAME folder, equally clean, merged and idle, must still be CANDIDATE. If the sibling stops being a candidate, the cure has
widened into "keep everything under .crew/" and the sweep has quietly stopped cleaning.

SAFETY (the same containment as test_disk_census_also_worktrees_f01540e9c045): a COPY of the census runs from inside the fixture, HOME
and TMPDIR are the fixture's, `--tmp-dir` is an empty folder, the Claude scratch lookup is switched off, and the run is REPORT-ONLY:
no `--remove-candidates`, so nothing here can remove anything.

Controls: mutate_night_own_clone_f015b3316723.py.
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

DRIVER = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('census_under_test', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "m.claude_scratch_root = lambda: None\n"
    "sys.argv = sys.argv[1:]\n"
    "sys.exit(m.main() or 0)\n")


class World:
    """A bare origin; a primary Studio `studios/argo-os` carrying a copy of the census; and, in `studios/.crew/`, two clones of origin
    that are clean, merged and 30 days idle: `fleet-ops-night` and `scratch-sibling`."""

    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home, self.temp, self.empty = self.root / 'home', self.root / 't', self.root / 'empty-tmp'
        for folder in (self.home, self.temp, self.empty):
            folder.mkdir()
        self.origin = self.root / 'origin.git'
        git_env.git_run('init', '-q', '--bare', str(self.origin), cwd=self.root)
        git_env.git_run('symbolic-ref', 'HEAD', 'refs/heads/main', cwd=self.origin)
        self.primary = self.root / 'studios' / 'argo-os'
        git_env.init_repo(self.primary)
        (self.primary / 'STUDIO.md').write_text('# fixture studio\n')
        git_env.git_run('add', '-A', cwd=self.primary)
        git_env.git_run('commit', '-q', '-m', 'base', cwd=self.primary)
        git_env.git_run('remote', 'add', 'origin', str(self.origin), cwd=self.primary)
        git_env.git_run('push', '-q', 'origin', 'main', cwd=self.primary)
        self.crew = self.root / 'studios' / '.crew'
        self.crew.mkdir()
        self.night, self.sibling = self.crew / 'fleet-ops-night', self.crew / 'scratch-sibling'
        for clone in (self.night, self.sibling):
            git_env.git_run('clone', '-q', str(self.origin), str(clone), cwd=self.root)
        # The census copy goes in AFTER the clones are made and the primary is committed: untracked, so no copy of the tools is a
        # "dirty" clone, and the primary's own copy is not in the base commit.
        self.install_census(self.primary)
        long_ago = time.time() - 30 * 86400
        for clone in (self.night, self.sibling):
            os.utime(clone, (long_ago, long_ago))                 # set last: git operations touch mtimes

    @staticmethod
    def install_census(studio: Path):
        shutil.copytree(TOOLS, studio / 'vault' / 'tools', ignore=shutil.ignore_patterns('tests', '__pycache__', '*.pyc'))
        (studio / '.tropo').mkdir(exist_ok=True)

    def env(self):
        # Built explicitly: git_env.scrubbed_env() ignores a HOME or TMPDIR handed to it (see the also-worktrees test's note).
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'TROPO_CENSUS_ALSO_WORKTREES_OF'}
        env.update({'HOME': str(self.home), 'TMPDIR': str(self.temp), 'GIT_OPTIONAL_LOCKS': '0',
                    'TROPO_TELEMETRY_ROOT': str(self.root / 'telemetry'), 'TROPO_ORIGIN': 'test'})
        env.pop('TROPO_PRIMARY_STUDIO', None)
        return env

    def dispositions(self, studio: Path) -> dict:
        """Report-only census run from `studio`: basename -> disposition, for the two clones under .crew/."""
        cmd = [sys.executable, '-I', '-c', DRIVER, str(studio / 'vault' / 'tools' / 'tropo-disk-census.py'),
               '--studio', str(studio), '--json', '--tmp-dir', str(self.empty)]
        cp = subprocess.run(cmd, env=self.env(), capture_output=True, text=True, timeout=300)
        assert cp.returncode == 0, (cp.returncode, cp.stdout[-600:], cp.stderr[-600:])
        report = json.loads(cp.stdout[cp.stdout.index('{'):])
        prefix = str(self.crew) + os.sep
        found = {os.path.basename(r['path']): r['disposition'] for r in report['rows'] if str(r['path']).startswith(prefix)}
        assert set(found) == {'fleet-ops-night', 'scratch-sibling'}, 'the fixture\'s clones were not both scanned: %r' % sorted(found)
        return found


class NightCloneIsAStandingHome(unittest.TestCase):

    def setUp(self):
        self.world = World(self)

    def test_from_another_copy_the_jobs_clone_is_kept_and_an_idle_sibling_is_not(self):
        found = self.world.dispositions(self.world.primary)
        self.assertTrue(found['scratch-sibling'].startswith('CANDIDATE'),
                        'the sibling must stay a candidate, or the cure keeps everything under .crew/: ' + found['scratch-sibling'])
        self.assertTrue(found['fleet-ops-night'].startswith('KEEP: standing-home'),
                        'the job\'s clone must be kept from any other copy: ' + found['fleet-ops-night'])

    def test_run_from_inside_the_clone_it_is_kept_as_the_primary_tree(self):
        """A pin, green before this change: the protection the job has today, from inside its own clone, must survive it."""
        self.world.install_census(self.world.night)
        found = self.world.dispositions(self.world.night)
        self.assertTrue(found['fleet-ops-night'].startswith('KEEP: primary-tree'), found['fleet-ops-night'])
        self.assertTrue(found['scratch-sibling'].startswith('CANDIDATE'), found['scratch-sibling'])


if __name__ == '__main__':
    unittest.main()
