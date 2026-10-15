#!/usr/bin/env python3
"""
---
uid: f01510457251
name: tropo-people
type: tool
status: active
owner: talos
domain: "Answer who a person or company is, who introduced you, what you last discussed, who owns the relationship and what is open, from the Studio's person, company, interaction and task records, with the basis of every match."
trigger_description: "Reach for this before you talk to or about someone the Studio has records on: to find out who a name really is (a guess is said to be a guess), who introduced them to you, what you last discussed directly, who owns the relationship and what is still open with them. Every answer says how the person was identified and at what level each statement stands, and it refuses rather than guess. It also lists the names in interactions that have no record yet, and audits the records for contact details where none may be."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-people.py [--json] [--studio DIR] [--include-archived] {check|show|intro|last|owner|open} '<name>' | brief '<name>' [--as-of YYYY-MM-DD] [--out PATH] | unresolved [--profiles DIR] | audit"
script_path: vault/tools/tropo-people.py
belt: true
belt_moment: find and read
belt_invocation: "python3 vault/tools/tropo-people.py check '<name>' --json"
belt_example: "python3 vault/tools/tropo-people.py brief '<name>' --as-of YYYY-MM-DD"
input:
  type: object
  properties:
    command: {type: string, enum: [check, show, intro, last, owner, open, unresolved, audit, brief]}
    name: {type: string, description: "the party asked about: a name, an alias, a uid or an identifier value; 'me' is the principal"}
    json: {type: boolean, description: "print the ONE answer object instead of its text rendering"}
    studio: {type: string, description: "the Studio root; default the Studio this tool sits in"}
    include_archived: {type: boolean, description: "bring archived and superseded records in, labelled as such"}
    profiles: {type: string, description: "unresolved and check: a folder of profile files; a file with no content is a stub profile, keyed by its folded file name"}
    as_of: {type: string, description: "brief: the date the briefing is for (YYYY-MM-DD); default today, printed as the input used; a label only, records dated after it are still shown"}
    out: {type: string, description: "brief: where to write it; it must resolve inside boards/ after symlinks (default boards/local/people/<uid>-<as-of>.md)"}
  required: [command]
output:
  type: object
  properties:
    question: {type: string, description: "which answer this is: check, profile, introduction_chain, last_discussed, owners, open_items, unresolved, audit, brief"}
    status: {type: string, enum: [MATCH, MAYBE, AMBIGUOUS, NONE, REFUSED], description: "the resolution of the query; unresolved and audit answer studio-wide (basis 'studio-wide, no party query'): unresolved and a clean audit MATCH, an audit with violations REFUSED with its report kept, unusable data REFUSED"}
    basis: {type: [string, "null"], description: "what the match was made on, printed as 'matched on <basis>'"}
    answered: {type: boolean, description: "an answer was produced"}
    matches: {type: array, items: {type: object, properties: {uid: {type: string}, name: {type: string}, kind: {type: string}}}}
    caveats: {type: array, description: "index stale, flagged, contested, departed, summary-basis-marked-sourced, data: each naming its record"}
    refusal: {type: [object, "null"], description: "code, cause, way_forward and exit_code when the question is refused"}
    exit_code: {type: integer, description: "0 answered (the audit passed); 1 could not answer (the audit found a violation); 2 usage or not built; 3 the data or the index is unusable"}
governance_category: read
spawnable_by:
  - all-executives
  - all-companions
created: 2026-10-07
created_by: talos-t110
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
---

## Intent

ERM B3 (dev-spec f01506d061f0): ask the Studio about the people it works with and get an answer a
person can trust, or a named refusal. Candidates come from the index (vault/00-index.sqlite) and
every statement from its record, read before it is asserted.

## Usage

python3 vault/tools/tropo-people.py --help lists the commands. Every command takes --json.

## Input / Output

One answer object per command (the `output` schema above); the text form is that object rendered by
the one renderer, `render`, which takes the object and nothing else.

## Governance

Reads the index, opened read-only, and the record files. It never creates, edits or merges a record.
Its one write is `brief`'s render under boards/ (AC9; default boards/local/people/<uid>-<as-of>.md),
after the shared contact scan and only where the destination resolves inside boards/. A briefing is
never a governed record and never a source, and the tool never commits it; whether anything should
keep it out of git is Metis's decision. `governance_category: read` is declared with that one write
in view, for Talos T110 to confirm.

## Verification

vault/tools/tests/test_people_tool_f01506d061f0.py: one test class per criterion of the spec, each
with its controls (--list-controls).

## Failure Modes

A data problem in one record is a caveat naming it, never an exception. An unusable index is exit 3
with the command that rebuilds it. A guess (MAYBE) is said to be one, never printed as a match.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import people_answers, people_index, personal_contact  # noqa: E402

STUDIO_ROOT = TOOLS.parents[1]
HELP = """tropo-people: ask the Studio about the people it works with (ERM B3, dev-spec f01506d061f0).

  python3 vault/tools/tropo-people.py [--json] [--studio DIR] [--include-archived] COMMAND ...

  check "<name | uid | identifier>"   who is this; a guess is said to be one, never a match
  show "<name>"                       one party and its statements, each with its level and flags
  intro "<name>"                      who introduced me to them: a chain to the principal, gaps named
  last "<name>"                       what we last discussed: direct contact only; copied on shown apart
  owner "<name>"                      who owns the relationship: declared owners only, never inferred
  open "<name>"                       open tasks linked to them, and guesses labelled as guesses
  unresolved [--profiles DIR]         names in interactions that have no record (AC13)
  audit                               the shared record checks and the contact scan of tasks (AC10)
  brief "<name>" [--as-of DATE] [--out PATH]
                                      what you need before calling them (AC9): written under boards/

