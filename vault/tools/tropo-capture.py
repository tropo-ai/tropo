#!/usr/bin/env python3
"""
---
uid: f015a160fab5
name: tropo-capture
type: tool
status: active
owner: talos
domain: "Run a command, keep ALL of its output in a file, report its real exit code, and never cut output without saying so."
trigger_description: "Reach for this whenever a command's output or exit code matters: a test suite, a sweep, a census, a build, anything slow or long. Piping into tail or head hides the exit code and throws away what you did not show; zsh does not split words the way scripts expect. This keeps every line in a file, reports how the command really ended, and marks exactly what it left out."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-capture.py [--label NAME] [--out PATH] [--head N] [--tail N] [--grep PATTERN] [--timeout SECONDS] ( -- COMMAND [ARG...] | --sh 'SHELL STRING' )"
script_path: vault/tools/tropo-capture.py
input:
  type: object
  properties:
    command: {type: array, items: {type: string}, description: "the command and its arguments, after --"}
    sh: {type: string, description: "a shell string, run under bash -c whatever the caller's own shell is"}
    label: {type: string}
    out: {type: string, description: "keep the output file here; default is <TMPDIR>/tropo-capture/"}
    head: {type: integer, default: 20}
    tail: {type: integer, default: 40}
    grep: {type: string, description: "a Python regular expression run against the saved file after the command ends"}
    timeout: {type: number, description: "seconds; the command's whole process group is stopped when it runs out"}
output:
  type: object
  properties:
    status: {type: string, enum: [exited, killed, timed-out, interrupted, not-started]}
    exit_code: {type: integer, description: "the command's own code; 128+N when killed by signal N; 124 when timed out; 128+N with status interrupted when tropo-capture itself was stopped by signal N (the command's group is stopped with it); 126 or 127 when it could not start; 64 when tropo-capture itself was called wrongly"}
    output_file: {type: string}
governance_category: read
spawnable_by:
  - all-executives
  - all-companions
created: 2026-09-26
created_by: talos-t93
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
belt: true
belt_invocation: "python3 vault/tools/tropo-capture.py [--label NAME] -- COMMAND [ARG...]"
belt_example: "python3 vault/tools/tropo-capture.py --label sweep -- python3 -m pytest -q vault/tools/tests"
---
"""
"""tropo-capture: run a command, keep every line it prints, and say how it really ended.

WHY THIS EXISTS. One family of shell mistakes kept recurring across a lineage that had
written it down: `cmd | tail -25` reports tail's exit code, not the command's; zsh does
not split `$list` into words; a 100-minute census piped through `tail` threw away its own
summary before anyone read it. Twenty-five memory lines in sixteen generations said so,
and the habit did not change (task f01565d79769). This makes the careful way the easy way.

WHAT IT DOES. It runs the command with stdin closed and stderr merged into stdout,
writing straight to a file. When the command ends it prints one fixed report: the command
as run, how it ended, how long it took, how much it printed and where the file is, then
the first and last lines. Anything left out is announced by a marker line, never silently.
It exits with the command's own code, so `tropo-capture ... && next` is honest.
If tropo-capture itself is stopped (TERM, Ctrl-C or HUP), it stops the command's whole
process group too, reports "interrupted" and exits 128+N; nothing is left running unseen.

The default file is scratch: the Studio's disk sweep may remove the tropo-capture temp
folder once it has sat idle. When the output is a receipt someone else will read, pass
--out PATH to keep it somewhere durable.

Example:
  python3 vault/tools/tropo-capture.py --label sweep -- python3 -m pytest -q vault/tools/tests
  python3 vault/tools/tropo-capture.py --sh 'for f in $(ls *.md); do wc -l "$f"; done'
  python3 vault/tools/tropo-capture.py --grep 'FAILED|Error' --label build -- make all
"""
import argparse
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

TIMEOUT_EXIT = 124          # GNU timeout's convention
NOT_EXECUTABLE_EXIT = 126   # shell convention: found but could not run
NOT_FOUND_EXIT = 127        # shell convention: command not found
USAGE_EXIT = 64             # EX_USAGE: tropo-capture itself was called wrongly. Not 2, which is the
                            # code commands most often return (argparse, grep); a caller reading only
                            # the code could not tell a misused wrapper from a command failing with 2.
