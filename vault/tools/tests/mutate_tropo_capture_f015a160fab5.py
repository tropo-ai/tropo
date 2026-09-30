#!/usr/bin/env python3
"""f015a160fab5 — the mutation control for tropo-capture, shipped with the tool.

Each mutation below is a regression a real hand could make, and each one removes a
mechanism the tool exists for. Each must turn exactly its named test RED by an ASSERTION
(a red by import error, crash or timeout proves nothing and counts as a miss). The
unmutated copy must be green first, so every red is the mutation's own.

    python3 -B vault/tools/tests/mutate_tropo_capture_f015a160fab5.py [workdir]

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
TOOL = 'tropo-capture.py'
TEST = 'test_tropo_capture_f015a160fab5'
T = f'tests.{TEST}.'

MUTATIONS = [
    ('exit code forced to 0',
     "        return 128 + (-returncode)\n    return returncode\n",
     "        return 128 + (-returncode)\n    return 0\n",
     'ExitCodes.test_the_commands_own_code_passes_through'),
    ('signal not mapped to 128+N',
     "        return 128 + (-returncode)\n",
     "        return returncode\n",
     'ExitCodes.test_a_killed_command_reports_its_signal'),
    ('timeout not passed to wait',
     "returncode = proc.wait(timeout=args.timeout)",
     "returncode = proc.wait()",
     'ExitCodes.test_a_timeout_stops_the_group_and_exits_124'),
    ('omitted-lines marker deleted (silent truncation)',
     "    out.append(OMITTED_MARKER.format(n=total - head - tail))\n",
     "",
     'NothingIsCutSilently.test_left_out_lines_are_announced_and_kept_in_the_file'),
    ('grep runs on the shown lines, not the saved file',
     "report += grep_lines(lines, pattern, args.grep_max)",
     "report += grep_lines(render_lines(lines, args.head, args.tail), pattern, args.grep_max)",
     'FilterAfterCapture.test_grep_finds_a_line_the_summary_did_not_show'),
    ('grep overflow line deleted',
     "        out.append(f'--- {len(hits) - len(shown)} more match(es) not shown; grep the file above ---')\n",
     "        pass\n",
     'FilterAfterCapture.test_grep_announces_matches_beyond_its_limit'),
    ('--sh runs under $SHELL instead of bash',
     "argv_to_run = [bash or 'bash', '-c', args.sh]",
     "argv_to_run = [os.environ.get('SHELL') or 'sh', '-c', args.sh]",
     'BashSemantics.test_sh_splits_words_like_bash'),
    ('stdin inherited from the caller',
     "stdin=subprocess.DEVNULL, env=env",
     "env=env",
     'Hygiene.test_the_command_gets_no_stdin'),
    ('PYTHONUNBUFFERED dropped from the child',
     "env = dict(os.environ, PYTHONUNBUFFERED='1')",
     "env = dict(os.environ)",
     'Hygiene.test_a_stopped_python_child_loses_nothing_buffered'),
    ('no signal handler: a stopped wrapper orphans its command (Argus A196, K1)',
     "    previous = {sig: signal.signal(sig, _on_signal) for sig in INTERRUPT_SIGNALS\n"
     "                if signal.getsignal(sig) is not signal.SIG_IGN}\n",
     "    previous = {}\n",
     'Interruption.test_sigterm_to_tropo_capture_stops_the_command_it_started'),
    ('handler installed over an inherited SIG_IGN: nohup no longer protects a run (Argus A198, N1)',
     "\n                if signal.getsignal(sig) is not signal.SIG_IGN}\n",
     "}\n",
     'Interruption.test_a_capture_under_nohup_survives_a_hangup',
     # The pair's other half must stay green under this mutation: the cure narrowed where the
     # handler goes, it did not remove it, so a live hangup still stops the command.
     'Interruption.test_a_hangup_to_tropo_capture_stops_the_command_it_started'),
    ('usage errors exit 2 again, indistinguishable from a command returning 2',
     "USAGE_EXIT = 64 ",
     "USAGE_EXIT = 2 ",
     'Usage.test_a_usage_error_exits_64_not_2'),
]


def run(tools, test):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=300)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f015a160fab5-'))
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
    for name, old, new, test, *stays_green in MUTATIONS:
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        pair = None
        try:
            cp = run(tools, T + test)
            if stays_green:
                pair = run(tools, T + stays_green[0])
        except subprocess.TimeoutExpired:
            cp = None
        finally:
            path.write_text(original)
        if stays_green and (pair is None or pair.returncode != 0):
            # The mutation reached further than the one mechanism it names: a control that
            # turns its sibling red too cannot tell the two defects apart.
            print(f'PAIR RED          {name}  ->  {stays_green[0].split(".")[-1]} should stay green')
            missed += 1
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
