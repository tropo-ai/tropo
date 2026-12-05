#!/usr/bin/env python3
"""tropo-recycle-purge — the retention half of the recycle bin (task f01537f20602).

Mike's ruling, 2026-09-18 (recorded on the task): purge recycle-bin content
older than 30 days at janitor run time, GIT-BACKED FILES ONLY — a file whose
bytes exist in git history can be recovered, so removing the working-tree copy
loses nothing; a file git has never seen is kept and named, never silently
destroyed (deletion discipline: the bin is soft-delete; this tool is the bin's
own expiry, and it refuses to be the way ungoverned bytes vanish).

Dry-run by default (warn-safe): prints every would-purge and every keep with
its reason. --apply executes. Ages read the day-folder dates first (the bin's
own convention: recycle/agent-deletions/YYYY-MM-DD/) and fall back to mtime
for loose files.

Usage:
  python3 vault/tools/tropo-recycle-purge.py [--days N] [--apply] [--vault-root PATH]
"""
import argparse
import datetime as dt
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
BIN = 'recycle/agent-deletions'
PURGE_LOG = 'recycle/purge.log'


def git_has(path, cwd):
    """True if git history contains at least one commit touching this path —
    the bytes are recoverable, so the working-tree copy is expendable."""
    r = subprocess.run(['git', '-C', cwd, 'log', '--oneline', '-1', '--', path],
                       capture_output=True, text=True, timeout=20)
    return r.returncode == 0 and bool(r.stdout.strip())


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--days', type=int, default=30, help='retention window (default 30, per the ruling)')
    ap.add_argument('--apply', action='store_true', help='execute the purge (default: dry-run report)')
    ap.add_argument('--vault-root', default=ROOT)
    args = ap.parse_args()

    bin_dir = os.path.join(args.vault_root, BIN)
    if not os.path.isdir(bin_dir):
        print('no recycle bin at %s — nothing to purge' % bin_dir)
        return 0

    today = dt.datetime.now(dt.timezone.utc).date()  # UTC clock (f015895a04b7 row 2)
    cutoff = today - dt.timedelta(days=args.days)
    purged, kept, kept_unbacked, kept_recent = [], [], [], []

    entries = sorted(os.listdir(bin_dir))
    for name in entries:
        p = os.path.join(bin_dir, name)
        if name == 'purge.log':
            continue
        # Age source: day-folder name first, mtime fallback for loose files.
        try:
            item_date = dt.date.fromisoformat(name)
        except ValueError:
            try:
                item_date = dt.date.fromtimestamp(os.path.getmtime(p))
            except OSError:
                item_date = today
        if item_date >= cutoff:
            kept_recent.append((name, 'dated %s, within %dd' % (item_date, args.days)))
            continue
        # Past the window: every FILE inside must be git-backed to purge.
        files = []
        if os.path.isdir(p):
            for dirpath, _dirnames, filenames in os.walk(p):
                for fn in filenames:
                    files.append(os.path.relpath(os.path.join(dirpath, fn), args.vault_root))
        else:
            files.append(os.path.relpath(p, args.vault_root))
        unbacked = [f for f in files if not git_has(f, args.vault_root)]
        if unbacked:
            kept_unbacked.append((name, '%d file(s) NOT in git history: %s' % (len(unbacked), ', '.join(unbacked[:3]))))
        else:
            purged.append((name, '%d git-backed file(s)' % len(files)))

    verb = 'PURGED' if args.apply else 'WOULD PURGE'
    print('=== tropo-recycle-purge (%s) — %dd window, git-backed only (f01537f20602) ==='
          % ('APPLY' if args.apply else 'DRY RUN', args.days))
    for name, why in purged:
        print('  %s: %s (%s)' % (verb, name, why))
    for name, why in kept_unbacked:
        print('  KEEP (never in git — recoverable nowhere else): %s (%s)' % (name, why))
    for name, why in kept_recent:
        print('  keep (within window): %s (%s)' % (name, why))
    print('\n  %s %d item(s); kept %d unbacked + %d in-window'
          % (verb, len(purged), len(kept_unbacked), len(kept_recent)))

    if args.apply and purged:
        removed = 0
        for name, _ in purged:
            target = os.path.join(bin_dir, name)
            if os.path.isdir(target):
                for dirpath, _d, fns in os.walk(target):
                    for fn in fns:
                        try:
                            os.remove(os.path.join(dirpath, fn))
                            removed += 1
                        except OSError:
                            pass
                # files removed; leave the (now empty) day folders for git to
                # reflect — actually remove them too; the bin is not governed shape
                try:
                    subprocess.run(['rm', '-rf', target], timeout=20)
                except Exception:
                    pass
            else:
                try:
                    os.remove(target)
                    removed += 1
                except OSError:
                    pass
        with open(os.path.join(args.vault_root, PURGE_LOG), 'a') as f:
            f.write('%s purged %d item(s) (%d file(s)) older than %d, git-backed only; kept %d unbacked, %d in-window\n'
                    % (dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), len(purged), removed,
                       args.days, len(kept_unbacked), len(kept_recent)))
        print('  purge.log appended; %d file(s) removed' % removed)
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
