#!/usr/bin/env python3
"""
---
uid: f01583a9e0bd
name: tropo-convert-notes
type: tool
status: active
owner: talos
domain: "Convert reviewed older records into typed records through a planned, reversible manifest, preserving and verifying references."
trigger_description: "Reach for this when a Studio holds older notes about people, companies, interactions or tasks that should become typed records, or a typed record must be re-minted as another type. Draft a manifest that names each old uid and the new type and fields, show the principal the plan, apply it, verify the mapping, and roll it back if needed. A record's type never changes in place: each new record is minted with supersedes, the old one is archived with superseded_by, and every reference across the Studio is re-pointed except the identity, provenance and protected ones, which are kept and reported."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-convert-notes.py [--json] [--studio DIR] {plan <manifest> | apply <manifest> [--allow-dirty] | verify <run> | rollback <run>}"
script_path: vault/tools/tropo-convert-notes.py
input:
  type: object
  properties:
    command: {type: string, enum: [plan, apply, verify, rollback]}
    manifest: {type: string, description: "plan and apply: the conversion manifest (YAML): batch, conversions, optional cases"}
    run: {type: string, description: "verify and rollback: the run id (the manifest's batch.run)"}
    allow_dirty: {type: boolean, description: "apply: proceed although tracked governed files have uncommitted changes (the answer and the receipt say so)"}
    json: {type: boolean, description: "print the ONE answer object instead of its text rendering"}
    studio: {type: string, description: "the Studio root; default the Studio this tool sits in"}
  required: [command]
output:
  type: object
  properties:
    command: {type: string}
    status: {type: string, enum: [PLAN, APPLIED, VERIFIED, FAILED, ROLLED_BACK, REFUSED]}
    refusal: {type: [object, "null"], description: "code, cause, way_forward and exit_code; a refused manifest lists its refusals by entry and key"}
    exit_code: {type: integer, description: "0 done; 1 refused, or the mapping does not hold (nothing written by a refusal); 2 usage; 3 the index is unusable"}
governance_category: update
spawnable_by:
  - all-executives
  - all-companions
created: 2026-10-09
created_by: talos-t114
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
---

## Intent

ERM B4, conversion (dev-spec f0151e47e6f6, AC10 and AC11): turn a Studio's older records into typed records
without breaking a single reference. Core capsule Rule 4 says a record's type does not change in place, so
every conversion takes route 2: mint a new record, supersede the old, re-point every inbound reference, and
prove the mapping.

## Usage

python3 vault/tools/tropo-convert-notes.py --help lists the commands. Every command takes --json.

## Input / Output

One answer object per command; the text form is that object rendered by `render`, which takes the object and
nothing else. The manifest format is lib/parties_draft.py's (the conversion kind).

## Governance

`plan` and `verify` read and write nothing. `apply` writes, only after the whole plan passes and only on a clean
governed tree (or with --allow-dirty, said in the answer and the receipt): it mints each new record through the
typed minter, fills it, supersedes each old record (status and state together for a typed record), re-points
the references the one retained-exception policy lets it rewrite, registers the changed records through the
sealed writer, and runs the mapping check. Its journal and receipt are under .tropo-studio/conversion-runs/<run>/.
On any failure it restores every file it touched and removes every record it minted. `rollback` restores a
completed run's files from the journal while no later edit has touched them. Nothing here confirms, merges or
guesses, and nothing selects a record by a Studio's own vocabulary: the manifest names every record.

## Verification

vault/tools/tests/test_extraction_curation_f0151e47e6f6.py: Route2ConversionIsGeneralAndChecked (AC10) and
ConversionIsAtomicAndReversible (AC11), with their controls (--list-controls).

## Failure Modes

A refusal names its cause and the way forward (exit 1). A refused manifest names each entry and key. A failed
apply is restored byte for byte and says so; a failed restore names the files it could not put back. A failed
re-registration after a rollback is said plainly with its repair command.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import route2  # noqa: E402

STUDIO_ROOT = TOOLS.parents[1]
HELP = """tropo-convert-notes: convert a Studio's older records to typed records by route 2
(ERM B4, dev-spec f0151e47e6f6).

  python3 vault/tools/tropo-convert-notes.py [--json] [--studio DIR] COMMAND ...

  plan <manifest>                    validate the whole manifest; say what apply will do
  apply <manifest> [--allow-dirty]   mint, supersede, re-point, register and check, atomically
  verify <run>                       the mapping check of a completed run
  rollback <run>                     undo a completed run from its journal

THE MANIFEST (lib/parties_draft.py) names each old uid and the new type and fields: batch (run, executive,
scope private), conversions (old, type, fields, sections, review), and optional cases (people-tool questions
to compare before and after). Route 2 selects ONLY what the manifest names.

WHAT EACH COMMAND DOES NOT DO. plan writes nothing and mints nothing. verify writes nothing. apply never
changes a record's type in place, never deletes a record, never rewrites an identity line, a provenance field,
a locked or protected carrier, or an evidence record's content (those are kept and reported), and never
confirms, merges or guesses. rollback never undoes a later edit: it refuses, naming the file. `<command>
--help` says more.

