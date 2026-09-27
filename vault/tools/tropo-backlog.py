#!/usr/bin/env python3
"""
---
uid: f015213dfb6a
title: tropo-backlog — refresh the Studio backlog ledger instead of re-grooming it
name: tropo-backlog
type: tool
status: active
owner: metis
domain: "Report what changed in the open backlog since the Studio backlog ledger was last groomed: new records, changed records, and records that closed."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-backlog.py refresh --ledger UID [--json]"
script_path: vault/tools/tropo-backlog.py
destructive: false
audit_required: false
writes_scope: []
governance_category: reporting
description: "Read-only. Parses the backlog ledger (a governed note whose rows start with a [uid](file) link, grouped under theme headings, with groomed_at in its front matter) and compares it with the current index: open records not in the ledger are NEW, ledger records edited after groomed_at are CHANGED, ledger records now terminal, archived or missing are GONE. Open means an open status AND a state that is not archived: the archive gesture flips state and leaves status alone. The groomer grooms only those rows, bumps groomed_at and commits. It never edits the ledger or any record."
domain_tags:
  - backlog
  - grooming
  - reporting
trigger_description: "Reach for this at the start of every backlog-grooming session, before reading anything else about the backlog. Groom what it reports; do not re-census the whole backlog. Pass your own ledger note's uid with --ledger; there is no default. In this Studio (Argo) the ledger is f015518c826b: python3 vault/tools/tropo-backlog.py refresh --ledger f015518c826b"
created: 2026-09-18
created_by: metis-g136
modified: 2026-09-24
modified_by: argus-a194   # f015c2cefa04: ships by an explicit FILE row; --ledger is required, --studio added
governed_by: 8dd772a0
member_of:
  - f0152f28a69e
schema_version: 2
extraction_scope: argo-reference  # Ships by the explicit FILE row in b2e7d4a9.
refs:
  - f015518c826b
  - 91d8f2c5
---

Why this exists (Mike, 2026-09-18): "Once we groom today, it should persist and you should just have to go in
and refresh it and not start from scratch each time." Three earlier backlog passes (2026-08-22, 2026-09-07,
2026-09-14) each started from zero. The ledger holds the judgement; this tool finds the rows that need new
judgement.

The population predicate below is the ledger's own `population:` line. If one changes, change the other.
The index is a per-machine product: this tool FINDS; the record's own front matter ASSERTS. A row reported
CHANGED or GONE is re-read from source before any grooming decision.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

# No default ledger (f015c2cefa04, argus-a194): the tool ships to every Studio, and a default
# naming one Studio's record is a private assumption. The operator names their own ledger.
NO_LEDGER = ("tropo-backlog: pass --ledger <uid of your backlog ledger note> "
             "(a governed note whose rows start with a [uid](file) link)")
HEADING = re.compile(r"^##\s+(.+?)\s*$")
# Terminal work comes from the one declared source (task f0154d5d9753). The
# per-type OPEN allowlist below deliberately STAYS: it is a genuinely
# type-specific answer ("which statuses mean open, for THIS type"), which is a
# different question from "is this work over", and the task's item 4 anticipates
# exactly such sets remaining.
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from lib.open_work import is_closed as _is_closed  # noqa: E402
from lib.governed_path import UID_HEX_PATTERN, is_governed_uid_shape  # noqa: E402

ROW = re.compile(rf"^\|\s*\[({UID_HEX_PATTERN})\]\(")
OPEN = {
    # f0151a081aa3 (metis-g140, 2026-09-19): three classes of open work were outside this
    # population, so the ledger and v1.100's ship gate 4 undercounted. Measured on this
    # machine's index at 3e9d346ff before the change: 20 test-specs (13 draft, 7 active),
    # 11 locked dev-specs (4 already on the ledger by hand), 1 task in `verify`, 2 in
    # `accepted` (the lifecycle machine's own non-terminal state). A locked dev-spec is open
    # work until its close flips it to done; a test-spec is open until done; `verify` and
    # `accepted` are tasks waiting on a hand, not finished. The control is in the test file:
    # removing a class drops NEW by exactly its size.
    "task": ("new", "accepted", "active", "verify", "open", "proposed", "backlog", "blocked"),
    "design-brief": ("design", "active", "draft", "proposed"),
    "dev-spec": ("draft", "design", "active", "locked"),
    "design-spec": ("draft", "design", "active"),
    "test-spec": ("draft", "active"),
}
NOT_THEMES = {"How to use it", "Summary"}


def studio_root() -> Path:
    return Path(__file__).resolve().parents[2]


def ledger_path(root: Path, uid: str) -> Path:
    hits = sorted((root / "vault" / "files").glob(f"*{uid}.md"))
    if not hits:
        sys.exit(f"tropo-backlog: no ledger record ending in {uid}.md under vault/files/")
    return hits[0]


def parse_ledger(path: Path) -> tuple[str, dict]:
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^groomed_at:\s*['\"]?(\d{4}-\d{2}-\d{2})", text, re.M)
    if not m:
        sys.exit(f"tropo-backlog: {path.name} has no groomed_at in its front matter")
    rows, theme = {}, None
    for line in text.splitlines():
        h = HEADING.match(line)
        if h:
            theme = None if h.group(1) in NOT_THEMES else h.group(1)
            continue
        r = ROW.match(line)
        if r and theme and is_governed_uid_shape(r.group(1)):
            rows[r.group(1)] = theme
    if not rows:
        sys.exit(f"tropo-backlog: {path.name} has no [uid](file) rows under a theme heading; "
                 "nothing to compare, which is a broken ledger, not a clean backlog")
    return m.group(1), rows


def index_rows(root: Path) -> dict:
    db = root / "vault" / "00-index.sqlite"
    if not db.is_file():
        sys.exit("tropo-backlog: vault/00-index.sqlite is absent on this machine; build it with "
                 "python3 vault/tools/tropo-rebuild-index.py --apply, then re-run")
    con = sqlite3.connect(str(db))
    out = {}
    for uid, typ, status, state, title, modified in con.execute(
            "SELECT uid, type, status, state, title, modified FROM entries"):
        out[uid] = {"type": typ or "", "status": (status or "").lower(),
                    "state": (state or "").lower(),
                    "title": (title or "")[:100], "modified": str(modified or "")[:10]}
    return out


def is_archived(rec: dict) -> bool:
    # A record carries TWO fields here, per Mike's locked vocabulary (63aaea28, v1.89): `status` is the
    # work (new, design, draft, done), in each type's own words; `state` is visibility, what
    # tropo-archive.py flips (active <-> archived), and it leaves `status` alone. `stage` is retired.
    # Reading `status` only counted 63 already-archived records as open backlog in the first
    # ledger (23 percent of 274), four of them as questions waiting on Mike. metis-g137, 2026-09-18.
    return rec.get("state") == "archived"


def is_open(rec: dict) -> bool:
    return rec["status"] in OPEN.get(rec["type"], ()) and not is_archived(rec)


def refresh(root: Path, ledger_uid: str) -> dict:
    path = ledger_path(root, ledger_uid)
    groomed_at, ledger = parse_ledger(path)
    idx = index_rows(root)
    new = sorted((u for u, r in idx.items() if is_open(r) and u not in ledger),
                 key=lambda u: idx[u]["modified"], reverse=True)
    changed, gone = [], []
    for u, theme in ledger.items():
        rec = idx.get(u)
        if rec is None or _is_closed(rec):
            gone.append(u)
        elif rec["modified"] > groomed_at:
            changed.append(u)
    by_theme = {}
    for theme in ledger.values():
        by_theme[theme] = by_theme.get(theme, 0) + 1

    def row(u, theme=None):
        rec = dict(idx.get(u, {"type": "?", "status": "missing from index", "state": "",
                               "title": "", "modified": ""}))
        if is_archived(rec):
            rec["status"] = f"{rec['status']}, archived"
        return {"uid": u, "theme": theme, **rec}

    return {"ledger": str(path.relative_to(root)), "groomed_at": groomed_at,
            "ledger_rows": len(ledger), "by_theme": by_theme,
            "new": [row(u) for u in new],
            "changed": [row(u, ledger[u]) for u in sorted(changed)],
            "gone": [row(u, ledger[u]) for u in sorted(gone)]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("---")[0] or None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="report new, changed and gone rows since groomed_at")
    r.add_argument("--ledger", help="uid of your backlog ledger note (required)")
    r.add_argument("--studio", type=Path, default=None,
                   help="Studio root (default: the Studio this tool lives in)")
    r.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.ledger:
        print(NO_LEDGER, file=sys.stderr)
        return 2
    root = args.studio.resolve() if args.studio else studio_root()
    report = refresh(root, args.ledger)
    if args.json:
        print(json.dumps(report, indent=1))
        return 0
    print(f"backlog ledger {report['ledger']} — groomed {report['groomed_at']}, "
          f"{report['ledger_rows']} rows")
    for key, label in (("new", "NEW — open, not in the ledger"),
                       ("changed", "CHANGED — edited after the last groom"),
                       ("gone", "GONE — now terminal, archived or missing")):
        items = report[key]
        print(f"\n{label}: {len(items)}")
        for it in items[:60]:
            theme = f" [{it['theme']}]" if it.get("theme") else ""
            print(f"  {it['uid']}  {it['type']:<12} {it['status']:<18} {it['modified']}  "
                  f"{it['title']}{theme}")
        if len(items) > 60:
            print(f"  ... {len(items) - 60} more (use --json)")
    print("\nGroom only the rows above, bump groomed_at, commit. "
          "The index finds; re-read each record's own front matter before deciding.")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
