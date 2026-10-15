#!/usr/bin/env python3
"""---
uid: f015e196b60a
name: tropo-memory-tier
type: tool
title: tropo-memory-tier — render, check, add to and drop from studio memory's current tier
description: The CLI over the one renderer of studio memory's current tier (lib/studio_memory_tier.py). render rewrites each row from its entry's rule field, check says whether the file equals its rendering, add appends a row for an entry and renders, drop moves a row to the tier's dropped list. Membership and order change only through add and drop.
status: active
owner: talos
domain: Render studio memory's current tier from its entries' rule fields; add or drop a row, never rebuild membership.
trigger_description: Reach for this whenever studio memory's current tier changes - after writing a studio-scope pin (add <uid>, from the memory-write skill), in the curator's vault-scope pass (render; never a rebuild from tier current), and to check a tier nobody should have hand-edited (check). A drop is ratified first.
spawnable_by: [all-executives]
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-memory-tier.py (render | check | add <uid> | drop <uid> --reason <why> --as <agent>)
script_path: vault/tools/tropo-memory-tier.py
input:
  type: object
  properties:
    command: {type: string, enum: [render, check, add, drop]}
    uid: {type: string}
    reason: {type: string}
    as: {type: string}
output:
  type: object
  properties:
    status: {type: string, enum: [rendered, unchanged, differs, added, dropped, refused]}
    warnings: {type: array}
destructive: false
governance_category: update
created: '2026-10-05'
created_by: talos-t105
modified: '2026-10-05'
modified_by: talos-t105
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [f015dcf61b39]
---

## 1. Intent
Keep studio memory's current tier short and true: each row renders from its entry's rule, and only
add and drop change which rows there are. Do not use it to edit agent memory surfaces.

## 2. Invocation Protocol
python3 vault/tools/tropo-memory-tier.py render | check | add <uid> | drop <uid> --reason <why> --as <agent>.

## 3. Input / Output
render and add rewrite the index file atomically and print one line per row that kept its text and
why; check prints the rows that differ and exits 1; drop prints where the row went.

## 4. Governance
Writes only the studio memory index (memory_surfaces.studio_index). A drop is a membership change and
is ratified before it runs; the dropped row stays in the file under the tier's dropped list.

## 5. Verification
check exits 0 when the file equals its rendering; render then check is always 0.

## 6. Failure Modes
| Exit | Meaning | What to do |
|---|---|---|
| 1 from check | the tier differs from its rendering | run render, or find the hand edit |
| 2 | refused: no tier heading, an unknown entry, a duplicate row | read the one-line reason |
---
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from lib import lifecycle_target, memory_surfaces  # noqa: E402
from lib import studio_memory_tier as tier  # noqa: E402

ROOT = TOOLS.parents[1]


def _index(root: Path) -> Path:
    return memory_surfaces.studio_index(root)


def _write(path: Path, text: str) -> None:
    lifecycle_target.atomic_write(path, text)


def _say(warnings) -> None:
    for w in warnings:
        print("  kept its text: " + w)


def cmd_render(root: Path, _args) -> int:
    path = _index(root)
    text = path.read_text(encoding="utf-8")
    rendered, warnings = tier.render(root, text)
    if rendered != text:
        _write(path, rendered)
    print(("rendered" if rendered != text else "unchanged") + f": {path.relative_to(root)}")
    _say(warnings)
    return 0


def cmd_check(root: Path, _args) -> int:
    path = _index(root)
    text = path.read_text(encoding="utf-8")
    rendered, _warnings = tier.render(root, text)
    if rendered == text:
        print(f"unchanged: {path.relative_to(root)} equals its rendering")
        return 0
    have = {r.uid: r.text for r in tier.parse(text).rows}
    want = {r.uid: r.text for r in tier.parse(rendered).rows}
    print(f"differs: {path.relative_to(root)} is not its rendering; run render, or find the hand edit")
    for uid in [u for u in have if have.get(u) != want.get(u)]:
        print(f"  row {uid}")
    return 1


def cmd_add(root: Path, args) -> int:
    path = _index(root)
    text = path.read_text(encoding="utf-8")
    parsed = tier.parse(text)
    if any(r.uid == args.uid for r in parsed.rows):
        print(f"refused: {args.uid} is already a row of the current tier")
        return 2
    entry = root / ".tropo-studio" / "memory" / "entries" / f"{args.uid}.md"
    if not entry.is_file():
        print(f"refused: no studio memory entry {entry.relative_to(root)}")
        return 2
    new = tier.Row(text=f"- [{tier.entry_title(root, args.uid)}](entries/{args.uid}.md)")
    new = tier._row(new.text)
    if parsed.rows:
        parsed.seps.append(parsed.seps[-1])          # the new last row carries the tier's tail
        parsed.seps[-2] = "\n\n"                     # one blank line between it and the row before
    else:
        parsed.seps.append("\n\n")
    parsed.rows.append(new)
    text = parsed.before + "".join(r.text + s for r, s in zip(parsed.rows, parsed.seps)) + parsed.after
    rendered, warnings = tier.render(root, text)
    _write(path, rendered)
    print(f"added: {args.uid} as row {len(parsed.rows)} of the current tier")
    _say([w for w in warnings if args.uid in w])
    return 0


def cmd_drop(root: Path, args) -> int:
    path = _index(root)
    text = path.read_text(encoding="utf-8")
    parsed = tier.parse(text)
    n = next((k for k, r in enumerate(parsed.rows) if r.uid == args.uid), None)
    if n is None:
        print(f"refused: {args.uid} is not a row of the current tier")
        return 2
    row = parsed.rows.pop(n)
    sep = parsed.seps.pop(n)
    if n == len(parsed.rows) and parsed.rows:        # the last row went: its tail moves up
        parsed.seps[-1] = sep
    tail = parsed.seps[-1] if parsed.seps else sep
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entry_line = "- (dropped {} by {}: {}) {}\n".format(stamp, args.as_agent, args.reason, row.text[2:].replace("\n", " "))
    if tier.DROPPED_HEADING in tail:
        tail = tail.rstrip("\n") + "\n" + entry_line + "\n"
    else:
        tail = tail.rstrip("\n") + "\n\n" + tier.DROPPED_HEADING + "\n\n" + entry_line + "\n"
    if parsed.seps:
        parsed.seps[-1] = tail
        text = parsed.before + "".join(r.text + s for r, s in zip(parsed.rows, parsed.seps)) + parsed.after
    else:
        text = parsed.before + tail.lstrip("\n") + parsed.after
    _write(path, text)
    print(f"dropped: {args.uid} moved to the tier's dropped list ({args.reason})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render, check, add to and drop from studio memory's current tier.")
    ap.add_argument("--root", type=Path, default=ROOT, help="Studio root (default: the tree this tool sits in)")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("render", help="rewrite each row from its entry's rule")
    sub.add_parser("check", help="exit 1 when the tier differs from its rendering")
    a = sub.add_parser("add", help="append a row for an entry, then render")
    a.add_argument("uid")
    d = sub.add_parser("drop", help="move a row to the tier's dropped list (ratify first)")
    d.add_argument("uid")
    d.add_argument("--reason", required=True)
    d.add_argument("--as", dest="as_agent", required=True)
    args = ap.parse_args(argv)
    root = args.root.resolve()
    try:
        return {"render": cmd_render, "check": cmd_check, "add": cmd_add, "drop": cmd_drop}[args.command](root, args)
    except ValueError as error:
        print(f"refused: {error}")
        return 2


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
