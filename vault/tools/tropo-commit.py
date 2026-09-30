#!/usr/bin/env python3
"""
---
uid: f015bb19bd47
name: tropo-commit
type: tool
status: active
owner: argus
domain: "Commit exactly the named paths in a Studio tree other agents share: never stages into the shared index, never takes a neighbour's staged work, never deletes a lock."
trigger_description: "Reach for this every time you commit in a Studio tree another agent may be working in, which is every shared primary. `git add <paths>` followed by a bare `git commit` takes the WHOLE shared index, including whatever a co-resident staged a second ago; this commits only the paths you name and prints a receipt read from the commit itself."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-commit.py -m \"<message>\" [-m \"<paragraph>\"] [--push] [--dry-run] [--landed-deletion <path>] -- <path> [<path> ...]"
script_path: vault/tools/tropo-commit.py
input:
  type: object
  properties:
    paths: {type: array, items: {type: string}, description: "files or directories, relative to the current directory or absolute inside the repository"}
    message: {type: array, items: {type: string}, description: "one -m per paragraph, as with git"}
    push: {type: boolean, description: "fast-forward push to origin/main after committing; never rebases, merges or forces"}
    dry_run: {type: boolean}
    landed_deletion: {type: array, items: {type: string}, description: "named paths whose deletion may already be committed (a recycle's printed step names its source): one whose most recent change on HEAD is its deletion is reported as already landed, not refused as a typo; every other path that matches nothing still refuses the whole call"}
  required: [paths]
output:
  type: object
  properties:
    status: {type: string, enum: [committed, nothing, planned, refused, lock-timeout, failed, scope-violation]}
    exit_code: {type: integer, description: "0 committed/nothing/planned, 10 refused, 11 failed, 12 lock-timeout, 13 committed but not pushed, 14 scope-violation (never 1 or 2, which are Python's crash and usage codes)"}
governance_category: create
spawnable_by:
  - all-executives
created: 2026-09-23
created_by: argus-a193
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
---
"""
"""tropo-commit: the commit command for a tree other agents share.

WHY THIS EXISTS. On 2026-09-23 metis-g145's bare `git commit` carried nine of
argus-a193's staged boot files under her name (6a84f219c), and his own commit
then failed on her index lock. The day before, a `git add -A` swept an A192 edit
into a talos-t89 commit. WAKE-DISCIPLINE already said "commit by pathspec"; the
Studio read that as `git add -- <paths>` plus a bare commit, which scopes the
add and not the commit. This command is the reading that holds. The mechanism,
the incident and the limits are in lib/scoped_commit.py; this file is the door.

    python3 vault/tools/tropo-commit.py -m "argus A193: ..." -m "Co-Authored-By: ..." -- path/a path/dir
    python3 vault/tools/tropo-commit.py --dry-run -- path/a        # what would be committed; touches nothing
    python3 vault/tools/tropo-commit.py --push -m "..." -- path/a   # then fast-forward push to origin/main

Relative paths resolve against the current directory, as they do for git. The
repository is the one containing the current directory unless --root says
otherwise.

A named path that matches nothing is a typo and refuses the whole call. The one
exception is asked for by name: `--landed-deletion <path>` (the path is also named
after --) says its deletion may already be committed, as when a recycle's printed
commit step is run a second time. If the most recent change to it on HEAD is its
deletion, it is reported as already landed; otherwise it refuses like any other
typo (P1 f01510831290, argus-a202's re-verification, item 1).

Exit codes start at 10 on purpose. Python exits 1 on a crash and argparse exits 2
on a usage error, so a "refused" of 1 would read exactly like a traceback: the
first run of this tool's own test proved it, passing a refusal check on a
SyntaxError. 0 committed, nothing to commit, or dry run · 10 refused (a named
path is unusable; nothing touched) · 11 git refused the commit (a hook, an error)
· 12 a lock stayed held past --lock-wait · 13 committed, but the requested push
did not happen · 14 the commit carries a path nobody named (inspect it, do not
push it).
"""
import argparse
import os
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import scoped_commit as sc  # noqa: E402

EXIT = {
    sc.COMMITTED: 0, sc.NOTHING: 0, sc.PLANNED: 0,
    sc.REFUSED: 10, sc.FAILED: 11, sc.LOCK_TIMEOUT: 12, sc.SCOPE_VIOLATION: 14,
}
EXIT_NOT_PUSHED = 13

