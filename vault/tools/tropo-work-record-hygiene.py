#!/usr/bin/env python3
"""tropo-work-record-hygiene — do open-status work records contradict their own close evidence?

Mike-directed 2026-09-20 (via talos-t88's f01583a5be60, and vela-v84's f0156c1c8b91):
two daily hygiene loops reported [ok] while 27 records sat unclosed for two months —
a scope gap. This tool is the permanent mechanism: the check, not the sweep.

Two faces, both warn-safe (deb77758 — they name records, they never edit them):

  face 1  SELF-CONTRADICTION (mechanically decidable): a record whose `status` is in
          the open set while its own frontmatter carries close evidence — `closed_at`,
          a signed/accepted `build_status`, or a terminal `state`. No judgment; catches
          e.g. status:locked + closed_at + mike-signed-accepted, and status:active +
          state:archived.

  face 2  LONG-UNCLOSED (judgment, so warn-only): work-typed records with no close
          stamp whose `modified` is older than --days (default 30), grouped by owner.
          Report, never auto-close — the owner rules (write-scope boundary).

THE EMPTY-INPUT CONTROL IS PART OF THE CONTRACT (f015d7e90844): a green verdict over
an empty population is a DIFFERENT verdict than green over a healthy one (exit 4, not
0) — the channel-tier lesson: a loop ran clean for months over a population that did
not exist. And the success print carries its own denominator ("0 of N", N > 0) so a
silently-shrinking population is visible on the day it happens (f015fd3a22e7).

Exit codes:  0 clean over non-empty population · 3 findings · 4 EMPTY INPUT (no
population) · 5 usage/scan error. There is no silent success and no 0-of-0 "clean".
"""

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[2]
FILES_DIR = STUDIO_ROOT / 'vault' / 'files'

#: statuses that END a record's open life (mirrors the studio-status board exclusion
#: set plus archived). Everything else reads as open.
TERMINAL_STATUSES = {
    'canceled', 'cancelled', 'closed', 'complete', 'completed', 'done', 'recycled',
    'retired', 'shipped', 'superseded', 'archived',
}

#: statuses that CLAIM openness. Deliberately narrower than "not terminal": type-native
#: settled statuses (`published` for kb-articles, `evergreen` for loops, the old
#: pipeline stage words) describe a record's permanent working state and claim nothing
#: about open-vs-closed — `status: published` over `state: archived` is an archived
#: article, not a contradiction. Only these claim ongoing openness.
OPEN_CLAIM_STATUSES = {
    'new', 'active', 'draft', 'design', 'locked', 'planned', 'proposed', 'review',
    'hold', 'pending', 'reopened', 'in-progress', 'in_progress',
}

#: `state` values that contradict an open `status`
TERMINAL_STATES = {
    'done', 'archived', 'superseded', 'shipped', 'closed', 'complete', 'completed',
    'recycled', 'retired', 'canceled', 'cancelled',
}

#: `build_status` values that are close evidence (signed/accepted family)
SIGNED_BUILD_STATUSES = {
    'mike-signed-accepted', 'mike-signed', 'signed', 'accepted', 'mike-accepted',
}

FM_RE = re.compile(r'\A---\n(.*?)\n---', re.S)
KEY_RE = r'^%s:[ \t]*(.*)$'


def scalar(fm: str, key: str):
    m = re.search(KEY_RE % re.escape(key), fm, re.M)
    if not m:
        return None
    v = m.group(1).strip()
    v = v.split('#', 1)[0].strip().strip('\'"')
    return v or None


def work_types():
    """The declared lifecycle work-type set (lib.work_item_types) — never a local copy."""
    sys.path.insert(0, str(STUDIO_ROOT / 'vault' / 'tools'))
    sys.path.insert(0, str(STUDIO_ROOT / 'vault' / 'tools' / 'lib'))
    try:
        from lib.work_item_types import WORK_ITEM_TYPES
        return set(WORK_ITEM_TYPES)
    except Exception as exc:  # pragma: no cover - import failure is a scan error
        print(f'[SCAN-ERROR] work_item_types import failed: {exc}', file=sys.stderr)
        raise SystemExit(5)


