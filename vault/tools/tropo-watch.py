#!/usr/bin/env python3
"""
---
uid: f015cfc9d585
name: tropo-watch
type: tool
status: active
owner: talos
domain: "Wait for an event addressed to you on origin/main, without waking for everyone else's commits and without touching the working tree."
trigger_description: "Reach for this when a collaborator may answer you this session and you want to be woken when they do: after you send a question, while a peer reviews your work, while you wait on a ruling. It polls origin, reads only the new event lines, and wakes you only for events addressed to your party or agent-root. Your own broadcasts do not wake you; a predecessor's message does. It never merges, so it is safe in a tree other agents share."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-watch.py --as <slug> [--generation <GEN>] [--interval SECONDS] [--max DURATION] [--flash | --broadcasts] [--once --since REF] [--git-timeout SECONDS] [--studio PATH]"
script_path: vault/tools/tropo-watch.py
input:
  type: object
  properties:
    as: {type: string, description: "your agent slug; party and agent-root uids are read from your unified entry"}
    generation: {type: string, description: "YOUR OWN generation, e.g. T93 if you are talos T93; a message from your own party signed by any other generation (a predecessor) then wakes you"}
    interval: {type: number, default: 60, description: "seconds between polls; the floor is 30"}
    max: {type: string, default: "2h", description: "how long to watch before giving up: seconds, or a number with s, m or h"}
    flash: {type: boolean, description: "also wake on any crew broadcast with severity flash"}
    broadcasts: {type: boolean, description: "also wake on ANY crew broadcast but your own, whatever its severity (a release freeze carries none)"}
    git_timeout: {type: number, description: "seconds any one git call may take; default 60, or 120 for fetch, diff and show"}
    once: {type: boolean, description: "check once, from --since to origin/main, and exit"}
    since: {type: string, description: "the commit to look from; default origin/main when the watch starts"}
  required: [as]
output:
  type: object
  properties:
    status: {type: string, enum: [woke, nothing, error]}
    exit_code: {type: integer, description: "0 something arrived for you (printed); 3 nothing arrived before --max, or nothing since --since with --once; 2 an error (identity unresolvable, git unavailable, a git read that failed or timed out, three fetch failures in a row). A git failure is never read as 'nothing arrived'."}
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
belt_moment: talk to the crew
---
"""
"""tropo-watch: wake me when something addressed to me lands on origin/main.

WHY THIS EXISTS. The Wake Discipline (d2bb4dda) asks an agent expecting a live counterpart
to arm an origin watch and act when it fires. No tool did it, so every generation wrote its
own loop, and the loops kept firing on movement instead of on people: on the agent's own
push, on every commit a busy crew made. Task f015e4c935d8 (talos-t73) measured 110 commits
on main in one day; T92 built the people-filtered shape and ran it against real events
(workspace/t92/.../talos-origin-watch.sh). This makes that shape a tested tool (f0154b0aa652).

WHAT IT DOES. It fetches origin, reads only the event lines added to vault/events/streams/
since the last look, and wakes (prints and exits 0) when one is addressed to your party or
agent-root uid. It skips your own crew broadcasts, which carry your party as their subject.
Pass YOUR OWN generation (--generation T93 if you are talos T93): the watch then knows which
messages are yours, and a message from your party signed by any OTHER generation, which is a
predecessor writing to you, wakes you. Without --generation, nothing from your own party
wakes you. It never merges, checks out or
stages: an observer must not change what it observes, and in a shared tree a background
merge changes files under a co-resident.

After it wakes: fetch, integrate, drain with tropo-check-events.py, then decide. A wake is
never authority. The drain stays the one place that knows answered state.

Examples:
  python3 vault/tools/tropo-watch.py --as talos --generation T93            # poll every 60 s for 2 h
  python3 vault/tools/tropo-watch.py --as talos --once --since 1a2b3c4d     # anything for me since then?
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

WOKE, NOTHING, ERROR = 0, 3, 2
INTERVAL_FLOOR = 30.0
STREAMS = 'vault/events/streams/'
FETCH_FAILURES_ALLOWED = 3
ROOT = Path(__file__).resolve().parent.parent.parent   # vault/tools/<this file> -> the Studio


def parse_duration(text: str) -> float:
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*', str(text))
    if not m:
        raise ValueError(f'not a duration: {text!r} (use seconds, or a number with s, m or h)')
    return float(m.group(1)) * {'': 1, 's': 1, 'm': 60, 'h': 3600}[m.group(2)]


class GitError(Exception):
    """A git read failed or timed out. Never read as 'nothing arrived': that is the silent
    miss a watch must not make (Argus A196, gate of fe3da8af5, hardening a and b)."""


#: --git-timeout, when given: the limit for every git call, replacing the per-call default.
_timeout_override: Optional[float] = None


def git(studio: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    """Run git. A timeout or an unrunnable git raises GitError; the caller reads the code."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    limit = _timeout_override or timeout
    try:
        return subprocess.run(['git', '-C', str(studio), *args], capture_output=True, text=True,
                              env=env, timeout=limit)
    except subprocess.TimeoutExpired:
        raise GitError(f'git {args[0]} took longer than {limit:g} s')
    except OSError as exc:
        raise GitError(f'cannot run git: {exc}')


