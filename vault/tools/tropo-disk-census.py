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
     (and, with --also-worktrees-of STUDIO, that Studio's too: for a census run from a
     .crew clone whose worktrees belong to the primary; same rules, f01540e9c045)
  4. <parent>/.crew          per-agent clones: standing homes vs task artifacts
  5. --scratch-dir           the desktop app's per-session scratch (opt-in;
                            unconfigured is NAMED, never silently skipped)

Usage:
  python3 vault/tools/tropo-disk-census.py [--studio PATH] [--scratch-dir PATH]
                                           [--json] [--max-age-days N]
"""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
#: Folders under `.crew/` the sweep keeps whichever copy runs it. The crew's slugs, and the night job's own clone (f015b3316723): its
#: top-level folder mtime is not touched by a nightly run, so from any other copy it reads as an idle, clean, merged copy of unknown make.
STANDING_HOMES = ('argus', 'cosmo', 'metis', 'orpheus', 'talos', 'vela', 'fleet-ops-night')
IDLE_DAYS_DEFAULT = 7
ABSENT = 'KEEP: absent on this machine (named, not skipped)'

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


def absent_row(path, maker, kind='cache'):
    """An absent place reads as a row, never as an error or a silent skip, so a box with
    no dev home runs clean and says what it did not find (f015e6c8c9f0)."""
    return {'path': path, 'size_gb': None, 'age_days': None, 'git': 'not-git', 'clean': 'n/a',
            'merged': 'n/a', 'maker': maker, 'kind': kind, 'disposition': ABSENT}


def claude_project_slug(studio_root):
    """Claude Code's project folder name for a Studio: its absolute path with every
    character outside [A-Za-z0-9-] replaced by '-' (so '/srv/a.b/s' becomes '-srv-a-b-s').
    Derived, never written, so no maintainer's name ships in the box (f0157c9e7afb)."""
    return re.sub(r'[^A-Za-z0-9-]', '-', os.path.abspath(studio_root))


def claude_scratch_root():
    """Claude Code's per-user scratch folder, /private/tmp/claude-<uid>, for the user running
    this census, or None where there is no POSIX uid (f0157c9e7afb)."""
    getuid = getattr(os, 'getuid', None)
    return '/private/tmp/claude-%d' % getuid() if getuid else None


