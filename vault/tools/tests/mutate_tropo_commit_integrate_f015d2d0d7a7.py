#!/usr/bin/env python3
"""f015d2d0d7a7: the mutation control for `tropo-commit --push` integrating BEFORE it commits.

Every mutation below is one a real hand could make: the old commit-first order put back, one guard
deleted, or the lazy way to fast-forward. Each must turn its named test RED by an ASSERTION (a red by
import error or crash proves nothing and counts as a miss). The unmutated copy must be green first,
so every red is the mutation's own. These were written before the code (T119, 2026-10-14).

    python3 -B vault/tools/tests/mutate_tropo_commit_integrate_f015d2d0d7a7.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the
baseline is green and every mutation is caught by an assertion. The existing harness for this tool,
mutate_tropo_commit_f015bb19bd47.py, is separate and must stay green beside this one.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_tropo_commit_integrate_f015d2d0d7a7'
T = MODULE + '.IntegrateBeforeCommitting.'

DRY_RUN_NOTE = """            print('NOTE: --dry-run did not fetch or integrate; a real --push does, commits nothing when origin '
                  'is ahead and this tree cannot fast-forward to it, and withholds the push when this tree is '
                  'ahead of origin.')"""

MUTATIONS = [
    # The task's own control: the old order, commit first and learn about origin at push time.
    ('integration removed from main(): the old commit-first order', 'tropo-commit.py',
     "            integration = sc.integrate_before_commit(root)\n",
     "            integration = sc.Integration()\n",
     'test_origin_moved_and_integrable_fast_forwards_commits_and_pushes'),
    ('the same, seen from the other side: a dirty file in the way and the commit is made anyway', 'tropo-commit.py',
     "            integration = sc.integrate_before_commit(root)\n",
     "            integration = sc.Integration()\n",
     'test_origin_moved_with_a_dirty_file_in_the_way_commits_nothing_and_names_it'),
    ('git fetch replaced by a call that succeeds and fetches nothing', 'lib/scoped_commit.py',
     "        fetched = _git(root, 'fetch', '-q', remote, timeout=180)\n",
     "        fetched = _git(root, 'rev-parse', 'HEAD', timeout=180)\n",
     'test_origin_moved_and_integrable_fast_forwards_commits_and_pushes'),
    ('a failed fast-forward is not a stop', 'lib/scoped_commit.py',
     "                out.ok = False\n", "                out.ok = True\n",
     'test_origin_moved_with_a_dirty_file_in_the_way_commits_nothing_and_names_it'),
    ('reset --hard instead of --ff-only (the lazy fast-forward): a neighbour\'s staged file is lost', 'lib/scoped_commit.py',
     "merged = _git(root, 'merge', '--ff-only', '--quiet', ref, timeout=120)",
     "merged = _git(root, 'reset', '--hard', ref, timeout=120)",
     'test_origin_moved_and_integrable_fast_forwards_commits_and_pushes'),
    ('the same lazy fast-forward: a local edit is destroyed instead of named', 'lib/scoped_commit.py',
     "merged = _git(root, 'merge', '--ff-only', '--quiet', ref, timeout=120)",
     "merged = _git(root, 'reset', '--hard', ref, timeout=120)",
     'test_origin_moved_with_a_dirty_file_in_the_way_commits_nothing_and_names_it'),
    ('the fast-forward happens in silence', 'lib/scoped_commit.py',
     "            out.notes.append(f'fast-forwarded {out.behind} commit(s) from {ref} before committing')\n",
     "            pass\n",
     'test_origin_moved_and_integrable_fast_forwards_commits_and_pushes'),
    ('the push is not withheld when ahead (publishes the neighbour\'s commit)', 'tropo-commit.py',
     "        if integration is not None and integration.ahead:\n", "        if False:\n",
     'test_a_neighbours_unpushed_commit_is_named_and_never_published_but_my_commit_lands'),
    ('the earlier commits are not named', 'lib/scoped_commit.py',
     "            out.ahead_commits = [f'{line[:9]} {line[41:]}' for line in listed.stdout.splitlines() if line.strip()]\n",
     "            out.ahead_commits = []\n",
     'test_a_neighbours_unpushed_commit_is_named_and_never_published_but_my_commit_lands'),
    ('ahead refuses the COMMIT instead of the push (the first design A218 reversed)', 'tropo-commit.py',
     "            if not integration.ok:\n", "            if not integration.ok or integration.ahead:\n",
     'test_offline_and_ahead_commits_a_second_time_but_names_the_first_because_the_fetch_decides_nothing'),
    ('a diverged tree is treated as merely behind: a fast-forward is tried and refuses', 'lib/scoped_commit.py',
     "        if out.ahead:\n            listed =", "        if out.ahead and not out.behind:\n            listed =",
     'test_diverged_commits_locally_publishes_nothing_and_says_diverged'),
    ('the checks run only when the fetch worked (G1: the fetch decides something)', 'lib/scoped_commit.py',
     "        if _git(root, 'rev-parse', '--verify', '--quiet', f'refs/remotes/{ref}', timeout=30).returncode != 0:\n",
     "        if problem or _git(root, 'rev-parse', '--verify', '--quiet', f'refs/remotes/{ref}', timeout=30).returncode != 0:\n",
     'test_offline_and_ahead_commits_a_second_time_but_names_the_first_because_the_fetch_decides_nothing'),
    ('the failed fetch is not said', 'lib/scoped_commit.py',
     "        out.notes.append(f'could not fetch {remote} ({problem}); compared with the last-known {ref}')\n",
     "        pass\n",
     'test_offline_and_not_ahead_still_commits_locally_and_says_the_fetch_failed'),
    ('integration runs without --push', 'tropo-commit.py',
     "    if args.push and state == 'branch' and branch == 'main':\n",
     "    if state == 'branch' and branch == 'main':\n",
     'test_without_push_nothing_is_fetched_integrated_or_refused'),
    ('the dry run is silent about not integrating', 'tropo-commit.py',
     DRY_RUN_NOTE, "            pass",
     'test_dry_run_with_push_touches_nothing_and_says_it_did_not_integrate'),
    ('the hint names the crew helper script (the cut A218\'s gate refused)', 'lib/scoped_commit.py',
     "    return ('Recovery, only when every unpushed commit is yours: integrate by hand (git pull --rebase), '\n"
     "            'then push. This tool never rebases or merges for you.')",
     "    return ('Recovery, only when every unpushed commit is yours: /bin/bash "
     "agents/talos/.tropo-capsule/workspace/t118/tools/push-rebase.sh .')",
     'test_the_recovery_hint_is_generic_and_names_no_crew_path_even_when_a_script_sits_at_the_old_place'),
    ('a crew path hides in a comment of a shipped file (only the source check can see it)', 'lib/scoped_commit.py',
     "def recovery_hint() -> str:\n", "def recovery_hint() -> str:  # see agents/talos/.tropo-capsule/x\n",
     'test_the_shipped_files_name_no_crew_path_at_all'),
    # The paths the first set did not imagine: exceptions, a non-zero exit, a cap, a tree with no origin.
    ('a hung fetch escapes as an exception', 'lib/scoped_commit.py',
     "    except (OSError, subprocess.SubprocessError) as error:\n        problem = type(error).__name__\n",
     "    except KeyError as error:\n        problem = type(error).__name__\n",
     'test_a_hung_fetch_is_said_and_never_escapes_and_the_ahead_check_still_runs'),
    ('a failed comparison is not noticed', 'lib/scoped_commit.py',
     "        if behind.returncode != 0 or ahead.returncode != 0:\n", "        if False:\n",
     'test_a_failed_comparison_is_said_and_integrates_nothing'),
    ('the list of earlier commits is not capped or counted', 'lib/scoped_commit.py',
     "    more = f' and {integration.ahead - len(shown)} more' if integration.ahead > len(shown) else ''\n",
     "    more = ''\n",
     'test_more_than_five_unpushed_commits_are_capped_counted_and_newest_first'),
    ('the list of earlier commits is oldest first and uncapped', 'lib/scoped_commit.py',
     "'log', '--max-count=5', '--format=%H %s', f'{ref}..HEAD'", "'log', '--reverse', '--format=%H %s', f'{ref}..HEAD'",
     'test_more_than_five_unpushed_commits_are_capped_counted_and_newest_first'),
    ('the push-time refusal loses the recovery hint', 'lib/scoped_commit.py',
     "'Nothing was rebased, merged or forced; integrate, then push. ' + recovery_hint())",
     "'Nothing was rebased, merged or forced; integrate, then push.')",
     'test_the_generic_recovery_hint_is_in_the_push_time_refusal_when_origin_moves_after_the_commit'),
    ('a tree that never saw origin is compared with a ref that does not exist', 'lib/scoped_commit.py',
     "f'refs/remotes/{ref}', timeout=30).returncode != 0:\n            return out\n",
     "f'refs/remotes/{ref}', timeout=30).returncode != 0:\n            pass\n",
     'test_a_tree_that_never_saw_origin_commits_locally_and_does_not_invent_a_comparison'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=600)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015d2d0d7a7-'))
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