def scan(root: Path, days: int, work_type_set):
    """Return (population, f1_strong, f1_state, f2_groups) over vault/files."""
    files_dir = root / 'vault' / 'files'
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    population, f1_strong, f1_state, f2 = [], [], [], {}
    for p in sorted(files_dir.glob('*.md')):
        try:
            src = p.read_text(errors='replace')
        except OSError:
            continue
        m = FM_RE.match(src)
        if not m:
            continue
        fm = m.group(1)
        status = scalar(fm, 'status')
        if not status:
            continue  # not a lifecycle record
        population.append(p.name)
        open_status = (status.lower() in OPEN_CLAIM_STATUSES
                       and status.lower() not in TERMINAL_STATUSES)
        if not open_status:
            continue
        uid = scalar(fm, 'uid') or p.stem
        state = (scalar(fm, 'state') or '').lower()
        build_status = (scalar(fm, 'build_status') or '').lower()
        closed_at = scalar(fm, 'closed_at')
        strong = []
        if closed_at:
            strong.append(f'closed_at {closed_at}')
        if build_status in SIGNED_BUILD_STATUSES:
            strong.append(f'build_status {build_status}')
        if strong:
            f1_strong.append((uid, p.name, status, '; '.join(strong)))
            continue  # unambiguous in any era; not also long-unclosed material
        if state in TERMINAL_STATES:
            # status claims openness, state says terminal. Era-laden: the July-era
            # archive gesture set state without flipping status, so this shape covers
            # a large historical population — recorded as a counted class with
            # exemplars, never as unbounded warn lines (the exemplar-window lesson).
            f1_state.append((uid, p.name, status, state))
            continue
        if scalar(fm, 'type') in work_type_set:
            modified = scalar(fm, 'modified') or ''
            if modified and modified < cutoff:
                owner = scalar(fm, 'owner') or scalar(fm, 'assigned_to') or 'unowned'
                f2.setdefault(owner, []).append((uid, p.name, modified))
    return population, f1_strong, f1_state, f2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--days', type=int, default=30,
                    help='long-unclosed threshold in days (default 30)')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    ap.add_argument('--root', default=str(STUDIO_ROOT), help='studio root (test fixture)')
    args = ap.parse_args()

    wt = work_types()
    population, f1_strong, f1_state, f2 = scan(Path(args.root), args.days, wt)

    if not population:
        # THE EMPTY-INPUT CONTROL: no population is not clean. It is its own verdict,
        # distinct in print and in exit code, so green-over-nothing can never read as
        # green-over-healthy.
        print('[EMPTY-INPUT] work-record hygiene: population is ZERO — no records with '
              'a status field were found. This is not a clean verdict; it means the scan '
              'is blind (wrong root, purged files, or a substrate change). exit 4.')
        return 4

    findings = bool(f1_strong or f1_state or f2)
    for uid, name, status, why in f1_strong:
        print(f'[WARN] face1a self-contradiction (strong evidence): {name} ({uid}) — '
              f'status:{status} claims open while carrying {why}')
    if f1_state:
        from collections import Counter
        by_status = Counter(st for _, _, st, _ in f1_state)
        sample = ', '.join(u for u, _, _, _ in f1_state[:20])
        more = f' (+{len(f1_state) - 20} more)' if len(f1_state) > 20 else ''
        hist = ', '.join(f'{k}:{v}' for k, v in by_status.most_common())
        print(f'[WARN] face1b state-contradiction CLASS: {len(f1_state)} records claim an '
              f'open status over a terminal state ({hist}) — era-laden shape (the July '
              f'archive gesture set state without flipping status); exemplars: {sample}{more}')
    EXEMPLARS_PER_OWNER = 10
    for owner in sorted(f2):
        recs = f2[owner]
        shown = ', '.join(u for u, _, _ in recs[:EXEMPLARS_PER_OWNER])
        more = f' (+{len(recs) - EXEMPLARS_PER_OWNER} more)' if len(recs) > EXEMPLARS_PER_OWNER else ''
        oldest = min(m for _, _, m in recs)
        print(f'[WARN] face2 long-unclosed (owner {owner}: {len(recs)}, oldest {oldest}): '
              f'{shown}{more}')
    print(f'work-record hygiene: face1a {len(f1_strong)} of {len(population)} strong '
          f'self-contradictions; face1b {len(f1_state)} of {len(population)} '
          f'state-contradictions; face2 {sum(len(v) for v in f2.values())} of '
          f'{len(population)} long-unclosed (>{args.days}d, work types, no close stamp)')

    if args.json:
        print(json.dumps({
            'population': len(population), 'face1a_strong': len(f1_strong),
            'face1b_state': len(f1_state),
            'face2_total': sum(len(v) for v in f2.values()),
            'face2_by_owner': {k: len(v) for k, v in f2.items()},
        }))
    return 3 if findings else 0


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