def _read(cp: subprocess.CompletedProcess, what: str) -> str:
    """stdout of a git read that must succeed, else GitError naming it."""
    if cp.returncode != 0:
        raise GitError(f'{what} exited {cp.returncode}: {cp.stderr.strip()[:300]}')
    return cp.stdout


def identity(studio: Path, slug: str):
    """(party_uid, agent_root_uid or None) from the agent's unified entry, or a reason string.

    The party comes from the shared resolver (lib/release_close_recognition), so this tool
    and the emitter cannot disagree about who you are; the agent-root is read from the same
    entry's frontmatter."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from lib.release_close_recognition import party_uid_for_agent
        from lib.governed_path import UID_HEX_PATTERN
    except ImportError as exc:
        return f'cannot load the identity resolver beside this tool: {exc}'
    party = party_uid_for_agent(studio, slug)
    if not party:
        return f'no unique party_uid for agent {slug!r} in {studio}/vault/agents (unknown, ambiguous or unreadable)'
    root = None
    for path in sorted((studio / 'vault' / 'agents').glob('*.md')):
        text = path.read_text(encoding='utf-8', errors='replace')
        if re.search(r'^party_uid:\s*%s\s*$' % re.escape(party), text, re.M):
            m = re.search(r'^agent_root_uid:\s*(%s)\s*$' % UID_HEX_PATTERN, text, re.M)
            root = m.group(1) if m else None
            break
    return party, root


def added_event_lines(studio: Path, old: str, new: str) -> List[dict]:
    """Events added to the streams between two commits, parsed; read from git objects only.
    Raises GitError when a read fails: an empty answer must mean nothing was added."""
    ancestry = git(studio, 'merge-base', '--is-ancestor', old, new)
    if ancestry.returncode not in (0, 1):             # 1 is "not an ancestor"; anything else failed
        _read(ancestry, f'git merge-base --is-ancestor {old[:10]} {new[:10]}')
    if ancestry.returncode == 0:
        diff = _read(git(studio, 'diff', '--no-ext-diff', '--unified=0', old, new, '--', STREAMS,
                         timeout=120), f'git diff {old[:10]}..{new[:10]}')
        raw = [line[1:] for line in diff.splitlines() if line.startswith('+{')]
    else:
        # Not a fast-forward: compare event ids instead of added lines.
        def lines_at(ref):
            listing = _read(git(studio, 'ls-tree', '-r', '--name-only', ref, '--', STREAMS),
                            f'git ls-tree {ref[:10]}').split()
            out = []
            for path in listing:
                out += _read(git(studio, 'show', f'{ref}:{path}', timeout=120),
                             f'git show {ref[:10]}:{path}').splitlines()
            return out
        seen = set()
        for line in lines_at(old):
            try:
                seen.add(json.loads(line).get('id'))
            except ValueError:
                continue
        raw = [l for l in lines_at(new) if l.startswith('{')]
        raw = [l for l in raw if _id(l) not in seen]
    events = []
    for line in raw:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events


def _id(line: str) -> Optional[str]:
    try:
        return json.loads(line).get('id')
    except ValueError:
        return None


def wakes(event: dict, party: str, root: Optional[str], slug: str, generation: Optional[str],
          flash: bool, broadcasts: bool = False) -> bool:
    """Does this event wake the watcher? The one rule, in one place."""
    kind = str(event.get('type') or '')
    data = event.get('data') if isinstance(event.get('data'), dict) else {}
    source = event.get('source_uid')
    subject = event.get('subject')
    if source == party:
        # Your own events never wake you, with one exception: a message from your own party
        # that names a different generation is a predecessor writing to you.
        sender = str(data.get('from') or '').lower()
        mine = f'{slug}-{generation}'.lower() if generation else None
        return bool(kind.startswith('tropo.message.') and subject in (party, root)
                    and mine and sender and sender != mine)
    if subject == party or (root and subject == root):
        return True
    if kind != 'tropo.broadcast.crew':
        return False
    # A crew broadcast is addressed to no one. The v1.101 freeze (category release, no
    # severity, empty subject) woke nobody under --flash, hence --broadcasts (hardening c).
    return bool(broadcasts or (flash and str(data.get('severity') or '').lower() == 'flash'))


def describe(event: dict) -> str:
    data = event.get('data') if isinstance(event.get('data'), dict) else {}
    sender = data.get('from') or event.get('source_uid') or '?'
    text = data.get('headline') or data.get('body') or ''
    first = str(text).strip().splitlines()[0] if str(text).strip() else ''
    return f"{event.get('time', '?')} {event.get('type', '?')} from {sender} | {first[:300]}  [{event.get('id', '?')}]"


def fetch(studio: Path, remote: str) -> Optional[str]:
    """None on success, else why. A fetch timeout is a fetch failure, counted like any other."""
    try:
        cp = git(studio, 'fetch', '-q', remote, timeout=120)
    except GitError as exc:
        return str(exc)
    return None if cp.returncode == 0 else (cp.stderr.strip() or f'git fetch exited {cp.returncode}')


def tip(studio: Path, remote: str, branch: str) -> Optional[str]:
    cp = git(studio, 'rev-parse', '--verify', '-q', f'{remote}/{branch}^{{commit}}')
    return cp.stdout.strip() or None


def curve(studio, args, party):
    """`--curve` (f015f1a8d513): one JSON line, from the events this folder holds; fetch and drain first."""
    from lib import delivery, listening
    try:
        answer = listening.plan(studio, args.slug, party, args.generation, interval=args.interval,
                                turn_costs_minutes=args.harness == 'codex',
                                unsent=delivery.unsent_events(studio, args.remote, args.branch))
    except Exception as exc:  # noqa: BLE001 - an unreadable bus is an error, never a long quiet sleep
        print(f'tropo-watch: the curve could not be computed ({type(exc).__name__}: {exc})', file=sys.stderr)
        return ERROR
    print(json.dumps(answer, sort_keys=True))
    return WOKE


def unsent_late(studio, args):
    """`lib.delivery.overdue` for this watcher, or None; a check that cannot run is said, never silent."""
    try:
        from lib import delivery
        return delivery.overdue(studio, args.slug, args.remote, args.branch)
    except Exception as exc:  # noqa: BLE001 - the watch for incoming events goes on
        print(f'tropo-watch: the unsent check did not run ({type(exc).__name__}: {exc})')
        return None


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog='tropo-watch',
        description=('Wait for an event addressed to you on origin/main, without waking for everyone '
                     "else's commits and without touching the working tree."),
        epilog=('exit 0: something arrived for you (printed) | exit 3: nothing arrived | exit 2: error. '
                'After a wake: fetch, integrate, then drain with tropo-check-events.py --as <slug>.'))
    p.add_argument('--as', dest='slug', required=True, help='your agent slug, e.g. talos')
    p.add_argument('--generation', help=('YOUR OWN generation, e.g. T93 if you are talos T93; then a message '
                                         'from your party signed by any other generation (a predecessor) wakes you'))
    p.add_argument('--interval', type=float, default=None, help='seconds between polls (floor 30; default 60)')
    p.add_argument('--curve', action='store_true',
                   help=('for a wake that costs a model turn: print, as one JSON line, how long to sleep before the next '
                         'check on your listen curve, and exit; the background watch does not need it'))
    p.add_argument('--harness', default=None, help='with --curve: codex skips the one-minute phase')
    p.add_argument('--max', default='2h', help='give up after this long: seconds, or 90m, 2h (default 2h)')
    p.add_argument('--flash', action='store_true', help='also wake on any crew broadcast with severity flash')
    p.add_argument('--broadcasts', action='store_true',
                   help='also wake on ANY crew broadcast but your own, whatever its severity')
    p.add_argument('--once', action='store_true', help='check once, from --since to origin/main, and exit')
    p.add_argument('--since', help='the commit to look from (default: origin/main when the watch starts)')
    p.add_argument('--git-timeout', type=float, default=None,
                   help='seconds any one git call may take (default 60, or 120 for fetch, diff and show)')
    p.add_argument('--studio', default=str(ROOT), help='the Studio to watch (default: this copy\'s own)')
    p.add_argument('--remote', default='origin')
    p.add_argument('--branch', default='main')
    args = p.parse_args(argv)
    global _timeout_override
    _timeout_override = args.git_timeout
    try:
        return _watch(args)
    except GitError as exc:
        print(f'tropo-watch: {exc}; this is an error, not "nothing arrived"', file=sys.stderr)
        return ERROR


def _watch(args) -> int:
    studio = Path(args.studio).resolve()
    try:
        limit = parse_duration(args.max)
    except ValueError as exc:
        print(f'tropo-watch: {exc}', file=sys.stderr)
        return ERROR
    who = identity(studio, args.slug)
    if isinstance(who, str):
        print(f'tropo-watch: {who}', file=sys.stderr)
        return ERROR
    party, root = who
    if args.curve:
        return curve(studio, args, party)
    interval = 60.0 if args.interval is None else args.interval
    if interval < INTERVAL_FLOOR:
        print(f'tropo-watch: --interval {interval:g} is below the 30 s floor; polling every 30 s')
        interval = INTERVAL_FLOOR

    problem = fetch(studio, args.remote)
    if problem:
        print(f'tropo-watch: cannot fetch {args.remote}: {problem}', file=sys.stderr)
        return ERROR
    current = tip(studio, args.remote, args.branch)
    if not current:
        print(f'tropo-watch: {args.remote}/{args.branch} does not resolve in {studio}', file=sys.stderr)
        return ERROR
    last = args.since or current
    if git(studio, 'rev-parse', '--verify', '-q', f'{last}^{{commit}}').returncode != 0:
        print(f'tropo-watch: --since {last!r} is not a commit here', file=sys.stderr)
        return ERROR
    axes = party + (f' and agent-root {root}' if root else ' (no agent-root uid in the entry)')
    print(f'tropo-watch: {args.slug} (party {axes}) from {last[:10]}'
          + ('' if args.once else f'; every {interval:g} s for {limit:g} s'))

    deadline = time.monotonic() + limit
    failures = 0
    while True:
        if current != last:
            hits = [e for e in added_event_lines(studio, last, current)
                    if wakes(e, party, root, args.slug, args.generation, args.flash, args.broadcasts)]
            if hits:
                print(f'tropo-watch: WOKE — {len(hits)} event(s) for {args.slug} in {last[:10]}..{current[:10]}:')
                for e in hits:
                    print('  ' + describe(e))
                print(f'next: fetch, integrate, then drain: python3 vault/tools/tropo-check-events.py --as {args.slug}')
                return WOKE
            last = current
        if not args.once:  # f015b9c72cd2: a send that was blocked moves nothing on origin, so ask this folder
            late = unsent_late(studio, args)
            if late:
                print('tropo-watch: WOKE — NOT SENT in this folder for over 3 minutes: '
                      + ', '.join(f'{name} {count}' for name, count in sorted(late.items())) + ' message(s).')
                print('next: each sender sends their own (tropo-commit.py --push on their stream file); this watch '
                      'pushes nothing')
                return WOKE
        if args.once:
            print(f'tropo-watch: nothing for {args.slug} up to {last[:10]}')
            return NOTHING
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(f'tropo-watch: nothing for {args.slug} in {limit:g} s; re-arm if the collaboration is still live')
            return NOTHING
        time.sleep(min(interval, remaining))
        problem = fetch(studio, args.remote)
        if problem:
            failures += 1
            print(f'tropo-watch: fetch failed ({failures} in a row): {problem}')
            if failures >= FETCH_FAILURES_ALLOWED:
                print('tropo-watch: giving up after three fetch failures in a row', file=sys.stderr)
                return ERROR
            continue
        failures = 0
        current = tip(studio, args.remote, args.branch) or current


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
