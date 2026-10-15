#!/usr/bin/env python3
"""
---
uid: f0151fa936bd
name: tropo-import-batch
type: tool
status: active
owner: talos
domain: "Import a reviewed batch from a manifest: plan, apply, refresh entries, and verify stored copies against a receipt."
trigger_description: "Reach for this when a founder says 'import these files', 'bring this folder in' or 'batch import', or hands you a reviewed manifest of files to bring into the Studio. `plan` validates the whole manifest and prints what apply would do (every refusal named, nothing written); `apply` writes each file's sidecar and entry through the one pair writer as the executive you name, refreshes the index per entry and keeps a receipt of the run; `refresh` re-renders one record from its source; `verify` holds the stored copies to the run's receipt and writes nothing. Reach for this tool for a BATCH a manifest describes; reach for the older import walker (tropo-import-walker.py, create-sidecar) for a single file or a folder reconcile with no manifest."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-import-batch.py {plan <manifest> [--executive SLUG] | apply <manifest> --executive SLUG [--confirm-public] [--confirm-replace-current] | refresh (--uid UID | --manifest M) --executive SLUG [--rebaseline --reason TEXT] | verify (<manifest> | --receipt RUN) [--executive SLUG]} [--studio-root DIR]"
script_path: vault/tools/tropo-import-batch.py
input:
  type: object
  properties:
    command: {type: string, enum: [plan, apply, refresh, verify]}
    manifest: {type: string, description: "plan, apply, verify, refresh --manifest: the reviewed manifest file"}
    executive: {type: string, description: "apply and refresh: the executive stamped as the editor (required); plan and verify: optional"}
    studio_root: {type: string, description: "the Studio root; default the Studio this tool sits in"}
    confirm_public: {type: boolean, description: "apply: allow entries whose scope is outside the private names"}
    confirm_replace_current: {type: boolean, description: "apply: allow replacing a source's current identity (the plan names the inbound references)"}
    uid: {type: string, description: "refresh: the record to re-render from its source"}
    rebaseline: {type: boolean, description: "refresh: accept a drifted source (needs reason)"}
    reason: {type: string, description: "refresh --rebaseline: why the drifted source is accepted"}
    receipt: {type: string, description: "verify: the run whose receipt every comparison is rebuilt from"}
  required: [command]
output:
  type: object
  properties:
    exit_code: {type: integer, description: "0 the plan is printed, apply or refresh completed (or had nothing to do), or verify passed; 1 refused, failed or not verified; 2 a usage error or no Studio"}
governance_category: update
spawnable_by:
  - all-executives
  - all-companions
created: 2026-10-10
created_by: talos-t115
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
---

## Intent

tropo-import-batch.py: import the batch a reviewed manifest describes, validated whole before anything is written.

Importer v2, dev-spec f0150d693472 (vault/files/importer-v2-a-batch-manifest-validated-whole-before-any-f0150d693472.md).

    python3 vault/tools/tropo-import-batch.py plan <manifest> [--studio-root DIR] [--executive SLUG]
    python3 vault/tools/tropo-import-batch.py apply <manifest> --executive SLUG [--studio-root DIR] [--confirm-public]
                                              [--confirm-replace-current]
    python3 vault/tools/tropo-import-batch.py refresh (--uid UID | --manifest M) --executive SLUG [--studio-root DIR]
                                              [--rebaseline --reason TEXT]
    python3 vault/tools/tropo-import-batch.py verify (<manifest> | --receipt RUN) [--studio-root DIR] [--executive SLUG]

BUILT: `plan`, `apply`, `refresh` and `verify` (handoff steps 2 to 6 of 7: AC1, AC3 to AC8, AC14, and AC7's receipt
files: entries.jsonl, baseline.json, attempts.jsonl, amendments.jsonl, rebaselines.jsonl, legacy.jsonl).

A SOURCE THAT ALREADY CARRIES AN IDENTITY (AC14): plan classifies it (current, foreign, inconsistent, unusable) and
prints the classification on its line with the disposition (`legacy: preserve`, a current identity's default, or
`legacy: replace`, a foreign one's), refusing what the rules cannot do; a replace of a current identity is a WARNING
naming the inbound references, and apply refuses it without --confirm-replace-current.

`plan` reads the manifest with a real YAML parser and validates the whole of it (lib/import_manifest.py) before it
prints anything. If anything is wrong it prints every refusal, each naming its entry and its key, and nothing else, and
exits 1. Otherwise it prints, per entry, what apply will do (create, refresh or unchanged, from the run's receipt; an
edit of a finished entry under the same run id is marked as an amendment) with the owner and the scope that entry
resolves to; the folders apply will create although the manifest names no entry for them; a WARNING naming every
entry whose scope is outside the private names (apply will require --confirm-public for them); and the counts; and
exits 0. Either way it writes nothing. (The main guard's tool_run wrapper writes one begin and one end telemetry line
into this tool's own Studio's tool-log, as every wrapped tool does; plan itself writes nothing.)

`apply` (lib/import_apply.py) runs the same validation, requires --executive (the editor it stamps), takes the walker's
reconciler lock only when it will write, writes each entry through lib/import_pair.py, runs the targeted index refresh
for each, stops at the first failure, and keeps the run's receipt in .tropo-studio/import-runs/<run>/. An exact repeat
writes nothing.

`refresh` (lib/import_apply.py, RefreshRun) re-renders a record's sidecar and entry from the sidecar, the authority,
with the source's hash recomputed into both, the scope from the run's approved record, and the targeted index refresh;
a record that already agrees is not touched. `--rebaseline --reason` accepts a drifted source: one rebaselines.jsonl
line, and an amendment line when the manifest's expected sha256 is reconciled; baseline.json is never rewritten.

`verify` (lib/import_verify.py) is read-only and deterministic: it holds every stored copy of the run's records to the
approved record in the receipt and prints one JSON object of its checks, then a short summary; exit 0 only when no
ERROR was found and at least one entry was checked. `--receipt RUN` rebuilds every comparison from the receipt alone.

The walker is loaded as a library by tropo-folder.py's own loader: this tool loads tropo-folder.py and uses its
`walker`, and reuses its _preflight_index_authority. The allowed scopes are the validator's
VALID_EXTRACTION_SCOPE_VALUES.

Exit: 0 the plan is printed, apply or refresh completed (or had nothing to do), or verify passed; 1 refused, failed or
not verified; 2 a usage error or no Studio.
"""

