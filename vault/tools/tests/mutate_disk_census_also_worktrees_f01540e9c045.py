#!/usr/bin/env python3
"""f01540e9c045 (R7(b)): the mutation control for the census learning to sweep another Studio's worktrees.

Every mutation is a slip a real hand could make. Each must turn its named test RED by an ASSERTION (a crash proves nothing and counts
as a miss); the unmutated copy must be green first. The REMOVAL tests refuse to remove anything unless every planned removal lies
inside the fixture (the belt), so even a mutation that points the census at the real machine cannot remove anything real: it is
caught by the belt, in a report-only run, before the removal command is ever issued.

    python3 -B vault/tools/tests/mutate_disk_census_also_worktrees_f01540e9c045.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught. NOT covered, and said so: the removal rules themselves (this change does not touch them; the differential test compares
their outcome to the primary's), and `fswatch*` project folders under the Claude scratch root, whose filter reads the slug of the
Studio the census COPY lives in, which differs for a clone (see the findings note).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_disk_census_also_worktrees_f01540e9c045'
T = MODULE + '.AlsoWorktreesOf.'

MUTATIONS = [
    ('the extra places are never scanned', 'tropo-disk-census.py',
     "    ] + [('worktrees of %s' % other, os.path.join(other, '.claude', 'worktrees')) for other in extras]\n",
     "    ]\n",
     'test_the_flag_gives_the_same_rows_as_running_in_the_primary'),
    ('the other Studio\'s worktree list is not merged: its worktrees read as plain checkouts (rm -rf)', 'tropo-disk-census.py',
     "            registered |= set(l.split(' ', 1)[1] for l in other_wt.splitlines() if l.startswith('worktree '))\n",
     "            pass\n",
     'test_the_flag_gives_the_same_rows_as_running_in_the_primary'),
    ('the same, caught where it hurts: the removal is not through git', 'tropo-disk-census.py',
     "            registered |= set(l.split(' ', 1)[1] for l in other_wt.splitlines() if l.startswith('worktree '))\n",
     "            pass\n",
     'test_removal_from_the_clone_takes_what_removal_from_the_primary_takes_and_through_git'),
    ('the wrong repository\'s worktree list is read (the run-from Studio\'s, not the other\'s)', 'tropo-disk-census.py',
     "        _, other_wt = git(other, 'worktree', 'list', '--porcelain')\n",
     "        _, other_wt = git(studio, 'worktree', 'list', '--porcelain')\n",
     'test_the_flag_gives_the_same_rows_as_running_in_the_primary'),
    ('the Studio being run from is listed twice when named', 'tropo-disk-census.py',
     "        if other and other != studio and other not in extras:\n",
     "        if other and other not in extras:\n",
     'test_naming_the_studio_itself_adds_no_second_copy_of_its_rows'),
    ('the environment variable is ignored', 'tropo-disk-census.py',
     "os.environ.get('TROPO_CENSUS_ALSO_WORKTREES_OF', '').split(os.pathsep)", "[]",
     'test_the_environment_variable_does_the_same_as_the_flag'),
    ('--tmp-dir is ignored: the machine\'s /private/tmp is scanned', 'tropo-disk-census.py',
     "        ('/private/tmp', args.tmp_dir),\n", "        ('/private/tmp', '/private/tmp'),\n",
     'test_tmp_dir_is_the_place_that_is_scanned_not_the_machines'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f01540e9c045-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    (base / '.tropo').mkdir()
    (base / 'STUDIO.md').write_text('# mutation fixture\n')
    if (STUDIO / '.gitignore').exists():
        shutil.copy(STUDIO / '.gitignore', base / '.gitignore')
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    baseline = run(tools, MODULE, env)
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test in MUTATIONS:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, T + test, env)
        finally:
            path.write_text(original)
        by_assertion = cp.returncode != 0 and 'FAILED (failures=' in cp.stderr and 'errors=' not in cp.stderr
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
