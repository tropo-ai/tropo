#!/usr/bin/env python3
"""
---
uid: f0158ebfa5d0
name: tropo-scratch
type: tool
status: active
owner: talos
domain: "List an agent's own scratch on disk: its clones, its worktrees, and registrations whose folders are gone, with size, state and whether each head is on origin."
trigger_description: "Reach for this before you write a retirement letter, before you ask whether scratch can be removed, or whenever you need to know what disk space your lineage is holding. Letters listed scratch from memory and drifted: one reported a 25 GB clone that was already gone, and 2.2 GB of an earlier generation's worktrees sat unlisted for nine days. This reads the disk and git, changes nothing, and prints a block you can paste."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-scratch.py --agent <slug> [--json] [--no-size] [--studio PATH]"
script_path: vault/tools/tropo-scratch.py
input:
  type: object
  properties:
    agent: {type: string, description: "the agent slug, e.g. talos"}
    json: {type: boolean, description: "print the machine record instead of the table"}
    no_size: {type: boolean, description: "skip du (faster); sizes read as unknown"}
    studio: {type: string, description: "the primary Studio; default this copy's own"}
  required: [agent]
output:
  type: object
  properties:
    status: {type: string, enum: [listed, incomplete, error]}
    exit_code: {type: integer, description: "0 listed (an empty list is a valid answer, said out loud); 3 listed, but at least one place could not be read, so the list is incomplete (each such row says why); 2 an error (no such agent, git unavailable)"}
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
belt_moment: close and release
---
"""
"""tropo-scratch: what scratch is this agent holding on disk, right now?

WHY THIS EXISTS (task f0158eb7bc6f). Retirement letters listed scratch from memory. T92's
letter reported `.crew/talos-wt`, 25 GB, which was already gone. `.talos-t83`, 2.2 GB of
T83's worktrees, was named in the T82-T84 letters, dropped out of every letter from T85 to
T92, and stayed on disk until T93 removed it. The disk is a machine fact; the machine should
report it.

WHAT IT LISTS, reading only (it removes, fetches and changes nothing):
  - clones: folders in <parent>/.crew named <agent> or <agent>-*, where <parent> is the
    folder holding the primary Studio;
  - hidden folders in <parent> named .<agent>-* (T83 kept its worktrees in one);
  - every worktree registered to one of those clones, named or not;
  - worktrees registered to the primary that are the agent's: its own name near the end of
    the path or in the branch; else not if another agent's name is there; else a generation
    tag (t83) in the folder name or branch that only this agent's lineage holds (Metis and
    Stratus share G, Talos and Tropo share T). A version such as v1.101 is never a tag;
  - registrations whose folder is gone ("prunable"): `git worktree prune` clears them;
  - anything that could not be read, as an UNREADABLE row with the reason (exit 3).
Each row gives size (du), clean or dirty, and whether its HEAD is on origin as of the last
fetch. Paths under <parent> print relative to it, so no home folder appears in the output.
Which places count is decided in lib/scratch_places.py, the reader retire shares.

Example:
  python3 vault/tools/tropo-scratch.py --agent talos            # a table to paste into a letter
  python3 vault/tools/tropo-scratch.py --agent talos --json     # the machine record
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import scratch_places  # noqa: E402  the one reader of "which places are this agent's"

ROOT = Path(__file__).resolve().parent.parent.parent   # vault/tools/<this file> -> the Studio
LISTED, ERROR, INCOMPLETE = 0, 2, 3   # 3: listed, but a place could not be read (never silent)
#: Invocation telemetry every tool run writes into its own tree. A tree whose only changes
#: are here holds no unsaved work, and must not read like one that does.
TOOL_LOG = '.tropo-studio/tool-log/'


def git(repo: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env=env, timeout=timeout)


def size_mb(path: Path, measure: bool) -> Optional[int]:
    if not measure or not path.exists():
        return None
    try:
        cp = subprocess.run(['du', '-sk', str(path)], capture_output=True, text=True, timeout=60)
        return int(cp.stdout.split()[0]) // 1024 if cp.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def describe(path: Path, kind: str, parent: Path, measure: bool, entry: Optional[dict] = None) -> dict:
    row = {'path': shown(path, parent), 'kind': kind, 'branch': None, 'head': None,
           'clean': None, 'changed': None, 'tool_log_only': None, 'on_origin': None,
           'size_mb': None, 'idle_days': None, 'error': None}
    if entry:
        row['branch'] = entry.get('branch')
        row['head'] = entry.get('head')
        row['error'] = entry.get('error')
    if kind in ('prunable', 'unreadable') or not path.exists():
        return row
    try:
        row['idle_days'] = round((time.time() - path.stat().st_mtime) / 86400.0, 1)
    except OSError:
        pass
    if (path / '.git').exists():
        # --untracked-files=all: a collapsed untracked folder (`?? .tropo-studio/`) could hold
        # telemetry or real work, and only its files say which.
        status = git(path, 'status', '--porcelain', '--untracked-files=all')
        if status.returncode == 0:
            changed = [line[3:] for line in status.stdout.splitlines() if line.strip()]
            real = [c for c in changed if not c.startswith(TOOL_LOG)]
            row['clean'] = not real
            row['changed'] = len(real)
            row['tool_log_only'] = bool(changed) and not real
        else:
            # A git tree git cannot read is unreadable, never "not a git tree" (Argus A196, C5).
            reason = (status.stderr.strip().splitlines() or [f'git status exited {status.returncode}'])[0]
            row['error'] = f'git cannot read it: {reason}'
        head = git(path, 'rev-parse', '--short=9', 'HEAD').stdout.strip()
        row['head'] = row['head'] or head or None
        if row['branch'] is None:
            b = git(path, 'symbolic-ref', '-q', '--short', 'HEAD').stdout.strip()
            row['branch'] = b or 'detached'
        remotes = git(path, 'branch', '-r', '--contains', 'HEAD')
        row['on_origin'] = bool(remotes.stdout.strip()) if remotes.returncode == 0 else None
    row['size_mb'] = size_mb(path, measure)
    return row


def shown(path: Path, parent: Path) -> str:
    return scratch_places.shown(path, parent)


def census(studio: Path, slug: str, measure: bool = True) -> List[dict]:
    """The places come from lib/scratch_places.py, the one reader retire shares, so the
    two cannot disagree about which places are this agent's; the state is added here."""
    parent = studio.resolve().parent
    rows = [describe(Path(place['path']), place['kind'], parent, measure, place)
            for place in scratch_places.places(studio, slug)]
    return sorted(rows, key=lambda r: r['path'])


