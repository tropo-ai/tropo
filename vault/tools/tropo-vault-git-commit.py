#!/usr/bin/env python3
"""tropo-vault-git-commit — vault-maintenance commit backstop (Git Beat 1, 98b9610a).

Registered maintenance loop runner: commits uncommitted vault drift, gated by FILE
QUIESCENCE. Owner: maintenance subsystem / Vela operational lane.

The gate, amended 2026-09-19 by vela-v83 at Mike's word ("I like the change for the
sweep. We are often active, so the old design was going to fail a lot. you can make
the change yourself"): the tool sweeps only files untouched for >= QUIESCENT_HOURS
(default 6) — protecting in-flight work exactly as well as the old no-active-session
gate (nobody's active edit sits still for six hours) while still deploying nightly
in a studio that is never idle. The protection lives IN the tool, so every caller
inherits it; previously it lived only in one caller's session check.

Deletions ('D' rows) have no mtime to check and are skipped and named — a deletion
is more often deliberate in-progress work than drift, and a backstop errs keep-side.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib.tropo_git_history import (  # noqa: E402
    commit_message_vault_maintenance,
    is_clean,
    is_git_repo,
    porcelain,
    repo_root,
    set_repo_root,
    stage_then_commit,
)

DEFAULT_QUIESCENT_HOURS = 6.0


def classify(status: str, quiescent_s: float, root: Path):
    """Split porcelain lines into (quiescent_paths, inflight_paths, skipped_deletions)."""
    quiescent, inflight, deletions = [], [], []
    for line in status.splitlines():
        if len(line) < 4:
            continue
        code, path = line[:2], line[3:].strip('"')
        if not path:
            continue
        if 'D' in code:  # deletion: no mtime to verify — keep-side, named
            deletions.append(path)
            continue
        p = root / path
        try:
            age_s = time.time() - p.stat().st_mtime
        except OSError:
            inflight.append(path)  # unverifiable is NOT sweepable
            continue
        (quiescent if age_s >= quiescent_s else inflight).append(path)
    return quiescent, inflight, deletions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--dry-run', action='store_true', help='Report only; do not commit')
    parser.add_argument('--vault-root', default='', help='Studio root override (tests only)')
    parser.add_argument('--quiescent-hours', type=float,
                        default=float(os.environ.get('TROPO_QUIESCENT_HOURS', DEFAULT_QUIESCENT_HOURS)),
                        help='a file must be untouched this long to be sweepable (default %g)'
                             % DEFAULT_QUIESCENT_HOURS)
    args = parser.parse_args()
    if args.vault_root:
        set_repo_root(Path(args.vault_root).resolve())
    root = repo_root()
    if not is_git_repo(root):
        print('SKIP: no git repository at studio root')
        return 0
    if is_clean(root):
        print('OK: working tree clean')
        return 0
    status = porcelain(root)
    quiescent, inflight, deletions = classify(status, args.quiescent_hours * 3600, root)
    print('DIRTY: %d path(s) | sweepable (untouched >= %gh): %d | in-flight (kept): %d | deletions (kept, no mtime): %d'
          % (len(status.splitlines()), args.quiescent_hours, len(quiescent), len(inflight), len(deletions)))
    for p in inflight:
        print('  keep (in-flight): %s' % p)
    for p in deletions:
        print('  keep (deletion): %s' % p)
    if not quiescent:
        print('OK: nothing quiescent — all drift is in-flight; the backstop deploys nothing')
        return 0
    if args.dry_run:
        print('WOULD COMMIT (quiescent only):')
        for p in quiescent:
            print('  %s' % p)
        return 0
    # Scoped since 2026-09-23 (lib/scoped_commit.py): only the quiescent paths are
    # committed, and a co-resident's staged in-flight work is left staged. Nothing is
    # staged on this path, so the message is handed its file list.
    ok, detail = stage_then_commit(lambda: commit_message_vault_maintenance(quiescent), root, paths=quiescent)
    if not ok:
        print('ERROR: vault-maintenance commit failed: %s' % detail, file=sys.stderr)
        return 1
    remaining = porcelain(root)
    if remaining and not all(l[3:].strip('"') in set(inflight + deletions) for l in remaining.splitlines() if len(l) >= 4):
        print('ERROR: unexpected dirty paths remain after commit:\n%s' % remaining[:500], file=sys.stderr)
        return 1
    print('COMMITTED: %s' % detail)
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
