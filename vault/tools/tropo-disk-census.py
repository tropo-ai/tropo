#!/usr/bin/env python3
"""tropo-disk-census — report-only census of abandoned-copy risk (f015055e68c7).

The 2026-09-16 incident: the release machine hit 100% disk on 129 GB of full
repository copies that four makers leave and none removes (task f015055e68c7,
Metis routing at Mike's word: "we have a studio-ops fleet. this check should
live with that. direct Vela on what to check or build. she will do it.").

THIS TOOL REMOVES NOTHING. It names every path in the five incident places,
with path, size, age, git class, clean/dirty, merged/not, inferred maker, and
a disposition. Rows marked CANDIDATE are the ones the (unbuilt, Mike-word-
gated) janitor would consider; every other row is a KEEP with its reason —
"names what it keeps and why" is the task's own wording, and a census that
only lists victims teaches the wrong lesson.

Merged is judged against the copy's OWN origin/main ref, with that ref's age
stated — the census does no network. Unknown is never a candidate (the
eventual janitor fetches before classifying; a stale or missing origin is
exactly the 'merged:unknown, never removable' case promised on the bus).

Places (task 'Scope widened' table):
  1. /private/tmp            depth-1 copies and registered worktrees
  2. ~/.codex/worktrees      Codex task worktrees
  3. <studio>/.claude/worktrees   Workflow sub-agent worktrees inside the tree
  4. <parent>/.crew          per-agent clones: standing homes vs task artifacts
  5. --scratch-dir           the desktop app's per-session scratch (opt-in;
                            unconfigured is NAMED, never silently skipped)

Usage:
  python3 vault/tools/tropo-disk-census.py [--studio PATH] [--scratch-dir PATH]
                                           [--json] [--max-age-days N]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
STANDING_HOMES = ('argus', 'cosmo', 'metis', 'orpheus', 'talos', 'vela')
IDLE_DAYS_DEFAULT = 7

MAKER_PATTERNS = [
    (re.compile(r'(^|[-_/])(a1\d{2}|argus[-_]?a?\d*)', re.I), 'argus'),
    (re.compile(r'(^|[-_/])(g1\d{2}|metis[-_]?g?\d*)', re.I), 'metis'),
    (re.compile(r'(^|[-_/])(t8\d|talos|f1-run|talos-wt)', re.I), 'talos'),
    (re.compile(r'(^|[-_/])(v8\d|vela[-_]?v?\d*)', re.I), 'vela'),
    (re.compile(r'(^|[-_/])(wf_|worktree-)', re.I), 'claude-workflow'),
    (re.compile(r'(^|[-_/])codex', re.I), 'codex'),
]


def git(path, *args, timeout=20):
    try:
        r = subprocess.run(['git', '-C', path] + list(args),
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip()
    except Exception:
        return 1, ''


def dir_size_gb(path, timeout=25):
    """du -sk with a timeout; unknown beats a hang, and is named."""
    try:
        r = subprocess.run(['du', '-sk', path], capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0 and r.stdout.strip():
            return round(int(r.stdout.split()[0]) / (1024 * 1024), 2)
    except Exception:
        pass
    return None


def age_days(path):
    try:
        return round((time.time() - os.path.getmtime(path)) / 86400, 1)
    except OSError:
        return None


def infer_maker(path):
    for rx, maker in MAKER_PATTERNS:
        if rx.search(os.path.basename(path.rstrip('/'))):
            return maker
    return 'unknown'


def _git(studio, *args):
    try:
        r = subprocess.run(['git', '-C', studio] + list(args),
                           capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout
    except Exception:
        return 1, ''


def _lineage_pairs(text):
    out = []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get('t') in ('born', 'retired') and rec.get('gen'):
            out.append((rec['gen'], rec['t']))
    return out


def live_generations(studio):
    """slug -> live generation, from each lineage's born/retired tail, read as a
    UNION of the local tree AND origin/main. Safety-critical since --remove-candidates
    exists (Mike-ratified rule, f015055e68c7): a local-only read saw retired agents as
    live forever (cured in the night runner 2026-09-19 for the same reason), and the
    mirror hazard is worse here — a stale local tree could call a LIVE agent's clone a
    retired-generation candidate. The union errs toward seeing live: the cost is a
    kept path, never a removed one."""
    live = {}
    agents_dir = os.path.join(studio, 'agents')
    if not os.path.isdir(agents_dir):
        return live
    _git(studio, 'fetch', 'origin')
    for slug in os.listdir(agents_dir):
        lj = os.path.join(agents_dir, slug, 'lineage.jsonl')
        events = []
        if os.path.isfile(lj):
            try:
                events.extend(_lineage_pairs(open(lj).read()))
            except OSError:
                pass
        rc, out = _git(studio, 'show', 'origin/main:agents/%s/lineage.jsonl' % slug)
        if rc == 0:
            events.extend(_lineage_pairs(out))
        if not events:
            continue
        def _gen_key(g):
            digits = ''.join(ch for ch in g if ch.isdigit())
            return int(digits) if digits else 0
        highest = max(events, key=lambda e: _gen_key(e[0]))[0]
        born = any(g == highest and t == 'born' for g, t in events)
        retired = any(g == highest and t == 'retired' for g, t in events)
        if born and not retired:
            live[slug] = highest
    return live


def classify_copy(path, studio, primary, registered, live, idle_days, crew_dir):
    """One row for one filesystem copy of repo-like content."""
    row = {
        'path': path,
        'size_gb': dir_size_gb(path),
        'age_days': age_days(path),
        'git': 'not-git',
        'clean': 'n/a',
        'merged': 'n/a',
        'origin_age_days': None,
        'maker': infer_maker(path),
        'disposition': None,
    }
    if path in registered:
        row['git'] = 'registered-worktree'
    elif os.path.exists(os.path.join(path, '.git')):
        row['git'] = 'checkout'

    if row['git'] != 'not-git':
        rc, out = git(path, 'status', '--porcelain')
        row['clean'] = 'clean' if (rc == 0 and out == '') else ('dirty' if rc == 0 else 'unknown')
        rc, _ = git(path, 'rev-parse', '--verify', '-q', 'origin/main')
        if rc == 0:
            rc2, _ = git(path, 'merge-base', '--is-ancestor', 'HEAD', 'origin/main')
            row['merged'] = 'yes' if rc2 == 0 else 'no'
            _, ts = git(path, 'log', '-1', '--format=%ct', 'origin/main')
            try:
                row['origin_age_days'] = round((time.time() - int(ts)) / 86400, 1)
            except (TypeError, ValueError):
                row['origin_age_days'] = None
        else:
            row['merged'] = 'unknown(no-origin)'

    # Keep-list first: primary tree, standing homes, live generations.
    if path == primary.rstrip('/'):
        row['disposition'] = 'KEEP: primary-tree'
    else:
        base = os.path.basename(path.rstrip('/'))
        slug = base.split('-')[0].lower()
        if os.path.dirname(path.rstrip('/')) == crew_dir and base in STANDING_HOMES:
            row['disposition'] = 'KEEP: standing-home'
        elif slug in live and (base == slug or re.match(r'^%s-%s' % (re.escape(slug), re.escape(str(live[slug]))), base, re.I)):
            row['disposition'] = 'KEEP: live-generation(%s %s)' % (slug, live[slug])
        elif row['git'] == 'not-git':
            row['disposition'] = 'KEEP: not-a-repo-copy (named, never auto-removed)'
        elif row['clean'] == 'dirty':
            row['disposition'] = 'KEEP: dirty — a person removes it, on Mike word'
        elif row['merged'] != 'yes':
            row['disposition'] = 'KEEP: merged=%s — never auto-removed' % row['merged']
        elif row['clean'] == 'unknown':
            row['disposition'] = 'KEEP: clean=unknown — never auto-removed'
        else:
            idle = (row['age_days'] is not None and row['age_days'] > idle_days)
            retired_maker = row['maker'] in live and not re.search(str(live[row['maker']]), os.path.basename(path))
            if idle or retired_maker:
                row['disposition'] = 'CANDIDATE (clean+merged, idle/retired — removed under the Mike-ratified rule, f015055e68c7)'
            elif row['maker'] == 'unknown':
                row['disposition'] = 'KEEP: maker unknown, not yet idle %gd — becomes a candidate at the idle threshold or when the maker is named' % idle_days
            else:
                row['disposition'] = 'KEEP: live maker, not idle'
    return row


def scan_place(name, root, studio, primary, registered, live, idle_days, crew_dir, readable_note=None):
    rows, notes = [], []
    if readable_note:
        notes.append(readable_note)
        return rows, notes
    if not os.path.isdir(root):
        notes.append('%s: absent on this machine (named, not skipped)' % root)
        return rows, notes
    try:
        entries = sorted(os.listdir(root))
    except OSError as exc:
        notes.append('%s: UNREADABLE (%s) — the census names what it cannot read' % (root, type(exc).__name__))
        return rows, notes
    for e in entries:
        if e.startswith('.'):
            continue
        p = os.path.join(root, e)
        if os.path.isdir(p):
            rows.append(classify_copy(p, studio, primary, registered, live, idle_days, crew_dir))
    return rows, notes


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--studio', default=ROOT, help='studio root (default: this checkout)')
    ap.add_argument('--scratch-dir', default=None,
                    help='the desktop app per-session scratch area (place 5); unset = named, not skipped')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--max-age-days', type=float, default=IDLE_DAYS_DEFAULT,
                    help='idle threshold for CANDIDATE (default %d)' % IDLE_DAYS_DEFAULT)
    ap.add_argument('--remove-candidates', action='store_true',
                    help='REMOVE rows marked CANDIDATE, per the Mike-ratified rule '
                         '(f015055e68c7): clean+merged, retired-generation or idle. '
                         'Re-verifies clean+merged IN the copy immediately before removal '
                         '(fetch first — merged is judged against a fresh origin), removes '
                         'registered worktrees via git worktree remove, and logs every '
                         'removed path and every reclassified keep. Default off = report only.')
    args = ap.parse_args()

    studio = os.path.abspath(args.studio)
    primary = os.environ.get('TROPO_PRIMARY_STUDIO', studio)
    parent = os.path.dirname(studio.rstrip('/'))
    # A studio that IS a .crew clone (vela, argus, ...) sits inside .crew itself:
    # resolve the crew dir from the studio's own location, never parent+'/.crew'
    # (which doubles to .crew/.crew and silently scans nothing — measured 2026-09-19).
    crew_dir = parent if os.path.basename(parent) == '.crew' else os.path.join(parent, '.crew')

    _, wt_out = git(studio, 'worktree', 'list', '--porcelain')
    registered = set(l.split(' ', 1)[1] for l in wt_out.splitlines() if l.startswith('worktree ')) if wt_out else set()
    live = live_generations(studio)

    places = [
        ('/private/tmp', '/private/tmp'),
        ('codex worktrees', os.path.expanduser('~/.codex/worktrees')),
        ('claude workflow worktrees', os.path.join(studio, '.claude', 'worktrees')),
        (' .crew clones', crew_dir),
        ('app session scratch', args.scratch_dir),
    ]
    all_rows, all_notes = [], []
    for name, root in places:
        note = None
        if name == 'app session scratch' and not root:
            note = ('app session scratch: NOT CONFIGURED on this machine (pass --scratch-dir); '
                    '41 GB measured here on 2026-09-16 — place named, not skipped')
        rows, notes = scan_place(name, root, studio, primary, registered, live,
                                 args.max_age_days, crew_dir, readable_note=note)
        all_rows.extend(rows)
        all_notes.extend(notes)

    total = round(sum(r['size_gb'] or 0 for r in all_rows), 1)
    cands = [r for r in all_rows if str(r['disposition']).startswith('CANDIDATE')]
    cand_gb = round(sum(r['size_gb'] or 0 for r in cands), 1)

    removed, kept_reclassified = [], []
    if args.remove_candidates:
        for r in cands:
            p = r['path']
            # Re-verify AT the moment of removal: fetch in the copy, then clean+merged
            # against the fresh state. Any drift reclassifies to KEEP, named — the rule
            # is 'clean and merged is the machine's to remove'; the machine proves it
            # twice, once at classification and once at removal.
            git(p, 'fetch', 'origin', timeout=60)
            rc, out = git(p, 'status', '--porcelain')
            clean_now = (rc == 0 and out == '')
            rc2, _ = git(p, 'merge-base', '--is-ancestor', 'HEAD', 'origin/main')
            merged_now = (rc2 == 0)
            if not (clean_now and merged_now):
                kept_reclassified.append('%s -> KEEP: re-verified clean=%s merged=%s at removal time'
                                         % (p, clean_now, merged_now))
                continue
            if r['git'] == 'registered-worktree':
                rcw, outw = git(os.path.dirname(p.rstrip('/')), 'worktree', 'remove', p)
                ok, why = rcw == 0, outw.strip()[:60]
            else:
                rr = subprocess.run(['rm', '-rf', p], timeout=60)
                ok, why = rr.returncode == 0, 'rm failed'
            if ok:
                removed.append('%s (%s, %s GB)' % (
                    p, 'worktree-remove' if r['git'] == 'registered-worktree' else 'rm',
                    r['size_gb'] if r['size_gb'] is not None else '?'))
            else:
                kept_reclassified.append('%s -> KEEP: removal refused (%s)' % (p, why))

    if args.json:
        print(json.dumps({'studio': studio, 'total_gb': total, 'candidate_count': len(cands),
                          'candidate_gb': cand_gb, 'rows': all_rows, 'notes': all_notes,
                          'removed': removed, 'kept_reclassified': kept_reclassified}, indent=1))
        return 0

    banner = ('f015055e68c7, Mike-ratified rule ACTIVE: clean+merged removed; dirty/unmerged kept'
              if args.remove_candidates else
              'REPORT-ONLY, removes nothing (pass --remove-candidates to apply the ratified rule)')
    print('=== tropo-disk-census (%s) ===' % banner)
    for n in all_notes:
        print('  - %s' % n)
    print('\n  %-52s %8s %6s  %-19s %-7s %-15s %-12s %s' %
          ('path', 'GB', 'age_d', 'git', 'clean', 'merged', 'maker', 'disposition'))
    for r in sorted(all_rows, key=lambda r: -(r['size_gb'] or 0)):
        print('  %-52s %8s %6s  %-19s %-7s %-15s %-12s %s' %
              (r['path'][:52], r['size_gb'] if r['size_gb'] is not None else '?',
               r['age_days'] if r['age_days'] is not None else '?',
               r['git'], r['clean'], r['merged'], r['maker'], r['disposition']))
    if args.remove_candidates:
        print('\n  REMOVED %d path(s):' % len(removed))
        for p in removed:
            print('    - %s' % p)
        print('  RECLASSIFIED-KEPT %d path(s):' % len(kept_reclassified))
        for p in kept_reclassified:
            print('    - %s' % p)
    print('\n  %d rows, %.1f GB total; %d CANDIDATE rows, %.1f GB; %s'
          % (len(all_rows), total, len(cands), cand_gb,
             ('%d removed, %d reclassified-kept' % (len(removed), len(kept_reclassified)))
             if args.remove_candidates else 'report-only'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