Every command takes --json and prints ONE object; without it, the same object is rendered to text
by `render`, which takes the object and nothing else, so the two forms cannot disagree. Candidates
come from the index (vault/00-index.sqlite) and every statement from its record. Nothing is written
but a briefing. --studio defaults to the Studio this tool sits in; every other path is an argument.

BRIEFINGS (brief): composed of the answers above (who, the organization, the board when they hold a
seat, how you met, where you stand, what is open, who owns, recent history, copied on, flagged
statements, what is not known). --as-of (YYYY-MM-DD, default today) is printed as the input used and
is the only date it reads, so the same records and date give the same bytes. It is a label, not a
view of the past: records dated after it are still shown. It is written to
boards/local/people/<uid>-<as-of>.md, or to --out, which must resolve inside boards/ after symlinks
(a path with '..' is refused), and only after the shared contact scan finds no email or phone; a
refusal names the path or the record and field, and nothing is written. The tool never commits it.

OPEN ITEMS (open): a task is linked when the person's or company's uid is in its refs; a task whose
title only names them is a guess, labelled found by name, not linked. A task is open when the task
capsule's lifecycle does not mark its status terminal and its state is active.

STUB PROFILES (unresolved, check): a stub profile is a file with no content in the folder --profiles
names, keyed by its folded file name (`ola-brandvold.md` is the name Ola Brandvold). Without
--profiles no profile is read: the Studio has no fixed place for profiles, so the argument is the
whole contract.

EXIT CODES (the one table, lib/people_index: EXIT_* and REFUSALS):
  0  an answer was produced (including "no introduction on record"; the audit passed)
  1  the tool could not answer (AMBIGUOUS, MAYBE, NONE, a refused question; the audit found a violation)
  2  usage (and a command that is not built yet)
  3  the data or the index is unusable (the index missing, unreadable or incomplete)
"""
#: command -> the answer's question.
QUESTIONS = {"check": "check", "show": "profile", "intro": "introduction_chain", "last": "last_discussed",
             "owner": "owners", "open": "open_items", "unresolved": "unresolved", "audit": "audit",
             "brief": "brief"}
NAMED = ("check", "show", "intro", "last", "owner", "open", "brief")
#: command -> why it is registered but not built (it answers `not-built`, exit 2). Empty: all are built.
NOT_BUILT: dict = {}
#: AC9: a briefing is written under boards/ only; its default home there.
BOARDS = "boards"
BRIEF_HOME = ("boards", "local", "people")


class UsageError(Exception):
    """A command line the tool cannot read."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def _options(parser, *, suppress: bool) -> None:
    default = (lambda value: argparse.SUPPRESS) if suppress else (lambda value: value)
    parser.add_argument("--json", action="store_true", default=default(False), help="print ONE object")
    parser.add_argument("--studio", default=default(None), help="the Studio root (default: this tool's Studio)")
    parser.add_argument("--include-archived", action="store_true", default=default(False),
                        help="bring archived and superseded records in, labelled")
    parser.add_argument("--profiles", default=default(None),
                        help="unresolved, check: a folder of profile files; a file with no content is a stub "
                             "profile, keyed by its folded file name")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="tropo-people.py", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    _options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    for name in QUESTIONS:
        command = sub.add_parser(name)
        _options(command, suppress=True)
        if name in NAMED:
            command.add_argument("name")
        if name == "brief":
            command.add_argument("--as-of", dest="as_of", default=None,
                                 help="the date the briefing is for, YYYY-MM-DD (default today); printed as a "
                                      "label, records dated after it are still shown")
            command.add_argument("--out", default=None,
                                 help="where to write it; it must resolve inside boards/ after symlinks")
    return parser


