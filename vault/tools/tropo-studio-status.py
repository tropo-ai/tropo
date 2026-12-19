#!/usr/bin/env python3
"""---
uid: f0150e626f4d
name: tropo-studio-status
type: tool
title: tropo-studio-status — the Studio's health, schedule, crew and your work, in one call
description: One argument-free call at every agent boot. Reports the studio-ops schedule (overdue, held, new), crew on deck from lineage, git state, the agent's own open-work counts, studio metadata, the nightly lane and the recent bus, and broadcasts only when a new item enters the attention set.
status: active
owner: vela
domain: Deterministic Studio health and orientation report; the one producer of boot-time warnings.
trigger_description: Reach for this at every boot (Group 3) and whenever you need the Studio's health, overdue loops, crew on deck or your own open-work count. Report each warning it prints with a recommended response; it dispatches nothing itself.
spawnable_by: [all-executives]
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-studio-status.py --as <slug> [--no-emit] [--board full]
script_path: vault/tools/tropo-studio-status.py
input:
  type: object
  properties:
    as: {type: string}
    no-emit: {type: boolean}
    board: {type: string}
output:
  type: object
  properties:
    report: {type: string}
destructive: false
governance_category: read
created: '2026-08-30'
created_by: vela-v76
modified: '2026-10-04'
modified_by: talos-t105
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [756a70a9, 0be90697, f01592f200c8]
belt: true
belt_moment: boot and recover
---

## 1. Intent
Tell a booting agent, deterministically from files, what in the Studio needs attention. Run it at
every boot and when health is in question. It reports and recommends; it never runs a loop.

## 2. Invocation Protocol
python3 vault/tools/tropo-studio-status.py --as <slug>. --no-emit skips the attention broadcast;
--board full prints the work items behind the counts.

## 3. Input / Output
A sectioned text report: schedule state, crew on deck, git state, your work board, studio
metadata, the nightly lane, studio identity, auto-emit, the recent bus and suggestions.

## 4. Governance
Reads files and git. Writes one crew broadcast only when a NEW identity enters the attention set
(not with --no-emit). Makes no other write.

## 5. Verification
The report's header carries a state signature; the same files give the same answer on any machine.

## 6. Failure Modes
| Line | Meaning | What to do |
|---|---|---|
| a section reads UNKNOWN | its source could not be read | treat it as a warning, never as green |
| STALE / HELD / NEW | a loop is overdue, held or never run | report it with a response; dispatch only on Mike's word |

---

tropo-studio-status — the deterministic orientation package (studio-ops v2.0).

Design brief: vault/files/756a70a9.md (Mike-ruled 2026-08-29/30; Metis review folded).
v0.2 — Argus A163 peer-review cures F1-F10 (evt_b51c083be28ac6fe_00000300), all ten.
v0.3 — metis-g119 2026-09-04, Mike-directed: the board section prints counts by
       default (--board full for the item list); the broadcast fires only when a
       NEW identity enters the attention set (an item leaving is not attention);
       the board line names its population so its number is the boot number.

One argument-free call at every agent boot. Files-only deterministic core: same
files, same answer, any machine, any harness — ordering is CONTENT-based
everywhere (no mtimes, no file order; union-merged files have no order).
Reads vault/studio-ops/roster.json + log.jsonl. Report and fail loudly; NEVER
act. On a changed attention-set the tool itself emits the warning broadcast
(deduped by identities+bucket — never durations) and appends its own
status_check line. The stale_key advances ONLY when the emit actually reached
the bus. Empty substrate is FATAL — silence is never all-clear.

Exit 0 = report delivered. Exit 1 = the tool could not compute (loud failure).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import pathlib
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPS = os.path.join(ROOT, 'vault', 'studio-ops')
ROSTER = os.path.join(OPS, 'roster.json')
LOG = os.path.join(OPS, 'log.jsonl')   # legacy single file; still a READ source forever


def _ops_rows(root=None):
    """Every studio-ops row this clone can see, across shards (f015935d0982).

    The log is sharded one file per writer instance, so a machine can no longer
    silently drop another machine's run records at a rebase tail conflict. This
    is the ONE reader; the three direct `log.jsonl` opens in this file now route
    through it, because three readers of one fact is how they drift apart.

    Returns (rows, bad_line_count) exactly like `read_jsonl`, so the callers'
    error handling is unchanged.
    """
    import sys as _sys
    _tools = os.path.join(ROOT, 'vault', 'tools')
    if _tools not in _sys.path:
        _sys.path.insert(0, _tools)
    from lib import ops_log as _ops_log
    return _ops_log.read_rows(root or ROOT)


def _ops_log_module():
    """The shard writer/reader module, loaded the way this file loads it elsewhere.

    A named accessor because there is now a WRITE site as well as the reads
    (f015935d0982), and a second copy of the sys.path dance is a second thing to
    get wrong.
    """
    import sys as _sys
    _tools = os.path.join(ROOT, 'vault', 'tools')
    if _tools not in _sys.path:
        _sys.path.insert(0, _tools)
    from lib import ops_log as _mod
    return _mod


def _ops_log_present(root=None):
    """True when ANY shard is readable. Replaces `os.path.isfile(log.jsonl)`,
    which after the migration answers False on a healthy Studio."""
    import sys as _sys
    _tools = os.path.join(ROOT, 'vault', 'tools')
    if _tools not in _sys.path:
        _sys.path.insert(0, _tools)
    from lib import ops_log as _ops_log
    return any(True for _ in _ops_log.iter_shard_paths(root or ROOT))
TOOL_UID = 'c1a4f2e0'

NOW = dt.datetime.now(dt.timezone.utc)
# F10: deterministic tie-break — completion outranks failure outranks holds;
# alphabetic within a tie is arbitrary but STABLE, which is the contract
EVENT_PRIORITY = {'run_complete': 0, 'run_failed': 1, 'held': 2, 'dispatched': 3}


def read_jsonl(path):
    rows, bad = [], 0
    if os.path.exists(path):
        with open(path) as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    bad += 1
    return rows, bad


def parse_at(s):
    """F3: normalize EVERYTHING to tz-aware UTC; never raise; None if hopeless.
    Date-only stamps get +24h (conservative: the event could be any time that
    day) — ruled a design convention, not a defect (peer-review F10 ruling);
    a future-effective stamp (today, date-precision) is clamped by callers."""
    s = str(s or '')
    if re.match(r'^\d{4}-\d{2}-\d{2}$', s):
        d = dt.datetime.strptime(s, '%Y-%m-%d').replace(tzinfo=dt.timezone.utc)
        return d + dt.timedelta(hours=24), 'date'
    try:
        t = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None, 'bad'
    if t.tzinfo is None:  # the obvious idiom (datetime.now().isoformat()) must not kill boots
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone(dt.timezone.utc), 'ts'


def last_event_per_runner(rows):
    """F10: resolve by (timestamp, event-priority) — never file order, never
    first-seen-wins on ties."""
    last = {}
    for ev in rows:
        r = ev.get('runner')
        if not r:
            continue
        t, prec = parse_at(ev.get('at'))
        if t is None:
            continue
        rank = (t, -EVENT_PRIORITY.get(ev.get('event'), 9))
        if r not in last or rank > last[r][0]:
            last[r] = (rank, t, ev, prec)
    # Alias credit (vela-v84 2026-09-23, standing authority): the night runner's
    # design IS disk census + disk-rule sweep + commit backstop — it stamps one
    # row under its own name and the two covered loop rows read stale beside a
    # green night row (found by argus-a193, 66h false alarms). Its run_complete
    # credits the covered runners too, newest-wins.
    ALIASES = {'fleet-ops-night': ('disk-census', 'git-commit-backstop')}
    for source, covered in ALIASES.items():
        if source in last and last[source][2].get('event') == 'run_complete':
            for target in covered:
                if target not in last or last[source][0] > last[target][0]:
                    last[target] = last[source]
    return last


def since(t, now):
    d = (now - t).total_seconds() / 3600
    if d < 0:
        return 'today (date precision)'
    return ('%dh ago' % round(d)) if d < 48 else ('%.0fd ago' % (d / 24))


def last_monday(now):
    m = now - dt.timedelta(days=now.weekday())
    return m.replace(hour=0, minute=0, second=0, microsecond=0)


def held_reason(ev):
    """The words a held row gives for the hold (f015fc44d51b). The documented writer, tropo-ops-log.py, stores them
    under `reason` for a held row; V88's hand-written rows carry `reason`; rows the writer wrote before it learned that
    carry them under `result`, and stay readable. `reason` wins when a row has both. A blank value, or one that is not
    text, is no text: the report says so rather than printing a blank or failing."""
    for key in ('reason', 'result'):
        text = ev.get(key)
        if isinstance(text, str) and text.strip():
            return text.rstrip()
    return 'no reason recorded'


def bucket_for(item, last, now):
    """F2/F6/F8: completion is run_complete ONLY. run_failed = failing (attention).
    dispatched-without-completion = in-flight. held and never-run enter the
    attention set — the two quietest states are the ones Mike most needs to see."""
    runner = item['runner']
    if runner not in last:
        return 'never-run', 'no run event in the studio log'
    _, t, ev, prec = last[runner]
    kind = ev.get('event')
    if kind == 'held':
        return 'held', 'held: %s (%s)' % (held_reason(ev), since(t, now))
    if kind == 'run_failed':
        return 'failing', 'last run FAILED %s: %s' % (since(t, now), str(ev.get('result', ''))[:60])
    if kind == 'dispatched':
        age_h = (now - t).total_seconds() / 3600
        return ('in-flight', 'dispatched %.0fh ago, no completion recorded' % age_h) if age_h < 24 \
            else ('failing', 'dispatched %.0fh ago and never completed' % age_h)
    if kind != 'run_complete':
        return 'never-run', 'unrecognized last event %r' % kind
    cad = item.get('cadence', 'daily')
    age_h = (now - t).total_seconds() / 3600
    if cad == 'weekly-monday':  # F8: real Monday semantics, not a weekly alias
        mon = last_monday(now)
        if t >= mon:
            return 'fresh', since(t, now)
        return 'overdue', 'due since Monday 00:00Z (last run %s)' % since(t, now)
    window_h = 24 if cad == 'daily' else 168
    if age_h > window_h:
        # F5: the OVERDUE AMOUNT, not the age
        return 'overdue', '%.1fh overdue' % (age_h - window_h)
    return 'fresh', since(t, now)


def memory_surface_staleness():
    """The sa.memory-curator row's truth source (defect cure, filed 2026-09-13 by vela-v82;
    built 2026-09-19 by vela-v83): the row used to bucket on the runner's last run_complete
    age, so a single-target fold of ONE surface reset it to green while the other surfaces
    rotted — measured: 'ok, 5d ago' while argus/talos/metis sat 12-16 generations behind.
    Now the row derives from tropo-check-memory-freshness.py's per-surface verdicts; surface
    staleness OVERRIDES the cadence bucket. Returns 'unavailable' when the instrument is unavailable
    (then the old age-based bucket stands, and the row says so — never silent), None when nothing
    needs attention, else {'stale': [(agent, generations)], 'debt': [(agent, fold, state)]}: a fold
    begun, publishing or unknown and not published is fold debt (f0154b0493ed AC18, A209's review
    289 finding 4: the freshness tool reported it and this row never read it)."""
    import subprocess as _sp
    try:
        r = _sp.run([_sys.executable, _os.path.join(ROOT, 'vault', 'tools',
                                                     'tropo-check-memory-freshness.py'), '--json'],
                    capture_output=True, text=True, timeout=60)
        out = json.loads(r.stdout)
        rows = out.get('rows') if isinstance(out, dict) else out
        stale = [(row.get('agent'), row.get('generations_since_fold'))
                 for row in rows if str(row.get('verdict', row.get('status', ''))).upper() == 'STALE']
        debt = [(row.get('agent'), d.get('fold') or d.get('detail'), d.get('state'))
                for row in rows for d in (row.get('fold_debt') or [])]
        return {'stale': stale, 'debt': debt} if (stale or debt) else None
    except Exception:
        return 'unavailable'


def section_ops(roster, rows, bad_lines):
    last = last_event_per_runner(rows)
    lines, attention = [], []
    marks = {'fresh': 'ok     ', 'overdue': 'STALE  ', 'held': 'HELD   ',
             'failing': 'FAILING', 'never-run': 'NEW    ', 'in-flight': 'FLIGHT '}
    mem_stale = memory_surface_staleness()
    for item in roster['items']:
        bucket, detail = bucket_for(item, last, NOW)
        if item['runner'] == 'sa.memory-curator':
            if isinstance(mem_stale, str):
                detail += ' | surface check UNAVAILABLE — bucket is runner-age only, NOT an all-clear'
            elif mem_stale:
                bucket = 'overdue'
                parts = []
                if mem_stale['stale']:
                    parts.append('%d memory surface(s) fold-overdue: %s'
                                 % (len(mem_stale['stale']),
                                    ', '.join('%s %sg' % (a, g) for a, g in mem_stale['stale'][:5])))
                if mem_stale['debt']:
                    parts.append('%d fold(s) begun and not published (fold debt): %s; finish with '
                                 'tropo-memory-fold.py status/reconcile --agent <slug>'
                                 % (len(mem_stale['debt']),
                                    ', '.join('%s %s (%s)' % (a, f, s) for a, f, s in mem_stale['debt'][:5])))
                detail = ' | '.join(parts) + (' — row derives from SURFACE freshness, not runner age '
                                              '(defect cure 2026-09-19)')
        lines.append('  [%s] %-24s %-14s %s' % (marks[bucket], item['runner'], item.get('cadence', ''), detail))
        if bucket in ('overdue', 'failing', 'held', 'never-run'):
            attention.append((item['runner'], bucket))
    if bad_lines:
        lines.append('  [WARN  ] %d unparseable log line(s) skipped (stated, not guessed)' % bad_lines)
    checks = [e for e in rows if e.get('runner') == 'tropo-studio-status' and e.get('event') == 'status_check']
    hdr = 'never (first run)'
    if checks:
        t, _ = parse_at(checks[-1].get('at'))
        if t is not None:
            hdr = since(t, NOW)
    # Ops-log horizon (2026-09-16, vela-v83, Mike: "when will an agent boot and tell me
    # there are no jobs to run?"): the schedule block above reads THIS machine's copy of
    # the ops log. A behind-tree boot (measured: metis's clone 2 days stale reported
    # loops overdue that had already run) must name its own horizon, or every stale
    # verdict masquerades as current studio truth.
    runs_at = [(t, kind) for e in rows if e.get('event') == 'run_complete'
               for t, kind in [parse_at(e.get('at'))] if t is not None]
    if runs_at:
        newest, kind = max(runs_at, key=lambda tk: tk[0])
        age_h = (NOW - newest).total_seconds() / 3600
        # f015b3629eed: the line never prints a time that has not come. parse_at puts a date-only stamp at the END of its day
        # (a ruled convention for the schedule buckets, which is why age_h above still reads the same instant), so the line shows
        # such a row as its DATE, and a row stamped after now is clamped to now and says so. Measured by V88 on 28 Nov 2026:
        # the report printed 2026-11-29T00:00:00Z at 01:59 on the 28th.
        if kind == 'date':
            shown = '%s (date only)' % (newest - dt.timedelta(hours=24)).strftime('%Y-%m-%d')
        elif newest > NOW:
            shown = '%s (a row stamped after now, clamped to now)' % NOW.strftime('%Y-%m-%dT%H:%M:%SZ')
        else:
            shown = newest.strftime('%Y-%m-%dT%H:%M:%SZ')
        lines.append('  ops-log horizon: newest run_complete %s%s'
                     % (shown,
                        ('  (STALE VIEW — this tree has not seen runs newer than %.0fh; fetch before trusting any overdue verdict above)'
                         % age_h if age_h > 24 else '')))
    return ('last status check: %s' % hdr), lines, attention, last


def frontmatter(path):
    try:
        text = open(path).read()
    except OSError:
        return {}
    m = re.match(r'^---\n(.*?)\n---', text, re.S)
    out = {}
    if m:
        for ln in m.group(1).split('\n'):
            mm = re.match(r'^([a-z_0-9]+):\s*(.*)$', ln)
            if mm:
                out[mm.group(1)] = mm.group(2).strip().strip("'\"")
    return out


def section_crew():
    lines = []
    home = os.path.join(ROOT, 'agents')
    for name in sorted(os.listdir(home)):
        lj = os.path.join(home, name, 'lineage.jsonl')
        if not os.path.exists(lj):
            continue
        born = retired = None  # (sort_key, idx, event)
        retired_gens = set()   # every generation with a `retired` line
        with open(lj) as f:
            for idx, ln in enumerate(f):
                try:
                    e = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if e.get('t') not in ('born', 'retired'):
                    continue
                t, _ = parse_at(e.get('at'))
                key = (t or dt.datetime.min.replace(tzinfo=dt.timezone.utc), idx)  # timestamp first, file order as fallback
                if e.get('t') == 'born':
                    if born is None or key > born[0]:
                        born = (key, e)
                else:
                    if e.get('gen'):
                        retired_gens.add(e.get('gen'))
                    if retired is None or key > retired[0]:
                        retired = (key, e)
        # THE GENERATION DECIDES, NOT THE LATEST TIMESTAMP. An agent is retired
        # iff the newest `born` generation has its own `retired` line. Comparing
        # the newest born against the newest retired reports a live agent as
        # retired whenever a predecessor's retirement is written late — vela V82
        # (born 09-13T02:54) read RETIRED because V81's recovered retirement was
        # written at 10:28 that same day. Same rule as boot-fast-path Group 0:
        # read the generation, never the file's last line.
        # [metis-g133, 2026-09-14 — self-heal, caught at her own boot]
        EPOCH = dt.datetime.min.replace(tzinfo=dt.timezone.utc)
        r_key, b_key = retired[0] if retired else None, born[0] if born else None
        if born and born[1].get('gen'):
            retired_wins = born[1].get('gen') in retired_gens
        else:
            # no generation to match on (legacy/backfilled lineage): fall back to
            # timestamps, retirement winning a tie
            retired_wins = retired and (
                born is None
                or r_key >= b_key  # tuple compare: timestamp, then idx
                or (r_key[0] == EPOCH and b_key[0] == EPOCH and r_key[1] > b_key[1])
            )
        if retired_wins:
            lines.append('  %-10s %-8s RETIRED  %s' % (name, '', ''))
        elif born:
            lines.append('  %-10s %-8s ACTIVE   %s' % (name, born[1].get('gen', ''), str(born[1].get('model', ''))[:20]))
    return 'crew on deck (lineage truth, generation-resolved)', lines


def primary_checkout():
    """(lines, attention): the state of the Studio's PRIMARY checkout, the folder Mike looks at (f01594d2970e step 1, argus A220).

    On 28 Nov 2026 `argo-os/` sat 93 commits behind origin for a month: two unpushed crew commits made every SessionStart fast-forward
    refuse, every crew clone was current, and this report, run from a `.crew/` clone, read ITS OWN clone (0 ahead, 0 behind) and said
    nothing of the primary. Run from a `.crew/<slug>` clone this reads the sibling primary (`<parent of .crew>/<repo name>`, the same
    origin URL or it is not the primary); run from any other checkout it reads that checkout. Read-only, from the checkout's own refs
    (the primary's last fetch; the report says so), never raises: a primary that cannot be read is reported as not read.

    A primary that holds local-only commits AND is behind origin cannot fast-forward: that is loud, names the blocking commits, and
    enters the attention set the crew broadcast keys on. Behind alone fast-forwards at its next session start: plain, no attention."""
    try:
        root = pathlib.Path(ROOT)

        def at(path, *a):
            done = subprocess.run(['git', '-C', str(path)] + list(a), capture_output=True, text=True, timeout=10)
            return done.returncode, done.stdout.strip()
        rc, url = at(root, 'config', '--get', 'remote.origin.url')
        name = url.rstrip('/').rsplit('/', 1)[-1].rsplit(':', 1)[-1]
        name = name[:-4] if name.endswith('.git') else name
        if rc != 0 or not name:
            return [], []
        own = root.parent.name != '.crew'
        target = root if own else root.parent.parent / name
        if not (target / '.git').exists():
            return [], []
        rc, target_url = at(target, 'config', '--get', 'remote.origin.url')
        if rc != 0 or target_url != url:
            return [], []                                  # a folder of that name that is not this Studio's primary
        rc_a, ahead_raw = at(target, 'rev-list', '--count', 'origin/main..HEAD')
        rc_b, behind_raw = at(target, 'rev-list', '--count', 'HEAD..origin/main')
        label = 'this folder' if own else 'primary %s' % name
        if rc_a != 0 or rc_b != 0:
            return ['  %s: state NOT READ (no origin/main ref there yet)' % label], []
        ahead, behind = int(ahead_raw or 0), int(behind_raw or 0)
        _, head = at(target, 'rev-parse', '--short', 'HEAD')
        if ahead and behind:
            _, rows = at(target, 'log', '--format=%h|%cI|%s', 'origin/main..HEAD')
            commits = [r.split('|', 2) for r in rows.splitlines() if r.count('|') >= 2]
            times = [parse_at(c[1])[0] for c in commits]
            times = [t for t in times if t is not None]
            if times:
                age_h = (NOW - min(times)).total_seconds() / 3600
                age = '%d day(s)' % (age_h // 24) if age_h >= 24 else '%d hour(s)' % max(age_h, 0)
            else:
                age = 'an unknown time'
            blocking = ' | '.join('%s %s' % (c[0], c[2][:70]) for c in commits[:5])
            lines = ['  !! %s CANNOT FAST-FORWARD: %d local-only commit(s), behind %d (its own last fetch); the oldest local-only commit is %s old.'
                     % (label, ahead, behind, age),
                     '     blocking: %s%s' % (blocking, ' | ...' if len(commits) > 5 else ''),
                     '     cure: "sync argo" (studio memory f0152e1c50f1): carry what is not on origin, keep a backup branch, tell any agent working '
                     'there, never reset under a live agent.']
            return lines, [('primary-checkout', 'diverged')]
        if own:
            return [], []                                  # the generic line already states this folder's counts
        note = ' (behind alone: it fast-forwards at its next session start)' if behind and not ahead else ''
        return ['  %s: HEAD %s | ahead %d / behind %d (its own last fetch)%s' % (label, head or '?', ahead, behind, note)], []
    except Exception as exc:  # noqa: BLE001 -- never raises, but never silent: a check that cannot look must say so (A220's should-fix)
        return ['  primary checkout: state NOT READ (%s: %s)' % (type(exc).__name__, str(exc)[:80])], []


def section_requests(shown=None):
    """f015f1a8d513: every request still waiting for its reply, with its id and age; all of them when `shown` is full."""
    try:
        from lib import listening
        lines = listening.age_lines(ROOT, limit=None if shown == 'full' else 10)
    except Exception as exc:  # noqa: BLE001 - a check that cannot look says so
        lines = ['  open requests: NOT READ (%s: %s)' % (type(exc).__name__, str(exc)[:80])]
    return 'open requests (waiting for a reply)', lines


def section_git():
    def g(*a):
        return subprocess.run(['git', '-C', ROOT] + list(a), capture_output=True, text=True).stdout.strip()
    head = g('rev-parse', '--short', 'HEAD') or '?'
    origin = g('rev-parse', '--short', 'origin/main') or '?'
    behind = g('rev-list', '--count', 'HEAD..origin/main') or '0'
    ahead = g('rev-list', '--count', 'origin/main..HEAD') or '0'
    subj = g('log', '-1', '--format=%s')[:80]
    lines = [
        '  HEAD %s | origin/main %s | ahead %s / behind %s (as of last fetch — core makes no network calls)' % (head, origin, ahead, behind),
        '  last commit: %s' % subj,
    ]
    try:  # f015b9c72cd2: a message that never left is named here, whoever wrote it
        from lib import delivery
        unsent = delivery.unsent_line(ROOT)
        if unsent:
            lines.append(unsent)
    except Exception as exc:  # noqa: BLE001 - a check that cannot look says so
        lines.append('  unsent events: NOT CHECKED (%s: %s)' % (type(exc).__name__, str(exc)[:80]))
    lines += primary_checkout()[0]
    return 'git state (local vs origin at last fetch)', lines


def section_disk(root=None):
    """Machine health: the f015055e68c7 loud line (task item 3, Metis routing
    2026-09-16, Mike word: 'we have a studio-ops fleet. this check should live
    with that'). One loud line when free disk is under the threshold OR
    registered worktrees exceed theirs; SILENT when healthy — task verification
    4 is exactly this pair ('below: prints; above: silence'), and an
    always-speaking line trains the founder to skip it.

    Thresholds read env overrides (TROPO_DISK_WARN_GIB default 20,
    TROPO_WORKTREE_WARN_COUNT default 50) so the fixture direction is forced
    WITHOUT filling a disk: TROPO_DISK_WARN_GIB=999999 makes the measured
    free space 'below threshold' honestly. Read-only; removes nothing (the
    removal gesture is gated on Mike's one-line rule and does not exist yet).
    """
    root = root or ROOT
    lines, attention = [], []
    try:
        warn_gib = float(os.environ.get('TROPO_DISK_WARN_GIB', '20'))
    except ValueError:
        warn_gib = 20.0
    try:
        warn_wt = int(os.environ.get('TROPO_WORKTREE_WARN_COUNT', '50'))
    except ValueError:
        warn_wt = 50
    triggers = []
    try:
        st = os.statvfs(root)
        free_gib = (st.f_bavail * st.f_frsize) / (1024 ** 3)
        if free_gib < warn_gib:
            triggers.append('free disk %.1f GiB below %g GiB' % (free_gib, warn_gib))
            attention.append(('disk-free', 'low'))
    except OSError as exc:
        # An unreadable check is named, never silent — silence would recreate
        # the all-green-over-stale-surfaces defect this report exists to end.
        lines.append('  [WARN] free-disk check unavailable (%s) — NOT an all-clear' % type(exc).__name__)
        attention.append(('disk-free', 'unknown'))
    try:
        r = subprocess.run(['git', '-C', root, 'worktree', 'list', '--porcelain'],
                           capture_output=True, text=True, timeout=30)
        n = r.stdout.count('\nworktree ') + (1 if r.stdout.startswith('worktree ') else 0)
        if n > warn_wt:
            triggers.append('%d registered worktrees above %d' % (n, warn_wt))
            attention.append(('worktree-count', 'high'))
    except Exception as exc:  # noqa: BLE001 — a broken census never takes the report down
        lines.append('  [WARN] worktree census unavailable (%s) — NOT an all-clear' % type(exc).__name__)
    if triggers:
        lines.append('  !! DISK %s — f015055e68c7: the next full disk is a 3 AM build death,'
                     ' not a surprise; census/removal run on the studio-ops loop, Mike word gates removal'
                     % '; '.join(triggers))
    return 'disk state', lines, attention


# Work-shaped types an agent actually drives. Deliberately excludes 'pipeline'
# (that type is pipeline-class STEP/STAGE DEFINITIONS — structural template
# entries, not live work; 89 of them read as "89 active pipelines" when the
# live-instance type is 'pipeline-run') and 'loop' (schedule infrastructure,
# reported separately in the studio-ops schedule-state section above).
# WHAT COUNTS AS BOARD WORK now comes from the declared set (f0158e31abd9,
# ruled by argus-a191 2026-09-20), not a tuple written here. This one and the
# boot packet's overlapped on three types and disagreed on nine; an agent read
# its packet and then this report and was told two different things about its
# own board, with neither surface saying it answered a different question.
# pipeline-run is NOT folded in: it is contested (f0154c2ecc30 — 84 quiet runs
# that read as live work) and is counted on its own named line below.

# Terminal work is answered by the ONE declared source, not by a private set
# here (task f0154d5d9753, argus-a184 2026-09-18). The set that stood here was
# one of at least 13 hand-written copies that disagreed with each other, and it
# had a second defect the shared reader does not: it was consulted via
# `status or state`, so an archived record carrying a live status (the archive
# gesture sets `state` and leaves `status` alone) was counted as OPEN.
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__))))
from lib.open_work import CLOSED_STATUSES, is_closed  # noqa: E402
# WHOSE work it is now comes from the SAME module as whether it is open
# (f01577646714, ruled by argus-a191 2026-09-20). Before this, both readers
# imported `is_closed` from here and each hand-wrote its own ownership test —
# which is exactly why they agreed about status and disagreed about ownership.
from lib import open_work as _open_work  # noqa: E402
from lib import work_item_types as _wit  # noqa: E402

WORK_TYPES = tuple(sorted(_wit.BOARD_TYPES))
SEPARATE_TYPES = tuple(sorted(_wit.COUNTED_SEPARATELY))


def _owner_slug(raw):
    """Normalize an owner/assigned_to value to a bare agent slug for matching.
    'argus-a123' -> 'argus', 'mike-maziarz' -> 'mike', 'vela' -> 'vela'.

    STILL USED for the studio-wide fallback and the per-agent grouping below,
    where the question is "roughly whose is this" across every agent at once and
    no lineage is loaded. It is NOT used to decide an agent's own board any more:
    that is `lib.open_work.in_scope` against `lib.open_work.identities`, the same
    resolver the boot packet calls, so the two instruments cannot disagree about
    whose work a record is (f01577646714).

    The difference between the two, measured 2026-09-20 before the resolver
    landed: this splits on the first '-' and so matches `talos-anything`,
    including generations that never existed; the resolver enumerates real
    births and can therefore say NO. On the live index they agreed exactly,
    38 and 38 — a latent divergence removed, not a live one cured."""
    if not raw:
        return None
    return str(raw).strip().lower().split('-')[0]


def _agent_identities(who):
    """The shared identity set for one agent slug, births included when readable.

    Lineage is read here and PASSED IN because `lib/open_work` holds no I/O: it
    is a set with a docstring, and keeping it that way is why it cannot drift.
    An unreadable lineage degrades to slug-only matching rather than refusing —
    a status report must not fail to print because a lineage file is missing."""
    generations = []
    path = _os.path.join(ROOT, 'agents', who, 'lineage.jsonl')
    try:
        with open(path) as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get('t') == 'born' and row.get('gen'):
                    generations.append(row['gen'])
    except OSError:
        pass
    return _open_work.identities(who, generations=generations)


def section_work(as_agent=None, board='counts'):
    idx = os.path.join(ROOT, 'vault', '00-index.jsonl')
    if not os.path.exists(idx):
        return 'work management — ABSENT', ['  vault/00-index.jsonl not built on this machine (derived projection; run rebuild) — stated, not guessed']

    if as_agent:
        who = as_agent.strip().lower()
        _who_identities = _agent_identities(who)
        counts = {}
        separate_counts = {}
        open_items = []
        with open(idx) as fh:
            idx_lines = fh.readlines()
        for ln in idx_lines:
            try:
                e = json.loads(ln)
            except json.JSONDecodeError:
                continue
            t = e.get('type')
            if t in SEPARATE_TYPES:
                # CONTESTED, so shown rather than folded or dropped
                # (f0158e31abd9). Dropping it silently would decide
                # f0154c2ecc30 by omission; folding it in is the harm that
                # record already describes.
                if not is_closed(e) and _open_work.in_scope(e, _who_identities, _open_work.EITHER):
                    separate_counts[t] = separate_counts.get(t, 0) + 1
                continue
            if t not in WORK_TYPES:
                continue
            # EITHER scope, stated explicitly: this board deliberately answers
            # 'owned by or assigned to', which the packet now splits into two
            # blocks. Same resolver, different declared scope — that is the
            # point of the scope argument being required rather than implied.
            mine = _open_work.in_scope(e, _who_identities, _open_work.EITHER)
            if not mine:
                continue
            if is_closed(e):
                continue
            st = e.get('status') or '?'
            k = '%s/%s' % (t, st)
            counts[k] = counts.get(k, 0) + 1
            open_items.append((t, st, e.get('uid'), (e.get('title') or '')[:60]))
        # v0.3: the first line is THE boot number and names its population, so
        # no second instrument with a different denominator competes with it.
        lines = ['  %d open work item(s) — the boot number (work types: %s; documents, notes and pipeline definitions are not work items and are not counted)'
                 % (len(open_items), ', '.join(WORK_TYPES))]
        lines += ['  %s: %d' % (k, v) for k, v in sorted(counts.items())]
        # NAMED, always, including when it is zero: a line that appears only
        # when non-empty is invisible exactly when it is clean, and the
        # reader cannot tell 'none' from 'not counted' (f015fd3a22e7).
        for _t in SEPARATE_TYPES:
            lines.append('  %s: %d — counted SEPARATELY, not in the number above; '
                         'work-shaped but contested (f0154c2ecc30: quiet runs read as live work)'
                         % (_t, separate_counts.get(_t, 0)))
        if not open_items:
            lines.append('  (nothing open owned by or assigned to %s)' % who)
        elif board == 'full':
            lines.append('  --- open items ---')
            for t, st, uid, title in sorted(open_items):
                lines.append('  [%s/%s] %s — %s' % (t, st, uid, title))
        else:
            lines.append('  (item list withheld at boot; --board full prints it; the rendered board lives at boards/%s/)' % who)
        lines.append('  (owner/assigned_to == %s, open statuses only, excludes %s; derived per-machine index — state assertions read source)'
                      % (who, '/'.join(sorted(CLOSED_STATUSES))))
        lines += pipeline_run_freshness_lines()  # f0154c2ecc30: quiet runs read as live work
        return 'your work board (%s)' % who, lines

    # No --as given: studio-wide fallback, unchanged legacy shape (kept for
    # any caller that hasn't been updated to pass --as yet).
    counts = {}
    with open(idx) as fh:
        idx_lines = fh.readlines()
    for ln in idx_lines:
        try:
            e = json.loads(ln)
        except json.JSONDecodeError:
            continue
        t = e.get('type')
        if t in ('task', 'design-brief', 'pipeline', 'loop'):
            k = '%s/%s' % (t, e.get('status', e.get('state', '?')))
            counts[k] = counts.get(k, 0) + 1
    lines = ['  %s: %d' % (k, v) for k, v in sorted(counts.items())]
    lines.append('  (studio-wide, no --as given; pass --as <agent> for your own open-items board — derived per-machine index; FIND-grade for discovery)')
    return 'work management (counts by type/status, studio-wide)', lines


def pipeline_run_freshness_lines():
    """f0154c2ecc30 (talos-t86, Mike-directed 2026-09-19): open-and-quiet pipeline runs
    read as live work on every board. One loud line separating them, from the promoted
    read-only census (tool tropo-pipeline-run-freshness.py, T86's logic verbatim).
    Runs are never written — visibility only, per the task and f015053eb8c7 §384."""
    import subprocess as _sp
    try:
        # --studio-root is named: the census defaults to the folder status happens to be run from.
        r = _sp.run([_sys.executable, _os.path.join(ROOT, 'vault', 'tools',
                                                    'tropo-pipeline-run-freshness.py'), '--json',
                     '--studio-root', str(ROOT)],
                    capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            said = (r.stderr.strip() or r.stdout.strip()).splitlines()
            return ['  pipeline runs: freshness UNAVAILABLE (exit %d: %s) — NOT an all-clear'
                    % (r.returncode, said[-1][:120] if said else 'it said nothing')]
        rows = json.loads(r.stdout)
        if not rows:
            return ['  pipeline runs: none in this Studio']
        buckets = {}
        for row in rows:
            buckets[row.get('bucket')] = buckets.get(row.get('bucket'), 0) + 1
        stale, recent = buckets.get('OPEN-STALE', 0), buckets.get('OPEN-RECENT', 0)
        if stale:
            return ['  pipeline runs: %d open-LIVE (active <30d) | %d open-QUIET 30d+ — the quiet ones READ AS LIVE WORK on boards; census-only, nothing closed (f0154c2ecc30)'
                    % (recent, stale)]
        return ['  pipeline runs: %d open, all active within 30d — no quiet-30d+ runs' % recent]
    except Exception as exc:  # noqa: BLE001 — status never goes down on this
        return ['  pipeline runs: freshness UNAVAILABLE (%s) — NOT an all-clear' % type(exc).__name__]


GENESIS_CURE = 'python3 vault/tools/tropo-rebuild-index.py --apply --vault-path .'



def section_pinned_evidence(root=None):
    """Has any emit written over drifted pinned evidence?

    The other half of f015007cf0c6 item 2, required by metis-g141 as the
    condition of her yes, and she is right about why. Turning the emit's
    refusal into a warning removed the thing that actually caught drift within
    fourteen minutes: the bus stopping. The stderr banner alone does not
    replace it, because real callers (`tropo-close-dev.py`, `tropo-archive.py`)
    run the emitter with capture_output and print stderr ONLY on a nonzero
    return code — which the change makes zero.

    So drift is RECORDED, and this is where it is read: the surface every agent
    already runs at boot. Warn-safe and unmissable, rather than warn-safe and
    inaudible — a smoke alarm nobody can hear is not one (f015eb797361).
    """
    root = root or ROOT
    lines = []
    if not _ops_log_present(root):
        return ('pinned evidence', lines)
    try:
        all_rows, _bad = _ops_rows(root)
    except OSError as exc:
        lines.append('  [WARN] pinned evidence: could not read the ops log (%s)' % exc)
        return ('pinned evidence', lines)
    rows = [r for r in all_rows if r.get('event') == 'drift_detected']
    if not rows:
        return ('pinned evidence', lines)
    # Only the current state matters: if the evidence is intact NOW, past drift
    # is history and saying otherwise would train readers to ignore this line.
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            '_ei_for_status', os.path.join(root, 'vault', 'tools', 'lib', 'event_identity.py'))
        _ei = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_ei)
        _ei.load_cutover_marker(__import__('pathlib').Path(root))
        lines.append('  [ok     ] pinned evidence: intact now (%d historical drift event(s) in the ops log)'
                     % len(rows))
    except Exception as exc:  # noqa: BLE001 — any failure here is the WARN case
        last = rows[-1]
        lines.append('  [WARN] PINNED EVIDENCE IS DRIFTED RIGHT NOW — emits are still being written')
        lines.append('         last drift recorded %s: %s' % (last.get('at'), str(last.get('result'))[:150]))
        lines.append('         current: %s' % str(exc)[:150])
        lines.append('         cure: restore the drifted file to its marker-pinned bytes '
                     '(git log --format="%h %s" -- <path>, then git checkout <prior> -- <path>)')
    return ('pinned evidence', lines)


#: How far back a refused or failed auto_emit stays on the boot report. There is
#: no "intact now" to re-check, as there is for pinned evidence — an event that
#: was not written stays unwritten — so the line ages out instead.
AUTO_EMIT_WINDOW_DAYS = 7


def section_auto_emit(root=None, now=None):
    """Did any substrate gesture finish WITHOUT its event landing?

    f0152aba5a10 AC2. `auto_emit` never raises, and real callers discard its
    stderr, so a refused or failed emit is recorded in the studio-ops log by
    `.tropo/scripts/lib/event_emitter.py` and READ HERE — the recorder without
    this reader would be a declared primitive with no caller.

    Three answers that must never look alike: none in the window (said out
    loud), some (WARN, with the latest), and could-not-read (WARN, different
    words). Silence is not one of them.
    """
    root = root or ROOT
    now = now or NOW
    title = 'auto-emit'
    if not _ops_log_present(root):
        return (title, ['  [WARN] auto-emit: no studio-ops log to read, so refused or failed '
                        'emits CANNOT be reported (not the same as none)'])
    cutoff = now - dt.timedelta(days=AUTO_EMIT_WINDOW_DAYS)
    rows = []
    try:
        for row in _ops_rows(root)[0]:
            if not str(row.get('event', '')).startswith('auto_emit_'):
                continue
            try:
                at = dt.datetime.strptime(row.get('at', ''), '%Y-%m-%dT%H:%M:%SZ').replace(
                    tzinfo=dt.timezone.utc)
            except Exception:  # noqa: BLE001
                continue
            if at >= cutoff:
                rows.append(row)
    except OSError as exc:
        return (title, ['  [WARN] auto-emit: could not read the ops log (%s), so refused or '
                        'failed emits CANNOT be reported' % exc])
    if not rows:
        return (title, ['  [ok     ] auto-emit: no refused or failed emits in the last %d days'
                        % AUTO_EMIT_WINDOW_DAYS])
    kinds = {}
    for r in rows:
        kind = str(r.get('event'))[len('auto_emit_'):]
        kinds[kind] = kinds.get(kind, 0) + 1
    last = rows[-1]
    return (title, [
        '  [WARN] %d substrate gesture(s) in the last %d days finished WITHOUT a gated event: %s'
        % (len(rows), AUTO_EMIT_WINDOW_DAYS,
           ', '.join('%s %d' % (k, kinds[k]) for k in sorted(kinds))),
        '         latest %s: %s' % (last.get('at'), str(last.get('result'))[:170]),
    ])


def section_identity(root=None):
    """v1.95 Spine A AC2(b) (f015de6b3a18): ONE [WARN] line naming the cure when
    the studio-identity manifest is absent or malformed; explicit OK when present.
    Mike's premise at the walk was that every boot already ran this script and
    would see the identity; neither boot path invoked it (activate.md: zero
    hits; the playbook: one prose mention). Both paths now carry a numbered
    step that runs it (activate.md 0d; 99341618 Step 0.0d). The reader is the
    mint tool's own — one definition of "well-formed manifest"."""
    root = root or ROOT
    lines = []
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            '_tropo_mint_id_for_status', os.path.join(root, 'vault', 'tools', 'tropo-mint-id.py'))
        _mint = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mint)
    except Exception as exc:  # noqa: BLE001 — the reader itself could not load
        lines.append('  [WARN] studio identity: could not load the manifest reader (%s: %s)'
                     % (type(exc).__name__, exc))
        return ('studio identity', lines)
    try:
        _mint.read_studio_identity(__import__('pathlib').Path(root))
    except _mint.StudioIdentityError as exc:
        lines.append('  [WARN] studio identity: %s' % exc)
        lines.append('         cure: %s  (first-boot genesis mints .tropo/studio-identity.md and the '
                     'starter vault-entity; Po runs it at her first greeting — ask her by name)'
                     % GENESIS_CURE)
    except Exception as exc:  # noqa: BLE001
        lines.append('  [WARN] studio identity: reader failed (%s: %s)' % (type(exc).__name__, exc))
    else:
        lines.append('  [OK] studio identity: present and valid')
    return ('studio identity', lines)


def section_meta():
    lines = []
    vpath = os.path.join(ROOT, '.tropo', 'version.md')
    v = open(vpath).read().strip() if os.path.exists(vpath) else '?'
    lines.append('  studio version: %s' % v)
    pend = os.path.join(ROOT, 'vault', 'updates', 'pending')
    real = [f for f in os.listdir(pend) if not f.startswith('.')] if os.path.isdir(pend) else []
    lines.append('  pending updates: %d' % len(real))
    pp = os.path.join(ROOT, '.tropo', 'publish-pending.json')
    if os.path.exists(pp):
        d = json.load(open(pp))
        lines.append('  publish marker: %s %s (%s)' % (d.get('version'), d.get('publish_state'), 'quiet' if d.get('publish_state') in ('live', 'deferred-by-mike') else 'ATTENTION'))
    # Boot-derivation freshness. argus-a167, 2026-09-02.
    #
    # The established-agent fast-path tells every booting agent to SKIP the full
    # Tier 1 + Tier 2 reads "when the gate is green -- the validator's last run
    # is the signal". Nothing at boot read that signal. Agents were deciding
    # whether to skip two reads on the strength of a check nobody ran; the only
    # way to see it was to hand-import the validator, which is what argus-a167
    # did at his own Group 0 rather than trust the instruction.
    #
    # A declared primitive with no caller, sitting inside the boot contract that
    # names it. Surfaced independently by talos-t60 at his own boot the same day,
    # who proposed exactly this row. One line, in the tool agents already run at
    # Group 3, so the signal the contract cites actually exists.
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location(
            '_tv', os.path.join(ROOT, 'vault', 'tools', 'tropo-validate.py'))
        _tv = _ilu.module_from_spec(_spec)
        import sys as _sys
        _sys.path.insert(0, os.path.join(ROOT, 'vault', 'tools'))
        _spec.loader.exec_module(_tv)
        import pathlib as _pl
        _f, _checked, _defects = _tv.check_boot_derivation_fresh(_pl.Path(ROOT))
        if _defects:
            lines.append('  boot derivations: %d/%d DRIFTED -- fall back to the FULL Tier 1 + Tier 2 reads' % (_defects, _checked))
            for _line in _f[:3]:
                lines.append('    %s' % _line[:150])
        else:
            lines.append('  boot derivations: %d/%d fresh (fast-path skip of Tier 1+2 is legitimate)' % (_checked, _checked))
    except Exception as _e:
        # Never fail the status run on this. An unreadable gate is reported as
        # unknown, not as green -- silence here would recreate the defect.
        lines.append('  boot derivations: UNKNOWN (%s) -- treat as RED, do the full reads' % type(_e).__name__)

    return 'studio metadata', lines


# f0159658133f. Steps of .github/workflows/candidate.yml that run BEFORE the lane looks at the commit's code: the runner and
# its toolchain. A red here says something about the lane's environment, never about HEAD. Matched by prefix; a test pins every
# name here to a real step of the workflow, so a rename cannot leave this reading as "not setup" forever.
CANDIDATE_SETUP_STEPS = ('Check out', 'Python at the studio', 'Install declared', 'Preflight')
CANDIDATE_BUILD_STEP = 'Build the candidate box from HEAD'


def candidate_run_steps(run_id):
    """The lane's steps for one run, in order, as ([{'name', 'conclusion'}], '') or (None, why). Never raises."""
    import subprocess as _sp
    if not run_id:
        return None, 'no run id'
    try:
        out = _sp.run(['gh', 'run', 'view', str(run_id), '--json', 'jobs'],
                      cwd=ROOT, capture_output=True, text=True, timeout=8)
        if out.returncode != 0:
            why = (out.stderr or out.stdout or 'gh run view failed').strip().splitlines()
            return None, (why[-1] if why else 'gh run view failed')[:60]
        steps = []
        for job in (json.loads(out.stdout or '{}').get('jobs') or []):
            for step in (job.get('steps') or []):
                steps.append({'name': str(step.get('name') or ''), 'conclusion': str(step.get('conclusion') or '')})
        return steps, ''
    except Exception as _e:
        return None, type(_e).__name__


def candidate_red_sentence(steps, why, url):
    """The one sentence under a red nightly: where the run died, never more than that tells.

    The old sentence, "the box did not build clean from HEAD", was printed for every red run, including 15 in a row that died at
    the Python setup step in 45 seconds and never looked at the code. A death before the code was read is the lane's
    environment; a death at the gates or the build is a verdict on the commit; steps that cannot be read claim neither."""
    if steps is None:
        return ('     the lane failed; which step failed could not be read (%s), so this is not yet a verdict on the commit. %s'
                % (why or 'unknown', url)).rstrip()
    failed = [s for s in steps if s.get('conclusion') == 'failure']
    if not failed:
        return '     no step is recorded as failed, so this is not a verdict on the commit. %s' % url
    name = failed[0]['name']
    if name.startswith(CANDIDATE_SETUP_STEPS):
        return ('     the lane stopped at its setup step "%s" before it looked at the code: the runner or its toolchain, '
                'not a verdict on this commit. %s' % (name, url)).rstrip()
    return '     the box did not build clean from HEAD: step "%s" failed. %s' % (name, url)


def read_rehearsal_report(run_id, head_sha, run=None):
    """The trigger's report the candidate lane kept for one run, or (None, why).

    F1 step 12 (tool f015ac52dc20). The lane uploads `candidate-rehearsal-<sha>`
    holding `report.json`, the JSON `tropo-candidate-rehearsal.py evaluate`
    printed on that run. `run` is the subprocess runner, injectable so the
    reader is testable with no GitHub in reach; every failure is a reason the
    caller prints, never a verdict it infers.
    """
    import subprocess as _sp
    import tempfile as _tf
    run = run or _sp.run
    if not run_id or not head_sha:
        return None, 'run id or head sha unknown'
    with _tf.TemporaryDirectory(prefix='candidate-rehearsal-') as tmp:
        try:
            out = run(['gh', 'run', 'download', str(run_id), '-n',
                       'candidate-rehearsal-%s' % head_sha, '-D', tmp],
                      cwd=ROOT, capture_output=True, text=True, timeout=20)
        except Exception as _e:
            return None, type(_e).__name__
        if out.returncode != 0:
            why = (out.stderr or out.stdout or 'gh run download failed').strip().splitlines()
            return None, (why[-1] if why else 'gh run download failed')[:80]
        p = os.path.join(tmp, 'report.json')
        if not os.path.exists(p):
            return None, 'artifact carries no report.json'
        try:
            with open(p) as fh:
                return json.load(fh), ''
        except Exception as _e:
            return None, 'report.json unreadable (%s)' % type(_e).__name__


def rehearsal_line(report, why=''):
    """One morning-signal line from the trigger's closed vocabulary (F1 §6).

    EXECUTED and REUSED read ok; ACTION_REQUIRED and PENDING_RETURN are open
    states and carry their next action; REFUSED is loud; an absent or
    unreadable report is NOT REPORTED and is never read as done. There is no
    default green: a status this line does not know is printed as itself with
    its next action, which is the vocabulary's own rule — no silent success.

    One case is said quietly (f0159e57fd79): a nightly build, which has no
    release run and never enables agent execution. Its rehearsal is owed at a
    release's adoption, so a daily ACTION REQUIRED asked for nothing anyone
    could do. Any other reason, or a release run, stays loud.
    """
    if not isinstance(report, dict) or not report:
        return ('  candidate rehearsal: NOT REPORTED (%s) -- the lane kept no trigger '
                'report; the rehearsal is unrun until a report says otherwise'
                % (why or 'no artifact'))
    status = str(report.get('status') or 'UNKNOWN')
    mode = str(report.get('mode') or '?')
    nxt = str(report.get('next_action') or report.get('cure') or report.get('message') or '').strip()
    nxt = nxt.split('. ')[0].rstrip('.')
    if status in ('EXECUTED', 'REUSED'):
        attempt = (' (attempt %s)' % report['attempt_id']) if report.get('attempt_id') else ''
        return '  candidate rehearsal: ok -- %s on the %s lane%s' % (status, mode, attempt)
    if status == 'REFUSED':
        return '  candidate rehearsal: !! REFUSED (%s) -- %s' % (
            report.get('reason') or '?', nxt or 'see the lane')
    detail = report.get('host_detail')
    if (status == 'ACTION_REQUIRED' and mode == 'UNCLASSIFIED'
            and isinstance(detail, dict) and detail.get('reason') == 'execution-not-enabled'):
        return ("  candidate rehearsal: not run on nightly builds -- owed at a release's "
                "adoption, on Mike's word")
    return '  candidate rehearsal: %s on the %s lane -- %s' % (
        status.replace('_', ' '), mode, nxt or 'see the lane')


def section_nightly():
    """The candidate lane's last result, in the surface Mike already reads.

    Wired 2026-09-07 by metis-g124 at Mike's word: "wire it into my morning
    signal". The lane (.github/workflows/candidate.yml, ruling record
    f015e0581314) builds the box from HEAD every night and reports. Before this
    row, its only surface was the GitHub Actions tab -- a developer page the
    founder has no reason to open, which makes a failing nightly a check nobody
    sees, which is worth nothing. That is risk 3 of the four named when the lane
    shipped, and this closes it.

    Offline-safe by the update-discovery pattern: any failure to reach GitHub is
    reported as UNKNOWN, never as green. A nightly we could not read is not a
    nightly that passed.
    """
    lines = []
    _creds_ok = False

    # DAILY GATE, not per-boot. metis-g124 measured the first version of this
    # section at 1.6-2.5s on the happy path but up to ~37s worst case (a slow,
    # not-dead network hitting both timeouts) -- imposed on EVERY agent boot,
    # for two facts that change once a day. That is the boot-overhead waste
    # OP-1's corollary names, added by the person who spent the day cutting it.
    #
    # Cached by the studio's own established pattern: the dated flag that
    # update-discovery has used since v1.79. First agent of the day pays ~2s and
    # writes the cache; every later boot reads it for nothing. .tropo/flags/ is
    # gitignored (machine-local state, task f0155dd8ab09), so the cache never
    # travels and never lies about another machine.
    # A DATE-keyed cache has a hole: boot at 06:00Z, cache green, the nightly
    # then fails at 07:00Z, and every boot that day reads green. So the cache
    # carries its own timestamp and expires after three hours -- staleness is
    # bounded to less than the gap between nightly runs, and a busy day pays a
    # couple of extra seconds rather than showing a stale all-clear.
    _cache = os.path.join(ROOT, '.tropo', 'flags', 'nightly-status.json')
    _TTL_H = 3
    # The live-channel verdict belongs to the installed version. Read it before
    # cache admission so an upgrade cannot inherit the previous version's green.
    try:
        with open(os.path.join(ROOT, '.tropo', 'version.md')) as _fh:
            _version = _fh.read()
    except (OSError, UnicodeError):
        _version = None
    _v = _version.strip().lstrip('v') if _version is not None else ''
    if os.path.exists(_cache):
        try:
            with open(_cache) as _fh:
                _c = json.load(_fh)
            _at, _ = parse_at(_c.get('at', ''))
            if (_at and 0 <= (NOW - _at).total_seconds() < _TTL_H * 3600
                    and 'version' in _c and _c['version'] == _version):
                return 'nightly candidate lane', _c['lines'] + [
                    '  (cached %s; refreshes after %dh)' % (since(_at, NOW), _TTL_H)]
        except Exception:
            pass  # an unreadable or expired cache is a miss, never a verdict

    try:
        import subprocess as _sp
        # MAIN'S RUNS ONLY (talos-t94, f015302aa06b). Without --branch, the newest run on
        # ANY branch stood in for main's nightly: a green dispatch on a test branch hid a
        # red main (four such dispatches on t83/session-two, 2026-09-18), and a
        # deliberately red one, which is how a lane change is tested, would tell every
        # agent the box did not build from HEAD.
        out = _sp.run(
            ['gh', 'run', 'list', '--workflow=candidate.yml', '--branch', 'main', '--limit', '1',
             '--json', 'conclusion,status,createdAt,headSha,url,event,databaseId'],
            cwd=ROOT, capture_output=True, text=True, timeout=8)
        if out.returncode != 0:
            raise RuntimeError((out.stderr or 'gh failed').strip().splitlines()[0][:80])
        runs = json.loads(out.stdout or '[]')
        if not runs:
            lines.append('  candidate lane: NEVER RUN -- the nightly has no history yet')
        else:
            r = runs[0]
            concl = r.get('conclusion') or r.get('status') or 'unknown'
            # parse_at returns (datetime, kind); take the datetime, and keep '?'
            # when it could not be parsed rather than inventing a time.
            _t, _kind = parse_at(r.get('createdAt', ''))
            when = since(_t, NOW) if _t else '?'
            sha = (r.get('headSha') or '')[:9]
            if concl == 'success':
                lines.append('  candidate lane: ok -- last build green %s (commit %s)' % (when, sha))
            elif concl in ('in_progress', 'queued', 'waiting'):
                lines.append('  candidate lane: %s (started %s; commit %s)' % (concl, when, sha))
            else:
                # The loud warn line. Mike, 2026-08-29: "read what is past due and
                # then warn me loudly."
                lines.append('  candidate lane: !! %s %s on commit %s'
                             % (str(concl).upper(), when, sha))
                # f0159658133f: say where the run died, not that the box "did not build clean" when the build never ran.
                _steps, _why = candidate_run_steps(r.get('databaseId'))
                lines.append(candidate_red_sentence(_steps, _why, r.get('url') or ''))
            # F1 step 12: the trigger's answer for this run, from the artifact the
            # lane kept. Read after the build line so a red build still says what
            # the rehearsal's state is; a missing report is NOT REPORTED, never ok.
            _rep, _why = read_rehearsal_report(r.get('databaseId'), r.get('headSha') or '')
            lines.append(rehearsal_line(_rep, _why))
    except Exception as _e:
        lines.append('  candidate lane: UNKNOWN (%s) -- could not reach GitHub; '
                     'treat as unchecked, never as green' % type(_e).__name__)

    # The credential half of the fire preconditions, checked HERE and not in CI.
    #
    # metis-g124, 2026-09-07: two of the eleven fire preconditions need secrets
    # (the Supabase key, a token for the release org). Running them in the
    # nightly would mean copying a production secret into GitHub Actions for a
    # check whose answer is almost always yes. Declined: the value is knowing a
    # key exists, the cost is a second system holding it. This machine already
    # has them, so the same fact costs nothing here.
    #
    # Names only. No value, no length, no prefix is ever printed.
    try:
        env_file = os.path.join(ROOT, 'tropo-app', '.env.local')
        need = ('NEXT_PUBLIC_SUPABASE_URL', 'SUPABASE_SECRET_KEY')
        if not os.path.exists(env_file):
            lines.append('  fire credentials: NOT FOUND at tropo-app/.env.local '
                         '-- a fire would refuse on fire-supabase-credentials')
        else:
            present = set()
            with open(env_file) as fh:
                for ln in fh:
                    k = ln.split('=', 1)[0].strip()
                    if k in need and ln.split('=', 1)[-1].strip():
                        present.add(k)
            missing = [k for k in need if k not in present]
            if missing:
                lines.append('  fire credentials: !! MISSING %s -- a fire would refuse'
                             % ', '.join(missing))
            else:
                lines.append('  fire credentials: ok -- both Supabase keys present (names only, never read)')
                _creds_ok = True
    except Exception as _e:
        lines.append('  fire credentials: UNKNOWN (%s) -- unchecked, never assume present'
                     % type(_e).__name__)

    # Can a customer still fetch what we published?
    #
    # This ran in CI for one hour on 2026-09-07 before its first run proved it
    # needs the Supabase key, which CI does not have and should not be given.
    # It lives here instead, where the credentials already are. Guarded: no
    # credentials means SKIPPED with the reason named, never a silent pass and
    # never a red line on a machine that was never going to be able to check.
    if _creds_ok:
        try:
            import subprocess as _sp2
            if _v:
                _o = _sp2.run(['python3', os.path.join(ROOT, 'vault', 'tools',
                                                       'tropo-publish-release.py'),
                               'verify-channel', '--version', _v],
                              cwd=ROOT, capture_output=True, text=True, timeout=12)
                if _o.returncode == 0:
                    lines.append('  live channel: ok -- v%s named current, every customer-facing url resolves' % _v)
                else:
                    _why = ((_o.stderr or '') + '\n' + (_o.stdout or '')).strip().splitlines()
                    _why = next((l.strip() for l in _why if 'RED' in l or 'error' in l.lower()), 'see verify-channel')
                    lines.append('  live channel: !! RED for v%s -- %s' % (_v, _why[:110]))
            else:
                lines.append('  live channel: UNKNOWN (installed version unavailable) -- unchecked')
        except Exception as _e:
            lines.append('  live channel: UNKNOWN (%s) -- unchecked' % type(_e).__name__)
    else:
        lines.append('  live channel: skipped (no credentials on this machine to read the manifest)')

    try:
        os.makedirs(os.path.dirname(_cache), exist_ok=True)
        with open(_cache, 'w') as _fh:
            json.dump({'at': NOW.isoformat(), 'version': _version, 'lines': lines}, _fh)
    except Exception:
        pass  # an unwritable cache costs a repeat check, never a wrong answer

    return 'nightly candidate lane', lines


def section_bus():
    """F1: content ordering only. Scan every stream file's tail for broadcast
    lines, rank by event time (content), take 5. No mtimes anywhere."""
    found = []
    sdir = os.path.join(ROOT, 'vault', 'events', 'streams')
    for fname in os.listdir(sdir):
        fp = os.path.join(sdir, fname)
        try:
            with open(fp) as f:
                tail = f.readlines()[-50:]
        except OSError:
            continue
        for ln in tail:
            if '"tropo.broadcast.crew"' in ln:
                try:
                    e = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                found.append((e.get('time', ''), e.get('data', {}).get('headline') or ''))
    found.sort(key=lambda x: x[0], reverse=True)
    lines = ['  %s %s' % (t[:16], h[:100]) for t, h in found[:5]]
    if not lines:
        lines = ['  (no crew broadcasts found in bounded scan)']
    return 'recent bus digest (last 5 broadcasts, content-ordered)', lines


def attention_ids(attention):
    return sorted('%s:%s' % (r, b) for r, b in attention)


def attention_key(attention):
    return hashlib.sha256('|'.join(attention_ids(attention)).encode()).hexdigest()[:16]


def decide_emit(attention, prev_ids, prev_key):
    """v0.3: emit only when a NEW identity (runner:bucket) enters the attention
    set. An item leaving — a loop turning green, a hold lifted — is not attention
    and must not wake every executive's drain. Returns (emit, reason, new_ids).
    prev_ids is the identity list the last status_check recorded; a legacy
    record carries only attention_key, so that one transition falls back to
    key inequality (the v0.2 rule) rather than guessing."""
    ids = attention_ids(attention)
    if not ids:
        return False, 'nothing needing attention', []
    if prev_ids is None:
        if prev_key is None:
            return True, 'first run', ids
        return (attention_key(attention) != prev_key), 'legacy record: key compare', ids
    new = sorted(set(ids) - set(prev_ids))
    if new:
        return True, 'new: %s' % ', '.join(new), new
    return False, 'deduped — no new identity entered the attention set (%d carried)' % len(ids), []


def emit_broadcast(attention, key, new_ids=None):
    if not attention:
        return None, 'broadcast: none emitted (nothing needing attention)'
    new_txt = ('NEW %s; ' % ', '.join(new_ids)) if new_ids else ''
    body = {
        'category': 'ops', 'severity': 'flash',
        'headline': 'STUDIO-OPS ATTENTION REPORT (tropo-studio-status, key %s): %s%s' % (key, new_txt, ', '.join('%s (%s)' % a for a in attention)),
        'body': 'Deterministic boot check per design brief 756a70a9. Report and fail loudly; no action taken. Dispatch on Mike word only; decision-class items belong on the decision board.',
    }
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, 'vault', 'tools', 'tropo-emit-event.py'),
         '--source-uid', TOOL_UID, '--source', '/tools/tropo-studio-status',
         '--type', 'tropo.broadcast.crew', '--lifecycle', 'ephemeral',
         '--data', json.dumps(body)],
        capture_output=True, text=True)
    ok = r.returncode == 0
    msg = 'broadcast: EMITTED %s' % (json.loads(r.stdout).get('id', '?') if ok and r.stdout.strip().startswith('{') else '?') if ok \
        else 'broadcast: EMIT FAILED (warn-safe; will retry next boot — key NOT advanced) :: %s' % r.stderr.strip()[:100]
    return ok, msg


