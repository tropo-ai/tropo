#!/usr/bin/env python3
"""f0158ebfa5d0 — the mutation control for tropo-scratch, shipped with the tool.

Each mutation removes one thing the census exists to get right: a place it must find, a
state it must tell apart, an attribution it must not make. Each must turn exactly its named
test RED by an ASSERTION (a red by crash or timeout counts as a miss). The unmutated copy
must be green first, so every red is the mutation's own.

    python3 -B vault/tools/tests/mutate_tropo_scratch_f0158ebfa5d0.py [workdir]

Works on a throwaway copy (the tool, lib/ and this test); the real tree is never edited.
Exit 0 only when the baseline is green and every mutation is caught by an assertion.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
TOOL = 'tropo-scratch.py'
LIB = 'lib/scratch_places.py'   # "which places are this agent's" moved here for retire to share (step 2)
TEST = 'test_tropo_scratch_f0158ebfa5d0'
T = f'tests.{TEST}.'

MUTATIONS = [
    ('worktree pass skipped', LIB,
     "    for repo in [studio] + clones:\n",
     "    for repo in []:\n",
     'WhatItLists.test_it_lists_clones_worktrees_hidden_folders_and_gone_registrations'),
    ('hidden-folder pass skipped (T83\'s .talos-t83 goes unseen)', LIB,
     "        if name.startswith('.' + slug + '-') and (parent / name).is_dir():\n",
     "        if False:\n",
     'WhatItLists.test_it_lists_clones_worktrees_hidden_folders_and_gone_registrations'),
    ('tool-log paths counted as real changes', TOOL,
     "            real = [c for c in changed if not c.startswith(TOOL_LOG)]\n",
     "            real = changed\n",
     'WhatItSaysAboutEach.test_tool_log_changes_alone_read_clean'),
    ('generation tag matched anywhere in the path', LIB,
     "os.path.basename(os.path.normpath(str(path)))",
     "os.path.normpath(str(path))",
     'WhatItLists.test_a_hex_session_id_is_not_a_generation_tag'),
    ('every .crew folder listed', LIB,
     "(name == slug or name.startswith(slug + '-'))",
     "True",
     'WhatItLists.test_another_agents_scratch_is_not_listed'),
    ('every HEAD reported on origin', TOOL,
     "        row['on_origin'] = bool(remotes.stdout.strip()) if remotes.returncode == 0 else None\n",
     "        row['on_origin'] = True\n",
     'WhatItSaysAboutEach.test_on_origin_tells_pushed_from_local'),
    ('C1: a version read as a generation (lookahead dropped)', LIB,
     "(?!\\.\\d)", "",
     'WhatItLists.test_a_version_is_not_a_generation_but_a_real_tag_is'),
    ('C2: other lineages ignored (a shared letter hands over a place)', LIB,
     "tag in own and tag not in others", "tag in own",
     'WhatItLists.test_a_shared_letter_does_not_hand_one_agents_place_to_another'),
    ('C3: the name matched against the whole path', LIB,
     "f'{_near(path, parent, studio_name)}", "f'{path}",
     'WhatItLists.test_the_parent_folder_name_claims_nothing'),
    ('C4: the own clone\'s worktrees filtered like the primary\'s', LIB,
     "if not own_clone and not names_agent(", "if not names_agent(",
     'WhatItLists.test_every_worktree_of_the_agents_own_clone_counts'),
    ('C5: a failed git read dropped (unreadable reads as quiet)', TOOL,
     "            row['error'] = f'git cannot read it: {reason}'\n", "            pass\n",
     'Unreadable.test_a_clone_git_cannot_read_is_unreadable_and_exits_3'),
]


def run(tools, test):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=300)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f0158ebfa5d0-'))
    tools = work / 'studio' / 'vault' / 'tools'
    if tools.exists():
        shutil.rmtree(tools)
    (tools / 'tests').mkdir(parents=True)
    shutil.copy(SRC / TOOL, tools / TOOL)
    shutil.copytree(SRC / 'lib', tools / 'lib', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy(SRC / 'tests' / f'{TEST}.py', tools / 'tests' / f'{TEST}.py')

    baseline = run(tools, T[:-1])
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test in MUTATIONS:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times in {rel}, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, T + test)
        except subprocess.TimeoutExpired:
            cp = None
        finally:
            path.write_text(original)
        # Read unittest's own summary line, never the whole stderr: an assertion message can
        # quote source that contains 'errors=' (it did: errors='replace'), and a whole-text
        # match then reads a clean assertion red as an error.
        summary = [] if cp is None else [l for l in cp.stderr.splitlines() if l.startswith('FAILED (')]
        by_assertion = (cp is not None and cp.returncode != 0 and bool(summary)
                        and 'failures=' in summary[-1] and 'errors=' not in summary[-1])
        if not by_assertion:
            missed += 1
        verdict = ('RED (caught)' if by_assertion else
                   'TIMED OUT' if cp is None else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)'))
        why = '' if cp is None else next((l for l in cp.stderr.splitlines() if l.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test.split(".")[-1]}')
        if why:
            print(f'                {why[:140]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