from __future__ import annotations

import argparse
import collections
import importlib.util
import sys
from pathlib import Path

from lib import import_apply
from lib import import_manifest
from lib import import_verify

SCRIPT_DIR = Path(__file__).resolve().parent
EXIT_OK, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2
#: The targeted index refresh apply runs for each record it writes (AC4).
INDEXER = SCRIPT_DIR / "tropo-rebuild-index.py"


def _load_sibling(filename: str, name: str):
    """A sibling tool loaded by path as a library, as tropo-folder.py loads the walker. Registered in sys.modules
    before it runs, because tropo-folder.py's dataclasses look their module up there."""
    spec = importlib.util.spec_from_file_location(name, str(SCRIPT_DIR / filename))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def refusal_line(refusal) -> str:
    return f"REFUSED: {refusal.entry} key {refusal.key}: {refusal.cause}: {refusal.detail}"


def entry_line(entry, context=None) -> str:
    line = (f"  {entry.action} {entry.kind:<6} {entry.rel}  owner={entry.owner} ({entry.owner_from})  "
            f"scope={entry.scope} ({entry.scope_from})")
    if entry.amendment:
        line += "  amendment (an edit under the same run id; the baseline stays as the original evidence)"
    if entry.unrecorded and not entry.adopting:
        line += "  receipt line pending (its record is on disk; apply finishes it)"
    note = import_manifest.legacy_note(context, entry) if context is not None else ""
    if note:
        line += f"  {note}"
    return line