def roadmap_advisory_lines(root=None):
    """Display-only roadmap lines for the studio-wide work section.

    R1 contract f015bc9a82a5 §5. Everything about this helper is constrained
    by one sentence: "This helper does not write events/logs, invoke emit, or
    change exit status."

    So it returns lines and nothing else. It is appended to the work section
    AFTER the signature, attention and emit decisions are computed, which is
    what keeps a roadmap-only change from moving the persisted signature, the
    nightly cache or the status-check payload. It is never injected inside
    section_nightly, whose output is cached and called on every invocation.

    "No roadmap" and "zero drift" are both SILENT -- the contract's own words,
    and the reason this returns an empty list rather than a reassuring line.
    An advisory that speaks when there is nothing to say trains people to skip
    it. But a duplicate or unreadable roadmap DOES speak, because pretending
    an unperformed check was all-clear is the failure this whole lane exists
    to end.

    Any unexpected failure degrades to a named warning rather than taking the
    status report down: status is read-only reporting, and a broken advisory
    must never be the reason a founder cannot see his Studio.
    """
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from lib import roadmap as _roadmap
        root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]

        selection = _roadmap.select_active_roadmap(root)
        lines = []

        for warning in selection.warnings:
            lines.append('  [roadmap] WARN %s' % warning)

        if not selection.has_roadmap:
            return lines          # no roadmap is normal, and silent

        drift = _roadmap.compute_drift(root, selection)
        if not drift:
            return lines          # zero drift is silent

        # Four DISTINCT observations. Protected divergence is intentional and
        # is never presented as a broken writer.
        for uid, release in drift.outside_horizon:
            lines.append('  [roadmap] labelled %s, which is not on the horizon: %s' % (release, uid))
        for uid, release in drift.unplaced_labelled:
            lines.append('  [roadmap] labelled %s but never placed: %s' % (release, uid))
        for uid, label, row in drift.label_mismatch:
            lines.append('  [roadmap] label %s disagrees with row %s: %s (writer drift)' % (label, row, uid))
        for uid, label, row in drift.protected_divergence:
            lines.append('  [roadmap] protected %s: label %s, row %s — intentional divergence, not a failed write' % (uid, label, row))
        lines.append('  [roadmap] advisory only; nothing here changes status or exit code')
        return lines
    except Exception as exc:  # noqa: BLE001 - never take the status report down
        return ['  [roadmap] WARN advisory unavailable (%s: %s); '
                'this is NOT an all-clear' % (type(exc).__name__, exc)]


