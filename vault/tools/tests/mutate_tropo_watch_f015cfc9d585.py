#!/usr/bin/env python3
"""f015cfc9d585 — the mutation control for tropo-watch, shipped with the tool.

Each mutation is a regression a real hand could make: the filter loosened back to the
movement it replaced, one axis or exception dropped, the watch taught to merge. Each must
turn exactly its named test RED by an ASSERTION (a red by crash or timeout counts as a
miss). The unmutated copy must be green first, so every red is the mutation's own.

    python3 -B vault/tools/tests/mutate_tropo_watch_f015cfc9d585.py [workdir]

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
TOOL = 'tropo-watch.py'
TEST = 'test_tropo_watch_f015cfc9d585'
T = f'tests.{TEST}.'

MUTATIONS = [
    ('own-party branch deleted (own broadcasts wake me)',
     "    if source == party:\n",
     "    if False:\n",
     'WhoWakesMe.test_my_own_birth_broadcast_does_not_wake_me'),
    ('wake on any subject (movement, not people)',
     "    if subject == party or (root and subject == root):\n        return True\n",
     "    if True:\n        return True\n",
     'WhoWakesMe.test_a_peer_commit_with_nothing_for_me_does_not_wake_me'),
    ('agent-root axis dropped',
     "    if subject == party or (root and subject == root):\n",
     "    if subject == party:\n",
     'WhoWakesMe.test_a_message_to_my_agent_root_wakes_me'),
    ('every own-party event excluded (predecessors silenced)',
     "        return bool(kind.startswith('tropo.message.') and subject in (party, root)\n"
     "                    and mine and sender and sender != mine)\n",
     "        return False\n",
     'WhoWakesMe.test_a_predecessor_message_wakes_me'),
    ('expiry reports a wake',
     "re-arm if the collaboration is still live')\n            return NOTHING\n",
     "re-arm if the collaboration is still live')\n            return WOKE\n",
     'Bounds.test_the_watch_expires_with_exit_3'),
    ('the watch merges origin/main after fetching',
     "    current = tip(studio, args.remote, args.branch)\n    if not current:\n",
     "    git(studio, 'merge', '--ff-only', '-q', f'{args.remote}/{args.branch}')\n"
     "    current = tip(studio, args.remote, args.branch)\n    if not current:\n",
     'ItNeverTouchesTheTree.test_a_wake_leaves_head_index_and_tree_untouched'),
    ('--flash ignored',
     "    return bool(broadcasts or (flash and str(data.get('severity') or '').lower() == 'flash'))\n",
     "    return bool(broadcasts or (False and str(data.get('severity') or '').lower() == 'flash'))\n",
     'WhoWakesMe.test_flash_wakes_only_when_asked'),
    ('no id comparison on a non-fast-forward',
     "        raw = [l for l in raw if _id(l) not in seen]\n",
     "        raw = raw\n",
     'ItNeverTouchesTheTree.test_rewritten_history_is_compared_by_event_id'),
    # Hardening after Argus A196's gate of fe3da8af5 (talos-t94).
    ('--broadcasts ignored',
     "    return bool(broadcasts or (flash and str(data.get('severity') or '').lower() == 'flash'))\n",
     "    return bool(False or (flash and str(data.get('severity') or '').lower() == 'flash'))\n",
     'Broadcasts.test_a_severity_free_broadcast_wakes_only_with_broadcasts'),
    ('a failed git read is read as its empty output',
     "    if cp.returncode != 0:\n        raise GitError(f'{what} exited",
     "    if False:\n        raise GitError(f'{what} exited",
     'GitFailures.test_a_failed_diff_is_an_error_not_nothing'),
    ('a git timeout escapes as a traceback',
     "    except subprocess.TimeoutExpired:\n        raise GitError(",
     "    except ZeroDivisionError:\n        raise GitError(",
     'GitFailures.test_a_git_call_past_its_timeout_exits_2_not_1'),
]


def run(tools, test):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=300)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015cfc9d585-'))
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
    path = tools / TOOL
    original = path.read_text()
    for name, old, new, test in MUTATIONS:
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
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
