#!/usr/bin/env python3
"""f0158d7f062c: the mutation control for the publisher's typed-ahead flush, its blank line and its heartbeat.

Every mutation is a slip a real hand could make in tropo-publish-release.py. Each must turn its named test RED by an ASSERTION (a crash
proves nothing and counts as a miss); the unmutated copy must be green first. The prompt tests run the changed functions in a child
process on a pseudo-terminal and the heartbeat tests run a fake slow `--verify` tool, so no mutation here can publish anything or touch
this machine's tree.

    python3 -B vault/tools/tests/mutate_publish_prompt_f0158d7f062c.py [workdir]

Works on a throwaway copy of vault/tools; the real tree is never edited. Exit 0 only when the baseline is green and every mutation is
caught.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_publish_prompt_f0158d7f062c'
TOOL = 'tropo-publish-release.py'
P, H = MODULE + '.TypedAheadInput.', MODULE + '.Heartbeat.'

#: (what a hand did, anchor that must appear exactly once, replacement, the test that must go red)
MUTATIONS = [
    ('the flush is taken out: typed-ahead input still reaches input()',
     '        termios.tcflush(fd, termios.TCIFLUSH)\n', '        pass\n',
     P + 'test_a_newline_typed_before_the_question_is_not_the_answer'),
    ('the same, caught where it hurts: the question is answered by the early newline',
     '        termios.tcflush(fd, termios.TCIFLUSH)\n', '        pass\n',
     P + 'test_with_only_an_early_newline_the_question_keeps_waiting'),
    ('the person is never told keystrokes were discarded',
     '    return pending\n', '    return False\n',
     P + 'test_a_newline_typed_before_the_question_is_not_the_answer'),
    ('the notice says something was discarded even when nothing was detected',
     '    return pending\n', '    return True\n',
     P + 'test_nothing_typed_early_still_says_typing_ahead_is_ignored_and_a_plain_y_answers'),
    ('the standing line is never printed: a half-typed y is lost in silence (the reviewer\'s finding 2)',
     '    else:\n        print("  (anything typed before this question is ignored)", flush=True)\n', '',
     P + 'test_a_half_typed_y_is_discarded_and_the_notice_says_it_does_not_count'),
    ('the flush catches too little: a stdin with no fileno crashes the question (the reviewer\'s finding 1)',
     '    except Exception:  # noqa: BLE001 — best effort by contract: a failed flush is an unflushed question, never a crash\n',
     '    except (OSError, ValueError):\n',
     P + 'test_a_stdin_with_no_usable_file_descriptor_still_gets_the_question'),
    ('a blank line is put above the notice as well, so the layout is not the suites line, the notice, one blank line, the question',
     '    flushed = _discard_typed_ahead()\n', '    print(flush=True)\n    flushed = _discard_typed_ahead()\n',
     P + 'test_one_blank_line_stands_directly_before_the_question_with_or_without_a_discard'),
    ('a flush that could not be made is reported as "no complete line" (the second review: the line then claims typing ahead is ignored)',
     '        return None\n    return pending\n', '        return False\n    return pending\n',
     P + 'test_a_flush_the_terminal_refuses_is_reported_not_claimed'),
    ('the proof gate drops stdin=DEVNULL: the 30-minute verify can read the founder\'s terminal',
     '--verify, the release folder\'s proof", timeout=1800, stdin=subprocess.DEVNULL)\n',
     '--verify, the release folder\'s proof", timeout=1800)\n',
     H + 'test_the_proof_gate_still_runs_the_verify_through_subprocess_run'),
    ('the proof gate\'s 30-minute bound is shortened',
     '--verify, the release folder\'s proof", timeout=1800, stdin=subprocess.DEVNULL)\n',
     '--verify, the release folder\'s proof", timeout=18, stdin=subprocess.DEVNULL)\n',
     H + 'test_the_proof_gate_still_runs_the_verify_through_subprocess_run'),
    ('an empty answer GIVEN AFTER the question becomes Yes (the default-No rule broken)',
     '    return answer == "y"\n', '    return answer in ("y", "")\n',
     P + 'test_an_enter_after_the_question_is_still_no'),
    ('the blank line before the question is dropped',
     '    print(flush=True)\n', '    pass\n',
     P + 'test_one_blank_line_stands_directly_before_the_question_with_or_without_a_discard'),
    ('the yes/no question does not prepare (no flush, no blank line)',
     '    _prepare_question()\n    try:\n        answer = input(f"{prompt} [y/N]: ").strip().lower()\n',
     '    try:\n        answer = input(f"{prompt} [y/N]: ").strip().lower()\n',
     P + 'test_a_newline_typed_before_the_question_is_not_the_answer'),
    ('the suite-reason question does not prepare',
     '    _prepare_question()\n    try:\n        answer = input(f"{prompt} ").strip()\n',
     '    try:\n        answer = input(f"{prompt} ").strip()\n',
     P + 'test_the_suite_reason_question_discards_typed_ahead_input_too'),
    ('the proof gate goes back to a silent subprocess.run',
     '        result = _run_with_heartbeat(\n'
     '            [sys.executable, str(RELEASE_FOLDER_TOOL), "--verify", str(folder)],\n'
     '            label="tropo-release-folder.py --verify, the release folder\'s proof", timeout=1800, stdin=subprocess.DEVNULL)\n',
     '        result = subprocess.run(\n'
     '            [sys.executable, str(RELEASE_FOLDER_TOOL), "--verify", str(folder)],\n'
     '            capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)\n',
     H + 'test_the_proof_gate_prints_a_line_every_interval_while_the_verify_runs'),
    ('the interval is ignored: the next line waits for the whole timeout, so none appears while it runs',
     '        while not stop.wait(interval):\n', '        while not stop.wait(timeout):\n',
     H + 'test_the_proof_gate_prints_a_line_every_interval_while_the_verify_runs'),
    ('the first line (what is running) is not printed',
     '    _say(f"  … {label}: started; this can take a long time, and a line follows every {_elapsed_text(interval)}.")\n',
     '    pass\n',
     H + 'test_the_proof_gate_prints_a_line_every_interval_while_the_verify_runs'),
    ('the timeout is not passed on: a hung check never times out',
     '        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **run_kwargs)\n',
     '        return subprocess.run(cmd, capture_output=True, text=True, timeout=None, **run_kwargs)\n',
     H + 'test_a_timeout_kills_the_child_and_raises'),
    ('a stdout that has gone away kills the check',
     '    try:\n        print(text, flush=True)\n    except (OSError, ValueError):\n        pass\n',
     '    print(text, flush=True)\n',
     H + 'test_a_closed_stdout_cannot_kill_the_check'),
    ('stderr is no longer captured: the helper changes what the caller gets',
     '        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **run_kwargs)\n',
     '        return subprocess.run(cmd, stdout=subprocess.PIPE, text=True, timeout=timeout, **run_kwargs)\n',
     H + 'test_the_helper_returns_what_subprocess_run_returns'),
    ('the child is run around subprocess.run (the slip that turned test_publish_reads_folder red)',
     '        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **run_kwargs)\n',
     '        return (lambda p: subprocess.CompletedProcess(cmd, p.returncode, *p.communicate()))('
     'subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **run_kwargs))\n',
     H + 'test_the_proof_gate_still_runs_the_verify_through_subprocess_run'),
    ('the heartbeat is never stopped: it keeps printing after the check has ended',
     '        stop.set()\n        heart.join(timeout=5)\n', '        heart.join(timeout=0.1)\n',
     H + 'test_the_heartbeat_stops_when_the_check_ends'),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-f0158d7f062c-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    (base / '.tropo').mkdir()
    (base / 'STUDIO.md').write_text('# mutation fixture\n')
    if (STUDIO / '.tropo' / 'scripts').is_dir():
        shutil.copytree(STUDIO / '.tropo' / 'scripts', base / '.tropo' / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    baseline = run(tools, MODULE, env)
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, old, new, test in MUTATIONS:
        path = tools / TOOL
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
        final = next((line for line in reversed(cp.stderr.splitlines()) if line.startswith('FAILED (') or line == 'OK'), '')
        by_assertion = cp.returncode != 0 and final.startswith('FAILED (failures=') and 'errors=' not in final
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