def release_page_lines(root=None):
    """AC7 of dev-spec f015075f4be2: ONE line while any release page is stale, unavailable
    or unconfigured, naming how many and the command; nothing when every page is current.

    Display-only, like roadmap_advisory_lines: it reads the pages' sidecars (the adapter's
    read-only release_states), writes nothing, and is added AFTER the signature, attention
    and emit decisions, so a page's state never moves them or the exit code. A status that
    cannot be read says so; silence is reserved for "every page is current"."""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from lib import release_board_refresh as _pages
        root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]
        states = _pages.release_states(root)
    except Exception as exc:  # noqa: BLE001 - never take the status report down
        return ['  [release pages] WARN status unavailable (%s: %s); this is NOT an all-clear'
                % (type(exc).__name__, exc)]
    waiting = [entry for entry in states if entry.get('state') != 'current']
    if not waiting:
        return []
    counts = {}
    for entry in waiting:
        counts[entry.get('state') or 'unknown'] = counts.get(entry.get('state') or 'unknown', 0) + 1
    return ['  [release pages] %d not current (%s); see: python3 vault/tools/tropo-render-roadmap.py '
            '--releases-status; repair: python3 vault/tools/tropo-render-roadmap.py --refresh-releases'
            % (len(waiting), ', '.join('%d %s' % (n, state) for state, n in sorted(counts.items())))]