HEADLINE = {
    sc.COMMITTED: 'COMMITTED',
    sc.NOTHING: 'NOTHING TO COMMIT',
    sc.PLANNED: 'DRY RUN, WOULD COMMIT',
    sc.REFUSED: 'REFUSED',
    sc.FAILED: 'FAILED',
    sc.LOCK_TIMEOUT: 'LOCK HELD, NOT COMMITTED',
    sc.SCOPE_VIOLATION: 'SCOPE VIOLATION',
}


def build_message(args) -> str:
    parts = []
    if args.file:
        parts.append(Path(args.file).read_text())
    parts.extend(args.message or [])
    return '\n\n'.join(p.strip('\n') for p in parts if p.strip())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog='tropo-commit',
        description='Commit exactly the named paths in a shared Studio tree (see the module docstring).')
    parser.add_argument('-m', '--message', action='append', help='message paragraph; repeat as with git')
    parser.add_argument('-F', '--file', help='read the message from this file (before any -m paragraphs)')
    parser.add_argument('--push', action='store_true',
                        help='fast-forward push to origin/main afterwards; never rebases, merges or forces')
    parser.add_argument('--dry-run', action='store_true', help='print what would be committed; touch nothing')
    parser.add_argument('--root', help='repository root (default: the repository containing the current directory)')
    parser.add_argument('--lock-wait', type=float, default=sc.DEFAULT_LOCK_WAIT_S,
                        help='seconds to wait out a neighbour\'s git lock (default %(default)g)')
    parser.add_argument('--landed-deletion', action='append', default=[], metavar='PATH',
                        help='a named path whose deletion may already be committed: reported as already '
                             'landed when its most recent change on HEAD is its deletion; repeatable')
    parser.add_argument('paths', nargs='+', help='files or directories to commit; put them after --')
    args = parser.parse_args(argv)

    cwd = Path.cwd()
    root = Path(args.root).resolve() if args.root else cwd
    paths = [p if os.path.isabs(p) else str(cwd / p) for p in args.paths]
    landed = [p if os.path.isabs(p) else str(cwd / p) for p in args.landed_deletion]
    try:
        message = build_message(args)
    except OSError as error:
        print(f'REFUSED: cannot read the message file: {error}', file=sys.stderr)
        return EXIT[sc.REFUSED]

    # The tool-call log travels with ordinary commits (f0159d2e3913): when at least
    # one named path is being committed, this machine's changed log files ride
    # along. With nothing named to commit, nothing is carried and NOTHING stands.
    # A missing log module skips the carry by name and leaves the commit unchanged.
    carried, skipped = [], []
    if sc.commit_paths(root, paths, message, lock_wait=args.lock_wait,
                       dry_run=True, landed_deletions=landed).status == sc.PLANNED:
        try:
            from lib import tool_log
        except ImportError as exc:
            skipped = [f"tool_log unavailable: {type(exc).__name__}: {exc}"]
        else:
            carried, skipped = tool_log.carry_paths(root)
    result = sc.commit_paths(root, paths + carried, message, lock_wait=args.lock_wait,
                             dry_run=args.dry_run, landed_deletions=landed)
    code = EXIT.get(result.status, EXIT[sc.FAILED])

    head = HEADLINE.get(result.status, result.status.upper())
    if result.status == sc.COMMITTED:
        head += f' {result.sha[:12]}'
    print(f'{head}: {result.detail}', file=sys.stdout if result.ok else sys.stderr)
    for letter, path in result.changes:
        print(f'  {letter} {path}')
    if result.marked_new:
        print(f'  ({len(result.marked_new)} new file(s) were marked intent-to-add, which stages no content)')
    for note in result.notes:
        print(f'  NOTE: {note}')
    for path in carried:
        print(f'  CARRIED tool-call log: {path}')
    for reason in skipped:
        print(f'  tool-log: skipped ({reason})')
    if result.others_staged:
        shown = ', '.join(result.others_staged[:8])
        more = f' and {len(result.others_staged) - 8} more' if len(result.others_staged) > 8 else ''
        print(f'  Left alone: {len(result.others_staged)} path(s) someone else has staged ({shown}{more}). '
              'They were not committed and are still staged.')

    if args.push and result.status == sc.COMMITTED:
        pushed, detail = sc.push_fast_forward(root)
        print(('PUSHED: ' if pushed else 'NOT PUSHED: ') + detail, file=sys.stdout if pushed else sys.stderr)
        if not pushed:
            return EXIT_NOT_PUSHED
    elif args.push and result.status == sc.NOTHING:
        print('NOT PUSHED: there was nothing to commit, so nothing new to push')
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