def _shell(question, query, refusal: dict) -> dict:
    return {"question": question, "query": query, "status": "REFUSED", "basis": f"refused: {refusal['code']}",
            "answered": False, "matches": [], "party": None, "principal": None, "resolution": None,
            "refusal": refusal, "caveats": []}


def _usage(message: str) -> dict:
    return _shell(None, None, {"code": "usage", "cause": message,
                               "way_forward": "Run python3 vault/tools/tropo-people.py --help.",
                               "exit_code": people_index.REFUSALS["usage"]})


def answer_for(args) -> dict:
    """The one object a command answers with."""
    if args.command is None:
        raise UsageError("name a command: " + ", ".join(QUESTIONS))
    question, query = QUESTIONS[args.command], getattr(args, "name", None)
    if args.command in NOT_BUILT:
        return _shell(question, query, {"code": "not-built", "cause": NOT_BUILT[args.command],
                                        "way_forward": "Use show, intro, last, owner and open for now.",
                                        "exit_code": people_index.REFUSALS["not-built"]})
    root = Path(args.studio) if args.studio else STUDIO_ROOT
    as_of = _as_of(args) if args.command == "brief" else None
    if as_of is not None and args.out is not None:
        _target, refusal = _destination(root, args.out, None, as_of)
        if refusal is not None:            # refused, naming the path, before anything is read or written
            return dict(_shell(question, query, refusal), as_of=as_of)
    corpus = people_index.load_corpus(root, include_archived=args.include_archived)
    if isinstance(corpus, people_index.Refusal):
        refusal = corpus.to_dict()
        refusal.pop("status", None)
        return _shell(question, query, refusal)
    if args.command == "brief":
        return _brief(root, corpus, query, as_of, args.out)
    if args.command == "check":
        return people_answers.check(corpus, query, profiles=args.profiles)
    if args.command == "unresolved":
        return people_answers.unresolved(corpus, profiles=args.profiles)
    if args.command == "audit":
        return people_answers.audit(corpus)
    return {"show": people_answers.profile, "intro": people_answers.introduction_chain,
            "last": people_answers.last_discussed, "owner": people_answers.owners,
            "open": people_answers.open_items}[args.command](corpus, query)


# ---- AC9: the briefing's one write -------------------------------------------------------------
def _refusal(code: str, cause: str, way_forward: str, **detail) -> dict:
    return dict({"code": code, "cause": cause, "way_forward": way_forward,
                 "exit_code": people_index.REFUSALS[code]}, **detail)


def _as_of(args) -> str:
    """The briefing's date and the tool's ONE clock reading: --as-of, else today. Printed as used."""
    if args.as_of is None:
        return datetime.date.today().isoformat()
    try:
        return datetime.date.fromisoformat(args.as_of).isoformat()
    except ValueError:
        raise UsageError(f"--as-of {args.as_of!r} is not a date written YYYY-MM-DD") from None