Every command takes --json and prints ONE object; without it, the same object is rendered to text by `render`.
--studio defaults to the Studio this tool sits in.

EXIT CODES (lib/route2: EXIT_* and REFUSALS):
  0  done (planned, applied, verified, rolled back)
  1  refused, or the mapping does not hold; a refusal writes nothing
  2  usage
  3  the index is unusable
"""
COMMAND_HELP = {
    "plan": (
        "plan <manifest> validates the whole conversion manifest against the Studio and says, per entry, what "
        "apply will mint and supersede, and how many references it would re-point and keep. It refuses, naming "
        "the entry and key: an old uid that is not a record or is already superseded, a new type that is not a "
        "locked human-mintable type, a field the new type's capsule does not allow, a contact detail in any "
        "authored field, a collision with an existing record, a new record whose own content names a converted "
        "uid outside a provenance field, and a new record that would fail its type's checks. It does NOT write "
        "anything and does NOT mint a uid."),
    "apply": (
        "apply <manifest> [--allow-dirty] refuses on a dirty governed tree (tracked files with uncommitted changes, "
        "Studio state aside) unless --allow-dirty is named, and then says so in the answer and the receipt; takes "
        "the one conversion lock; plans again, whole; journals the pre-image of every file it will touch; mints each "
        "new record through the typed minter with supersedes, fills it, supersedes each old record (a typed record "
        "by status and state together, a note by state) with superseded_by, re-points every mutable reference "
        "across the Studio (governed files at any depth, agents, boards, docs, nested and non-markdown text files), "
        "registers the changed records through the sealed writer, and runs the mapping check. On any failure it "
        "restores every file and removes every minted record: the Studio is as it was. It does NOT change a type in "
        "place, does NOT delete a record, does NOT rewrite identity lines, provenance fields, locked or protected "
        "carriers or evidence records (kept and reported), and does NOT confirm, merge or guess."),
    "verify": (
        "verify <run> is the mapping check of a completed run, read from its receipt: each old uid maps to a new "
        "record of the right type that says supersedes; the old is archived with superseded_by; the subject's name "
        "is unchanged; its own traversal of every surface reports each remaining occurrence of an old uid by file "
        "and line, the retained ones apart from the missed; the index edges are read the same way; the generic "
        "dangling check is a second reading (it cannot see a reference left on the archived original); and the "
        "people tool answers the questions it answered before the same way. Exit 1 on any miss. It does NOT write."),
    "rollback": (
        "rollback <run> undoes a completed run from its journal: every file it changed back to its pre-image and "
        "every record it minted removed, then the index restored as the run found it (when nothing has written it "
        "since) or re-derived by the sealed writer. It refuses, naming the file, when a later edit has touched a "
        "file the run changed, and does NOT undo that edit or anything else."),
}


class UsageError(Exception):
    """A command line the tool cannot read."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def _options(parser, *, suppress: bool) -> None:
    default = (lambda value: argparse.SUPPRESS) if suppress else (lambda value: value)
    parser.add_argument("--json", action="store_true", default=default(False), help="print ONE object")
    parser.add_argument("--studio", default=default(None), help="the Studio root (default: this tool's Studio)")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="tropo-convert-notes.py", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    _options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    for name, text in COMMAND_HELP.items():
        command = sub.add_parser(name, help=text, description=text)
        _options(command, suppress=True)
        if name in ("plan", "apply"):
            command.add_argument("manifest", help="the conversion manifest (YAML)")
        if name == "apply":
            command.add_argument("--allow-dirty", dest="allow_dirty", action="store_true",
                                 help="proceed on a dirty governed tree; the answer and the receipt say so")
        if name in ("verify", "rollback"):
            command.add_argument("run", help="the run id (the manifest's batch.run)")
    return parser


def answer_for(args) -> dict:
    """The one object a command answers with."""
    if args.command is None:
        raise UsageError("name a command: " + ", ".join(COMMAND_HELP))
    root = Path(args.studio) if args.studio else STUDIO_ROOT
    if args.command == "plan":
        return route2.plan(root, args.manifest)
    if args.command == "apply":
        return route2.apply(root, args.manifest, allow_dirty=args.allow_dirty)
    if args.command == "verify":
        return route2.verify(root, args.run)
    if args.command == "rollback":
        return route2.rollback(root, args.run)
    raise UsageError(f"unknown command {args.command!r}")


# ---- the ONE renderer: the object in, text out; it reads nothing else ------------------------------
def render(answer) -> str:
    refusal = answer.get("refusal")
    if refusal:
        lines = [f"Refused ({refusal.get('code')}): {refusal.get('cause')} {refusal.get('way_forward')}"]
        for item in refusal.get("refusals") or []:
            lines.append(f"  {item.get('entry')} {item.get('key') or ''}: {item.get('code')}: {item.get('cause')}")
        for rel in refusal.get("files") or []:
            lines.append(f"  {rel}")
        for rel in answer.get("dirty") or []:
            lines.append(f"  uncommitted: {rel}")
        return "\n".join(lines)
    body = {"plan": _render_plan, "apply": _render_apply, "verify": _render_verify,
            "rollback": _render_rollback}.get(answer.get("command"))
    return "\n".join(body(answer) if body is not None else [])


