#!/usr/bin/env python3
"""
---
uid: f015c20099d4
title: post-upgrade-diagnostic — Tool
name: post-upgrade-diagnostic
type: tool
status: active
owner: talos
domain: "After an upgrade: run the shipped instruments on a disposable copy of the upgraded Studio and print one verdict, one receipt and its boundary. Writes nothing in the Studio it judges except the tool-call log."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-post-upgrade-diagnostic.py [--as SLUG] [--receipt PATH] [--studio PATH] [--json]"
script_path: vault/tools/tropo-post-upgrade-diagnostic.py
input:
  type: object
  properties:
    as:
      type: string
      description: "The operating agent's registered slug (the actor exercise A writes as). Default: the copy's only unified entry carrying agent: and party_uid:."
    receipt:
      type: string
      description: "Where to write the receipt (tropo.post-upgrade-diagnostic/1); refused inside the Studio tree. Default: printed on stdout."
    studio:
      type: string
      description: "The Studio to diagnose. Default: the tree this script sits in."
    json:
      type: boolean
      description: "Print the receipt as the one JSON object on stdout instead of the report."
destructive: false
audit_required: false
writes_scope:
  - .tropo-studio/tool-log/**
governance_category: lifecycle
description: "Exercises A, B and C of the post-upgrade machinery acceptance battery (f015528c8005), then tropo-preflight, tropo-test and the import scanner, each through its own shipped CLI on a scratch copy of the Studio, read only from their exits and JSON. FAIL beats UNAVAILABLE beats PASS; exit 1, 3, 0, and 2 for a refusal. The boundary is printed with every verdict."
trigger_description: "Run at Step 9 of the update walk (166c07db), after the apply and its checks, with --as and --receipt \"$STAGING/diagnostic-receipt.json\"."
created: 2026-10-07
created_by: talos-t110
modified: 2026-10-07
modified_by: talos-t110
schema_version: 2
extraction_scope: ship
refs:
  - f0152d36c336
  - f015528c8005
tags:
  - tool
  - cli
  - post-upgrade
  - diagnostic
---
"""
from __future__ import annotations

import sys

# Before any import of lib/: the diagnostic's own process writes no __pycache__ into the Studio
# it judges (Talos T110's phase 2 pin). A plain `python3` would otherwise cache every lib module
# it imports, a non-observational write in AC2's scope. Its children run with -B and
# PYTHONDONTWRITEBYTECODE=1 as well.
sys.dont_write_bytecode = True

"""tropo-post-upgrade-diagnostic: dev-spec f0152d36c336 (locked v0.4), Step A.

An orchestrator, never a new check: lib/post_upgrade_diagnostic.py holds the registry, the live
inventory, the copy, the scrubbed environment, the six primitives, the fold, the boundary and the
receipt. This file is the command: its four flags, its refusals, what it prints and the exit.

No flag lets anyone supply or override a verdict.
"""

import argparse
import json
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import post_upgrade_diagnostic as pud  # noqa: E402


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _refuse(reason: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"schema": pud.SCHEMA, "status": "refused", "reason": reason},
                         indent=2, sort_keys=True))
    print(f"REFUSED: {reason}", file=sys.stderr)
    return pud.REFUSAL_EXIT