def _destination(root: Path, out, party, as_of: str):
    """(the file, None) when the destination resolves inside boards/ AFTER symlinks are resolved, else
    (None, the refusal naming the path as given). The default is boards/local/people/<uid>-<as-of>.md;
    a relative --out is read from the current directory, as any path argument is."""
    boards = (root / BOARDS).resolve()
    given = Path(out) if out is not None else Path(*BRIEF_HOME, f"{party}-{as_of}.md")
    named = str(out) if out is not None else given.as_posix()
    way = f"Write it under {BOARDS}/ (the default is {'/'.join(BRIEF_HOME)}/<uid>-<as-of>.md)."
    if ".." in given.parts:
        return None, _refusal("out-not-contained", f"The destination {named} holds '..': a briefing is written "
                              f"only under {BOARDS}/.", way, path=named)
    base = given if given.is_absolute() else (Path.cwd() if out is not None else root) / given
    target = base.resolve()
    try:
        inside = target.relative_to(boards)
    except ValueError:
        inside = None
    if inside is None or not inside.parts or target.is_dir():
        return None, _refusal("out-not-contained", f"The destination {named} resolves to {target}, which is not "
                              f"a file inside {boards}: a briefing is written only under {BOARDS}/.", way, path=named)
    return target, None


_PATH_PART = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def _record_at(obj, path: str):
    """The record a scanned field of the briefing object came from: the innermost interaction, task,
    seat holder or party on the way down the path."""
    found, here = None, obj
    for name, index in _PATH_PART.findall(path.split(" (key)")[0]):
        try:
            here = here[int(index)] if index else here[name]
        except (KeyError, IndexError, TypeError, ValueError):
            break
        if isinstance(here, dict):
            ids = [here[key] for key in ("interaction", "task") if isinstance(here.get(key), str)]
            ids += [here[key].get("uid") for key in ("holder", "party", "company", "owner")
                    if isinstance(here.get(key), dict)]
            found = next((uid for uid in ids if uid), found)
    return found


def _contact_refusal(answer: dict, text: str):
    """The shared contact scan (lib/personal_contact) over the text about to be written; when it finds
    an email or a phone, the same scan over the object names the record and field. None when clean."""
    in_text = [f for f in personal_contact.scan_text(text, "the briefing text") if f[0] == personal_contact.ERROR]
    if not in_text:
        return None
    sections = {key: answer.get(key) for key in answer.get("sections") or []}
    fields = [{"record": _record_at(sections, path), "field": path, "detail": message}
              for grade, path, message in personal_contact.scan(sections, "", None, allow_email_work=False)
              if grade == personal_contact.ERROR]
    if not fields:
        fields = [{"record": None, "field": "the briefing text", "detail": message} for _g, _p, message in in_text]
    named = "; ".join(f"{f['record'] or 'the rendered text'} at {f['field']}" for f in fields)
    return _refusal("brief-holds-contact-detail",
                    f"The briefing would hold an email address or a phone number ({named}), so it is not written.",
                    "Remove the contact detail from the record named (the audit lists every one), then brief again.",
                    fields=fields)


def _write(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)


def _brief_shell(answer: dict, refusal: dict) -> dict:
    """A refused briefing carries none of its sections: what it would have said is not printed either."""
    return {"question": "brief", "query": answer.get("query"), "as_of": answer.get("as_of"), "status": "REFUSED",
            "basis": f"refused: {refusal['code']}", "answered": False, "matches": answer.get("matches") or [],
            "party": answer.get("party"), "principal": answer.get("principal"), "resolution": None,
            "refusal": refusal, "caveats": [], "sections": []}


def _brief(root: Path, corpus, query, as_of: str, out) -> dict:
    """AC9: compose (lib/people_answers.briefing), then the destination, then the scan, then the write."""
    answer = people_answers.briefing(corpus, query, as_of)
    if not answer.get("answered"):
        return answer
    target, refusal = _destination(root, out, answer["who"]["party"]["uid"], as_of)
    if refusal is not None:
        return _brief_shell(answer, refusal)
    text = render(answer)
    refusal = _contact_refusal(answer, text)
    if refusal is not None:
        return _brief_shell(answer, refusal)
    _write(target, text + "\n")
    answer["written"] = os.path.relpath(target, root.resolve()).replace(os.sep, "/")
    return answer


def exit_for(answer: dict) -> int:
    """The exit, from the one table (lib/people_index), never retyped here."""
    refusal = answer.get("refusal")
    if refusal and refusal.get("code") in people_index.REFUSALS:
        return people_index.REFUSALS[refusal["code"]]
    if answer.get("question") == "audit":
        return people_index.EXIT_ANSWERED if answer.get("result") == "PASS" else people_index.EXIT_VIOLATIONS
    return people_index.EXIT_ANSWERED if answer.get("answered") else people_index.EXIT_UNANSWERED