def _render_plan(answer) -> list:
    lines = [f"Plan for run {answer.get('run')} (nothing written, no uid minted):"]
    for entry in answer.get("entries") or []:
        lines.append(f"  {entry.get('entry')}: {entry.get('says')} (old {entry.get('old_type')} at {entry.get('old_path')})")
    repoint = answer.get("repoint") or {}
    lines.append(f"Re-point: {repoint.get('references', 0)} reference(s) in {repoint.get('files', 0)} file(s); "
                 f"{repoint.get('retained', 0)} kept by the retained-exception policy"
                 + (":" if repoint.get("retained_by_reason") else " (none)."))
    texts = repoint.get("retained_reasons") or {}
    for key, count in (repoint.get("retained_by_reason") or {}).items():
        lines.append(f"  kept {count}: {key}: {texts.get(key) or key}")
    for rel, count in (repoint.get("by_file") or {}).items():
        lines.append(f"  {rel}: {count}")
    lines.append(str(answer.get("note") or ""))
    return lines


def _render_apply(answer) -> list:
    lines = [f"Applied run {answer.get('run')}" + (" on a dirty tree (--allow-dirty): " + ", ".join(answer.get("dirty"))
                                                  if answer.get("allow_dirty") else "") + "."]
    for item in answer.get("mapping") or []:
        lines.append(f"  {item.get('old')} -> {item.get('new')} ({item.get('type')}, {item.get('new_path')})")
    for rel, count in (answer.get("repointed") or {}).items():
        lines.append(f"  re-pointed {count} in {rel}")
    lines.append(f"Kept {len(answer.get('retained') or [])} occurrence(s) by the retained-exception policy.")
    registered = answer.get("registered") or {}
    lines.append(f"Registered through the sealed writer ({registered.get('writer')}).")
    check = answer.get("check") or {}
    lines.append(f"Mapping check: {'holds' if check.get('ok') else 'FAILS'}; {check.get('cases_compared')} people-tool "
                 f"answer(s) compared; journal {answer.get('journal')}; receipt {answer.get('receipt')}.")
    return lines


def _render_verify(answer) -> list:
    lines = [f"Verify run {answer.get('run')}: {answer.get('status')} ({answer.get('surfaces_walked')} files walked)."]
    for item in answer.get("mapping") or []:
        lines.append(f"  {item.get('old')} -> {item.get('new')} ({item.get('type')})")
    for problem in answer.get("problems") or []:
        lines.append(f"  MAPPING {problem.get('check')}: {problem.get('detail')}")
    for occ in answer.get("missed") or []:
        lines.append(f"  MISSED {occ.get('path')}:{occ.get('line')} {occ.get('uid')} ({occ.get('where')} {occ.get('key') or ''})")
    for edge in answer.get("edges_missed") or []:
        lines.append(f"  MISSED index edge {edge.get('src')} {edge.get('rel')} {edge.get('dst')}: {edge.get('why')}")
    reasons, texts = {}, {}
    for occ in answer.get("retained") or []:
        reasons[occ.get("reason")] = reasons.get(occ.get("reason"), 0) + 1
        texts[occ.get("reason")] = occ.get("reason_text")
    lines.append("Retained:" + ("" if reasons else " none."))
    for key, count in sorted(reasons.items()):
        lines.append(f"  kept {count}: {key}: {texts.get(key) or key}")
    dangling = answer.get("dangling") or {}
    lines.append(f"Second reading (the dangling check): {len(dangling.get('findings') or [])} reference(s) of this run "
                 f"dangling.")
    cases = answer.get("cases") or {}
    lines.append(f"People tool: {cases.get('compared')} answer(s) compared, {len(cases.get('differ') or [])} differ.")
    return lines


def _render_rollback(answer) -> list:
    lines = [f"Rolled back run {answer.get('run')}: {len(answer.get('restored') or [])} file(s) restored, "
             f"{len(answer.get('removed') or [])} removed; index: {(answer.get('registered') or {}).get('writer')}."]
    if answer.get("warning"):
        lines.append(f"WARN: {answer['warning']}")
    return lines


def _usage(message: str) -> dict:
    return route2.refused(None, "usage", message, "Run python3 vault/tools/tropo-convert-notes.py --help.")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        answer = answer_for(_parser().parse_args(argv))
    except UsageError as exc:
        answer = _usage(str(exc))
    answer["exit_code"] = route2.exit_for(answer)
    answer.pop("exit_code_hint", None)
    text = json.dumps(answer, ensure_ascii=False, indent=2, default=str) if as_json else render(answer)
    sys.stdout.write(text + "\n")
    return answer["exit_code"]


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
