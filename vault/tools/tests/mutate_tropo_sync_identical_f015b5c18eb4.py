#!/usr/bin/env python3
"""f015b5c18eb4: the mutation control for tropo-sync fast-forwarding over files that already equal origin.

Every mutation below is one a real hand could make: the retry deleted (A208's own control), a guard
removed, or the lazy way to stage and unstage. Each must turn its named test RED by an ASSERTION (a red
by import error or crash proves nothing and counts as a miss). The unmutated copy must be green first,
so every red is the mutation's own. Written before the code (T119, 2026-10-14).

    python3 -B vault/tools/tests/mutate_tropo_sync_identical_f015b5c18eb4.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is
green and every mutation is caught by an assertion.

NOT covered, and said so: a symlink or a directory counted as equal (the guard is one `islink`/`isfile`
test with no case of its own), and a `git add` that itself fails (the merge that follows refuses anyway, so
no observable behavior differs).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_tropo_sync_identical_f015b5c18eb4'
T = MODULE + '.IdenticalFilesDoNotBlockTheFastForward.'

MUTATIONS = [
    # A208's own control: with the retry removed, case 1 reports NOT fast-forwarded.
    ('the retry removed', 'tropo-sync.py',
     "        retried = _fast_forward_over_equal(root, equal)\n",
     "        retried = subprocess.CompletedProcess([], 1, '', 'retry removed')\n",
     'test_identical_uncommitted_file_fast_forwards_names_it_and_leaves_nothing_staged'),
    ('the success is not marked ready: the exit code stays 1', 'tropo-sync.py',
     "            st.overlapping_paths = []\n            st.work_ready = WORK_READY\n",
     "            st.overlapping_paths = []\n",
     'test_identical_uncommitted_file_fast_forwards_names_it_and_leaves_nothing_staged'),
    ('the success line loses the names', 'tropo-sync.py',
     "                   % (st.behind, len(equal), \", \".join(equal)))\n",
     "                   % (st.behind, len(equal), ''))\n",
     'test_identical_uncommitted_file_fast_forwards_names_it_and_leaves_nothing_staged'),
    ('the retry runs even when a path differs (the comparison decides nothing): one byte', 'tropo-sync.py',
     "    if st.overlapping_paths and not differ:\n", "    if st.overlapping_paths:\n",
     'test_one_byte_different_does_not_fast_forward_and_names_the_path_as_differing'),
    ('the same, in a mix: the equal file is staged although another path differs', 'tropo-sync.py',
     "    if st.overlapping_paths and not differ:\n", "    if st.overlapping_paths:\n",
     'test_a_mix_of_equal_and_different_files_stages_nothing_at_all'),
    ('the differing path is not named', 'tropo-sync.py',
     "        st.say(\"ff-pull: these paths differ from origin: %s\" % \", \".join(differ))\n",
     "        pass\n",
     'test_one_byte_different_does_not_fast_forward_and_names_the_path_as_differing'),
    ('no unstage after a refused retry', 'tropo-sync.py',
     "    if merged.returncode != 0 and ours:\n", "    if False:\n",
     'test_a_file_changed_after_the_check_is_kept_unstaged_and_the_tree_is_left_behind'),
    ('git add -A instead of the named paths', 'tropo-sync.py',
     "    staged = _git(root, \"--literal-pathspecs\", \"add\", \"--\", *paths)\n",
     "    staged = _git(root, \"add\", \"-A\")\n",
     'test_unrelated_state_is_never_staged_unstaged_or_touched'),
    ('an unscoped reset takes back everything staged', 'tropo-sync.py',
     "        _git(root, \"--literal-pathspecs\", \"reset\", \"-q\", \"--\", *ours)\n",
     "        _git(root, \"reset\", \"-q\")\n",
     'test_a_neighbours_staged_file_stays_staged_when_our_retry_is_refused'),
    ('a neighbour\'s staged path counted as ours', 'tropo-sync.py',
     "    ours = [rel for rel in paths if rel not in before]\n", "    ours = list(paths)\n",
     'test_a_neighbours_staged_file_stays_staged_when_our_retry_is_refused'),
    ('raw bytes instead of git\'s own comparison (no clean filters)', 'tropo-sync.py',
     "hashed = _git(root, \"hash-object\", \"--path=\" + rel, \"--\", str(target))",
     "hashed = _git(root, \"hash-object\", \"--no-filters\", \"--\", str(target))",
     'test_a_crlf_working_copy_equals_its_lf_blob_because_git_does_the_comparing'),
    ('the mode is not part of "equal"', 'tropo-sync.py',
     "        if hashed.returncode == 0 and hashed.stdout.strip() == oid and mode == held_mode:\n",
     "        if hashed.returncode == 0 and hashed.stdout.strip() == oid:\n",
     'test_a_file_that_differs_only_in_its_mode_is_left_to_todays_message'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=600)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015b5c18eb4-'))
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
