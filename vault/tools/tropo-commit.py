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
    push: {type: boolean, description: "fetch and fast-forward from origin/main before committing (nothing is committed when it cannot), then fast-forward push to origin/main; when this tree is already ahead of origin the commit lands and the push is withheld, naming the earlier commits; never rebases, merges or forces"}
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
belt: true
belt_moment: verify and land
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

`--push` learns where origin is BEFORE it commits (f015d2d0d7a7): it fetches, fast-forwards when origin
moved (and commits NOTHING, naming the file in the way, when git cannot), and when this tree already
holds commits origin lacks (a neighbour's unpushed work) it commits and withholds only the push,
naming those commits. A dry run does neither. It never rebases, merges, resets or forces.

Relative paths resolve against the current directory, as they do for git. The
repository is the one containing the current directory unless --root says
otherwise.

A named path that matches nothing is a typo and refuses the whole call. The one
exception is asked for by name: `--landed-deletion <path>` (the path is also named
after --) says its deletion may already be committed, as when a recycle's printed
commit step is run a second time. If the most recent change to it on HEAD is its
deletion, it is reported as already landed; otherwise it refuses like any other
typo (P1 f01510831290, argus-a202's re-verification, item 1).

A commit that changes a file the Tropo box ships (one the Studio's
tropo-image-manifest.json lists and an upgrade replaces) is WARNED on stderr, each
file named: the next upgrade overwrites it. It is never refused, and the exit code
and receipt are unchanged. No manifest, no warning (f015e1ba1832).

Exit codes start at 10 on purpose. Python exits 1 on a crash and argparse exits 2
on a usage error, so a "refused" of 1 would read exactly like a traceback: the
first run of this tool's own test proved it, passing a refusal check on a
SyntaxError. 0 committed, nothing to commit, or dry run · 10 refused (a named
path is unusable, or `--push` from a tree that is not on main; nothing touched) · 11 git refused the commit (a hook, an error)
· 12 a lock stayed held past --lock-wait · 13 committed, but the requested push
did not happen · 14 the commit carries a path nobody named (inspect it, do not
push it).
"""
import argparse
import json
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


#: f015e1ba1832: the list of every file a Tropo box ships, at the root of a Studio installed or
#: upgraded from one (tropo-build-release.py step 9d writes it; tropo-apply-image.py installs it
#: and reads it). Argo's own Studio has none.
IMAGE_MANIFEST = 'tropo-image-manifest.json'


def tropo_governed(root, changes):
    """(governed, note): the (letter, path) pairs in `changes` the next upgrade overwrites, and a
    note when the check could not be made.

    A path is Tropo-governed when the Studio's image manifest lists it and apply does not skip it
    as the Studio's own state: the same two inputs tropo-apply-image.py derives its replace set
    from. A path lookup only, never a hash (Mike, 2026-10-04: upgrades stay at copy-and-paste
    speed). One git call and at most one JSON read, nothing cached. With no manifest the answer
    is ([], None), so a Studio not installed from a box commits exactly as before. It never
    raises: a warning must never become the reason a commit fails."""
    try:
        top = sc._git(Path(root), 'rev-parse', '--show-toplevel')
        if top.returncode != 0:
            return [], None
        manifest = Path(top.stdout.strip()) / IMAGE_MANIFEST
        if not manifest.is_file():
            return [], None
        files = json.loads(manifest.read_text(encoding='utf-8')).get('files')
        if not isinstance(files, (dict, list)):
            raise ValueError("it has no 'files' list")
        from lib.package_state_exclusions import is_studio_state
        listed = set(files)
        return [(letter, path) for letter, path in changes
                if path in listed and not is_studio_state(path)], None
    except Exception as error:  # noqa: BLE001
        return [], (f'the Tropo-governed check against {IMAGE_MANIFEST} was skipped '
                    f'({type(error).__name__}: {str(error)[:200]}); the commit is unaffected.')


def warn_tropo_governed(root, changes, *, dry_run=False) -> None:
    """Warn on stderr, naming each Tropo-governed file this commit changes. Never refuses."""
    governed, note = tropo_governed(root, changes)
    if not (governed or note):
        return
    sys.stdout.flush()  # after the receipt, also when both streams share one pipe
    if note:
        print(f'NOTE: {note}', file=sys.stderr)
    if not governed:
        return
    print(f"WARNING: this commit {'would change' if dry_run else 'changes'} {len(governed)} "
          f'Tropo-governed file(s). The Tropo box ships them ({IMAGE_MANIFEST} at the Studio root '
          "lists them), so the next upgrade replaces each with Tropo's copy and this change "
          "survives only in that upgrade's backup. Make Studio changes in Studio-owned files, and "
          'send a fix to a Tropo file upstream to Tropo.', file=sys.stderr)
    for letter, path in governed:
        print(f"  TROPO-GOVERNED {letter} {path}: the next upgrade will "
              f"{'restore' if letter == 'D' else 'overwrite'} it", file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog='tropo-commit',
        description='Commit exactly the named paths in a shared Studio tree (see the module docstring).')
    parser.add_argument('-m', '--message', action='append', help='message paragraph; repeat as with git')
    parser.add_argument('-F', '--file', help='read the message from this file (before any -m paragraphs)')
    parser.add_argument('--push', action='store_true',
                        help='fetch and fast-forward from origin/main BEFORE committing (commits nothing when it '
                             'cannot), then fast-forward push afterwards, except when this tree was already ahead '
                             'of origin: then the commit lands and nothing is pushed; never rebases, merges or forces')
    parser.add_argument('--dry-run', action='store_true', help='print what would be committed; touch nothing')
    parser.add_argument('--root', help='repository root (default: the repository containing the current directory)')
    parser.add_argument('--lock-wait', type=float, default=sc.DEFAULT_LOCK_WAIT_S,
                        help='seconds to wait out a neighbour\'s git lock (default %(default)g)')
    parser.add_argument('--landed-deletion', action='append', default=[], metavar='PATH',
                        help='a named path whose deletion may already be committed: reported as already '
                             'landed when its most recent change on HEAD is its deletion; repeatable')
    parser.add_argument('--primary', metavar='FOLDER',
                        help='in a crew clone: the folder of the Studio this session came from, where the harness does '
                             'not say it (v1.106 item 13)')
    parser.add_argument('paths', nargs='+', help='files or directories to commit; put them after --')
    args = parser.parse_args(argv)
    if args.primary:
        if os.environ.get('TROPO_STUDIO_PRIMARY') not in (None, args.primary):
            print('REFUSED: --primary and TROPO_STUDIO_PRIMARY name different Studios. Nothing was staged or committed.',
                  file=sys.stderr)
            return 1
        os.environ['TROPO_STUDIO_PRIMARY'] = args.primary  # carried to every layer and child this run starts

    cwd = Path.cwd()
    root = Path(args.root).resolve() if args.root else cwd
    paths = [p if os.path.isabs(p) else str(cwd / p) for p in args.paths]
    landed = [p if os.path.isabs(p) else str(cwd / p) for p in args.landed_deletion]
    try:
        message = build_message(args)
    except OSError as error:
        print(f'REFUSED: cannot read the message file: {error}', file=sys.stderr)
        return EXIT[sc.REFUSED]

    # Which branch is this tree on? Asked BEFORE anything is staged or committed (f0158609acd0).
    # `--push` means main, and a commit made on another agent's branch in a tree the whole crew
    # commits in is the harm itself: refusing at push time, as push_fast_forward still does, is
    # correct and arrives after it. Without --push the commit still lands where the tree is, as
    # before, but the first line says where that is. An unknown state (not a repository) is left
    # to commit_paths, which refuses it in its own words.
    state, branch = sc.head_state(root)
    where = f'branch {branch}' if state == 'branch' else 'a detached HEAD'
    if state in ('branch', 'detached') and branch != 'main':
        cure = ("Commit from your own .crew/<slug> clone, or ask the branch's owner to return "
                'this tree to main.')
        if args.push and not args.dry_run:
            print(f'REFUSED: --push targets main, but this tree is on {where}. Nothing was staged or '
                  f'committed: a commit here would land on that branch, not on main. {cure} '
                  '(Without --push, tropo-commit commits on the current branch.)', file=sys.stderr)
            return EXIT[sc.REFUSED]
        if args.push:
            print(f'NOTE: --push would be REFUSED here: this tree is on {where}, not main. {cure}')
        else:
            print(f'ON {where.upper() if state == "detached" else where} (not main): this commit lands there, '
                  'not on main.')

    # INTEGRATE BEFORE COMMITTING (f015d2d0d7a7, the same class as the branch check above). `--push` used
    # to commit, then fetch, then refuse because origin had moved: the commit already existed, so a shared
    # tree was left ahead of origin and behind it at once (2026-10-04, twice). Now the tree learns where
    # origin is first. BEHIND: fast-forward, or commit NOTHING and name the file in the way. AHEAD (a
    # neighbour's unpushed commit): the commit is made and only the PUSH is withheld (A218, evt 3478), so
    # offline work is not blocked after one commit. A dry run does neither, and says so.
    integration = None
    if args.push and state == 'branch' and branch == 'main':
        if args.dry_run:
            print('NOTE: --dry-run did not fetch or integrate; a real --push does, commits nothing when origin '
                  'is ahead and this tree cannot fast-forward to it, and withholds the push when this tree is '
                  'ahead of origin.')
        else:
            integration = sc.integrate_before_commit(root)
            for note in integration.notes:
                print(f'NOTE: {note}')
            if not integration.ok:
                print(f'REFUSED: {integration.detail}', file=sys.stderr)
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
    # f015e1ba1832: a change to a file the box ships is warned on stderr, never refused.
    if result.status in (sc.COMMITTED, sc.PLANNED):
        warn_tropo_governed(root, result.changes, dry_run=result.status == sc.PLANNED)

    # f015b9c72cd2: a commit that carries an event says, as its LAST line, whether the event is on origin.
    from lib import delivery
    event = result.status == sc.COMMITTED and any(delivery.STREAM.match(path) for _letter, path in result.changes)
    sent, said = False, None
    if args.push and result.status == sc.COMMITTED:
        if integration is not None and integration.ahead:
            # Earlier commits travel only under the Studio's grant and only when all are event traffic
            # (Argus A228); otherwise only the push is refused, as before (A218, evt 3478).
            if event:
                sent, said = delivery.deliver(root, result.sha, [result.sha])
            if sent:
                print('PUSHED: ' + said)
            else:
                print('NOT PUSHED: ' + sc.ahead_detail(root, integration), file=sys.stderr)
                code = EXIT_NOT_PUSHED
        else:
            sent, detail = sc.push_fast_forward(root)
            print(('PUSHED: ' if sent else 'NOT PUSHED: ') + detail, file=sys.stdout if sent else sys.stderr)
            if sent:
                said = delivery.SENT
            else:
                said, code = detail, EXIT_NOT_PUSHED
    elif args.push and result.status == sc.NOTHING:
        print('NOT PUSHED: there was nothing to commit, so nothing new to push')
    failed = code == EXIT_NOT_PUSHED
    if (event and delivery.has_origin(root)) or failed:
        sys.stderr.flush()
        if sent:
            print(said)
        else:
            why = said or ('the push was not asked for' if not args.push else 'see the reason above')
            print(f"{'NOT SENT' if event else 'NOT PUSHED'}: {why}. This commit is local only. When that is cleared: "
                  'git fetch origin && git merge --no-edit origin/main && git push origin HEAD:main')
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