# ---- the ONE renderer: the object in, text out; it reads nothing else ----------------------------
def render(answer):
    """The text form of one answer object."""
    lines = _render_head(answer)
    if answer.get("answered"):
        body = {"check": _render_check, "profile": _render_profile, "introduction_chain": _render_intro,
                "last_discussed": _render_last, "owners": _render_owners, "open_items": _render_open,
                "unresolved": _render_unresolved, "audit": _render_audit,
                "brief": _render_brief}.get(answer.get("question"))
        if body is not None:
            lines += body(answer)
    elif answer.get("question") == "check":
        lines += _render_check(answer)
    return "\n".join(lines + _render_caveats(answer))


def _render_name(match) -> str:
    return f"{match.get('name')} ({match.get('kind')})" if match else "?"


def _render_people(people) -> str:
    return " and ".join(str(p.get("name") or p.get("uid")) for p in people or []) or "someone"


def _render_statement(item) -> str:
    level = item.get("level")
    flags = item.get("flags") or []
    tags = [str(level)] + [f"flagged {f}" for f in flags]
    if item.get("basis"):
        tags.append(f"basis {item.get('basis')}")
    if item.get("source"):
        tags.append(f"source {item.get('source')}")
    tags += _render_confirmation(item)
    if item.get("level_note"):
        tags.append(f"level note: {item.get('level_note')}")
    return "[" + "; ".join(tags) + "]"


def _render_confirmation(item) -> list:
    """Who confirmed a statement, when, and which note holds the principal's words (the person and
    company capsules at 1.1), as the statement carries them; nothing for a statement that carries none,
    so one confirmed the 1.0 way prints as it always did."""
    tags = []
    if item.get("confirmed_by") or item.get("confirmed_on"):
        by = f" by {item.get('confirmed_by')}" if item.get("confirmed_by") else ""
        on = f" on {item.get('confirmed_on')}" if item.get("confirmed_on") else ""
        tags.append(f"confirmed{by}{on}")
    if item.get("confirmed_source"):
        tags.append(f"words in {item.get('confirmed_source')}")
    return tags


def _render_when(item) -> str:
    return f"on {item.get('occurred')}" if item.get("occurred") else "on an undated occasion"


def _render_head(answer) -> list:
    refusal = answer.get("refusal")
    status = answer.get("status")
    query = answer.get("query")
    resolution = answer.get("resolution") or {}
    if refusal:
        return [f"Refused ({refusal.get('code')}): {refusal.get('cause')} {refusal.get('way_forward')}"]
    principal = answer.get("principal_resolution")
    if principal and principal.get("status") != "MATCH":
        names = "; ".join(_render_name(m) for m in principal.get("matches") or [])
        return [f"The principal is {principal.get('status')}: {names or 'no record'}. Say which record is you."]
    if status == "MATCH" and not answer.get("party"):
        return []           # a studio-wide answer (unresolved, audit) names no party; its body says what it is
    if status == "MATCH":
        party = answer.get("party") or {}
        lines = [f"{_render_name(party)}, matched on {party.get('basis')}."]
        if party.get("sentence"):
            lines.append(f"It {party.get('sentence')}.")
        for note in party.get("not_to_be_confused_with") or []:
            lines.append(f"Not {note}.")
        return lines
    if status == "MAYBE":
        guesses = "; ".join(f"{m.get('name')} ({m.get('basis')})" for m in resolution.get("matches") or [])
        return [f'No record is called "{query}". A guess, not a match: {guesses}.']
    if status == "AMBIGUOUS":
        matches = resolution.get("matches") or []
        lines = [f'"{query}" could be {len(matches)} records: '
                 + "; ".join(f"{_render_name(m)}, {m.get('basis')}" for m in matches) + ". Say which."]
        for shared in resolution.get("shared_identifiers") or []:
            holders = ", ".join(f"{h.get('name')} (source {h.get('source')}, issuer {h.get('issuer')})"
                                for h in shared.get("holders") or [])
            lines.append(f"They share the identifier {shared.get('key')} {shared.get('value')}: {holders}.")
        for finding in resolution.get("findings") or []:
            lines.append(f"Finding ({finding.get('kind')}): {finding.get('message')}.")
        return lines
    if status == "NONE":
        lines = [f'No record for "{query}".']
        for left in resolution.get("excluded") or []:
            lines.append(f"Left out: {left.get('name')} ({left.get('uid')}): {left.get('why')}.")
        return lines
    return []