def root_guidance_lines(root=None):
    """The root CLAUDE.md and AGENTS.md advisory: one line per file whose project-filing block is
    missing or outdated, and where the owner's agent finds the edit; nothing when both are current.

    Read-only and local, so it reports in an offline Studio and in one already on the current
    release. Added after the signature, attention and emit decisions, like release_page_lines, so
    it moves none of them or the exit code. It never edits a root file."""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from lib import root_guidance as _root_guidance
        root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]
        return _root_guidance.advisory_lines(root)
    except Exception as exc:  # noqa: BLE001 - never take the status report down
        return ['  [WARN] root guidance could not be checked (%s: %s); this is NOT an all-clear'
                % (type(exc).__name__, exc)]


def unfiled_files_lines(root=None, actor=None):
    """The unfiled-files warning: one entry per project whose folder holds files nobody has filed, each with the
    one command that files them (`tropo-project.py --as <actor> continue "<project>"`); nothing when there are none.

    Read-only and local (it walks project folders and looks for each file's companion record; it never files, moves
    or writes anything), so it reports offline. Added after the signature, attention and emit decisions, like
    root_guidance_lines, so it moves none of them or the exit code."""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from lib import unfiled_files as _unfiled_files
        root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]
        return _unfiled_files.advisory_lines(root, actor)
    except Exception as exc:  # noqa: BLE001 - never take the status report down
        return ['  [WARN] unfiled files could not be checked (%s: %s); this is NOT an all-clear'
                % (type(exc).__name__, exc)]


