#!/usr/bin/env python3
"""
---
uid: f01517b5a1cb
name: memory-fold
type: tool
title: "memory-fold — the post-close memory fold as begin, publish, status and reconcile"
status: active
owner: talos
domain: "The retired agent's own memory fold, with the rules held by the machine: the boundary fixed at begin, a create-only snapshot, a section-aware compare-and-swap against the successor's edits, tool-written fold fields, one atomic replace and a receipt per transition, every transition under one short lock."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-memory-fold.py begin --agent <slug> --by <slug-gen> | publish --fold <id> --draft <path> [--commit [--include <path>]...] | status --agent <slug> | reconcile --agent <slug>"
script_path: vault/tools/tropo-memory-fold.py
spawnable_by:
  - all-executives
  - sa.memory-curator
input:
  type: object
  properties:
    agent: {type: string, description: "the agent whose surface is folded (begin, status, reconcile)"}
    by: {type: string, description: "who folds, as <slug>-<gen> (e.g. talos-t106); the generation is read from it unless --generation is given"}
    fold: {type: string, description: "the fold id begin printed: fold:<slug>:<GEN>:<seq>"}
    draft: {type: string, description: "the new surface, written by the agent wherever it likes"}
    commit: {type: boolean, description: "after a publish, commit by pathspec through tropo-commit.py with the trailer Tropo-Fold: <id>: the surface, folds.jsonl and every snapshot the receipts name, nothing else unless --include names it"}
    include: {type: array, description: "with --commit, an entry file you wrote that the draft links, to commit with the fold; a linked file you did not name is listed under not_committed and left for its owner"}
    json: {type: boolean, description: "one JSON object on stdout"}
output:
  type: object
  properties:
    status: {type: string, enum: [begun, published, already-published, refused, reconciled, unreadable]}
    exit_code: {type: integer, description: "0 done or nothing to do, 10 refused (nothing written), 11 the receipts cannot be read (nothing written); status always 0"}
write_scope: ["agents/<slug>/.tropo-capsule/memory/folds.jsonl", "agents/<slug>/.tropo-capsule/memory/history/agent-memory-pre-<GEN>-fold-<seq>.md", "agents/<slug>/.tropo-capsule/memory/<surface>", "agents/<slug>/.tropo-capsule/memory/.fold.lock"]
destructive: false
governance_category: create
created: 2026-10-05
created_by: talos-t106
modified: 2026-10-05
modified_by: talos-t106
version: "1.1"
dev_spec: "f0154b0493ed"
refs:
  - f0154b0493ed
  - f01543be8238
governed_by: 8dd772a0
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: ship
trigger_description: "Reach for this after your retirement close returns, to fold your own memory surface: begin, write the new surface from the lines it shows you, publish. When a fold was interrupted, status says where it stopped and reconcile finishes the bookkeeping."
---
"""
"""tropo-memory-fold: the fold the machine publishes and recovers (dev-spec f0154b0493ed, step B).

    python3 vault/tools/tropo-memory-fold.py begin --agent talos --by talos-t106
    python3 vault/tools/tropo-memory-fold.py publish --fold fold:talos:T106:1 --draft /tmp/new-surface.md --commit
    (add --include <path> for each entry file you wrote that the draft links; a linked file you did not write
     is listed under not_committed and left for its owner)
    python3 vault/tools/tropo-memory-fold.py status --agent talos          # read-only, takes no lock
    python3 vault/tools/tropo-memory-fold.py reconcile --agent talos       # receipts only

begin fixes N (the newline-terminated lines in the agent log now), takes the snapshot and prints
the unfolded lines with the publish command. You write the new surface wherever you like; the
words are yours. publish refuses a stale fold, a missing or altered snapshot, a link that does not
resolve, or a draft that loses or undoes a successor's edit made since begin; otherwise it writes
the fold fields itself (last_curated_boundary: N whatever the draft says), replaces the surface in
one atomic step and records a receipt. The library, its rules and its test hooks are in
lib/memory_fold.py.
"""
import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import memory_fold as mf  # noqa: E402

EXIT_REFUSED = 10
EXIT_UNREADABLE = 11


def _emit(result: dict, as_json: bool, human) -> None:
    if as_json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        human(result)


def _human_begin(r: dict) -> None:
    print(f"BEGUN {r['fold']}: boundary {r['prior_boundary']} -> N={r['boundary']} "
          f"({len(r['window'])} line(s) to fold; prior boundary from {r['prior_boundary_basis']})")
    print(f"  snapshot {r['snapshot']['path']} (sha256 {r['snapshot']['sha256'][:12]})")
    for c in r["classified"]:
        print(f"  classified first: {c['fold']} -> {c['to']} ({c['detail']})")
    for old in r["superseded"]:
        print(f"  superseded: {old}")
    for o in r["skipped_orphans"]:
        print(f"  skipped orphan snapshot (left untouched): {o['path']}")
    for w in r["warnings"]:
        print("  " + w)
    print(f"--- unfolded log lines {r['prior_boundary'] + 1}..{r['boundary']} of {r['log']['path']} ---")
    for row in r["window"]:
        print(f"{row['line']}: {row['text']}")
    print("--- end ---")
    print("Write the new surface wherever you like, then: " + r["publish_command"])


