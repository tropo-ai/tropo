#!/usr/bin/env python3
"""f015b3316723: the mutation control for the night job's own clone recovering a lost push race, and the census keeping that clone.

Every mutation is a slip a real hand could make. Each must turn its named test RED by an ASSERTION (a crash proves nothing and counts as a
miss); the unmutated copy must be green first. The tests drive the real `main()` against a scratch origin with the census and the backstop
replaced by stand-ins, and the census test is report-only, so no mutation here can touch this machine's tree or remove anything.

    python3 -B vault/tools/tests/mutate_night_own_clone_f015b3316723.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught. NOT covered, and said so: the launchd job itself (not installed by this change), a real network failure, and a git that fails in
a way the fixture's local origin cannot produce.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
NIGHT = 'tests.test_night_own_clone_f015b3316723.OwnClone.'
CENSUS = 'tests.test_disk_census_night_clone_f015b3316723.NightCloneIsAStandingHome.'
NIGHT_TOOL, CENSUS_TOOL = 'tropo-fleet-ops-night.py', 'tropo-disk-census.py'

#: (what a hand did, file, anchor that must appear exactly once, replacement, the test that must go red)
MUTATIONS = [
    ('the predicate is never true: the clone is treated as a primary and nothing is recovered', NIGHT_TOOL,
     "    return tuple(os.path.abspath(studio).split(os.sep)[-2:]) == OWN_CLONE\n", "    return False\n",
     NIGHT + 'test_a_lost_race_in_the_jobs_own_clone_is_recovered'),
    ('the predicate is always true: the shared primary is rebased too', NIGHT_TOOL,
     "    return tuple(os.path.abspath(studio).split(os.sep)[-2:]) == OWN_CLONE\n", "    return True\n",
     NIGHT + 'test_the_same_race_in_a_shared_primary_is_left_exactly_as_before'),
    ('the predicate looks at the folder name only, not where it lives', NIGHT_TOOL,
     "    return tuple(os.path.abspath(studio).split(os.sep)[-2:]) == OWN_CLONE\n",
     "    return os.path.basename(os.path.abspath(studio)) == OWN_CLONE[1]\n",
     NIGHT + 'test_the_predicate_is_the_clone_the_installer_makes_and_nothing_else'),
    ('the rebase does not fetch first: it replays on a stale origin/main', NIGHT_TOOL,
     "    rc, _, err = _git(studio, 'fetch', 'origin', timeout=120)\n    if rc != 0:\n        return False, 'fetch failed (%s)' % _one_line(err), 0\n",
     "    pass\n",
     NIGHT + 'test_a_lost_race_in_the_jobs_own_clone_is_recovered'),
    ('a commit the job did not make is replayed like its own', NIGHT_TOOL,
     "    if foreign:\n", "    if False:\n",
     NIGHT + 'test_a_commit_the_job_did_not_make_is_never_rebased_at_the_push'),
    ('the same, at the start of the run', NIGHT_TOOL,
     "    if foreign:\n", "    if False:\n",
     NIGHT + 'test_a_commit_the_job_did_not_make_is_not_rebased_at_the_start_either'),
    ('the foreign-commit check looks only at the OLDEST unpushed commit (Argus A219\'s mutant, which survived the first 17)', NIGHT_TOOL,
     "    foreign = [s for s in subjects if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     "    foreign = [s for s in subjects[:1] if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     NIGHT + 'test_a_person_commit_on_top_of_a_stranded_job_commit_is_refused_at_the_push'),
    ('the same mutant, at the start of the run', NIGHT_TOOL,
     "    foreign = [s for s in subjects if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     "    foreign = [s for s in subjects[:1] if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     NIGHT + 'test_a_person_commit_on_top_of_a_stranded_job_commit_is_not_rebased_at_the_start_either'),
    ('its mirror: the check looks only at the NEWEST unpushed commit, which is always the job\'s own', NIGHT_TOOL,
     "    foreign = [s for s in subjects if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     "    foreign = [s for s in subjects[-1:] if not s.startswith(OWN_COMMIT_PREFIXES)]\n",
     NIGHT + 'test_a_person_commit_on_top_of_a_stranded_job_commit_is_refused_at_the_push'),
    ('the backstop\'s commit subject is not known as the job\'s own', NIGHT_TOOL,
     "OWN_COMMIT_PREFIXES = ('fleet-ops-night: ', 'tropo: vault-maintenance commit backstop')\n",
     "OWN_COMMIT_PREFIXES = ('fleet-ops-night: ',)\n",
     NIGHT + 'test_both_of_a_nights_commits_are_replayed'),
    ('a conflicted rebase is not aborted: the clone is left mid-rebase', NIGHT_TOOL,
     "        _git(studio, 'rebase', '--abort')\n", "        pass\n",
     NIGHT + 'test_a_conflict_aborts_the_rebase_cleanly_and_pushes_nothing'),
    ('a refused recovery is ignored: it pushes again anyway', NIGHT_TOOL,
     "    if not ok:\n        return 'push: refused, not retried (%s); left local, named here' % detail\n",
     "    if False:\n        return 'push: refused, not retried (%s); left local, named here' % detail\n",
     NIGHT + 'test_a_conflict_aborts_the_rebase_cleanly_and_pushes_nothing'),
    ('the retry is not once: a third push is tried', NIGHT_TOOL,
     "    return 'push: refused twice (left local, named here): %s' % _one_line(outp)\n",
     "    rcp, outp = sh(['git', 'push', 'origin', 'HEAD:main'], cwd=studio)\n"
     "    return 'push: refused twice (left local, named here): %s' % _one_line(outp)\n",
     NIGHT + 'test_the_retry_is_once_not_forever'),
    ('the settle leg is not wired into main()', NIGHT_TOOL,
     "        notes.extend(settle_own_clone(STUDIO))\n", "        pass\n",
     NIGHT + 'test_the_clone_is_fast_forwarded_before_the_legs_run'),
    ('the settle leg also moves a shared primary', NIGHT_TOOL,
     "    if not is_own_clone(studio):\n        return []\n    from lib import scoped_commit\n",
     "    from lib import scoped_commit\n",
     NIGHT + 'test_a_shared_primary_is_not_fast_forwarded_at_the_start'),
    ('a commit stranded by an earlier night is never replayed at the start', NIGHT_TOOL,
     "    elif state.ahead and state.behind:\n", "    elif False:\n",
     NIGHT + 'test_a_commit_stranded_by_an_earlier_night_is_rebased_at_the_start'),
    ('git\'s several lines of stderr go into the one-line log row as they are', NIGHT_TOOL,
     "    return ' '.join(str(text).split())[:limit]\n", "    return str(text)[:limit]\n",
     NIGHT + 'test_an_unreachable_origin_is_named_and_not_fatal'),
    ('the replay stashes a dirty tree to get through (--autostash)', NIGHT_TOOL,
     "    rc, _, err = _git(studio, 'rebase', 'origin/main', timeout=120)\n",
     "    rc, _, err = _git(studio, 'rebase', '--autostash', 'origin/main', timeout=120)\n",
     NIGHT + 'test_a_dirty_tree_is_named_and_the_edit_survives'),
    ('the night job\'s clone is dropped from the census keep-list', CENSUS_TOOL,
     "'vela', 'fleet-ops-night')", "'vela')",
     CENSUS + 'test_from_another_copy_the_jobs_clone_is_kept_and_an_idle_sibling_is_not'),
    ('the keep-list is widened to everything under .crew/', CENSUS_TOOL,
     "        if os.path.dirname(path.rstrip('/')) == crew_dir and base in STANDING_HOMES:\n",
     "        if os.path.dirname(path.rstrip('/')) == crew_dir:\n",
     CENSUS + 'test_from_another_copy_the_jobs_clone_is_kept_and_an_idle_sibling_is_not'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015b3316723-'))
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

    baseline = run(tools, 'tests.test_night_own_clone_f015b3316723', env)
    census_base = run(tools, 'tests.test_disk_census_night_clone_f015b3316723', env)
    ok = baseline.returncode == 0 and census_base.returncode == 0
    print('baseline (unmutated copy): night', 'GREEN' if baseline.returncode == 0 else 'RED',
          '| census', 'GREEN' if census_base.returncode == 0 else 'RED')
    if not ok:
        print((baseline.stderr + census_base.stderr)[-1500:])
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
            cp = run(tools, test, env)
        finally:
            path.write_text(original)
        by_assertion = cp.returncode != 0 and 'FAILED (failures=' in cp.stderr and 'errors=' not in cp.stderr
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.split(".")[-1]}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