def readable_flag_lines(root=None):
    """The readable-filenames switch warning (task f01566e2bc2a, slice 5): one line when the switch
    file is in a problem state (legacy-on, future-schema, malformed, unreadable), naming the file,
    what it means for new records and the exact command; nothing for absent, on, off or legacy-off.

    Read-only, through the one parser (lib/governed_path.read_readable_flag), so it says what the
    writers do. Added after the signature, attention and emit decisions, like unfiled_files_lines,
    so it moves none of them or the exit code. A warning, never a block."""
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        from lib import governed_path as _gp
        root = pathlib.Path(root) if root else pathlib.Path(__file__).resolve().parents[2]
        warning = _gp.readable_flag_warning(_gp.read_readable_flag(root))
    except Exception as exc:  # noqa: BLE001 - never take the status report down
        return ['  [WARN] the readable-filenames switch could not be checked (%s: %s); this is NOT an all-clear'
                % (type(exc).__name__, exc)]
    return ['  [WARN] ' + warning] if warning else []


def signature_sections(sections):
    """Drop nightly display ages without hiding verdicts, commits or errors."""
    result = {}
    for title, lines in sections:
        if title == 'studio-ops schedule state':
            continue
        if title == 'nightly candidate lane':
            lines = [
                re.sub(r'\b\d+[hd] ago\b|today \(date precision\)', '<age>', line)
                if line.startswith('  candidate lane:') and 'UNKNOWN' not in line else line
                for line in lines if not line.startswith('  (cached ')
            ]
        result[title] = lines
    return result