STOP_GRACE_SECONDS = 5.0
OMITTED_MARKER = '--- {n} line(s) not shown; the full output is in the file above ---'
#: Stopping tropo-capture must stop the command it started. The command runs in its own
#: session (so its group can be stopped whole), which also means these signals never reach
#: it on their own: without the handler, a killed wrapper leaves a suite running unseen.
INTERRUPT_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


class _Interrupted(Exception):
    """tropo-capture itself was told to stop; the command it started stops with it."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _on_signal(signum, frame):
    raise _Interrupted(signum)


class _Parser(argparse.ArgumentParser):
    """argparse, except that a usage error exits USAGE_EXIT rather than 2."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f'tropo-capture: {message}', file=sys.stderr)
        sys.exit(USAGE_EXIT)


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog='tropo-capture',
        description=('Run a command, keep ALL of its output in a file, report its real exit code, '
                     'and never cut output without saying so.'),
        epilog=("example: python3 vault/tools/tropo-capture.py --label sweep -- python3 -m pytest -q "
                "vault/tools/tests   |   the exit code is the command's own; 124 means it timed out, "
                "128+N that it (or tropo-capture, reported as interrupted) was stopped by signal N, "
                "127 that it could not be found, 64 that tropo-capture was called wrongly"),
    )
    p.add_argument('--label', help='a short name for the run; used in the output file name')
    p.add_argument('--out', help=('keep the output here instead of <TMPDIR>/tropo-capture/, which is scratch '
                                  'the disk sweep may remove; use it for anything that is a receipt'))
    p.add_argument('--head', type=int, default=20, help='how many first lines to show (default 20)')
    p.add_argument('--tail', type=int, default=40, help='how many last lines to show (default 40)')
    p.add_argument('--grep', metavar='PATTERN',
                   help='after the run, print the saved lines matching this Python regular expression')
    p.add_argument('--grep-max', type=int, default=200,
                   help='show at most this many matches, and say how many more there were (default 200)')
    p.add_argument('--timeout', type=float, metavar='SECONDS',
                   help="stop the command's whole process group after this many seconds")
    p.add_argument('--sh', metavar='STRING',
                   help="run this string under bash -c, whatever shell you are sitting in")
    p.add_argument('command', nargs=argparse.REMAINDER, help='-- then the command and its arguments')
    return p


def exit_code_for(returncode: int, timed_out: bool) -> int:
    """The code tropo-capture exits with: the command's own, in the shell's conventions."""
    if timed_out:
        return TIMEOUT_EXIT
    if returncode < 0:
        return 128 + (-returncode)
    return returncode


def describe_ending(returncode: int, timed_out: bool, timeout: Optional[float]) -> tuple:
    """(status, one sentence) for the report's exit line."""
    if timed_out:
        return 'timed-out', f"timed out after {timeout:g} s; the command's process group was stopped"
    if returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = 'unknown signal'
        return 'killed', f'killed by signal {-returncode} ({name})'
    return 'exited', "the command's own exit code"


def safe_label(text: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '-', text).strip('-.')
    return cleaned[:40] or 'run'