def _render_check(answer) -> list:
    lines = []
    for entry in answer.get("unrecorded") or []:
        lines.append(f"Named in {entry.get('interactions')} interaction(s) without a record: {entry.get('name')}.")
        for stub in entry.get("stub_profiles") or []:
            lines.append(f"A profile file with no content exists: {stub}.")
    return lines


def _render_profile(answer) -> list:
    record = answer.get("record") or {}
    lines = []
    if record.get("aliases"):
        lines.append("Also written as: " + "; ".join(record.get("aliases")) + ".")
    for item in answer.get("identifiers") or []:
        lines.append(f"Identifier {item.get('key')}: {item.get('value')} (issuer {item.get('issuer')}, "
                     f"source {item.get('source')}).")
    for item in answer.get("affiliations") or []:
        lines.append(f"{item.get('role')} at {item.get('org')}" + (" (former)" if item.get("status") == "former" else "")
                     + f" {_render_statement(item)}")
    for item in answer.get("roles") or []:
        lines.append(f"Role: {item.get('role')} {_render_statement(item)}")
    for item in answer.get("facts") or []:
        lines.append(f"{item.get('text')} {_render_statement(item)}")
    lines += _render_owners(answer.get("owners") or {})
    return lines


def _render_intro(answer) -> list:
    lines = []
    for number, chain in enumerate(answer.get("chains") or [], 1):
        lines.append(f"Chain {number}:")
        for step in chain.get("steps") or []:
            lines.append(f"  {_render_people(step.get('introducer'))} introduced "
                         f"{(step.get('introduced') or {}).get('name')} to {_render_people(step.get('introduced_to'))} "
                         f"{_render_when(step)} {_render_statement(step)}")
    for gap in answer.get("gaps") or []:
        lines.append(f"Gap: {gap.get('message')}.")
    if not answer.get("chains"):
        party = answer.get("party") or {}
        lines.append(f"No introduction of {party.get('name')} to you is on record.")
        if answer.get("introduced_to_others"):
            lines.append(f"Introduced to: {_render_people(answer.get('introduced_to_others'))}.")
    return lines


def _render_interaction(item) -> str:
    text = f"{item.get('occurred') or 'undated'}, {item.get('interaction_type')}: {item.get('summary')} " \
           f"{_render_statement(item)} ({item.get('interaction')})"
    label = item.get("recorded_against")
    if label:
        text += f", recorded against {label.get('name')} (archived, merged into {label.get('merged_into')})"
    return text


def _render_last(answer) -> list:
    lines = []
    party = answer.get("party") or {}
    if answer.get("latest"):
        lines.append("Last direct contact:")
        lines += [f"  {_render_interaction(item)}" for item in answer.get("latest")]
        if not answer.get("order_established"):
            lines.append("  Their order is not established; listed by uid (display order, not evidence).")
    else:
        lines.append(f"No direct contact with {party.get('name')} is on record.")
    for item in answer.get("undated") or []:
        lines.append(f"Undated direct contact: {_render_interaction(item)}")
    for item in answer.get("copied_on") or []:
        lines.append(f"Copied on: {_render_interaction(item)}")
    for item in answer.get("meeting_set") or []:
        lines.append(f"Meeting set, not yet held: {_render_interaction(item)}")
    for item in answer.get("invited_only") or []:
        lines.append(f"Invited only, not shown to have been held: {_render_interaction(item)}")
    for item in answer.get("closest") or []:
        roles = item.get("roles") or {}
        lines.append(f"Closest: {_render_interaction(item)}; you: {', '.join(roles.get('principal') or [])}; "
                     f"them: {', '.join(roles.get('party') or [])}")
    return lines


def _render_owner(owner) -> str:
    text = f"{str(owner.get('rank')).capitalize()} owner: {(owner.get('owner') or {}).get('name')} " \
           f"[{owner.get('level')}], declared by {owner.get('declared_by')} on {owner.get('declared_on')}"
    text += "".join(f"; {tag}" for tag in _render_confirmation(owner))
    if owner.get("level_note"):
        text += f"; level note: {owner.get('level_note')}"
    if not owner.get("current"):
        text += f"; not current ({', '.join(owner.get('flags') or [])})"
    if owner.get("contested"):
        text += "; contested"
    if owner.get("departed"):
        text += "; has left: the ownership needs a new declaration"
    return text + "."