def _guarded(name, section, *args):
    """One section that can never take the report down: a section that cannot run says
    so in its own lines. Only the uninitialised report uses this, because a fresh box is
    exactly where a section's inputs (an index, a git history, a network) may be absent."""
    try:
        result = section(*args)
        return result[0], result[1]
    except Exception as exc:  # noqa: BLE001 -- the report must complete and say what failed
        return name, ['  [WARN] %s unavailable (%s: %s)' % (name, type(exc).__name__, str(exc)[:140])]


def report_uninitialised(args):
    """The status of a Studio whose studio-ops roster does not exist (f01586c9cc99).

    Everything that does not depend on the ops schedule still reports: identity first
    (as it always has, so Po's Step 0d completes on a fresh box), then crew, git, disk,
    work, metadata, the nightly lane, pinned evidence, auto-emit and the bus. Nothing
    is written: no ops row, no broadcast, no status-check, because a report must not
    initialise the substrate by side effect, and exit is 0 (not initialised is a state,
    not a failure). The FATAL floor stays for a roster that exists and was emptied or
    corrupted: silence is never all-clear THERE."""
    why = '%s absent' % (OPS if not os.path.isdir(OPS) else ROSTER)
    id_title, id_lines = _guarded('studio identity', section_identity)
    sections = [
        (id_title, id_lines),
        ('studio-ops schedule state', [
            '  [WARN] studio-ops substrate not initialised (%s) -- expected on a fresh '
            'Studio; the ops loops create it' % why]),
        _guarded('crew', section_crew),
        _guarded('git state', section_git),
        _guarded('disk state', section_disk),
        _guarded('work management', section_work, args.as_agent, args.board),
        _guarded('studio metadata', section_meta),
        _guarded('nightly candidate lane', section_nightly),
        _guarded('pinned evidence', section_pinned_evidence),
        _guarded('auto-emit', section_auto_emit),
        _guarded('open requests', section_requests, args.requests),
        _guarded('recent bus digest', section_bus),
    ]
    _release_lines = release_page_lines(ROOT)       # f015075f4be2 AC7: present only when a page is not current
    if _release_lines:
        sections.append(('release pages', _release_lines))
    _root_lines = root_guidance_lines(ROOT)         # present only when a root file lacks the current block
    if _root_lines:
        sections.append(('root guidance', _root_lines))
    _unfiled_lines = unfiled_files_lines(ROOT, args.as_agent)  # a fresh Studio is this path: the warning must reach it
    if _unfiled_lines:
        sections.append(('unfiled files', _unfiled_lines))
    _flag_lines = readable_flag_lines(ROOT)         # a fresh Studio from the skeleton is this path
    if _flag_lines:
        sections.append(('readable filenames', _flag_lines))
    if args.json:
        print(json.dumps({'uninitialised': True, 'sections': {t: ls for t, ls in sections}}, indent=1))
        return 0
    print('=== tropo-studio-status (studio-ops NOT INITIALISED) === %s' % NOW.strftime('%Y-%m-%dT%H:%M:%SZ'))
    for title, lines in sections:
        if lines:
            print('\n%s' % title)
            print('\n'.join(lines))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-emit', action='store_true', help='dry run (no broadcast, no log write)')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--as', dest='as_agent', default=None,
                     help='agent slug (e.g. vela) — scopes the work-management section to open items owned by or assigned to this agent; omit for the studio-wide fallback')
    ap.add_argument('--board', choices=('counts', 'full'), default='counts',
                     help='counts (default, the boot shape) or full (every open item with its title)')
    ap.add_argument('--requests', choices=('oldest', 'full'), default='oldest',
                    help='oldest (default: the ten oldest open requests) or full (all of them, with ids)')
    args = ap.parse_args()

    # F7: empty substrate is FATAL — never a silent all-clear. But a FRESH BOX
    # has no studio-ops substrate by construction, and Po's Step 0d runs this
    # script on exactly that box to learn the Studio has no identity yet (v1.95
    # Spine A AC2b). Measured 2026-09-06 by argus-a172 on a HEAD candidate: the
    # floor fired first and the identity WARN never printed, so the arrival
    # walk's AC2b row failed on every honest box. The identity section runs
    # before the floor; the floor still returns 1.
    if not os.path.exists(ROSTER):
        # No roster means studio-ops was never initialised. That used to depend on
        # whether the FOLDER existed: absent was a WARN and a clean exit, present was
        # FATAL. But any runner that writes an ops row creates the folder (the boot's
        # own update-check does), so a Studio that had never been seeded flipped to
        # FATAL on every boot and printed nothing else (f01586c9cc99, MindBridge
        # v1.102.0). The roster is what makes a substrate initialised; its absence is
        # not corruption. A roster that EXISTS and is emptied, unreadable or without a
        # log still hits the floor below.
        return report_uninitialised(args)
    if not _ops_log_present():
        title, lines = section_identity()
        if lines:
            print(title)
            for line in lines:
                print(line)
        print('FATAL: studio-ops substrate missing (%s)' % OPS)
        return 1
    def identity_before_ops_error(message):
        title, lines = section_identity()
        print(title)
        for line in lines:
            print(line)
        print(message)
        return 1

    try:
        with open(ROSTER) as roster_file:
            roster = json.load(roster_file)
        rows, bad_lines = _ops_rows()
    except (OSError, ValueError) as exc:
        return identity_before_ops_error('FATAL: studio-ops substrate unreadable (%s: %s)' %
                                         (type(exc).__name__, exc))
    if not isinstance(roster, dict) or not roster.get('items'):
        return identity_before_ops_error(
            'FATAL: studio-ops roster has no items — emptied or corrupted; refusing to report all-clear')
    if not rows:
        return identity_before_ops_error(
            'FATAL: studio-ops log is empty — truncated or corrupted; refusing to report all-clear')

    try:
        sla, ops_lines, attention, _ = section_ops(roster, rows, bad_lines)
        # f015055e68c7: disk attention enters the SAME set the broadcast keys
        # on, computed before attention_key() below — a full disk becomes a
        # crew flash through the existing machinery, not a second emitter.
        _disk_title, _disk_lines, _disk_attention = section_disk()
        attention = attention + _disk_attention
        # f01594d2970e: a primary that cannot fast-forward enters the same set, so it reaches the crew broadcast and not only a git line
        attention = attention + primary_checkout()[1]
        sections = [
            ('studio-ops schedule state', ops_lines),
            section_crew(), section_git(), (_disk_title, _disk_lines), section_work(args.as_agent, args.board), section_meta(),
            section_nightly(), section_identity(), section_pinned_evidence(), section_auto_emit(), section_requests(args.requests),
            section_bus(),
        ]

        # F9: signature over SUBSTANCE with all growing quantities (ages, ago-text)
        # stripped — buckets and content only; presentation never enters the hash
        sig_core = {
            'ops_buckets': sorted('%s:%s' % (i['runner'], bucket_for(i, last_event_per_runner(rows), NOW)[0]) for i in roster['items']),
            'sections': signature_sections(sections),
        }
        sig = hashlib.sha256(json.dumps(sig_core, sort_keys=True).encode()).hexdigest()[:16]
        checks = [e for e in rows if e.get('runner') == 'tropo-studio-status' and e.get('event') == 'status_check']
        prev_sig = checks[-1].get('signature') if checks else None
        prev_key = checks[-1].get('attention_key') if checks else None
        prev_ids = checks[-1].get('attention_ids') if checks else None

        key = attention_key(attention)
        ids = attention_ids(attention)
        do_emit, why, new_ids = decide_emit(attention, prev_ids, prev_key)

        # §5 single insertion point. The signature, attention key and emit
        # decision above are already computed and are NOT revisited, so a
        # roadmap-only change cannot move them. Studio-wide only: the contract
        # forbids this advisory in --as output, where it would be a per-agent
        # nag about someone else's planning.
        if not args.as_agent:
            _advisory = roadmap_advisory_lines(ROOT)
            if _advisory:
                sections = [
                    (title, list(lines) + _advisory) if title.startswith('work management')
                    else (title, lines)
                    for title, lines in sections
                ]
        # f015075f4be2 AC7: the release pages' one line, in every mode (an agent booting
        # with --as sees it too), after the decisions above so it moves none of them.
        _release_lines = release_page_lines(ROOT)
        if _release_lines:
            sections = sections + [('release pages', _release_lines)]
        _root_lines = root_guidance_lines(ROOT)
        if _root_lines:
            sections = sections + [('root guidance', _root_lines)]
        _unfiled_lines = unfiled_files_lines(ROOT, args.as_agent)
        if _unfiled_lines:
            sections = sections + [('unfiled files', _unfiled_lines)]
        _flag_lines = readable_flag_lines(ROOT)
        if _flag_lines:
            sections = sections + [('readable filenames', _flag_lines)]
    except Exception as exc:  # read-only report preparation; never turn corrupt ops into silent identity
        return identity_before_ops_error('FATAL: studio-ops report failed (%s: %s)' %
                                         (type(exc).__name__, exc))
    if args.no_emit:
        emit_ok, bcast = None, 'broadcast: suppressed (--no-emit)'
    elif not do_emit:
        emit_ok, bcast = None, 'broadcast: none emitted (%s, key %s)' % (why, key)
    else:
        emit_ok, bcast = emit_broadcast(attention, key, new_ids)

    if args.json:
        print(json.dumps({'signature': sig, 'changed_since_last': sig != prev_sig,
                          'attention': attention, 'attention_key': key,
                          'unparseable_lines_skipped': bad_lines,
                          'sections': {t: ls for t, ls in sections}}, indent=1))
    else:
        print('=== tropo-studio-status (studio-ops v2.0, post-peer-review cures) === %s' % NOW.strftime('%Y-%m-%dT%H:%M:%SZ'))
        print(sla)
        print('state signature: %s%s' % (sig, '  (CHANGED since last look — substance)' if sig != prev_sig else ''))
        print(bcast)
        for title, lines in sections:
            if not lines:
                # a silent section is silent (AC2b: "nothing when present");
                # the title alone would read as a section that forgot to speak
                continue
            print('\n%s' % title)
            print('\n'.join(lines))
        if attention:
            print('\nSUGGESTION (relay to studio owner; do not act):')
            for r, b in attention:
                if r in ('disk-free', 'worktree-count'):
                    print('  - %s [%s]: see the disk state section — f015055e68c7;'
                          ' census names keeps/removes; REMOVAL IS MIKE-WORD-GATED' % (r, b))
                elif r == 'primary-checkout':
                    print('  - %s [%s]: see the git state section — f01594d2970e; the cure is "sync argo" (studio memory f0152e1c50f1),'
                          ' with the folder\'s agents told first' % (r, b))
                else:
                    print('  - %s [%s]: run on Mike word, or route if owned elsewhere (roster note)' % (r, b))

    if not args.no_emit:
        # F4: the attention key advances ONLY when the emit reached the bus;
        # a failed emit retries next boot instead of suppressing forever
        # THROUGH THE SHARD WRITER, NOT THE LEGACY FILE — f015935d0982, the one
        # writer my own cut-over missed, found by argus-a190's non-author run.
        # I moved the three READS in this file onto `_ops_rows` and wrote, in its
        # docstring, "three readers of one fact is how they drift apart" — and
        # left the single WRITE appending to `log.jsonl`, which line 35 marks as
        # a read source forever. A row written to the legacy file is still found
        # by the union reader TODAY, which is exactly why it looked fine: the
        # sharding exists so a rebase tail conflict cannot drop a machine's run
        # records, and a writer still on the shared file is the one that can be
        # dropped. One fact, two writers, one updated.
        _ops_log_module().append_row(pathlib.Path(ROOT), {
            'at': NOW.strftime('%Y-%m-%dT%H:%M:%SZ'), 'runner': 'tropo-studio-status',
            'event': 'status_check', 'signature': sig,
            'attention_key': key if emit_ok in (True, None) or not attention else prev_key,
            # v0.3: identities persist so the next run can tell a
            # new entrant from a leaver; a failed emit keeps the
            # previous list so the entrant is retried next boot
            'attention_ids': ids if emit_ok in (True, None) or not attention else (prev_ids or []),
            'emit_ok': emit_ok,
            'attention_count': len(attention),
            'unparseable_skipped': bad_lines,
            'by': {'actor': 'tool', 'id': 'tropo-studio-status'}})
    return 0


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
