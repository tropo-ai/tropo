#!/usr/bin/env python3
"""f015357f9b6c (R2): the mutation control for `born` and `retire` committing the crew brief with the lineage line.

Every mutation is a slip a real hand could make. Each must turn its named test RED by an ASSERTION (a crash proves
nothing and counts as a miss); the unmutated copy must be green first. A mutation that SURVIVES is read as a vacuous
test, not an unimportant mutation.

    python3 -B vault/tools/tests/mutate_crew_brief_rides_with_lineage_f015357f9b6c.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is green and every
mutation is caught. A mutation whose anchor is not found exactly once is reported BROKEN and counts as a miss, so a
re-wrap of the code under test can never read as a pass.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
MODULE = 'tests.test_crew_brief_rides_with_lineage_f015357f9b6c'
BIRTH = MODULE + '.BirthCommitsTheBrief.'
CLOSE = MODULE + '.CloseCommitsTheBrief.'
TOOL = 'tropo-lineage.py'

MUTATIONS = [
    ('the birth renders the brief but leaves it out of its commit', TOOL,
     '             *(["00-crew-brief.md"] if brief["status"] == "rendered" else [])],\n', '             ],\n',
     BIRTH + 'test_the_birth_commit_holds_the_brief_rendered_after_the_lineage_line'),
    ('the birth commits a brief the renderer failed on', TOOL,
     'if brief["status"] == "rendered" else [])],', 'if brief["status"] != "absent" else [])],',
     BIRTH + 'test_a_renderer_that_fails_costs_the_birth_nothing_and_commits_no_brief'),
    ('a renderer that fails refuses the birth', TOOL,
     "            notes.append(f\"crew brief not rendered: {brief['detail']}\")\n", "            raise SystemExit(2)\n",
     BIRTH + 'test_a_renderer_that_fails_costs_the_birth_nothing_and_commits_no_brief'),
    ('a failed render is not said out loud', TOOL,
     "            notes.append(f\"crew brief not rendered: {brief['detail']}\")\n", "            pass\n",
     BIRTH + 'test_a_renderer_that_fails_costs_the_birth_nothing_and_commits_no_brief'),
    ('the birth renders before it knows it will commit (a --no-commit birth rewrites the brief)', TOOL,
     '    step = None\n    if (not getattr(args, "no_commit", False) and args.by != "studio-genesis"\n',
     '    rerender_crew_brief(root, timeout=30)\n    step = None\n    if (not getattr(args, "no_commit", False) and args.by != "studio-genesis"\n',
     BIRTH + 'test_no_commit_does_not_run_the_renderer_or_touch_the_brief'),
    ('the same slip, caught on a side branch', TOOL,
     '    step = None\n    if (not getattr(args, "no_commit", False) and args.by != "studio-genesis"\n',
     '    rerender_crew_brief(root, timeout=30)\n    step = None\n    if (not getattr(args, "no_commit", False) and args.by != "studio-genesis"\n',
     BIRTH + 'test_a_side_branch_birth_does_not_run_the_renderer'),
    ('the close no longer owns the brief it rendered', TOOL,
     'if (decided["crew_brief"].get("state") == "confirmed" and brief_rel in', 'if (False and brief_rel in',
     CLOSE + 'test_the_close_commit_holds_the_brief_rendered_after_the_retirement_row'),
    ('the close owns the brief whenever a file is there, whatever the journal says', TOOL,
     'if (decided["crew_brief"].get("state") == "confirmed" and brief_rel in (decided["crew_brief"].get("paths") or ())\n',
     'if (True\n', CLOSE + 'test_a_close_whose_render_failed_commits_no_brief_and_still_closes'),
    ('the close reads this run\'s memory of the render, not the journal', TOOL,
     'decided["crew_brief"].get("state") == "confirmed"', '(performed.get("crew_brief") or {}).get("status") == "rendered"',
     CLOSE + 'test_a_close_finished_in_two_runs_still_commits_the_brief'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-r2-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    (base / '.tropo').mkdir()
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
