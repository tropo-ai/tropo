#!/usr/bin/env python3
"""
---
uid: f0154c56c8fa
title: check-identifiers — Tool
name: check-identifiers
type: tool
status: active
owner: argus
domain: "Does an identifier this Studio asserts actually name anything? Resolves bare hex tokens across every namespace that mints them — Git commits, governed records wherever they are filed, memory entries, event streams, pipeline steps — and reports the ones that name nothing. Warn-only, always: it never refuses and never exits nonzero on a finding."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-check-identifiers.py [--commits N | --file PATH ... | --text STR] [--json] [--studio PATH]"
script_path: vault/tools/tropo-check-identifiers.py
belt: true
belt_moment: verify and land
belt_invocation: "python3 vault/tools/tropo-check-identifiers.py"
belt_example: "python3 vault/tools/tropo-check-identifiers.py --commits 20"
input:
  type: object
  properties:
    commits:
      type: integer
      description: "Scan the last N commit messages."
    file:
      type: array
      description: "Scan these files' text."
    text:
      type: string
      description: "Scan a literal string (for a quick check before writing it down)."
    json:
      type: boolean
      description: "Machine-readable findings."
destructive: false
audit_required: false
writes_scope: []
governance_category: verification
description: "f0154c56c8fa. Two Argus generations in a row recorded the same failure in their own handover letters — identifiers typed from memory instead of read, including a commit hash that did not exist. The cure had always been prose, and the prose did not work. This is the mechanical check: it resolves a token or it says nobody knows what that is."
domain_tags:
  - verification
  - identifiers
  - self-healing
trigger_description: "Run before writing an identifier into a commit message, a spec, or a governed record — and over a range of commits to audit what has already been claimed. Catches an identifier that names NOTHING; it cannot catch a real identifier used wrongly, which needs a run or a non-author."
created: 2026-09-19
created_by: argus-a188
governed_by: 8dd772a0
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: ship
refs:
  - f015a7546c60
tags:
  - tool
  - cli
  - verification
---
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.identifier_resolution import Resolver, scan_text  # noqa: E402


def resolve_studio_root(explicit: str | None = None) -> Path:
    if explicit:
        root = Path(explicit).resolve()
        if not (root / "vault").is_dir():
            raise SystemExit(f"REFUSED: {root} has no vault/ — not a Studio root")
        return root
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "vault").is_dir() and (candidate / "agents").is_dir():
            return candidate
    raise SystemExit("REFUSED: could not resolve Studio root")


def scan_commits(root: Path, count: int, resolver: Resolver) -> list:
    done = subprocess.run(
        ["git", "log", f"-{count}", "--format=%H%x00%B%x01"],
        cwd=root, capture_output=True, text=True,
    )
    if done.returncode != 0:
        return [{"where": "git", "error": (done.stderr or "").strip()[:200]}]
    findings = []
    for chunk in done.stdout.split("\x01"):
        if not chunk.strip():
            continue
        sha, _, body = chunk.partition("\x00")
        for row in scan_text(body, resolver):
            row["where"] = f"commit {sha[:9]}"
            findings.append(row)
    return findings


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Report identifiers that name nothing. WARN-ONLY: this tool never "
            "refuses and never exits nonzero because of a finding — a check "
            "that blocks on a heuristic is how the heuristic gets switched off."
        )
    )
    parser.add_argument("--commits", type=int, help="scan the last N commit messages")
    parser.add_argument("--file", action="append", default=[], help="scan a file's text")
    parser.add_argument("--text", help="scan a literal string")
    parser.add_argument("--studio", help="studio root (default: auto)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if not (args.commits or args.file or args.text):
        parser.error("give one of --commits, --file or --text")

    root = resolve_studio_root(args.studio)
    resolver = Resolver(root)
    findings: list = []

    if args.commits:
        findings += scan_commits(root, args.commits, resolver)
    for name in args.file:
        path = Path(name)
        if not path.is_file():
            findings.append({"where": name, "error": "not a file"})
            continue
        for row in scan_text(path.read_text(encoding="utf-8", errors="replace"), resolver):
            row["where"] = name
            findings.append(row)
    if args.text:
        for row in scan_text(args.text, resolver):
            row["where"] = "--text"
            findings.append(row)

    if args.json:
        print(json.dumps({"findings": findings, "count": len(findings)}, indent=2))
        return 0

    if not findings:
        # Say what was checked, not just that nothing was found. "No findings"
        # and "nothing ran" print the same reassuring silence otherwise, which
        # is the exact defect this Studio keeps paying for (crew pin
        # f015a7546c60) and which this tool has no licence to reproduce.
        scanned = []
        if args.commits:
            scanned.append(f"{args.commits} commit message(s)")
        if args.file:
            scanned.append(f"{len(args.file)} file(s)")
        if args.text:
            scanned.append("one string")
        if resolver.examined == 0:
            # NOT a pass. Nothing was examined, and saying "every one resolved"
            # here is the empty state wearing the face of success — the class
            # metis-g141 named on 2026-09-20 and the one this tool has least
            # licence to reproduce while reporting on identifiers.
            print(f"identifiers: NO IDENTIFIER-SHAPED TOKEN WAS FOUND in "
                  f"{', '.join(scanned)}. Nothing was checked, which is not the "
                  f"same as nothing being wrong — if you expected tokens here, "
                  f"the input or the tokenizer is the problem.")
            return 0
        print(f"identifiers: all {resolver.examined} resolved — checked "
              f"{', '.join(scanned)} against {len(resolver._vault)} declared uids, "
              f"{len(resolver._memory)} memory entries, "
              f"{len(resolver._streams)} event streams, and Git.")
        return 0

    print(f"identifiers: {len(findings)} that name nothing\n")
    for row in findings:
        if row.get("error"):
            print(f"  [{row['where']}] could not scan: {row['error']}")
            continue
        print(f"  {row['token']}  [{row['where']}]")
        print(f"      … {row['context']}")
    print("\nEach names nothing in any namespace this Studio mints: Git, governed\n"
          "records (wherever filed), memory entries, event streams, pipeline steps.\n"
          "Warn-only — nothing is blocked. Fix the text, or file what is missing.")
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
