#!/usr/bin/env python3
"""
---
uid: f0154b8e1c73
title: tropo-ops-log — append to and read the sharded studio-ops log
name: tropo-ops-log
type: tool
status: active
owner: talos
domain: "Append one studio-ops row to THIS clone's shard, or read the union of every shard. The shell-facing face of lib/ops_log."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-ops-log.py append --runner <r> --event <e> --result "<text>"
script_path: vault/tools/tropo-ops-log.py
destructive: false
governance_category: studio-ops
created: 2026-09-20
created_by: talos-t87
governed_by: 8dd772a0
---

WHY THIS EXISTS, and it is metis-g141's call rather than mine.

The ops log is sharded one file per writer instance (`f015935d0982`), so a writer
must resolve its own shard before appending. In Python that is one import. From a
SHELL — the boot fast-path's step 5.1.6 snippet, a git hook, a night runner — it
would mean embedding a `python3 -c` with a sys.path insert and a lib import inside
a one-liner, which is how a boot instruction acquires a way to go subtly wrong.

She asked, before editing the fast-path, whether a boot-inline writer should call
`append_row` directly or whether a CLI should exist. A CLI. The shell should say
what it means and nothing about where the file lives.

The OLD boot line appended to a path:

    echo '{"at": "...", "runner": "update-discovery", ...}' >> vault/studio-ops/log.jsonl

which is exactly the shared-tail append that lost five run_complete rows to a
rebase. Replacing it with a path is replacing one hazard with a newer one; the
point of this tool is that no caller needs to know a path at all.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO / "vault" / "tools"))
from lib import ops_log  # noqa: E402


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Append to, or read, the sharded studio-ops log.")
    sub = parser.add_subparsers(dest="action")

    ap = sub.add_parser("append", help="append one row to THIS clone's shard")
    ap.add_argument("--runner", required=True,
                    help="the scheduled item this row is about (roster.json name)")
    ap.add_argument("--event", required=True,
                    help="run_complete | held | dispatched | stale_broadcast | ...")
    ap.add_argument("--result", default="",
                    help="one line of what happened; for a held row, why it is held (stored as the row's `reason`)")
    ap.add_argument("--at", default=None,
                    help="ISO-8601 UTC; defaults to now. Pass a real timestamp, never "
                         "a guess: overdue math reads this field.")
    ap.add_argument("--precision", default="datetime", choices=["datetime", "date"])
    ap.add_argument("--by-actor", default="tool", choices=["tool", "agent", "human-principal"])
    ap.add_argument("--by-id", default="tropo-ops-log",
                    help="who did it — the tool name, or the agent generation")
    ap.add_argument("--json", action="store_true", help="print the row and shard as JSON")

    rp = sub.add_parser("read", help="the union of every shard, oldest source first")
    rp.add_argument("--runner", default=None, help="only rows for this runner")
    rp.add_argument("--json", action="store_true")

    sub.add_parser("shard", help="print the shard path this clone writes to")

    args = parser.parse_args()
    action = args.action or "read"

    if action == "shard":
        print(ops_log.shard_path(STUDIO))
        return 0

    if action == "read":
        rows, bad = ops_log.read_rows(STUDIO)
        if args.runner:
            rows = [r for r in rows if isinstance(r, dict) and r.get("runner") == args.runner]
        if args.json:
            print(json.dumps({"rows": rows, "bad_lines": bad}))
            return 0
        for row in rows:
            print(json.dumps(row, sort_keys=True))
        # Say what could NOT be read, on stderr so it never pollutes the rows.
        if bad:
            print(f"[WARN] {bad} unparseable line(s) in the studio-ops shards — "
                  f"reported, not skipped silently", file=sys.stderr)
        return 0

    # A hold's text is its `reason`: that is the key the status report reads for a held row (f015fc44d51b). Every other
    # event keeps `result`, which the report reads for a failed run.
    text_key = "reason" if args.event == "held" else "result"
    row = {
        "at": args.at or _now(),
        "precision": args.precision,
        "runner": args.runner,
        "event": args.event,
        text_key: str(args.result)[:400],
        "by": {"actor": args.by_actor, "id": args.by_id},
    }
    shard = ops_log.append_row(STUDIO, row)
    if args.json:
        print(json.dumps({"row": row, "shard": str(shard.relative_to(STUDIO))}))
    else:
        print(f"[DONE] {args.runner} {args.event} -> {shard.relative_to(STUDIO)}")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