def main(argv=None, *, timeouts=None) -> int:
    """`timeouts` is for this tool's own tests (a primitive past a lowered timeout); no flag
    exposes it, and it can only make a primitive UNAVAILABLE, never PASS."""
    parser = argparse.ArgumentParser(
        description=("Run the shipped instruments on a disposable copy of this upgraded Studio "
                     "and print one verdict, one receipt and its boundary."))
    parser.add_argument("--as", dest="actor", metavar="SLUG",
                        help="the operating agent's registered slug (exercise A's actor)")
    parser.add_argument("--receipt", metavar="PATH",
                        help="write the receipt here (outside the Studio tree); default: stdout")
    parser.add_argument("--studio", metavar="PATH",
                        help="the Studio to diagnose (default: the tree this script sits in)")
    parser.add_argument("--json", action="store_true",
                        help="print the receipt as one JSON object instead of the report")
    args = parser.parse_args(argv)

    studio = Path(args.studio).resolve() if args.studio else Path(__file__).resolve().parents[2]
    if not ((studio / "vault").is_dir() and (studio / ".tropo").is_dir()):
        return _refuse(f"not a Tropo Studio (no vault/ and .tropo/): {studio}", args.json)
    if args.actor is not None and not args.actor.strip():
        return _refuse("--as is blank: name the operating agent's registered slug", args.json)
    receipt_path = None
    if args.receipt:
        receipt_path = Path(args.receipt).expanduser()
        receipt_path = (receipt_path.parent.resolve() / receipt_path.name)
        if _inside(receipt_path, studio):
            return _refuse(f"--receipt {receipt_path} is inside the Studio being diagnosed; a "
                           f"receipt there is a write in the Studio it judges. Put it outside "
                           f"(the update walk uses $STAGING/diagnostic-receipt.json).", args.json)
        if not receipt_path.parent.is_dir():
            return _refuse(f"--receipt {receipt_path}: its folder does not exist", args.json)
    scratch_parent = Path(tempfile.gettempdir()).resolve()
    if _inside(scratch_parent, studio):
        return _refuse(f"the scratch folder {scratch_parent} (TMPDIR) is inside the Studio being "
                       f"diagnosed; the copy made there would be a write in the Studio it judges, "
                       f"and a copy of itself. Point TMPDIR outside the Studio.", args.json)

    receipt = pud.diagnose(studio, actor=args.actor, tool_path=Path(__file__).resolve(),
                           timeouts=timeouts)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if receipt_path is not None:
        try:
            receipt_path.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"RECEIPT NOT WRITTEN: {receipt_path}: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            return pud.REFUSAL_EXIT
    if args.json:
        print(text)
    else:
        print(pud.render(receipt))
        if receipt_path is not None:
            print(f"RECEIPT: {receipt_path}")
        else:
            print("RECEIPT:")
            print(text)
        _print_root_guidance(studio)
    return receipt["exit"]


#: The human report's heading for owner-file edits; the Update Walk's Step 10 names it.
OWNER_EDITS_HEADING = "OWNER FILE EDITS (not part of the verdict; act after the walk's receipt checks):"


def _owner_trigger_files(studio: Path) -> tuple[list, list]:
    """The owner files the existing compaction-trigger check fails, read from that check's own
    findings (tropo-validate's check_compact_continue_trigger_copy, run read-only on the Studio).
    Returns (files, warnings)."""
    import importlib.util

    from lib import root_guidance
    try:
        name = "tropo_validate_for_owner_edits"
        validate = sys.modules.get(name)
        if validate is None:
            spec = importlib.util.spec_from_file_location(
                name, Path(__file__).resolve().parent / "tropo-validate.py")
            validate = importlib.util.module_from_spec(spec)
            sys.modules[name] = validate  # its dataclasses look their module up here
            try:
                spec.loader.exec_module(validate)
            except BaseException:
                sys.modules.pop(name, None)
                raise
        found, _, _ = validate.check_compact_continue_trigger_copy(studio, customer_mode=True)
    except Exception as exc:  # noqa: BLE001 -- an advisory never changes the verdict
        return [], [f"  [WARN] the compaction-trigger lines could not be checked "
                    f"({type(exc).__name__}: {exc})"]
    return root_guidance.owner_trigger_files(found, studio), []


def _print_root_guidance(studio: Path) -> None:
    """After the verdict and receipt, in the human report only: name every owner file with a due
    edit (the filing block, a stale compaction-trigger line) and point at the one playbook note
    that tells the owner's agent how to offer them. Read-only, and outside the receipt, the JSON
    and the exit; the validator's FAIL stays as it is."""
    try:
        from lib import root_guidance
        trigger_files, lines = _owner_trigger_files(studio)
        lines = lines + root_guidance.advisory_lines(studio, trigger_files=trigger_files)
    except Exception as exc:  # noqa: BLE001 -- an advisory never changes the verdict
        lines = [f"  [WARN] owner files could not be checked ({type(exc).__name__}: {exc})"]
    if lines:
        print()
        print(OWNER_EDITS_HEADING)
        print("\n".join(lines))


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
