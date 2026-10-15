#!/usr/bin/env python3
"""
---
uid: f01576f80f8e
name: tropo-curate
type: tool
status: active
owner: talos
domain: "Curate the Studio's person and company records with the principal: list possible duplicates with their evidence, show the interview card that names the weakest lines and the next question, apply a merge the principal previewed and ordered, and record the principal's words and the confirmations they support."
trigger_description: "Reach for this when people or company records need curating: to see which records may be the same party and why (it never merges them by itself), to show the principal one record's card, which names each statement's level, source and date, the weakest lines in a stated order and the one question to ask next, to preview a merge and apply it when the principal orders it, or to record what the principal said and confirm the lines it covers. Merging and confirming are the principal's acts: both are refused for an agent."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-curate.py [--json] [--studio DIR] {duplicates | card <uid> | queue [--profiles DIR] | merge --plan <duplicate> <survivor> | merge --apply --by <principal> <duplicate> <survivor> | statement --by <principal> --text-file <path> [--refs <uid> ...] | confirm --by <principal> --source <note> --attr <record>:<attribute> ...}"
script_path: vault/tools/tropo-curate.py
input:
  type: object
  properties:
    command: {type: string, enum: [duplicates, card, queue, merge, statement, confirm]}
    profiles: {type: string, description: "queue: a folder of profile files; a file with no content is a stub profile"}
    text_file: {type: string, description: "statement: a file holding the principal's words"}
    refs: {type: array, items: {type: string}, description: "statement: the records the words speak to"}
    author: {type: string, description: "statement: the note's captured_by (default: by)"}
    source: {type: string, description: "confirm: the note holding the principal's words"}
    attr: {type: array, items: {type: string}, description: "confirm: <record>:<attribute>, e.g. <uid>:facts[0] or <uid>:level"}
    uid: {type: string, description: "card: the uid of a person or company record"}
    plan: {type: boolean, description: "merge: print the change set and write nothing"}
    apply: {type: boolean, description: "merge: apply the change set (needs by)"}
    by: {type: string, description: "merge --apply, statement, confirm: the actor; it must resolve to a human principal"}
    duplicate: {type: string, description: "merge: the uid of the record to archive"}
    survivor: {type: string, description: "merge: the uid of the record that survives"}
    json: {type: boolean, description: "print the ONE answer object instead of its text rendering"}
    studio: {type: string, description: "the Studio root; default the Studio this tool sits in"}
  required: [command]
output:
  type: object
  properties:
    command: {type: string}
    status: {type: string, enum: [OK, PLAN, MERGED, ALREADY, RECORDED, CONFIRMED, REFUSED]}
    refusal: {type: [object, "null"], description: "code, cause, way_forward and exit_code when the command is refused"}
    exit_code: {type: integer, description: "0 done; 1 refused (nothing written); 2 usage; 3 the index is unusable"}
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

ERM B4, curation (dev-spec f0151e47e6f6, AC6 to AC9): keep the Studio's person and company records
honest with the principal. Possible duplicates are shown with their evidence and never merged by
themselves; the interview card makes the weak lines visible, one question at a time; the queue names
who has no record yet; a merge is the principal's previewed act; a confirmation is the principal's
batch, from a note of their own words.

## Usage

python3 vault/tools/tropo-curate.py --help lists the commands. Every command takes --json.

## Input / Output

One answer object per command; the text form is that object rendered by `render`, which takes the
object and nothing else.

## Governance

Reads the index (vault/00-index.sqlite, through B3's reader) and the record files. `duplicates`,
`queue`, `card` and `merge --plan` write nothing, merge nothing and confirm nothing. `merge --apply` writes
two record files (the duplicate's status, state and merged_into; the survivor's aliases); `statement`
mints one note through the typed minter and fills it (private); `confirm` writes only the named
attributes' level, confirmed_by, confirmed_on, confirmed_source and level_note. Each writes only for
an actor that resolves to a human principal by B2's confirmation rule. After merge --apply and
confirm write, the edited records' index rows are refreshed through the Studio's sealed multi-surface
writer (tropo-rebuild-index.py's freshen_many); a refresh that fails is reported with its repair
command and never undoes the write. The minter freshens a statement note's row at its birth, and the
note's row is refreshed again after statement fills it. The tool checks the shape of a claim, not its
truth.

## Verification

vault/tools/tests/test_extraction_curation_f0151e47e6f6.py: one test class per criterion, each with its
controls (--list-controls).

## Failure Modes

A refusal names its cause and the way forward and writes nothing (exit 1). Usage is exit 2. An
unusable index is exit 3 with the command that rebuilds it. A card that would hold a contact detail
is refused naming the record's field, and none of it is printed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import curation  # noqa: E402

STUDIO_ROOT = TOOLS.parents[1]
HELP = """tropo-curate: curate the Studio's person and company records with the principal
(ERM B4, dev-spec f0151e47e6f6).

  python3 vault/tools/tropo-curate.py [--json] [--studio DIR] COMMAND ...

  duplicates        possible duplicate pairs, each with the evidence that made it one
  card <uid>        the interview card of one person or company record
  queue [--profiles DIR]
                    names in interactions that no record holds (the people tool's queue)
  merge --plan <duplicate> <survivor>
                    the exact change set of a merge; nothing written
  merge --apply --by <principal> <duplicate> <survivor>
                    the principal's merge: archive the duplicate, add its names to the survivor
  statement --by <principal> --text-file <path> [--refs <uid> ...]
                    the principal's words, verbatim, as a note carrying surfaced_by
  confirm --by <principal> --source <note> --attr <record>:<attribute> ...
                    the principal's batch: the named attributes set to confirmed, each with its note

WHAT EACH COMMAND DOES NOT DO. duplicates, queue, card and merge --plan write nothing, merge nothing
and confirm nothing. Merging and confirming are the principal's acts, done only by merge --apply and
confirm (and statement records the words a confirmation cites): each refuses an actor that does not
resolve to a human principal (or to a person record whose principal_uid names one), so an agent never
merges and never confirms its own claim. Nothing here deletes a record or rewrites a reference to a
merged one. The tool checks the shape of a claim, not its truth. `<command> --help` says more.

Every command takes --json and prints ONE object; without it, the same object is rendered to text
by `render`, which takes the object and nothing else. --studio defaults to the Studio this tool sits
in.

EXIT CODES (lib/curation: EXIT_* and REFUSALS):
  0  done
  1  refused, with the cause and the way forward; nothing was written
  2  usage
  3  the index is unusable (missing, unreadable or incomplete)
"""
COMMAND_HELP = {
    "duplicates": (
        "List pairs of person or company records that may be the same party: they share an identifier "
        "value under one key (each holder with its issuer and source), their names are equal once folded "
        "(case, accents and punctuation set aside), or a name or alias of one is an alias of the other. "
        "Each pair carries its evidence. An archived record is never a candidate, and the principal's own "
        "record is never paired with the person record linked to it. It does NOT merge (merging is the "
        "principal's previewed act), does NOT confirm anything and writes nothing."),
    "card": (
        "Print the interview card of one person or company: each attribute with its level, source and "
        "date as written; flagged statements (contested, superseded, retracted) as such; the weakest "
        "lines (unverified, summary-basis, uncited, undated) in that stated order, more weaknesses first, "
        "then by field and position; and the next question for each, to be asked one at a time. "
        "Identifier values are not printed. The shared contact scan reads the card before it prints: a "
        "card that would hold an email address or a phone number is refused naming the field. It is "
        "deterministic, does NOT merge, does NOT confirm and writes nothing."),
    "queue": (
        "List the names that appear in interactions without a record: the people tool's unresolved queue "
        "(keyed by folded name, ranked by distinct sources; --profiles DIR adds stub profiles), each with "
        "its spellings, counts, dates and roles, and a possible match named when the resolver has one. It "
        "does NOT create a record, does NOT link a participant, does NOT merge, does NOT confirm and writes "
        "nothing."),
    "merge": (
        "merge --plan <duplicate> <survivor> prints the exact change set and writes nothing. "
        "merge --apply --by <actor> <duplicate> <survivor> applies that same change set, and only when the "
        "actor resolves to a human principal of this Studio (or to a person record whose principal_uid "
        "names one): an agent's slug, a contact and an unresolved name are refused. Applied, it archives "
        "the duplicate (status and state together) with merged_into naming the survivor and adds the "
        "duplicate's name and aliases to the survivor's aliases. It does NOT copy facts, affiliations, "
        "roles or owners, does NOT rewrite any reference to the duplicate, deletes nothing and confirms "
        "nothing. Refused: either record already archived, the principal's own record with their person "
        "record, the survivor named as the duplicate, two kinds, the pair reversed. Repeating a merge "
        "already applied reports 'already merged', writes nothing and exits 0."),
    "statement": (
        "statement --by <principal> --text-file <path> [--refs <uid> ...] [--author <label>] records the "
        "principal's words verbatim as a note, minted through the typed minter, carrying surfaced_by (the "
        "principal record the actor resolves to), extraction_scope private and, with --refs, the records the "
        "words speak to (a summary-basis line can be confirmed only from a note whose refs name it). The "
        "actor must resolve to a human principal; the shared contact scan reads the words first. --author "
        "is the note's captured_by (default: --by). It does NOT confirm anything (confirm does, from the note "
        "it mints), merges nothing, and checks the shape of the claim, not its truth."),
    "confirm": (
        "confirm --by <actor> --source <note> --attr <record>:<attribute> [...] sets each named attribute "
        "(a person's or company's statement by <field>[<index>], e.g. facts[0]; an interaction's account by "
        "level) to confirmed, with confirmed_by (the principal record), confirmed_on (today), "
        "confirmed_source (the note) and a level_note naming what the statement covers, its source and date, "
        "and what it replaces; no other field is written, and a level change is an edit with its note, never "
        "a second fact. Refused: an actor that is not a human principal (an agent never confirms its own "
        "claim), a missing note, a note that is not a note or carries no surfaced_by, a surfaced_by naming "
        "another principal, an archived record, an attribute that does not exist, and a summary-basis "
        "attribute the note's refs do not cover. The tool checks the shape of the claim, not its truth: "
        "that the principal's own words are on record and name the principal, the same limit as a "
        "principal's word recorded in a channel. It merges nothing."),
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
    parser = _Parser(prog="tropo-curate.py", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    _options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    for name, text in COMMAND_HELP.items():
        command = sub.add_parser(name, help=text, description=text)
        _options(command, suppress=True)
        if name == "card":
            command.add_argument("uid", help="the uid of a person or company record")
        if name == "queue":
            command.add_argument("--profiles", default=None,
                                 help="a folder of profile files; a file with no content is a stub profile")
        if name == "merge":
            mode = command.add_mutually_exclusive_group(required=True)
            mode.add_argument("--plan", action="store_true", help="print the change set; write nothing")
            mode.add_argument("--apply", action="store_true", help="apply it (needs --by, a human principal)")
            command.add_argument("--by", default=None, help="--apply: the actor, the principal's uid or slug")
            command.add_argument("duplicate", help="the uid of the record to archive")
            command.add_argument("survivor", help="the uid of the record that survives")
        if name == "statement":
            command.add_argument("--by", required=True, help="the principal whose words these are (uid or slug)")
            command.add_argument("--text-file", dest="text_file", required=True, help="a file holding the words")
            command.add_argument("--refs", nargs="+", action="extend", default=[],
                                 help="uids of the records the words speak to (written to the note's refs)")
            command.add_argument("--author", default=None, help="the note's captured_by (default: --by)")
        if name == "confirm":
            command.add_argument("--by", required=True, help="the actor: the principal's uid or slug")
            command.add_argument("--source", required=True, help="the note holding the principal's words")
            command.add_argument("--attr", dest="attrs", nargs="+", action="extend", required=True,
                                 help="<record>:<attribute>, e.g. <uid>:facts[0] or <uid>:level")
    return parser


def _usage(message: str) -> dict:
    return curation.refused(None, "usage", message, "Run python3 vault/tools/tropo-curate.py --help.")


def answer_for(args) -> dict:
    """The one object a command answers with."""
    if args.command is None:
        raise UsageError("name a command: " + ", ".join(COMMAND_HELP))
    root = Path(args.studio) if args.studio else STUDIO_ROOT
    if args.command == "duplicates":
        return curation.find_duplicates(root)
    if args.command == "card":
        return curation.build_card(root, args.uid, render=render)
    if args.command == "queue":
        return curation.unresolved_queue(root, profiles=args.profiles)
    if args.command == "merge":
        if args.plan:
            return curation.merge_plan(root, args.duplicate, args.survivor)
        if not (args.by or "").strip():
            raise UsageError("merge --apply needs --by <actor>: the principal's uid or slug.")
        return curation.merge_apply(root, args.duplicate, args.survivor, by=args.by)
    if args.command == "statement":
        try:
            text = Path(args.text_file).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise UsageError(f"--text-file {args.text_file} cannot be read as UTF-8 text ({type(exc).__name__}).") from None
        return curation.record_statement(root, args.by, text, refs=args.refs, author=args.author)
    if args.command == "confirm":
        return curation.confirm(root, args.by, args.source, args.attrs)
    raise UsageError(f"unknown command {args.command!r}")


# ---- the ONE renderer: the object in, text out; it reads nothing else ------------------------------
def render(answer) -> str:
    refusal = answer.get("refusal")
    if refusal:
        lines = [f"Refused ({refusal.get('code')}): {refusal.get('cause')} {refusal.get('way_forward')}"]
        for field in refusal.get("fields") or []:
            lines.append(f"  {field.get('record')} {field.get('field')}: {field.get('detail')}")
        return "\n".join(lines)
    body = {"duplicates": _render_duplicates, "card": _render_card, "queue": _render_queue, "merge-plan": _render_merge,
            "merge-apply": _render_merge, "statement": _render_statement,
            "confirm": _render_confirm}.get(answer.get("command"))
    lines = body(answer) if body is not None else []
    for caveat in answer.get("caveats") or []:
        lines.append(f"Caveat ({caveat.get('kind')}) {caveat.get('uid') or ''}: "
                     f"{'; '.join(caveat.get('reasons') or []) or caveat.get('detail') or ''}".rstrip(": "))
    return "\n".join(lines)


def _render_evidence(evidence) -> str:
    if evidence.get("kind") == "shared-identifier":
        holders = "; ".join(f"{h.get('uid')}: {h.get('key')} {h.get('value')}, issuer {h.get('issuer')}, "
                            f"source {h.get('source')}" for h in evidence.get("holders") or [])
        return f"they share the identifier {evidence.get('key')} {evidence.get('value')} ({holders})"
    labels = "; ".join(f"{item.get('uid')} {item.get('as')} \"{item.get('label')}\""
                       for item in evidence.get("labels") or [])
    what = "their names are equal once folded" if evidence.get("kind") == "equal-name" else "their aliases overlap"
    return f"{what}: \"{evidence.get('folded')}\" ({labels})"


def _render_duplicates(answer) -> list:
    pairs = answer.get("pairs") or []
    lines = [f"{len(pairs)} possible duplicate pair(s). {answer.get('note')}"]
    for pair in pairs:
        a, b = pair.get("a") or {}, pair.get("b") or {}
        lines.append(f"- {a.get('name')} ({a.get('uid')}) and {b.get('name')} ({b.get('uid')}), {pair.get('kind')}:")
        for evidence in pair.get("evidence") or []:
            lines.append(f"    {_render_evidence(evidence)}")
        if pair.get("declared_distinct"):
            lines.append("    one of them names the other as not to be confused with: kept visible, decide it")
    return lines


def _render_queue(answer) -> list:
    entries = answer.get("entries") or []
    if not entries:
        return ["No name appears in an interaction without a record."]
    lines = [f"{len(entries)} name(s) appear without a record, most sources first. {answer.get('note')}"]
    for entry in entries:
        text = (f"- {entry.get('name')}: {entry.get('interactions')} interaction(s), {entry.get('sources')} source(s), "
                f"{entry.get('first') or 'undated'} to {entry.get('latest') or 'undated'}, roles "
                f"{', '.join(entry.get('roles') or []) or 'none'}")
        if len(entry.get("spellings") or []) > 1:
            text += "; spelled " + " / ".join(entry.get("spellings"))
        for match in entry.get("possible_matches") or []:
            text += f"; possibly {match.get('name')} ({match.get('uid')}, {match.get('basis')}), never linked"
        for stub in entry.get("stub_profiles") or []:
            text += f"; stub profile {stub}"
        lines.append(text)
    return lines


def _render_level(attr) -> str:
    parts = [str(attr.get("level") or "no level")]
    parts.append(f"source {attr.get('source')}" if attr.get("source") else "no source")
    parts.append(f"{attr.get('date_field') or 'as_of'} {attr.get('date')}" if attr.get("date") else "undated")
    if attr.get("basis"):
        parts.append(f"basis {attr.get('basis')}")
    for flag in attr.get("flags") or []:
        parts.append(f"flagged {flag}")
    if attr.get("level_note"):
        parts.append(f"level note: {attr.get('level_note')}")
    return "; ".join(parts)


def _render_card(answer) -> list:
    lines = [f"Card of {answer.get('name')} ({answer.get('kind')}, {answer.get('uid')}), status "
             f"{answer.get('record_status')}" + (f", archived ({answer.get('archived_reason')})" if answer.get("archived")
                                                  else "") + "."]
    if answer.get("aliases"):
        lines.append("Also written as: " + "; ".join(answer.get("aliases")) + ".")
    for ident in answer.get("identifiers") or []:
        lines.append(f"Identifier {ident.get('key')} (value not printed): issuer {ident.get('issuer')}, "
                     f"source {ident.get('source')}, as of {ident.get('as_of') or 'undated'}.")
    lines.append("Attributes (level; source; date):")
    for attr in answer.get("attributes") or []:
        lines.append(f"  {attr.get('attribute')} {attr.get('says')}: {_render_level(attr)}")
    flagged = answer.get("flagged") or []
    lines.append("Flagged statements:" if flagged else "Flagged statements: none.")
    for item in flagged:
        lines.append(f"  {item.get('attribute')} {item.get('says')}: flagged {', '.join(item.get('flags') or [])}"
                     + (f" ({item.get('flag_note')})" if item.get("flag_note") else ""))
    weakest = answer.get("weakest") or []
    order = ", ".join(answer.get("weakness_order") or [])
    if weakest:
        lines.append(f"Weakest lines, in the stated order ({order}; more weaknesses first; then field and position):")
        for number, line in enumerate(weakest, 1):
            lines.append(f"  {number}. {line.get('attribute')} {line.get('says')}: {', '.join(line.get('weaknesses'))}")
            lines.append(f"     Question: {line.get('question')}")
        lines.append(f"Ask one at a time. Next: {answer.get('next_question')}")
    else:
        lines.append("No weak line: every current statement is sourced or confirmed, cited and dated.")
    lines.append("This card neither merges nor confirms, and writes nothing.")
    return lines


def _render_refresh(answer) -> list:
    refresh = answer.get("index_refresh")
    if not refresh:
        return []
    if refresh.get("refreshed"):
        return [f"Index rows refreshed through the sealed writer: {', '.join(refresh.get('uids') or [])}."]
    return [f"WARN: {refresh.get('warning')}"] + [f"  Repair: {line}" for line in refresh.get("repair") or []]


def _render_merge(answer) -> list:
    dup, surv = answer.get("duplicate") or {}, answer.get("survivor") or {}
    if answer.get("status") == "ALREADY":
        return [str(answer.get("message"))]
    head = "Plan (nothing written)" if answer.get("status") == "PLAN" else "Merged"
    lines = [f"{head}: {dup.get('name')} ({dup.get('uid')}) into {surv.get('name')} ({surv.get('uid')})."]
    for change in answer.get("changes") or []:
        lines.append(f"{change.get('path')} (sha256 {change.get('sha256_before', '')[:12]} -> "
                     f"{change.get('sha256_after', '')[:12]}):")
        for field in change.get("fields") or []:
            lines.append(f"  {field.get('field')}: {json.dumps(field.get('before'), ensure_ascii=False)} -> "
                         f"{json.dumps(field.get('after'), ensure_ascii=False)}")
        lines += ["  " + line for line in (change.get("diff") or "").rstrip("\n").split("\n") if line]
    lines.append(str(answer.get("leaves") or ""))
    if answer.get("written"):
        lines.append("Written: " + ", ".join(answer.get("written")) + f" (by {answer.get('by')}).")
    return lines + _render_refresh(answer)


def _render_statement(answer) -> list:
    lines = [f"Recorded the principal's words verbatim as note {answer.get('uid')} ({answer.get('path')}), surfaced_by "
             f"{answer.get('surfaced_by')}, extraction_scope {answer.get('extraction_scope')}."]
    if answer.get("refs"):
        lines.append("It speaks to: " + ", ".join(answer.get("refs")) + ".")
    lines.append(f"Nothing is confirmed yet: confirm --by {answer.get('by')} --source {answer.get('uid')} "
                 f"--attr <record>:<attribute>.")
    lines += _render_refresh(answer)
    lines.append(str(answer.get("limit") or ""))
    return lines


def _render_confirm(answer) -> list:
    lines = [f"Confirmed from note {answer.get('source')} by {answer.get('principal')} on {answer.get('confirmed_on')}:"]
    for item in answer.get("confirmed") or []:
        lines.append(f"  {item.get('record')}:{item.get('attribute')} (was {item.get('level_before') or 'no level'})")
    for change in answer.get("changes") or []:
        lines += ["  " + line for line in (change.get("diff") or "").rstrip("\n").split("\n") if line]
    lines.append("Written: " + ", ".join(answer.get("written") or []) + ".")
    lines += _render_refresh(answer)
    lines.append(str(answer.get("limit") or ""))
    return lines


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        answer = answer_for(_parser().parse_args(argv))
    except UsageError as exc:
        answer = _usage(str(exc))
    answer["exit_code"] = curation.exit_for(answer)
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