def warning_line(warning) -> str:
    return f"WARNING: {warning.entry}: {warning.detail}; apply will require --confirm-public (AC3)"


def cmd_plan(args) -> int:
    folder = _load_sibling("tropo-folder.py", "_tropo_folder_for_import_batch")
    walker = folder.walker
    try:
        studio_root = walker.resolve_studio_root(args.studio_root)
    except SystemExit as exc:
        print(f"tropo-import-batch: {exc}", file=sys.stderr)
        return EXIT_USAGE
    validator = _load_sibling("tropo-validate.py", "_tropo_validate_for_import_batch")
    manifest = Path(args.manifest)
    report = import_manifest.validate(
        studio_root, manifest, walker=walker, folder=folder,
        allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES, executive=args.executive)
    if report.refusals:
        for refusal in report.refusals:
            print(refusal_line(refusal))
        print(f"plan: refused: {len(report.refusals)} refusal(s); nothing was written, and nothing will be until the "
              "whole manifest passes")
        return EXIT_REFUSED
    context = report.context
    import_manifest.resolve_actions(context)
    print(f"plan: manifest {args.manifest} (sha256 {context.manifest_sha256}), run {context.run}, "
          f"{len(report.entries)} entries")
    for entry in report.entries:
        print(entry_line(entry, context))
    implicit = import_manifest.intermediate_folders(context)
    if implicit:
        print(f"plan: apply will also create {len(implicit)} folder(s) the manifest names no entry for, the walker's "
              f"way, with the executive as owner, creator and editor: {', '.join(implicit)}")
    for note in import_manifest.folder_notes(context):
        print(note)
    for warning in report.warnings:
        print(warning_line(warning))
    for warning in import_manifest.replace_warnings(context):
        print(warning)
    for warning in context.contact_warnings:  # AC11: a WARN of the shared contact scan, named, never refusing
        print(f"WARNING: {warning.entry} key {warning.key}: {warning.detail}")
    actions = collections.Counter(entry.action for entry in report.entries)
    print(f"plan: {len(report.entries)} entries ({', '.join(f'{a} {n}' for a, n in sorted(actions.items()))}); "
          f"{len(report.warnings)} warning(s); nothing was written")
    return EXIT_OK


def cmd_apply(args) -> int:
    folder = _load_sibling("tropo-folder.py", "_tropo_folder_for_import_batch")
    walker = folder.walker
    try:
        studio_root = walker.resolve_studio_root(args.studio_root)
    except SystemExit as exc:
        print(f"tropo-import-batch: {exc}", file=sys.stderr)
        return EXIT_USAGE
    validator = _load_sibling("tropo-validate.py", "_tropo_validate_for_import_batch")
    return import_apply.ApplyRun(
        studio_root, Path(args.manifest), walker=walker, folder=folder,
        allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES, executive=args.executive,
        confirm_public=args.confirm_public, indexer=INDEXER, refusal_line=refusal_line,
        confirm_replace_current=args.confirm_replace_current).run()


def cmd_refresh(args) -> int:
    folder = _load_sibling("tropo-folder.py", "_tropo_folder_for_import_batch")
    walker = folder.walker
    try:
        studio_root = walker.resolve_studio_root(args.studio_root)
    except SystemExit as exc:
        print(f"tropo-import-batch: {exc}", file=sys.stderr)
        return EXIT_USAGE
    validator = _load_sibling("tropo-validate.py", "_tropo_validate_for_import_batch")
    return import_apply.RefreshRun(
        studio_root, uid=args.uid, manifest_path=Path(args.manifest) if args.manifest else None, walker=walker,
        folder=folder, allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES, executive=args.executive,
        rebaseline=args.rebaseline, reason=args.reason, indexer=INDEXER, refusal_line=refusal_line).run()