def _render_owners(answer) -> list:
    lines = [_render_owner(owner) for owner in answer.get("owners") or []]
    for org in answer.get("through") or []:
        for owner in org.get("owners") or []:
            lines.append(f"Through {org.get('org')}: {_render_owner(owner)} Whether it covers this party is "
                         f"{org.get('covers_this_person')}.")
    if answer.get("statement"):
        lines.append(answer.get("statement"))
    return lines


def _render_open(answer) -> list:
    lines = []
    for task in answer.get("linked") or []:
        label = task.get("recorded_against")
        lines.append(f"{task.get('title')} ({task.get('task')}, status {task.get('status')})"
                     + (f", recorded against {label.get('name')} (archived)" if label else ""))
    for task in answer.get("found_by_name") or []:
        lines.append(f"{task.get('title')} ({task.get('task')}, status {task.get('status')}): "
                     f"{task.get('link')} (matched {task.get('matched')})")
    if not answer.get("linked") and not answer.get("found_by_name"):
        lines.append(f"No open task names {(answer.get('party') or {}).get('name')}.")
    return lines


def _render_unresolved(answer) -> list:
    entries = answer.get("entries") or []
    if not entries:
        return ["No name appears without a record."]
    lines = [f"{len(entries)} name(s) appear without a record, most sources first:"]
    for entry in entries:
        text = (f"  {entry.get('name')}: {entry.get('interactions')} interaction(s), {entry.get('sources')} "
                f"source(s), {entry.get('first') or 'undated'} to {entry.get('latest') or 'undated'}, "
                f"roles {', '.join(entry.get('roles') or []) or 'none'}")
        if len(entry.get("spellings") or []) > 1:
            text += "; spelled " + " / ".join(entry.get("spellings"))
        for match in entry.get("possible_matches") or []:
            text += f"; possibly {match.get('name')} ({match.get('basis')}), never merged"
        for stub in entry.get("stub_profiles") or []:
            text += f"; stub profile {stub}"
        lines.append(text)
    return lines


def _render_audit(answer) -> list:
    checked = answer.get("checked") or {}
    lines = [f"AUDIT {answer.get('result')}: " + ", ".join(f"{kind} {count}" for kind, count in checked.items())
             + " checked."]
    for item in answer.get("violations") or []:
        lines.append(f"  {item.get('uid')} ({item.get('kind')}) {item.get('field') or '-'}: {item.get('check')}: "
                     f"{item.get('detail')}")
    return lines


#: AC9: the briefing's section headings (the board's names its organization).
_BRIEF_TITLES = {"who": "Who", "organization": "The organization", "how_you_met": "How you met",
                 "where_you_stand": "Where you stand", "what_is_open": "What is open", "who_owns": "Who owns",
                 "recent_history": "Recent history", "copied_on": "Copied on",
                 "flagged_statements": "Flagged statements", "not_known": "What is not known"}


def _render_brief(answer) -> list:
    """AC9's briefing: its date as given, then its sections in the order the object lists them."""
    party = (answer.get("who") or {}).get("party") or {}
    lines = [f"As of {answer.get('as_of')}."]
    for key in answer.get("sections") or []:
        if key == "board":
            for board in answer.get("board") or []:
                lines += ["", f"## The board of {board.get('org')}"] + _render_seats(board.get("seats"))
            continue
        lines += ["", f"## {_BRIEF_TITLES.get(key, key)}"] + _render_brief_section(key, answer.get(key), party)
    if answer.get("written"):
        lines += ["", f"Written to {answer.get('written')}."]
    return lines


def _render_seats(seats) -> list:
    lines = []
    for seat in seats or []:
        represents = (f"represents {seat.get('represents')}" if seat.get("represents") is not None
                      else "represents: none recorded")
        label = " (inferred)" if seat.get("inferred") else ""
        lines.append(f"- {(seat.get('holder') or {}).get('name')} ({seat.get('role')}): {represents}{label} "
                     f"{_render_statement(seat)}")
    return lines or ["No seat is on record."]