def _human_publish(r: dict) -> None:
    if r["status"] == "already-published":
        print(f"ALREADY PUBLISHED {r['fold']}: {r['detail']}")
    else:
        print(f"PUBLISHED {r['fold']}: boundary {r['prior_boundary']} -> {r['boundary']}, surface "
              f"{r['prior_bytes']} -> {r['new_bytes']} bytes ({r['surface']})")
        for c in r["concurrent_carried"]:
            print(f"  carried the successor's line under {c['section']}: {c['line']}")
        for c in r["concurrent_removed"]:
            print(f"  kept the successor's removal from {c['section']}: {c['line']}")
    for c in r["classified"]:
        print(f"  classified first: {c['fold']} -> {c['to']} ({c['detail']})")
    for w in r.get("warnings", []):
        print("  " + w)
    if r.get("commit"):
        print(f"  commit (exit {r['commit']['exit']}): {r['commit']['output']}")
        for rel in r["commit"].get("not_committed", []):
            print(f"  NOT committed (linked by the draft, new or changed, and not yours unless you name it with "
                  f"--include): {rel}")


def _human_status(r: dict) -> None:
    for note in r.get("notes", []):
        print(note)
    if r.get("unreadable"):
        print(f"UNREADABLE: {r['unreadable']}")
        return
    print(f"Folds of {r['agent']} ({r['receipts']}; surface {r['surface']}):")
    if not r["folds"]:
        print("  none recorded")
    for f in r["folds"]:
        line = f"  {f['fold']}  {f['status']}  boundary {f['prior_boundary']} -> {f['boundary']}  by {f['by']}"
        if f.get("detail"):
            line += f"  ({f['detail']})"
        print(line)
        audit = f.get("audit") or {}
        if audit.get("superseded_by"):
            print(f"      superseded by {audit['superseded_by']}")
        for path in audit.get("skipped_orphans", []):
            print(f"      skipped orphan snapshot (an interrupted begin's, left untouched): {path}")
        if audit.get("published"):
            p = audit["published"]
            print(f"      published at boundary {p['boundary']}: carried {p['concurrent_carried']} line(s) the "
                  f"successor added, kept {p['concurrent_removed']} removal(s)"
                  + (f"; reconciled after an interruption, surface sha256 observed {str(p['observed_sha256'])[:12]}"
                     if p["reconciled"] else ""))
    if r["debt"]:
        print("FOLD DEBT: " + ", ".join(r["debt"]))


def _human_reconcile(r: dict) -> None:
    if not r["classified"]:
        print(f"RECONCILED {r['agent']}: no fold was publishing; nothing written")
    for c in r["classified"]:
        print(f"RECONCILED {c['fold']}: publishing -> {c['to']} ({c['detail']})")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tropo-memory-fold",
                                     description="The post-close memory fold (see the module docstring).")
    parser.add_argument("--root", help="Studio root (default: the Studio this tool sits in)")
    parser.add_argument("--json", action="store_true", help="one JSON object on stdout")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("begin", help="fix N, snapshot, show the unfolded lines")
    b.add_argument("--agent", required=True)
    b.add_argument("--by", required=True, help="<slug>-<gen>, e.g. talos-t106")
    b.add_argument("--generation", help="the folding generation when --by is not <slug>-<gen>")
    p = sub.add_parser("publish", help="check, replace the surface atomically, record the receipt")
    p.add_argument("--fold", required=True)
    p.add_argument("--draft", required=True)
    p.add_argument("--commit", action="store_true", help="then commit by pathspec through tropo-commit.py: the "
                   "surface, folds.jsonl and the snapshots; nothing else unless named with --include")
    p.add_argument("--include", action="append", default=[], metavar="PATH",
                   help="with --commit, also commit this file you wrote (an entry the fold created); repeatable. "
                        "A linked file you did not name is never committed, only listed")
    s = sub.add_parser("status", help="read-only: each fold's state; takes no lock")
    s.add_argument("--agent", required=True)
    r = sub.add_parser("reconcile", help="classify interrupted publishes; receipts only")
    r.add_argument("--agent", required=True)
    r.add_argument("--by", default=None)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else TOOLS.parents[1]

    try:
        if args.command == "begin":
            _emit(mf.begin(root, args.agent, args.by, args.generation), args.json, _human_begin)
        elif args.command == "publish":
            if args.include and not args.commit:
                raise mf.FoldRefused("--include only goes with --commit; nothing written")
            mf.check_includes(root, args.include)          # before anything is written
            result = mf.publish(root, args.fold, args.draft)
            if args.commit:
                result["commit"] = mf.commit(root, result, TOOLS, args.include)
            _emit(result, args.json, _human_publish)
            if args.commit and result["commit"]["exit"] != 0:
                return result["commit"]["exit"]
        elif args.command == "status":
            _emit(mf.status(root, args.agent), args.json, _human_status)
        else:
            _emit(mf.reconcile(root, args.agent, args.by), args.json, _human_reconcile)
    except mf.FoldRefused as exc:
        if args.json:
            print(json.dumps({"status": "refused", "reason": exc.reason, "details": exc.details}, indent=2,
                             ensure_ascii=False))
        else:
            print(f"REFUSED: {exc.reason}", file=sys.stderr)
            for line in exc.details:
                print(f"  {line}", file=sys.stderr)
        return EXIT_REFUSED
    except mf.FoldUnreadable as exc:
        if args.json:
            print(json.dumps({"status": "unreadable", "reason": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"UNREADABLE: {exc}", file=sys.stderr)
        return EXIT_UNREADABLE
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