def cmd_verify(args) -> int:
    folder = _load_sibling("tropo-folder.py", "_tropo_folder_for_import_batch")
    walker = folder.walker
    try:
        studio_root = walker.resolve_studio_root(args.studio_root)
    except SystemExit as exc:
        print(f"tropo-import-batch: {exc}", file=sys.stderr)
        return EXIT_USAGE
    validator = _load_sibling("tropo-validate.py", "_tropo_validate_for_import_batch")
    return import_verify.Verify(
        studio_root, walker=walker, folder=folder, allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES,
        manifest_path=Path(args.manifest) if args.manifest else None, run=args.receipt, executive=args.executive,
        refusal_line=refusal_line).run()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="tropo-import-batch.py",
        description="Import the batch a reviewed manifest describes (importer v2): `plan`, `apply`, `refresh` and "
                    "`verify`.")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="validate the whole manifest and print what apply would do; writes nothing")
    plan.add_argument("manifest", help="the manifest (YAML)")
    plan.add_argument("--studio-root", default=None, help="the Studio (default: found from the working directory)")
    plan.add_argument("--executive", default=None,
                      help="the executive running the import: the owner when the manifest names none")
    apply = commands.add_parser("apply", help="validate the whole manifest, then write it under the reconciler lock")
    apply.add_argument("manifest", help="the manifest (YAML)")
    apply.add_argument("--studio-root", default=None, help="the Studio (default: found from the working directory)")
    apply.add_argument("--executive", default=None,
                       help="the executive running the import (required): stamped as creator and editor, and the "
                            "owner when the manifest names none")
    apply.add_argument("--confirm-public", action="store_true",
                       help="write the entries whose scope is outside the private names (AC3); without it they are "
                            "refused by name")
    apply.add_argument("--confirm-replace-current", action="store_true",
                       help="replace this Studio's current identities the manifest marks legacy: replace (AC14): the "
                            "old entry archived with superseded_by; without it each is refused, naming its inbound "
                            "references")
    refresh = commands.add_parser("refresh", help="re-render a record's sidecar and entry from its sidecar (the "
                                                  "authority), the source's hash in both, and its index row")
    target = refresh.add_mutually_exclusive_group(required=True)
    target.add_argument("--uid", default=None, help="the record to refresh (one a run's receipt records)")
    target.add_argument("--manifest", default=None, help="refresh every finished file entry of this manifest's run")
    refresh.add_argument("--studio-root", default=None, help="the Studio (default: found from the working directory)")
    refresh.add_argument("--executive", default=None, help="the executive running the refresh (required): the editor")
    refresh.add_argument("--rebaseline", action="store_true",
                         help="accept each drifted source's bytes as its value (AC7): one rebaselines.jsonl line each")
    refresh.add_argument("--reason", default=None, help="why the drifted bytes are accepted (required with "
                                                        "--rebaseline)")
    verify = commands.add_parser("verify", help="check the run, read-only: every stored copy against the approved "
                                                "record in the receipt (AC8); exit 0 only when no ERROR and at least "
                                                "one entry checked")
    verify.add_argument("manifest", nargs="?", default=None, help="the manifest of the run to verify")
    verify.add_argument("--receipt", default=None, metavar="RUN", help="verify from the receipt alone (AC7)")
    verify.add_argument("--studio-root", default=None, help="the Studio (default: found from the working directory)")
    verify.add_argument("--executive", default=None,
                        help="the owner when the manifest names none (as plan resolves it)")
    args = parser.parse_args(argv)
    if args.command == "verify":
        if (args.manifest is None) == (args.receipt is None):
            parser.error("verify takes a manifest or --receipt RUN, one of the two")
        if args.receipt is not None and not import_manifest._RUN.fullmatch(args.receipt):
            parser.error(f"--receipt {args.receipt!r} is not a run id")
        return cmd_verify(args)
    if args.command == "apply":
        return cmd_apply(args)
    if args.command == "refresh":
        if args.reason is not None and not args.rebaseline:
            parser.error("--reason belongs to --rebaseline: a plain refresh accepts no source bytes")
        return cmd_refresh(args)
    return cmd_plan(args)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