def user_temp_dir():
    """The running user's temp folder, derived and never written as a literal (f0157c9e7afb):
    $TMPDIR through tempfile, which on macOS is the per-user folder under /var/folders. A job
    launchd starts gets no TMPDIR (the night shift's plist sets none), and tempfile would then
    answer /tmp, so on macOS the unset case asks the system (`getconf DARWIN_USER_TEMP_DIR`)."""
    if not os.environ.get('TMPDIR') and sys.platform == 'darwin':
        try:
            answer = subprocess.run(['getconf', 'DARWIN_USER_TEMP_DIR'], capture_output=True,
                                    text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            answer = ''
        if answer:
            return os.path.realpath(answer)
    return os.path.realpath(tempfile.gettempdir())


#: The Studio this copy of the census belongs to: vault/tools/<this file> -> the Studio root.
STUDIO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def declared_homes():
    """(releases, candidates, None) from lib/tropo_roots.py beside this copy, the one
    declaration the release tools read (f015e6c8c9f0), or (None, None, why) when it cannot
    be read. Loaded by file, as the release tools load it, so neither sys.path nor the
    other `lib` package decides which declaration answers."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib', 'tropo_roots.py')
    try:
        spec = importlib.util.spec_from_file_location('_census_tropo_roots', path)
        roots = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(roots)
    except (OSError, ImportError, RuntimeError) as exc:  # no lib/ beside this copy, or no Studio above it
        return None, None, 'lib/tropo_roots.py unreadable (%s: %s)' % (type(exc).__name__, exc)
    return str(roots.RELEASES_DIR), str(roots.CANDIDATES_DIR), None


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
                         'removed path and every reclassified keep. Default off = report only. '
                         'Regenerable caches over --cache-threshold-gb are removed whole '
                         '(2026-09-25 incident class).')
    ap.add_argument('--cache-threshold-gb', type=float, default=2.0,
                    help='removal threshold for regenerable cache places (default 2.0 GB)')
    ap.add_argument('--also-worktrees-of', action='append', default=None, metavar='STUDIO',
                    help='also scan STUDIO/.claude/worktrees, classified by the rules below and judged against '
                         "STUDIO's own worktree list (repeatable; or TROPO_CENSUS_ALSO_WORKTREES_OF, paths joined by "
                         'the OS path separator). For a census run from a .crew clone whose worktrees belong to '
                         'the primary (f01540e9c045). Only where it looks: no rule changes.')
    ap.add_argument('--tmp-dir', default='/private/tmp', metavar='PATH',
                    help='the depth-1 temp place (default /private/tmp); a test seam, so a test can point the '
                         'removal run at an empty folder instead of the machine\'s')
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

    # Other Studios whose worktrees this run also sweeps (f01540e9c045). A worktree belongs to the repository that
    # made it, so each is judged against THAT Studio's own `git worktree list`: classed `registered-worktree`, it is
    # removed with `git worktree remove` (which refuses a dirty tree) and never with rm -rf. The Studio being run
    # from is never listed twice.
    extras = []
    for raw in (args.also_worktrees_of or []) + os.environ.get('TROPO_CENSUS_ALSO_WORKTREES_OF', '').split(os.pathsep):
        other = os.path.abspath(raw) if raw else ''
        if other and other != studio and other not in extras:
            extras.append(other)
    for other in extras:
        _, other_wt = git(other, 'worktree', 'list', '--porcelain')
        if other_wt:
            registered |= set(l.split(' ', 1)[1] for l in other_wt.splitlines() if l.startswith('worktree '))

    places = [
        ('/private/tmp', args.tmp_dir),
        ('codex worktrees', os.path.expanduser('~/.codex/worktrees')),
        ('claude workflow worktrees', os.path.join(studio, '.claude', 'worktrees')),
        (' .crew clones', crew_dir),
        ('app session scratch', args.scratch_dir),
    ] + [('worktrees of %s' % other, os.path.join(other, '.claude', 'worktrees')) for other in extras]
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

    # Regenerable cache places (vela-v84, 2026-09-25 full-disk incident, Mike-directed
    # permanent fix): Apple system Python caches bytecode by ABSOLUTE path, so every
    # throwaway worktree and sealed-box boot the crew fans out leaves its .pyc behind
    # forever — 724,319 orphaned files / 27 GB measured filling the disk while the
    # census reported the repo-copy places green. A cache over threshold is removed
    # whole under --remove-candidates: it is regenerable by definition, verified by
    # the proving run (7.3 MB residue cleared and Python re-cached on next use).
    cache_path = os.path.expanduser('~/Library/Caches/com.apple.python')  # portability:exempt — macOS host convention: Apple system Python's bytecode cache, the same place on any Mac
    cache_row = {
        'path': cache_path,
        'size_gb': dir_size_gb(cache_path),
        'age_days': None, 'git': 'not-git', 'clean': 'n/a', 'merged': 'n/a',
        'maker': 'python', 'kind': 'cache',
    }
    if cache_row['size_gb'] is not None and cache_row['size_gb'] > args.cache_threshold_gb:
        cache_row['disposition'] = ('CANDIDATE (cache) — regenerable bytecode over %.1f GB '
                                    'threshold; removed whole (2026-09-25 incident)' % args.cache_threshold_gb)
    else:
        cache_row['disposition'] = 'KEEP: cache under threshold'
    if not os.path.isdir(cache_path):
        cache_row = absent_row(cache_path, 'python')
    all_rows.append(cache_row)

    # Claude session scratch (2026-09-25 full scan): the largest self-produced surface
    # on the machine (45 GB over 145 session dirs; two monster sessions held 39 GB).
    # REPORTED, never auto-removed — the 2026-09-16 design names this place
    # person-gated because LIVE sessions write here; the idle split below gives the
    # person the number they need without opening a live session's directory.
    # Retention rules (Mike-ruled 2026-09-25: "we need to find a way to sweep this
    # weekly as part of studio ops" — state-based rules under --remove-candidates;
    # the night shift invokes them nightly and they fire only when accumulation
    # exists, which is weekly in practice and rolling-correct for daily builders).
    #   candidates keep-newest-3   — boxes built by hand or by an agent with
    #                                 tropo-build-candidate-box.py --out (no scheduled
    #                                 writer: the GitHub candidate lane builds in its
    #                                 runner's temp), unbounded before this rule
    #                                 (3.7GB measured 2026-09-25).
    #   releases keep-current+kb  — zips are cloud-published (Supabase); receipts
    #                                 cite hashes, not local paths (4.3GB measured).
    #   idle Claude sessions >7d  — person-gate LIFTED to machine rule by Mike's
    #                                 2026-09-25 word; live sessions untouched.
    #   vm_bundles when app absent— regenerable app asset; only swept when the
    #                                 Claude desktop app is not running (10GB).
    # The candidate and release places are read from their one declaration in
    # lib/tropo_roots, never from this machine's layout (f015e6c8c9f0).
    rel_root, cand_root, undeclared = declared_homes()
    if undeclared:
        all_notes.append('candidate and release places: UNDECLARED here, %s (named, not skipped)' % undeclared)
    if cand_root and os.path.isdir(cand_root):
        entries = sorted(os.listdir(cand_root), key=lambda n: os.path.getmtime(os.path.join(cand_root, n)), reverse=True)
        for n in entries[3:]:
            p = os.path.join(cand_root, n)
            all_rows.append({'path': p, 'size_gb': dir_size_gb(p), 'age_days': None,
                             'git': 'not-git', 'clean': 'n/a', 'merged': 'n/a',
                             'maker': 'candidate-build', 'kind': 'cache',
                             'disposition': 'CANDIDATE (cache) — candidate box past keep-newest-3'})
    elif cand_root:
        all_rows.append(absent_row(cand_root, 'candidate-build'))
    if rel_root and os.path.isdir(rel_root):
        vers = [n for n in os.listdir(rel_root) if n.startswith('v')]
        vers.sort(key=lambda v: [int(x) for x in v[1:].split('.') if x.isdigit()])
        keep = set(vers[-2:]) | {'kb'}
        for n in os.listdir(rel_root):
            if n in keep:
                continue
            p = os.path.join(rel_root, n)
            if not os.path.isdir(p):
                continue
            all_rows.append({'path': p, 'size_gb': dir_size_gb(p), 'age_days': None,
                             'git': 'not-git', 'clean': 'n/a', 'merged': 'n/a',
                             'maker': 'release-build', 'kind': 'cache',
                             'disposition': 'CANDIDATE (cache) — release folder past keep-current (cloud-published)'})
    elif rel_root:
        all_rows.append(absent_row(rel_root, 'release-build'))
    app_running = subprocess.run(['pgrep', '-f', 'Claude.app'], capture_output=True).returncode == 0
    vm = os.path.expanduser('~/Library/Application Support/Claude/vm_bundles')  # portability:exempt — macOS host convention: the Claude desktop app's support folder, the same place on any Mac
    if os.path.isdir(vm):
        g = dir_size_gb(vm, timeout=60)
        all_rows.append({'path': vm, 'size_gb': g, 'age_days': None, 'git': 'not-git',
                         'clean': 'n/a', 'merged': 'n/a', 'maker': 'claude-app', 'kind': 'cache',
                         'disposition': ('KEEP: app running — regenerable bundle swept only when Claude desktop is absent'
                                         if app_running else
                                         'CANDIDATE (cache) — regenerable VM bundle, app absent')})
    else:
        all_rows.append(absent_row(vm, 'claude-app'))
    # User-T test fixtures (2026-09-26, the FIFTH generator — and the biggest:
    # 158 GB of leaked full-studio scratch copies measured in /var/folders T;
    # 'first-hour-studio-*' alone was dozens of ~2 GB copies. Test fixtures that
    # error mid-run never clean up. Two tiers under --remove-candidates:
    #   our-pattern entries idle >2h  — fixture prefixes the studio's suites mint
    #   any readable entry idle >7d   — the catch-all, same week as session scratch
    # SIP-protected system TemporaryItems are unreadable and stay macOS's own.)
    tdir = user_temp_dir()   # derived, never a literal: a literal is one maintainer's Mac (f0157c9e7afb)
    FIXTURE_PAT = re.compile(r'first-hour-studio|skeptic|composed-journey|debt-split-telemetry'
                             r'|tropo[-_]|control[-_]pair|control_rehearsal|wrh-test|pytest'
                             r'|candidate|metis-g|t87|t91|f1-|-studio-|scratch', re.I)
    if os.path.isdir(tdir):
        now_t = time.time()
        for n in sorted(os.listdir(tdir)):
            p = os.path.join(tdir, n)
            if not os.path.isdir(p) or n.startswith('com.apple.') or n == 'TemporaryItems':
                continue
            try:
                age_h = (now_t - os.path.getmtime(p)) / 3600.0
            except OSError:
                continue
            if FIXTURE_PAT.search(n) and age_h > 2:
                why = 'fixture-pattern, idle %.0fh' % age_h
            elif age_h > 7 * 24:
                why = 'any-entry, idle >7d'
            else:
                continue
            g = dir_size_gb(p, timeout=15)
            if g is not None and g >= 0.05:
                all_rows.append({'path': p, 'size_gb': g, 'age_days': round(age_h / 24.0, 1),
                                 'git': 'not-git', 'clean': 'n/a', 'merged': 'n/a',
                                 'maker': 'test-fixture', 'kind': 'cache',
                                 'disposition': 'CANDIDATE (cache) — %s (2026-09-26 fifth generator)' % why})
    else:
        all_rows.append(absent_row(tdir, 'test-fixture'))
    scratch = claude_scratch_root()
    project = claude_project_slug(STUDIO_ROOT)
    if scratch and os.path.isdir(scratch):
        s_size = dir_size_gb(scratch, timeout=60)
        idle_cut = time.time() - 7 * 86400
        idle_gb, live_gb, n_idle, n_live = 0.0, 0.0, 0, 0
        idle_paths = []
        for proj in os.listdir(scratch):
            p = os.path.join(scratch, proj)
            if not os.path.isdir(p) or not os.path.isdir(os.path.join(p, project)) and proj.startswith('fswatch'):
                continue
            for sess in (os.listdir(p) if os.path.isdir(p) else []):
                sp = os.path.join(p, sess)
                if not os.path.isdir(sp):
                    continue
                try:
                    idle = os.path.getmtime(sp) < idle_cut
                except OSError:
                    continue
                g = dir_size_gb(sp, timeout=15) or 0.0
                if idle:
                    idle_gb += g; n_idle += 1
                    if g >= 0.05:
                        idle_paths.append((sp, g))
                else:
                    live_gb += g; n_live += 1
        for sp, g in idle_paths:
            all_rows.append({'path': sp, 'size_gb': g, 'age_days': None, 'git': 'not-git',
                             'clean': 'n/a', 'merged': 'n/a', 'maker': 'claude', 'kind': 'cache',
                             'disposition': 'CANDIDATE (cache) — idle Claude session scratch >7d (Mike-ruled 2026-09-25)'})
        all_rows.append({
            'path': scratch, 'size_gb': s_size, 'age_days': None, 'git': 'not-git',
            'clean': 'n/a', 'merged': 'n/a', 'maker': 'claude', 'kind': 'scratch',
            'disposition': ('KEEP: person-gated — %.1f GB idle(>7d, %d sessions) + %.1f GB live(%d) '
                            '— the idle half is the reclaimable half, Mike word' % (idle_gb, n_idle, live_gb, n_live)),
        })
    else:
        all_rows.append(absent_row(scratch, 'claude', kind='scratch'))

    total = round(sum(r['size_gb'] or 0 for r in all_rows), 1)
    cands = [r for r in all_rows if str(r['disposition']).startswith('CANDIDATE')]
    cand_gb = round(sum(r['size_gb'] or 0 for r in cands), 1)

    removed, kept_reclassified = [], []
    if args.remove_candidates:
        for r in cands:
            p = r['path']
            if r.get('kind') == 'cache':
                # Regenerable cache: removed whole, no git re-verification applies —
                # the rule is the cache's own definition, threshold-gated.
                rr = subprocess.run(['rm', '-rf', p], timeout=120)
                if rr.returncode == 0:
                    removed.append('%s (%s, %s GB) [cache]' % (
                        p, 'rm', r['size_gb'] if r['size_gb'] is not None else '?'))
                else:
                    kept_reclassified.append('%s -> KEEP: cache removal failed' % p)
                continue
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
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