def render(rows: List[dict], slug: str, parent: Path) -> str:
    lines = [f'tropo-scratch: {slug} — {len(rows)} place(s) under {parent.name}/ '
             f'(sizes from du; "on origin" as of the last fetch)']
    if not rows:
        lines.append('  nothing: no clone, hidden folder or registered worktree names this agent')
    for r in rows:
        size = '?' if r['size_mb'] is None else (f"{r['size_mb'] / 1024:.1f} GB" if r['size_mb'] >= 1024 else f"{r['size_mb']} MB")
        if r['error']:
            state = f"UNREADABLE — {r['error']}"
        elif r['kind'] == 'prunable':
            state = 'folder gone — `git worktree prune` clears it'
        elif r['clean'] is None:
            state = 'not a git tree'
        elif r['clean']:
            state = 'clean (tool-log only)' if r['tool_log_only'] else 'clean'
        else:
            state = f"DIRTY ({r['changed']} path(s))"
        origin = {True: 'on origin', False: 'NOT on origin', None: ''}[r['on_origin']]
        idle = '' if r['idle_days'] is None else f"idle {r['idle_days']} d"
        lines.append(f"  {r['path']:<44} {r['kind']:<13} {r['branch'] or '':<40} {r['head'] or '':<9} "
                     f"{state:<8} {origin:<13} {size:>8} {idle}".rstrip())
    return '\n'.join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog='tropo-scratch',
        description=("List an agent's own scratch on disk: clones, worktrees and registrations whose "
                     'folders are gone. Reads only; removes nothing.'),
        epilog=('exit 0: listed (an empty list says so) | exit 3: listed, but some place could not be '
                'read, so the list is incomplete | exit 2: error'))
    p.add_argument('--agent', required=True, help='the agent slug, e.g. talos')
    p.add_argument('--json', action='store_true', help='print the machine record')
    p.add_argument('--no-size', action='store_true', help='skip du; sizes read as unknown')
    p.add_argument('--studio', default=str(ROOT), help="the primary Studio (default: this copy's own)")
    args = p.parse_args(argv)
    studio = Path(args.studio)
    if not (studio / 'agents' / args.agent).is_dir():
        print(f'tropo-scratch: no agent folder agents/{args.agent} in {studio}', file=sys.stderr)
        return ERROR
    try:
        rows = census(studio, args.agent, measure=not args.no_size)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f'tropo-scratch: could not read the disk or git: {exc}', file=sys.stderr)
        return ERROR
    unreadable = [r for r in rows if r['error']]
    if args.json:
        print(json.dumps({'agent': args.agent, 'parent': studio.resolve().parent.name,
                          'places': rows, 'unreadable': len(unreadable)}, indent=1))
    else:
        print(render(rows, args.agent, studio.resolve().parent))
        if unreadable:
            print(f'  {len(unreadable)} place(s) could not be read: this list is incomplete, '
                  'not a list of everything')
    return INCOMPLETE if unreadable else LISTED


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