def _render_brief_organization(section) -> list:
    lines = []
    for item in section or []:
        if item.get("role") is not None:
            lines.append(f"{item.get('role')} at {item.get('org')} {_render_statement(item)}")
        about = item.get("about")
        if about:
            lines.append(f"About {about.get('name')}: {about.get('description') or 'no description is recorded'}")
            lines += [f"  - {fact.get('text')} {_render_statement(fact)}" for fact in about.get("facts") or []]
            lines += [f"  - Role: {role.get('role')} {_render_statement(role)}" for role in about.get("roles") or []]
        else:
            lines.append(f"{item.get('org')}: no company record, so what it is is not known.")
    return lines or ["No current organization is on record."]


def _render_brief_standing(section, name) -> list:
    lines = []
    if section.get("latest"):
        lines.append("Last direct contact:")
        lines += [f"  {_render_interaction(item)}" for item in section.get("latest")]
        if not section.get("order_established"):
            lines.append("  Their order is not established; listed by uid (display order, not evidence).")
    else:
        lines.append(f"No direct contact with {name} is on record.")
    for item in section.get("undated") or []:
        lines.append(f"Undated direct contact: {_render_interaction(item)}")
    for item in section.get("meeting_set") or []:
        lines.append(f"Meeting set, not yet held: {_render_interaction(item)}")
    for item in section.get("invited_only") or []:
        lines.append(f"Invited only, not shown to have been held: {_render_interaction(item)}")
    return lines


def _render_brief_history(section, name) -> list:
    lines = [f"- {_render_interaction(item)}" for item in section.get("direct") or []]
    if section.get("more"):
        lines.append(f"  and {section.get('more')} earlier direct contact(s).")
    if lines:
        return lines
    lines = [f"No direct contact with {name} is on record."]
    for item in section.get("closest") or []:
        roles = item.get("roles") or {}
        lines.append(f"Closest: {_render_interaction(item)}; you: {', '.join(roles.get('principal') or [])}; "
                     f"them: {', '.join(roles.get('party') or [])}")
    return lines


def _render_brief_unknown(section) -> list:
    lines = []
    for item in section or []:
        lines.append(str(item.get("detail")))
        for seat in item.get("seats") or []:
            lines.append(f"  - {(seat.get('holder') or {}).get('name')}: {seat.get('role')} at {seat.get('org')} "
                         f"(the organization is {seat.get('resolution')}, not a company record)")
    return lines or ["Nothing is named as not known."]


def _render_brief_section(key, section, party) -> list:
    name = party.get("name")
    if key == "who":
        who = section or {}
        lines = [f"{_render_name(who.get('party'))}."]
        if who.get("description"):
            lines.append(str(who.get("description")))
        if who.get("aliases"):
            lines.append("Also written as: " + "; ".join(who.get("aliases")) + ".")
        lines += [f"Not {other}." for other in who.get("not_to_be_confused_with") or []]
        return lines
    if key == "organization":
        return _render_brief_organization(section)
    if key == "how_you_met":
        return _render_intro(dict(section or {}, party=party))
    if key == "where_you_stand":
        return _render_brief_standing(section or {}, name)
    if key == "what_is_open":
        return (_render_open(dict(section, party=party)) if section is not None
                else ["Which tasks are open is not known."])
    if key == "who_owns":
        return _render_owners(section or {})
    if key == "recent_history":
        return _render_brief_history(section or {}, name)
    if key == "copied_on":
        return [f"- {_render_interaction(item)}" for item in section or []] or ["Not copied on anything on record."]
    if key == "flagged_statements":
        return [_render_caveat(caveat) for caveat in section or []] or ["None on record."]
    if key == "not_known":
        return _render_brief_unknown(section)
    return []


def _render_caveat(caveat) -> str:
    detail = caveat.get("detail") or "; ".join(caveat.get("reasons") or []) or ""
    where = caveat.get("uid") or ""
    if caveat.get("owner"):
        where += f" owner {caveat.get('owner')}"
    if caveat.get("field"):
        where += f" {caveat.get('field')}"
    return f"Caveat ({caveat.get('kind')}) {where}: {detail}".rstrip(": ")


def _render_caveats(answer) -> list:
    return [_render_caveat(caveat) for caveat in answer.get("caveats") or []]


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    try:
        answer = answer_for(_parser().parse_args(argv))
    except UsageError as exc:
        answer = _usage(str(exc))
    answer["exit_code"] = exit_for(answer)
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