def default_out(label: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    return Path(tempfile.gettempdir()) / 'tropo-capture' / f'{stamp}-{label}-{os.getpid()}.log'


def split_lines(data: bytes) -> list[str]:
    text = data.decode('utf-8', errors='replace')
    if not text:
        return []
    lines = text.split('\n')
    if lines[-1] == '':
        lines.pop()
    return lines


def render_lines(lines: list[str], head: int, tail: int) -> list[str]:
    """The lines to show, with a marker wherever lines were left out. Never cuts silently."""
    head, tail = max(head, 0), max(tail, 0)
    total = len(lines)
    if total == 0:
        return ['--- no output ---']
    if total <= head + tail:
        return [f'--- all {total} line(s) shown ---'] + lines
    out = [f'--- first {head} line(s) ---'] + lines[:head]
    out.append(OMITTED_MARKER.format(n=total - head - tail))
    out += [f'--- last {tail} line(s) ---'] + (lines[total - tail:] if tail else [])
    return out


def grep_lines(lines: list[str], pattern: re.Pattern, limit: int) -> list[str]:
    hits = [(i, line) for i, line in enumerate(lines, 1) if pattern.search(line)]
    out = [f'--- grep {pattern.pattern!r}: {len(hits)} matching line(s) in the saved file ---']
    shown = hits[:max(limit, 0)]
    out += [f'{i}: {line}' for i, line in shown]
    if len(hits) > len(shown):
        out.append(f'--- {len(hits) - len(shown)} more match(es) not shown; grep the file above ---')
    return out


def stop_group(proc: subprocess.Popen) -> None:
    """Stop the command and everything it started: TERM, a grace period, then KILL."""
    for sig, wait in ((signal.SIGTERM, STOP_GRACE_SECONDS), (signal.SIGKILL, None)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = list(args.command)
    if command and command[0] == '--':
        command = command[1:]
    if args.sh is not None and command:
        parser.print_usage(sys.stderr)
        print('tropo-capture: give either --sh STRING or -- COMMAND, not both', file=sys.stderr)
        return USAGE_EXIT
    if args.sh is None and not command:
        parser.print_usage(sys.stderr)
        print('tropo-capture: nothing to run; put the command after --, or use --sh', file=sys.stderr)
        return USAGE_EXIT
    pattern = None
    if args.grep is not None:
        try:
            pattern = re.compile(args.grep)
        except re.error as exc:
            print(f'tropo-capture: --grep is not a valid regular expression: {exc}', file=sys.stderr)
            return USAGE_EXIT

    if args.sh is not None:
        bash = shutil.which('bash')
        argv_to_run = [bash or 'bash', '-c', args.sh]
        shown_command = 'bash -c ' + shlex.quote(args.sh)
        label = safe_label(args.label or 'sh')
    else:
        argv_to_run = command
        shown_command = shlex.join(command)
        label = safe_label(args.label or os.path.basename(command[0]))

    out_path = Path(args.out).expanduser() if args.out else default_out(label)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONUNBUFFERED='1')   # a stopped Python child loses nothing buffered

    started = time.monotonic()
    timed_out = False
    not_started = None
    interrupted = None
    returncode = 0
    # A signal the caller ignored stays ignored (Argus A198's gate, N1): a capture started under
    # nohup must survive a hangup, which is the one thing nohup is for, and this tool is meant
    # for exactly those long runs. Only a signal left live gets the handler that stops the
    # command along with tropo-capture.
    previous = {sig: signal.signal(sig, _on_signal) for sig in INTERRUPT_SIGNALS
                if signal.getsignal(sig) is not signal.SIG_IGN}
    try:
        with open(out_path, 'wb') as sink:
            try:
                proc = subprocess.Popen(argv_to_run, stdout=sink, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, env=env, start_new_session=True)
            except FileNotFoundError as exc:
                not_started = (NOT_FOUND_EXIT, f'could not start: {exc.strerror}: {argv_to_run[0]!r}')
            except PermissionError as exc:
                not_started = (NOT_EXECUTABLE_EXIT, f'could not start: {exc.strerror}: {argv_to_run[0]!r}')
            else:
                try:
                    returncode = proc.wait(timeout=args.timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    stop_group(proc)
                    returncode = proc.returncode if proc.returncode is not None else -signal.SIGKILL
                except _Interrupted as stop:
                    # A second signal must not cut the cleanup short.
                    for sig in INTERRUPT_SIGNALS:
                        signal.signal(sig, signal.SIG_IGN)
                    interrupted = stop.signum
                    stop_group(proc)
                    returncode = proc.returncode if proc.returncode is not None else -signal.SIGKILL
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    elapsed = time.monotonic() - started

    if not_started:
        code, sentence = not_started
        status = 'not-started'
    elif interrupted:
        code = 128 + interrupted
        status = 'interrupted'
        sentence = (f'tropo-capture was stopped by signal {interrupted} ({signal.Signals(interrupted).name}); '
                    "the command's process group was stopped with it")
    else:
        code = exit_code_for(returncode, timed_out)
        status, sentence = describe_ending(returncode, timed_out, args.timeout)

    data = out_path.read_bytes()
    lines = split_lines(data)
    report = [
        f'tropo-capture: {label}',
        f'  command:  {shown_command}',
        f'  exit:     {code} ({sentence})',
        f'  status:   {status}',
        f'  duration: {elapsed:.1f} s',
        f'  output:   {len(lines)} line(s), {len(data):,} byte(s) -> {out_path}',
    ]
    report += render_lines(lines, args.head, args.tail)
    if pattern is not None:
        report += grep_lines(lines, pattern, args.grep_max)
    print('\n'.join(report))
    return code


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
