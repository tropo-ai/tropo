#!/usr/bin/env python3
"""f015bb19bd47 — the mutation control for tropo-commit, shipped with the cure.

Every mutation below is one a real hand could make: the old commit shape put back
in each place it used to live, or one guard deleted. Each must turn exactly its
named test RED by an ASSERTION (a red by import error or crash proves nothing and
counts as a miss). The unmutated copy must be green first, so every red is the
mutation's own.

    python3 -B vault/tools/tests/mutate_tropo_commit_f015bb19bd47.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0
only when the baseline is green and every mutation is caught by an assertion.
First run 2026-09-23 by argus-a193: 9 of 9 caught. And the shipped code still had
a defect none of the nine named: it handed git the paths as named, so a named
directory holding nothing committable made the retirement close commit nothing.
metis-g145 found it by running the callers' own suites; it is mutation 2 now.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
T = 'tests.test_tropo_commit_f015bb19bd47.'

OLD_SHAPE = '''

def _old_shape(studio, paths, message):
    import subprocess as _s
    from lib import scoped_commit as _sc
    _s.run(['git', '-C', studio, 'add', '--', *paths])
    cp = _s.run(['git', '-C', studio, 'commit', '-q', '-m', message])
    return _sc.CommitResult(_sc.COMMITTED if cp.returncode == 0 else _sc.FAILED)
'''

MUTATIONS = [
    ('bare commit in _run_commit', 'lib/scoped_commit.py',
     "    return _git(root, 'commit', '--only', '-m', message,\n"
     "                '--pathspec-from-file=-', '--pathspec-file-nul', stdin=_nul(files))",
     "    _git(root, 'add', '--', *files)\n    return _git(root, 'commit', '-m', message)",
     'TheDefectAndTheCure.test_scoped_commit_leaves_a_neighbours_staged_file', ''),
    ('commit the paths as named, not the planned files (the shipped first version)', 'lib/scoped_commit.py',
     "    files = [path for _, path in expected]\n", "    files = scope\n",
     'WhatItCommits.test_a_named_directory_with_nothing_to_commit_does_not_sink_the_call', ''),
    ('plain add instead of intent-to-add', 'lib/scoped_commit.py',
     "_git(root, 'add', '--intent-to-add', '--pathspec-from-file=-',",
     "_git(root, 'add', '--pathspec-from-file=-',",
     'TheDefectAndTheCure.test_a_marked_new_file_cannot_ride_a_bare_commit', ''),
    ('scope check deleted', 'lib/scoped_commit.py',
     "outside = [p for _, p in changes if not in_scope(p, scope)]", "outside = []",
     'TheDefectAndTheCure.test_the_scope_check_refuses_a_bare_commit', ''),
    ('receipt read from HEAD', 'lib/scoped_commit.py',
     "full = _git(root, 'rev-parse', '--verify', '-q', found.group(1) + '^{commit}')",
     "full = _git(root, 'rev-parse', 'HEAD')",
     'TheDefectAndTheCure.test_the_receipt_is_read_from_our_commit', ''),
    ('typo refusal deleted', 'lib/scoped_commit.py',
     "    if missing:\n        raise _Refusal(", "    if False:\n        raise _Refusal(",
     'WhatItRefuses.test_a_typo_refuses_the_whole_call', ''),
    ('unmark deleted', 'lib/scoped_commit.py',
     "undo = _unmark(root, marked, deadline)", "undo = ''",
     'Contention.test_a_refused_commit_takes_back_its_marks', ''),
    # P1 f01510831290, argus-a202's re-verification item 1: the landed-deletion relaxation.
    ('landed relaxation given to every caller (the state A202 found)', 'lib/scoped_commit.py',
     "for p in missing if p in landed_ok)", "for p in missing)",
     'LandedDeletions.test_a_typo_matching_a_long_deleted_path_refuses_without_the_flag', ''),
    ('landed deletion read from every ref, not HEAD', 'lib/scoped_commit.py',
     "'--no-renames', 'HEAD', '--', path)", "'--no-renames', '--all', '--', path)",
     'LandedDeletions.test_a_deletion_on_another_branch_is_not_a_landed_deletion', ''),
    ('landed NOTE dropped', 'lib/scoped_commit.py',
     "already = [f'already landed (deleted in {sha}): {path}' for path, sha in landed]", "already = []",
     'LandedDeletions.test_a_landed_deletion_named_with_the_flag_is_reported_not_refused', ''),
    ('retirement close back to add + bare commit', 'tropo-lineage.py',
     "done = scoped_commit.commit_paths(root, existing, message)",
     "git('add', '--', *existing); git('commit', '-q', '-m', message); "
     "done = scoped_commit.CommitResult(scoped_commit.COMMITTED, sha=git('rev-parse', 'HEAD').stdout.strip())",
     'TheCallersThatUsedToSweep.test_the_retirement_close_commits_only_its_own_paths', ''),
    ('backstop helper back to stage + bare commit', 'lib/tropo_git_history.py',
     "    if paths is not None and not allow_empty:\n        return _commit_scoped(paths, build_message(), root)",
     "    if False:\n        pass",
     'TheCallersThatUsedToSweep.test_the_backstop_leaves_a_young_staged_file_alone', ''),
    ('night landing back to add + bare commit', 'tropo-fleet-ops-night.py',
     "    done = scoped_commit.commit_paths(\n        studio, paths,",
     "    done = _old_shape(\n        studio, paths,",
     'TheCallersThatUsedToSweep.test_the_night_landing_commits_only_the_ops_log', OLD_SHAPE),
    # f0158609acd0: the branch is checked BEFORE the commit. Deleting the early check is exactly the
    # old behavior (commit first, refuse at push time), so this one is the task's own control.
    ('branch check back to push time only (the old behavior)', 'tropo-commit.py',
     "        if args.push and not args.dry_run:\n", "        if False:\n",
     'TheBranchCheck.test_push_from_another_branch_refuses_before_it_commits_anything', ''),
    ('a detached HEAD counts as main', 'tropo-commit.py',
     "if state in ('branch', 'detached') and branch != 'main':", "if state == 'branch' and branch != 'main':",
     'TheBranchCheck.test_push_from_a_detached_head_refuses_before_it_commits_anything', ''),
    ('the branch banner dropped', 'tropo-commit.py',
     "            print(f'ON {where.upper() if state == \"detached\" else where} (not main): this commit lands there, '\n"
     "                  'not on main.')", "            pass",
     'TheBranchCheck.test_without_push_a_side_branch_commit_still_lands_and_the_first_line_names_the_branch', ''),
    # f015e1ba1832: the warning on a commit that changes a file the box ships. Warn, never refuse.
    ('the Tropo-governed warning never printed', 'tropo-commit.py',
     "        warn_tropo_governed(root, result.changes, dry_run=result.status == sc.PLANNED)\n",
     "        pass\n",
     'TheOwnershipWarning.test_a_commit_to_shipped_paths_warns_on_stderr_naming_each_one', ''),
    ('a shipped file apply never replaces counted as Tropo-governed', 'tropo-commit.py',
     "if path in listed and not is_studio_state(path)]", "if path in listed]",
     'TheOwnershipWarning.test_a_shipped_file_an_upgrade_never_replaces_gets_no_warning', ''),
    ('a path that only starts like a manifest entry counted as governed (prefix match for exact)', 'tropo-commit.py',
     "if path in listed and not is_studio_state(path)]",
     "if any(path.startswith(entry) for entry in listed) and not is_studio_state(path)]",
     'TheOwnershipWarning.test_a_near_name_of_a_shipped_path_is_the_studios_own_and_is_not_warned', ''),
    ('no guard for a Studio without a manifest', 'tropo-commit.py',
     "        if not manifest.is_file():\n            return [], None\n", "",
     'TheOwnershipWarning.test_without_a_manifest_the_commit_is_exactly_as_before', ''),
    ('a manifest error escapes into the commit', 'tropo-commit.py',
     "    except Exception as error:  # noqa: BLE001\n", "    except ImportError as error:  # noqa: BLE001\n",
     'TheOwnershipWarning.test_an_unreadable_manifest_never_breaks_a_commit', ''),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=600)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015bb19bd47-'))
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

    baseline = run(tools, T[:-1], env)
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test, append in MUTATIONS:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new) + append)
        try:
            cp = run(tools, T + test, env)
        finally:
            path.write_text(original)
        by_assertion = cp.returncode != 0 and 'FAILED (failures=' in cp.stderr and 'errors=' not in cp.stderr
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.split(".")[-1]}')
        if why:
            print(f'                {why[:140]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
