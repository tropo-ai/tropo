#!/usr/bin/env python3
"""
---
uid: f015b763dae8
name: tropo-extract-parties
type: tool
status: active
owner: talos
domain: "Read a governed dossier exactly as written, then plan, apply and verify a drafted manifest of unverified people, companies and interactions; drafts only."
trigger_description: "Reach for this when a principal hands you a dossier, meeting notes or a pasted thread already in the Studio and says 'who is in this', 'pull the people out of this' or 'draft records from this document'. read <source-uid> returns its ids, dated lines and header, attendee, author and speaker lines exactly as written, with offsets; it infers nothing. You draft the manifest; plan <manifest> validates it whole, names every refusal by entry and key, links a name only on a sure match and lists the rest, and writes nothing."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-extract-parties.py [--json] [--studio DIR] {read <source-uid> | plan <manifest> | apply <manifest> | verify <run>}"
script_path: vault/tools/tropo-extract-parties.py
input:
  type: object
  properties:
    command: {type: string, enum: [read, plan, apply, verify]}
    run: {type: string, description: "verify: the run id whose receipt to read"}
    source_uid: {type: string, description: "read: the uid of a governed text source (a working copy, or an imported or extracted text through its governed record)"}
    manifest: {type: string, description: "plan, apply: the drafted manifest (YAML): batch, sources, parties, interactions, tasks"}
    json: {type: boolean, description: "print the ONE answer object instead of its text rendering"}
    studio: {type: string, description: "the Studio root; default the Studio this tool sits in"}
  required: [command]
output:
  type: object
  properties:
    command: {type: string}
    status: {type: string, enum: [OK, PLAN, APPLIED, VERIFIED, REFUSED]}
    covered: {type: integer, description: "verify: the number of entries checked; zero is never a pass"}
    defects: {type: array, description: "verify: each defect with its entry, record, field and code"}
    identifiers: {type: array, description: "read: each identifier-shaped string exactly as written, with its character offsets"}
    timeline: {type: array, description: "read: each timeline line with its date and time exactly as written, or undated"}
    lines: {type: array, description: "read: each header, attendee, author and speaker line, with its names as written"}
    entries: {type: array, description: "plan: per entry, what apply will create"}
    participants: {type: array, description: "plan: each participant's resolution (MATCH linked; MAYBE, AMBIGUOUS, NONE null and listed; symbolic; group)"}
    mint_order: {type: array, description: "plan: the keys in the order apply will mint"}
    refusals: {type: array, description: "plan: every refusal of the manifest, each naming its entry and key"}
    refusal: {type: [object, "null"], description: "code, cause, way_forward and exit_code when the command is refused"}
    exit_code: {type: integer, description: "0 read, planned, applied, or applied again to a run already complete (nothing written); 1 refused (a refused plan writes nothing; a failed apply says what it undid and what it could not; a changed manifest under an existing run id names both sha256s); 2 usage; 3 the index is unusable"}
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

ERM B4, extraction (dev-spec f0151e47e6f6, AC1 to AC5 and AC15): read the dossiers an assistant wrote about a
meeting or a person, and draft from them records that never claim more than a draft. The mechanical part is read
mechanically and exactly; everything else is the agent's judgment, drafted in a manifest the principal reviews.

BUILT: `read` (AC2) and `plan` (AC1's ceiling and AC3's whole-batch validation; nothing minted), leg 1 of the
extraction slice; `apply` (AC4, leg 2 checkpoints 1 and 2: the plan first, one lock, birth through the typed
minter's prepare_birth and its own transaction, the fill plan uses, the sealed writer's refresh, check-one, the
receipt; undo by removal of provable bytes only; the receipt immutable once complete; resume of the same manifest
only); `verify <run>` (AC15, checkpoint 3: the records against the receipt's own snapshot, read only); and, in
leg 3, a commitment drafted as a task (AC5): born `new`, asked of the entry's named entity or of the human
principal the batch names, with no owner unless the manifest names one.

## Usage

python3 vault/tools/tropo-extract-parties.py --help lists the commands. Every command takes --json.

## Input / Output

One answer object per command; the text form is that object rendered by `render`, which takes the object and
nothing else. `read`'s offsets are characters (code points) into the body text the Studio's body reader returns:
for a governed record, its bytes after the frontmatter's closing fence, decoded as UTF-8; for an imported text,
the whole file; for an Office file, its current extracted text. `body[start:end]` is the value; lines count from 1.

THE LINE RULES. Written from the synthetic corpus (vault/tools/tests/fixtures/extraction/extraction/) and from
nothing else (ruling 2 of f015084d94a3); each is carried by a fixture and named by a test, and `read` lists them
in its answer (`rules`). A rule reads the text as written: nothing is normalized, case-folded, reordered,
completed or classified (a name written with `(group)` keeps it; whether it is a group is the drafter's call, in
the manifest).

## Governance

`read` reads the index (vault/00-index.jsonl and its archive, rows only) and one source through the Studio's body
reader (lib/orient_stage_c.StudioBodyReader), which reads a governed record's body, or an imported or extracted text
only through its governed record, and keeps its own refusals for a missing, stale, unsynced or placeholder source.
`plan` reads the manifest, the same index rows, the people and companies through B3's index reader and resolver
(lib/people_index, lib/people_resolve), each type's capsule, and a cited source's text through the same body reader,
and validates the manifest whole (lib/parties_draft.validate_extraction). Neither writes anything, mints anything,
confirms or merges anything; `plan` links a participant only on B3's MATCH. `apply` writes only through the
Studio's own doors: the typed minter, loaded in this process, for each birth (its prepare_birth, which runs every
birth check and returns the exact text, persisted through the minter's own sealed-writer transaction: ruling 12 of
f015084d94a3), one atomic write of the record it minted (the fill), the sealed writer (tropo-rebuild-index.py
--only, and --remove to undo a failed entry), and its own lock and receipt under .tropo-studio/extraction-runs/
(Studio state). It never edits a source.

## Verification

vault/tools/tests/test_extraction_curation_f0151e47e6f6.py: MechanicalReadIsExact (AC2), ExtractionDraftsOnly (AC1)
and PlanValidatesWholeAndNeverGuesses (AC3), with their controls (--list-controls).

## Failure Modes

A refusal names its cause and the way forward and writes nothing (exit 1): for `read`, a uid that is not a uid, a
uid with no index row (not a governed record), and each of the body reader's own refusals under its own code; for
`plan`, every refusal of the manifest at once, each naming its entry and key. Usage is exit 2. A Studio with no
usable index is exit 3 with the command that rebuilds it.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import yaml  # noqa: E402

from lib import governed_path, index_surfaces  # noqa: E402
from lib import orient_stage_c, parties_draft  # noqa: E402

STUDIO_ROOT = TOOLS.parents[1]
EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_INDEX = 0, 1, 2, 3

# ---- the line rules, each carried by the corpus (vault/tools/tests/fixtures/extraction/extraction/) ----------------
RULES = (
    ("directory-id", "A directory person id: 8-4-4-4-12 hexadecimal digits in either case, standing alone (no letter, "
                     "digit or hyphen touching it), reported exactly as written."),
    ("reference-id", "An identifier-shaped reference: 2 to 6 capital letters, a hyphen and 3 to 6 digits, standing "
                     "alone, reported exactly as written."),
    ("quote-depth", "A line's leading run of `>` marks, each optionally followed by one space, is its quote depth (the "
                    "number of marks); the line rules read the rest of the line."),
    ("timeline-item", "A `- ` list item under a heading whose text is exactly `Timeline`, up to the next heading: its "
                      "text as written; its date when the text begins with YYYY-MM-DD, YYYY-MM or YYYY standing alone "
                      "(a month stays a month, a year a year), and its time of day, as text, when that date is followed "
                      "by one space and HH:MM; any other item is undated."),
    ("header-line", "An email header line, `From:`, `Sent:`, `To:`, `Cc:` or `Subject:` and one space, at any quote "
                    "depth: the field and the value as written."),
    ("attendee-line", "A calendar line, `Organizer:` or `Attendees:` and one space: the field and the value as written."),
    ("author-line", "`Author:` and one space: the value as written."),
    ("speaker-line", "A transcript line, `[HH:MM] <name>: <text>`: the time as text, the speaker's name and the text, "
                     "as written."),
    ("name-list", "The names of `To:`, `Cc:` and `Attendees:` are the value split at `; ` and nothing else, each "
                  "exactly as written (a `Last, First` name stays one name, never turned round; a name written with "
                  "` (group)` keeps it, and read says nothing about what it means); `From:`, `Organizer:`, `Author:` "
                  "and a speaker hold one name; `Sent:` and `Subject:` hold none."),
)
DIRECTORY_ID = re.compile(
    r"(?<![0-9A-Za-z-])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(?![0-9A-Za-z-])")
REFERENCE_ID = re.compile(r"(?<![0-9A-Za-z-])[A-Z]{2,6}-[0-9]{3,6}(?![0-9A-Za-z-])")
#: The two shapes never overlap, by their lookarounds: a reference starting inside a directory id has a hex digit
#: or hyphen before it; one starting before it puts a letter, digit or hyphen before the directory id; one starting
#: at it would need a hyphen within its first seven characters, where a directory id has eight hex digits. So each
#: match is its own identifier, and no overlap check is kept.
IDENTIFIER_SHAPES = (("directory-id", DIRECTORY_ID), ("reference-id", REFERENCE_ID))
QUOTE = re.compile(r"(?:> ?)+")
HEADING = re.compile(r"#{1,6} ")
TIMELINE_HEADING = re.compile(r"#{1,6} Timeline\s*")
TIMELINE_ITEM = "- "
DATED = re.compile(r"(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{4}-[0-9]{2}|[0-9]{4})(?![0-9-])"
                   r"(?: (?P<time>[0-9]{2}:[0-9]{2})(?![0-9:]))?")
FIELD_LINE = re.compile(r"(?P<field>From|Sent|To|Cc|Subject|Organizer|Attendees|Author): (?P<value>.+)")
SPEAKER_LINE = re.compile(r"\[(?P<time>[0-9]{2}:[0-9]{2})\] (?P<name>[^:\[\]]+): (?P<value>.+)")
LINE_KINDS = {"From": "header", "Sent": "header", "To": "header", "Cc": "header", "Subject": "header",
              "Organizer": "attendee", "Attendees": "attendee", "Author": "author"}
LIST_FIELDS = frozenset({"To", "Cc", "Attendees"})
ONE_NAME_FIELDS = frozenset({"From", "Organizer", "Author"})
NAME_SEPARATOR = "; "

OFFSETS = ("Offsets are characters (code points) into the body text read: a governed record's bytes after its "
           "frontmatter's closing fence, an imported text's whole file, or an Office file's current extracted text, "
           "decoded as UTF-8. body[start:end] is the value; lines count from 1.")
DOES_NOT = ("read infers no role, relationship, affiliation, group or date, resolves no name and links no record; it "
            "does not confirm, merge or guess; it writes nothing.")
#: The way forward for each of the body reader's own refusals (lib/orient_stage_c.BodySourceError codes).
READER_WAYS = {
    "SOURCE_TEXT_UNAVAILABLE": "Put the imported text back where its record says, or re-import it; then read it again.",
    "MOUNTED_SOURCE_MISSING": "Make the source file available where its record says; then read it again.",
    "MOUNTED_SOURCE_DATALESS": "Make the file available locally (it is a cloud placeholder); then read it again.",
    "EXTRACT_CACHE_UNSYNCED": "Run python3 vault/tools/tropo-extract-text.py sync; then read it again.",
}
DEFAULT_READER_WAY = "Repair the source its record names, then read it again; read never reads around the reader."

HELP = """tropo-extract-parties: read a governed dossier mechanically, the first step of drafting unverified
records from it (ERM B4, dev-spec f0151e47e6f6).

  python3 vault/tools/tropo-extract-parties.py [--json] [--studio DIR] COMMAND ...

  read <source-uid> the directory ids and references, the dated timeline lines and the header, attendee,
                    author and speaker lines of one governed source, exactly as written, with offsets
  plan <manifest>   the drafted manifest validated whole: every refusal by entry and key, or what apply will
                    create, who is linked and who is listed unresolved, and the mint order

WHAT IT DOES NOT DO. read infers no role, relationship, affiliation, group or date, resolves no name and
links no record. plan mints nothing and writes nothing; it links a name only when B3's resolver answers MATCH,
and leaves every other name null, kept and listed. Neither confirms, merges or guesses. It does not police the
prose of a fact: a pronoun written inside a fact's text is not detected (a named limit), so pronouns are drafted
only as a quote with its source. The template tier of tropo-check-one (placeholders, sections, the body) reads the
file the minter renders, so it runs at apply, not here. Who is who, and what
each line means, is the agent's judgment, drafted in a manifest the principal reviews. A task is never
assigned by guess: its requester is the batch's principal, its recipient the entity its entry names or else that
principal, and its owner only what the manifest names.

Every command takes --json and prints ONE object; without it, the same object is rendered to text by
`render`, which takes the object and nothing else. --studio defaults to the Studio this tool sits in.

EXIT CODES:
  0  done
  1  refused, with the cause and the way forward; nothing was written
  2  usage
  3  the index is unusable (missing)
"""
COMMAND_HELP = {
    "read": (
        "read <source-uid> reads one governed text source (a working copy, or an imported or extracted text "
        "through its governed record, by the Studio's body reader, whose refusals for a missing, stale, unsynced "
        "or placeholder source it keeps) and returns, each with its character offsets: the directory person ids "
        "and references exactly as written (never normalized or case-folded); the timeline lines with their "
        "dates exactly as written (a month stays a month, an undated line stays undated, a time of day is kept "
        "as text); and the header, attendee, author and speaker lines, with their names exactly as written. It "
        "reads by the rules it lists in its answer and by nothing else. It does NOT infer a role, a relationship, "
        "an affiliation, a group or a date, does NOT resolve a name or link a record, does NOT confirm, merge or "
        "guess, and writes nothing. A path or a name is not a source: give the source's uid."),
    "plan": (
        "plan <manifest> validates a drafted manifest whole before anything is written: the draft ceiling (a "
        "person or company at proposed, every level unverified, scope private, no confirmation, pronouns only as "
        "a quote of the source, no generated or inferred field) and every check of the batch (an unknown field, a "
        "source that is not a governed record, a party reference that is neither a uid in the index nor an "
        "@<key> of the manifest, a date not in a written shape, a contact detail, an identifier an existing "
        "record holds, a key missing, repeated, of the wrong kind or in a cycle). A refused manifest lists every "
        "refusal, each naming its entry and key. A valid one prints, per entry, what apply will create, each "
        "participant's resolution through the people tool's resolver, asked about the participant's own written name "
        "(MATCH linked; MAYBE, AMBIGUOUS and NONE left null, kept and listed with their candidates; a record name "
        "written in `party` is a proposal, linked only when the written name MATCHes the same record; an @<key> "
        "symbolic, never resolved), and the mint order. It "
        "runs the type's own check family (person, company, interaction) over each record as apply would write it, "
        "in memory; the template tier of tropo-check-one reads the file the minter renders, so it runs at apply. "
        "It does NOT police the prose of a fact: a pronoun written inside a fact's text is not detected (a named "
        "limit), so pronouns are drafted only as a quote with its source. "
        "It does NOT mint, does NOT write, does NOT link anything but a MATCH, and does NOT confirm, merge or guess."),
}
COMMAND_HELP["apply"] = (
    "apply <manifest> plans the manifest whole first and mints nothing when the plan refuses. Then, under one "
    "extraction lock and in the plan's mint order, it births each record through the typed minter (its own checks "
    "and its own sealed-writer transaction, in this process), replaces each @<key> with the uid minted for it before "
    "the record that holds it is written, fills the record with the fill plan uses, refreshes its rows through the "
    "sealed writer, checks it with tropo-check-one, and writes its line in the run's receipt "
    "(.tropo-studio/extraction-runs/<run>.json). A birth the minter's transaction refuses (a file already at its "
    "path, say) was never born and is never touched. A record that fails after its birth is undone by removal (its "
    "own file, then its own rows by uid through the sealed writer) only while it holds bytes the run can prove (the "
    "text the minter prepared, or the bytes the run wrote); a record another writer changed is kept and named, and a "
    "removal the writer refuses is kept and said with the command that finishes it. The same manifest applied again "
    "resumes its run from its receipt: a complete run is reported unchanged and nothing is written; a partial run "
    "mints only the entries not finished, after retrying a refused removal, and waits while a record another writer "
    "changed is still there. A different manifest under an existing run id is refused, naming both sha256s. It does "
    "NOT confirm, merge or guess, and writes every record unverified, proposed (a task: new) and private. A task it "
    "writes is asked of the entity its entry names or of the batch's principal, and has no owner the manifest did not name.")
COMMAND_HELP["verify"] = (
    "verify <run> reads the run's receipt and the approved snapshot stored in it (never the manifest file, which may "
    "be gone or edited) and checks, for every entry, the record at the receipt's uid field by field: its type, AC1's "
    "ceilings, created_by, no @key left, and equality with the snapshot's authored fields plus the typed minter's "
    "generated envelope. It exits 1 naming entry, record and field on any defect, a receipt not complete, a snapshot "
    "that does not match its digest, or a run that covers no entry, and prints the number of entries it covered. It "
    "does NOT write anything, does NOT read the manifest file, and does NOT confirm, merge, repair or guess.")
PLAN_DOES_NOT = ("plan minted nothing and wrote nothing; it links a name only on B3's MATCH and leaves every other "
                 "name null, kept and listed; it does not confirm, merge or guess.")


# ---- refusals ----------------------------------------------------------------------------------------------
def refused(code: str, cause: str, way_forward: str, exit_code: int = EXIT_REFUSED, command: str = "read") -> dict:
    return {"command": command, "status": "REFUSED",
            "refusal": {"code": code, "cause": cause, "way_forward": way_forward, "exit_code": exit_code}}


def exit_for(answer: dict) -> int:
    refusal = answer.get("refusal")
    return int(refusal.get("exit_code", EXIT_REFUSED)) if refusal else EXIT_OK


def _relative(root: Path, text: str) -> str:
    """A path or message with this Studio's root taken off: nothing printed names the machine's paths."""
    for base in {str(root), str(root.resolve())}:
        text = text.replace(base.rstrip(os.sep) + os.sep, "")
    return text


# ---- the scan ----------------------------------------------------------------------------------------------
def line_table(body: str) -> list:
    """(line number, offset of its first character, its text) for every line of the body."""
    out, start = [], 0
    for number, text in enumerate(body.split("\n"), 1):
        out.append((number, start, text))
        start += len(text) + 1
    return out


def quote_of(text: str) -> tuple:
    """(quote depth, where the line's content starts) by the quote-depth rule."""
    marks = QUOTE.match(text)
    if marks is None:
        return 0, 0
    return marks.group(0).count(">"), marks.end()


def read_identifiers(body: str, table: list) -> list:
    """The directory-id and reference-id rules over the whole body, in the order they appear."""
    starts = [start for _number, start, _text in table]
    out = []
    for kind, shape in IDENTIFIER_SHAPES:
        for found in shape.finditer(body):
            number, _line_start, text = table[bisect.bisect_right(starts, found.start()) - 1]
            depth = quote_of(text)[0]
            value = found.group(0)
            out.append({"kind": kind, "value": value, "start": found.start(), "end": found.end(),
                        "line": number, "quote_depth": depth})
    out.sort(key=lambda item: item["start"])
    return out


def read_timeline(table: list) -> list:
    """The timeline-item rule: each item with its date and time as written, or undated."""
    out, inside = [], False
    for number, start, text in table:
        if HEADING.match(text):
            inside = TIMELINE_HEADING.fullmatch(text) is not None
            continue
        if not inside or not text.startswith(TIMELINE_ITEM) or len(text) == len(TIMELINE_ITEM):
            continue
        at = start + len(TIMELINE_ITEM)
        item_text = text[len(TIMELINE_ITEM):]
        dated = DATED.match(item_text)
        if dated:
            date = dated.group("date")
            time = dated.group("time")
            date_span = (at + dated.start("date"), at + dated.end("date"))
            time_span = (at + dated.start("time"), at + dated.end("time")) if time is not None else (None, None)
        else:
            date = time = None
            date_span = time_span = (None, None)
        out.append({"text": item_text, "start": at, "end": at + len(item_text), "line": number,
                    "date": date, "date_start": date_span[0], "date_end": date_span[1],
                    "time": time, "time_start": time_span[0], "time_end": time_span[1]})
    return out


def name_entry(part: str, at: int) -> dict:
    """One name exactly as written, with its offsets: never turned round, completed or classified."""
    name = part
    return {"name": name, "start": at, "end": at + len(part)}


def names_of(field: str, value: str, value_at: int) -> list:
    """The name-list rule: the names a field's value holds, each as written."""
    if field in LIST_FIELDS:
        parts = value.split(NAME_SEPARATOR)
    elif field in ONE_NAME_FIELDS:
        parts = [value]
    else:
        return []
    out, cursor = [], 0
    for part in parts:
        offset = value.index(part, cursor)
        cursor = offset + len(part)
        if part:
            out.append(name_entry(part, value_at + offset))
    return out


def read_lines(table: list) -> list:
    """The header-line, attendee-line, author-line and speaker-line rules, at any quote depth."""
    out = []
    for number, start, text in table:
        depth, content_at = quote_of(text)
        content = text[content_at:]
        at = start + content_at
        header = FIELD_LINE.fullmatch(content)
        if header:
            field = header.group("field")
            value = header.group("value")
            value_at = at + header.start("value")
            item = {"kind": LINE_KINDS[field], "field": field, "line": number, "quote_depth": depth,
                    "value": value, "start": value_at, "end": value_at + len(value),
                    "time": None, "time_start": None, "time_end": None,
                    "names": names_of(field, value, value_at)}
            out.append(item)
            continue
        spoken = SPEAKER_LINE.fullmatch(content)
        if spoken:
            value = spoken.group("value")
            value_at = at + spoken.start("value")
            out.append({"kind": "speaker", "field": None, "line": number, "quote_depth": depth,
                        "value": value, "start": value_at, "end": value_at + len(value),
                        "time": spoken.group("time"), "time_start": at + spoken.start("time"),
                        "time_end": at + spoken.end("time"),
                        "names": [name_entry(spoken.group("name"), at + spoken.start("name"))]})
    return out


# ---- read --------------------------------------------------------------------------------------------------
def read(root: Path, uid: str) -> dict:
    """The one answer of `read <uid>`: a governed source only, through the Studio's body reader."""
    if not isinstance(uid, str) or not governed_path.is_governed_uid_shape(uid):
        return refused("not-a-uid", f"{uid!r} is not a uid: read takes the uid of a governed source, never a path "
                       f"or a name.", "Find the source's uid (its record's `uid:`) and read that.")
    if not (root / "vault" / index_surfaces.CURRENT_INDEX_NAME).is_file():
        return refused("index-unusable", f"This Studio has no index (vault/{index_surfaces.CURRENT_INDEX_NAME}), "
                       f"so no source can be shown to be a governed record.",
                       "Rebuild it: python3 vault/tools/tropo-rebuild-index.py --apply", EXIT_INDEX)
    rows = index_surfaces.load_index_records(root, include_archive=True)
    records = {str(row.get("uid")): row for row in rows if row.get("uid")}
    if uid not in records:
        return refused("not-a-governed-record", f"{uid} is not a governed record of this Studio (the index holds no "
                       f"row for it), and read takes a governed source only.",
                       "Bring the file in as a governed record (import it, or extract it to a working copy), "
                       "refresh the index, then read it by its uid.")
    record = records.get(uid) or {}
    reader = orient_stage_c.StudioBodyReader(root, root / "vault" / "files", records)
    try:
        source = reader.source(uid)
    except orient_stage_c.BodySourceError as exc:
        return refused(exc.code, _relative(root, f"The Studio's body reader refused {uid}: {exc.message}."),
                       READER_WAYS.get(exc.code, DEFAULT_READER_WAY))
    except (ValueError, OSError) as exc:
        return refused("source-unreadable", _relative(root, f"The source of {uid} cannot be read "
                                                            f"({type(exc).__name__}: {exc})."), DEFAULT_READER_WAY)
    try:
        body = source.body.decode("utf-8")
    except UnicodeError:
        return refused("source-not-text", f"The body of {uid} is not UTF-8 text.", DEFAULT_READER_WAY)
    table = line_table(body)
    return {
        "command": "read", "status": "OK", "refusal": None,
        "source": {"uid": uid, "type": record.get("type"), "state": record.get("state"),
                   "source_kind": source.source_kind, "citation_path": _relative(root, str(source.citation_path)),
                   "revision_sha256": source.revision_sha256,
                   "body_sha256": hashlib.sha256(source.body).hexdigest(),
                   "characters": len(body), "lines": len(table)},
        "offsets": OFFSETS,
        "identifiers": read_identifiers(body, table),
        "timeline": read_timeline(table),
        "lines": read_lines(table),
        "rules": [{"rule": name, "reads": text} for name, text in RULES],
        "does_not": DOES_NOT,
    }


# ---- plan --------------------------------------------------------------------------------------------------
def draft_studio(root: Path):
    """What plan reads of the Studio (lib/parties_draft.DraftStudio), or B3's index refusal."""
    from lib import people_index, people_resolve
    rows = index_surfaces.load_index_records(root, include_archive=True)
    governed = {str(row["uid"]): row for row in rows if row.get("uid")}
    corpus = people_index.load_corpus(root)
    if isinstance(corpus, people_index.Refusal):
        return corpus
    body_reader = orient_stage_c.StudioBodyReader(root, root / "vault" / "files", governed)

    def source_text(uid):
        """A governed source's text through the Studio's body reader; None for anything it refuses."""
        if not isinstance(uid, str) or uid not in governed:
            return None
        try:
            return body_reader.source(uid).body.decode("utf-8")
        except (orient_stage_c.BodySourceError, ValueError, OSError):
            return None

    def fm_of(uid):
        """A governed record's frontmatter (B3's loaded record when it holds one, else the file's), or None."""
        if not isinstance(uid, str) or uid not in governed:
            return None
        loaded = corpus.get(uid)
        if loaded is not None:
            return loaded.fm
        try:
            raw = body_reader.source_path(uid).read_bytes()
        except (orient_stage_c.BodySourceError, ValueError, OSError):
            return None
        end = raw.find(b"\n---\n", 3)
        if not raw.startswith(b"---\n") or end < 0:
            return None
        try:
            data = yaml.safe_load(raw[4:end].decode("utf-8"))
        except (UnicodeError, yaml.YAMLError):
            return None
        return data if isinstance(data, dict) else None

    return parties_draft.DraftStudio(root, governed, people_resolve.Resolver(corpus), source_text, fm_of)


def _creates(entry: dict) -> str:
    fields = entry["fields"]
    if entry["type"] in ("person", "company"):
        return (f'a {entry["type"]} "{fields.get("name")}" at status {fields.get("status")}, every level unverified, '
                f'scope {entry["extraction_scope"]}')
    if entry["type"] == "task":
        asked = "the batch's principal" if entry.get("asked_of_the_principal") else "the entity its entry names"
        return (f'a task "{fields.get("title")}" at status {fields.get("status")}, asked of {asked}, no owner unless the '
                f'entry names one, scope {entry["extraction_scope"]}, with {len(fields.get("refs") or [])} ref(s)')
    return (f'an interaction "{fields.get("title") or fields.get("summary")}" at level {fields.get("level")}, scope '
            f'{entry["extraction_scope"]}, with {len(fields.get("participants") or [])} participant(s)')


def validated(root: Path, manifest: str, command: str) -> dict:
    """The manifest validated whole, as plan and apply both need it: {answer} when it is refused (nothing minted,
    nothing written), else {data, sha, named, drafted, studio}."""
    path = Path(manifest)
    data, sha, load_refusals = parties_draft.load(path)
    named = {"name": path.name, "sha256": sha}
    if not load_refusals and not (root / "vault" / index_surfaces.CURRENT_INDEX_NAME).is_file():
        return {"answer": refused("index-unusable", f"This Studio has no index (vault/"
                                  f"{index_surfaces.CURRENT_INDEX_NAME}), so no source or party can be checked.",
                                  "Rebuild it: python3 vault/tools/tropo-rebuild-index.py --apply", EXIT_INDEX, command)}
    studio = None if load_refusals else draft_studio(root)
    if studio is not None and not isinstance(studio, parties_draft.DraftStudio):
        return {"answer": refused(studio.code, studio.cause, studio.way_forward, EXIT_INDEX, command)}
    drafted, refusals = ([], load_refusals) if load_refusals else parties_draft.validate_extraction(data, studio=studio)
    if refusals:
        answer = refused("manifest-refused", f"{len(refusals)} refusal(s), each naming its entry and key; {command} "
                         f"wrote nothing and minted nothing.", "Correct each named entry and key, then plan again.",
                         EXIT_REFUSED, command)
        answer.update(manifest=named, refusals=refusals, does_not=PLAN_DOES_NOT)
        return {"answer": answer}
    return {"answer": None, "data": data, "sha": sha, "named": named, "drafted": drafted, "studio": studio,
            "path": str(path)}


def plan(root: Path, manifest: str) -> dict:
    """The one answer of `plan <manifest>`: the manifest validated whole; nothing minted, nothing written."""
    checked = validated(root, manifest, "plan")
    if checked["answer"] is not None:
        return checked["answer"]
    data, named, drafted = checked["data"], checked["named"], checked["drafted"]
    rows = [row for entry in drafted for row in entry["resolutions"]]
    batch = data.get("batch") or {}
    tasks = [entry for entry in drafted if entry["section"] == "tasks"]
    answer = {
        "command": "plan", "status": "PLAN", "refusal": None, "refusals": [], "manifest": named,
        "batch": {"run": batch.get("run"), "executive": batch.get("executive"),
                  "scope": batch.get("scope", parties_draft.DEFAULT_SCOPE),
                  **({"principal": batch["principal"]} if batch.get("principal") else {})},
        "entries": [{"key": entry["key"], "section": entry["section"], "type": entry["type"],
                     "creates": _creates(entry)} for entry in drafted],
        "participants": rows,
        "unresolved": [row for row in rows if row["party"] is None and row["resolution"] != "group"],
        "mint_order": parties_draft.mint_order(drafted),
        "snapshot_sha256": parties_draft.digest(drafted),
        "does_not": PLAN_DOES_NOT,
    }
    if tasks:      # AC5: how many tasks, and how many will be asked of the principal (the entry named nobody)
        answer["tasks"] = {"count": len(tasks),
                           "asked_of_the_principal": sum(1 for entry in tasks if entry.get("asked_of_the_principal")),
                           "principal": tasks[0]["fields"].get("requested_by")}
    return answer


# ---- apply (AC4, checkpoint 1: as far as a finished record and its receipt entry) ---------------------------------
RUNS_REL = Path(".tropo-studio") / "extraction-runs"
LOCK_NAME = "apply.lock"
REBUILD_REL = "vault/tools/tropo-rebuild-index.py"
CHECK_ONE_REL = "vault/tools/tropo-check-one.py"
APPLY_DOES_NOT = ("apply drafts only: every record unverified, proposed and private; it does not confirm, merge or "
                  "guess, links a name only on B3's MATCH, and never gives a task an owner the manifest did not name. A record that fails after its "
                  "birth is undone by removal (its own file, then its own rows through the sealed writer) only when "
                  "its bytes are provably the run's own, never by putting bytes back; another writer's change is "
                  "kept. A run resumes only its own manifest and never touches a finished entry; a complete run's "
                  "receipt is never written again.")


class ApplyFailure(Exception):
    """One entry could not be finished: a code and one sentence."""

    def __init__(self, code: str, cause: str) -> None:
        super().__init__(cause)
        self.code = code
        self.cause = cause


class LockHeld(Exception):
    """Another apply holds this Studio's extraction lock."""


class ExtractionLock:
    """One extraction run at a time in a Studio: a file created O_EXCL under .tropo-studio/extraction-runs/, removed
    when the run ends and on SIGTERM, SIGINT or SIGHUP."""

    def __init__(self, root: Path, run: str) -> None:
        self.path = Path(root) / RUNS_REL / LOCK_NAME
        self.run = run
        self._held = False
        self._previous: dict = {}

    def __enter__(self):
        import signal
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise LockHeld(f"{(RUNS_REL / LOCK_NAME).as_posix()} is held by another apply") from None
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"run": self.run, "pid": os.getpid()}) + "\n")
        self._held = True
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            try:
                self._previous[signum] = signal.signal(signum, self._on_signal)
            except ValueError:            # not the main thread: the lock is still released on exit
                pass
        return self

    def _on_signal(self, signum, _frame):
        self.release()
        raise SystemExit(128 + signum)

    def release(self) -> None:
        if self._held:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            self._held = False

    def __exit__(self, *exc):
        import signal
        self.release()
        for signum, handler in self._previous.items():
            signal.signal(signum, handler)
        return False


def receipt_path(root: Path, run: str) -> Path:
    return Path(root) / RUNS_REL / f"{run}.json"


def write_receipt(root: Path, run: str, receipt: dict) -> None:
    """The receipt, rewritten whole and atomically as each entry finishes (or fails)."""
    path = receipt_path(root, run)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(receipt, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _child(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", *args], cwd=str(root), capture_output=True, text=True)


def _said(proc: subprocess.CompletedProcess) -> str:
    return ((proc.stderr or "") + (proc.stdout or "")).strip()[-300:]


def mint_title_for(root: Path, entry: dict) -> Optional[str]:
    """The --title the typed minter takes for this entry's type (None when its template has no title token)."""
    from lib import template_leg
    if template_leg.declares_title(template_leg.load_mint_template(root, entry["type"])):
        return parties_draft.title_of(entry)
    return None


def load_minter(root: Path):
    """The typed minter (`tropo-mint-id.py`), loaded in this process from this tool's own directory, as
    tropo-roadmap.py's `_load_tool` loads it (ruling 12 of f015084d94a3). `root` is the Studio every call names."""
    import importlib.util
    alias = "_extract_parties_minter"
    spec = importlib.util.spec_from_file_location(alias, TOOLS / "tropo-mint-id.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


def mint_entry(root: Path, entry: dict, executive: str, started=None) -> tuple:
    """(uid, path relative to the Studio, born) of one record born through the typed minter, in this process (ruling
    12): its `prepare_birth` runs every birth check (registry, provenance, title, uid, stamp, containment) and returns
    the uid, the canonical path and the EXACT text before anything is written; `born` is the sha256 of that text,
    kept in memory and never read back from the disk; the text is persisted through the minter's own sealed-writer
    transaction (`persist_birth`). The arguments are the ones the minter's command line gives `mint_file`: the Studio,
    the author, the title when the template takes one, and the activation uid from TROPO_ACTIVATION_UID. A refusal
    by the minter or by its transaction leaves the canonical source and every derived surface unchanged: nothing was
    born, there is nothing to undo, and the entry fails with the refusal's text and no uid (`mint-refused`); a file
    already at the path is another writer's and is never touched."""
    minter = load_minter(root)
    try:
        prepared = minter.prepare_birth(entry["type"], author=executive, title=mint_title_for(root, entry),
                                        activation_uid=os.environ.get("TROPO_ACTIVATION_UID") or None,
                                        studio_root=Path(root).resolve(), fill=None)
    except Exception as exc:  # noqa: BLE001 -- every refusal of the minter's checks, said as one
        raise ApplyFailure("mint-refused", f"the typed minter refused the {entry['type']} of entry {entry['key']} "
                                           f"before anything was written: {exc}") from None
    rel = Path(prepared.path).relative_to(prepared.studio_root).as_posix()
    born = hashlib.sha256(prepared.text.encode("utf-8")).hexdigest()
    # Ruling 15: the receipt names this birth (its started intent) BEFORE the sealed transaction; if that write fails,
    # it raises here and nothing is born.
    if started is not None:
        started(prepared.uid, rel, born)
    try:
        persist_birth(minter, prepared)
    except RuntimeError as exc:
        raise ApplyFailure("mint-refused", f"the typed minter's transaction refused the {entry['type']} of entry "
                                           f"{entry['key']} (uid {prepared.uid} at {rel}, never born): "
                                           f"{str(exc)[:600]}") from None
    return (prepared.uid, rel, hashlib.sha256(prepared.text.encode("utf-8")).hexdigest(),
            stamped_by_the_minter(prepared.text))


def settle_started(root: Path, run: str, receipt: dict) -> None:
    """Ruling 15, on resume: the entry whose birth the receipt names as started and never finished (the run was
    stopped by something the rollback does not catch). It is settled by the rules that exist and written as the
    `failed` line a survived failure writes, so `clear_failed` takes it from there; no hash read from the disk is
    ever made ownership. No file at its path and no row of its uid: nothing was born. Otherwise `undo_by_removal`
    with the started `born`: a file holding the prepared bytes is the run's own, removed with its rows by uid; an
    absent file whose rows remain has the sealed writer's removal asked for (a refusal blocks the key, with the uid
    and the command); a file holding anything else is kept with its row and named. No fill hash is recorded, so a
    record stopped after its fill is one the run cannot prove, kept and named as interrupted."""
    started = receipt.get("started")
    uid, rel = started.get("uid"), started.get("path")
    if not (Path(root) / str(rel)).exists() and not load_minter(root)._derived_uid_present(root, uid):
        cleanup = None
    else:
        cleanup = undo_by_removal(root, uid, rel, started.get("born"), None)
        if cleanup.get("outcome") == "kept-changed-by-another-writer":
            cleanup["outcome"] = "kept-interrupted"
    receipt["entries"].append({"key": started.get("key"), "type": started.get("type"), "uid": uid if cleanup else None,
                               "outcome": "failed", "code": "interrupted",
                               "why": "the run stopped after this entry's birth began and before its line was written",
                               "cleanup": cleanup})
    receipt["started"] = None
    write_receipt(root, run, receipt)


def stamped_by_the_minter(text: str) -> dict:
    """What the minter stamped that the template and the receipt's identity and actor cannot say alone, read from the
    prepared text in memory (never from the disk): the date it stamped (`created`), the activation provenance it
    resolved, and the `member_of` it grounded from this Studio's projects at birth. The receipt keeps it beside the
    uid, so `verify` can rebuild the generated envelope the typed-mint contract says the record must carry."""
    end = text.find("\n---\n", 3)
    stamped = yaml.safe_load(text[4:end]) if text.startswith("---\n") and end > 0 else {}
    stamped = stamped if isinstance(stamped, dict) else {}
    out = {"on": str(stamped.get("created")), "activation_uid": stamped.get("created_by_activation_uid")}
    if "member_of" in stamped:
        out["member_of"] = stamped.get("member_of")
    # Ruling 16: the contract versions exactly as the minter stamped them, under the source's own field names; a
    # version the prepared text does not carry is said as not stamped, never given an invented value.
    for field in ("capsule_version", "schema_version"):
        if field in stamped:
            out[field] = stamped[field]
        else:
            out.setdefault("not_stamped", []).append(field)
    return out


def persist_birth(minter, prepared) -> None:
    """THE MINTER'S OWN PERSISTENCE, COPIED: the canonical non-capsule branch of `mint_file` in tropo-mint-id.py
    (the freshen_many transaction with the prepared text as the source's bytes, the path required absent, unrelated
    mounts reconciled, the exact index row verified by the minter's own `_verify_minted_index_row` inside the
    transaction, the bounded retry on transient contention, and its refusal text). It must follow the minter: a
    change there is a change here. This is the second copy of that tail (conversion's lib/route2.py takes the same in
    job 13), a candidate for one shared home once both land. Raises RuntimeError after the transaction has left the
    canonical source and every derived surface unchanged."""
    import contextlib
    import io
    import time
    root, uid, out_path = prepared.studio_root, prepared.uid, prepared.path
    type_name, instance_text = prepared.type_name, prepared.text
    freshener = minter._load_rebuild_index(root)
    diagnostic = ""
    transaction_verified = False

    def verify_birth() -> None:
        nonlocal transaction_verified
        minter._verify_minted_index_row(root, uid, out_path, type_name)
        transaction_verified = True

    for attempt in range(4):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = freshener.freshen_many(
                (uid,),
                root,
                source_replacements={out_path: instance_text.encode("utf-8")},
                require_absent_sources=(out_path,),
                reconcile_unrelated_mounts=True,
                post_write_verify=verify_birth,
            )
        diagnostic = (stderr.getvalue() or stdout.getvalue()).strip()
        transient_contention = (
            "changed outside the owned projections" in diagnostic
            or "source inventory incomplete" in diagnostic
        )
        if code == 0 or not transient_contention or attempt == 3:
            break
        time.sleep(0.05 * (attempt + 1))
    if code != 0:
        current_index = root / "vault/00-index.jsonl"
        missing_current = (
            "REFUSAL: required current + archive union surface "
            f"{current_index} is missing"
        )
        if missing_current in diagnostic and not os.path.lexists(current_index):
            diagnostic += (
                "\nThis Studio has no index yet. Run: "
                "python3 vault/tools/tropo-rebuild-index.py --apply --vault-path ."
                "\nThen re-run your mint."
            )
        raise RuntimeError(
            "mint transaction refused; canonical source and all derived "
            f"surfaces remain unchanged"
            + (f": {diagnostic}" if diagnostic else "")
        )
    if not transaction_verified:
        raise RuntimeError(
            "freshener returned success without transactional identity verification"
        )
    if stderr.getvalue().strip():
        # As the minter: reconciliation is reported only after the source and the exact row are verified.
        print(stderr.getvalue().strip(), file=sys.stderr)


def fill_record(root: Path, entry: dict, uid: str, rel: str, minted: dict, born: str) -> str:
    """THE FILL over the file the minter wrote, the same fill plan runs in memory (parties_draft.fill_frontmatter and
    fill_body): every @key replaced by the uid minted for it before the record is written, then one atomic write.
    A birth that no longer holds exactly the text the minter prepared (`born`, its sha256) was changed by another
    writer: the run does not write over it (ruling 12). Returns `post`, the sha256 of the bytes this run wrote, taken
    in memory."""
    path = Path(root) / rel
    raw_bytes = path.read_bytes()
    if hashlib.sha256(raw_bytes).hexdigest() != born:
        raise ApplyFailure("birth-changed", f"the fresh birth {uid} ({rel}) no longer holds the bytes it was born "
                                            f"with: another writer changed it before the fill, and the run does not "
                                            f"write over it")
    raw = raw_bytes.decode("utf-8")
    end = raw.find("\n---\n", 3)
    if not raw.startswith("---\n") or end < 0:
        raise ApplyFailure("fill-failed", f"the minted record {uid} has no frontmatter to fill")
    fm = parties_draft.fill_frontmatter(yaml.safe_load(raw[4:end]) or {}, entry, minted)
    left = re.findall(r'"(@[a-z0-9][a-z0-9_-]*)"', json.dumps(fm))
    if left:
        raise ApplyFailure("fill-failed", f"entry {entry['key']} still names {', '.join(left)}: an entry it refers to "
                                          f"was not minted before it")
    try:
        body = parties_draft.fill_body(raw[end + len("\n---\n"):], entry, minted, parties_draft.SourceLinks(root))
    except parties_draft.AmbiguousLink as exc:
        raise ApplyFailure("fill-failed", f"entry {entry['key']} links a record two files claim: {exc}") from None
    data = ("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, default_flow_style=False, width=10 ** 6)
            + "---\n" + body).encode("utf-8")
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)
    return hashlib.sha256(data).hexdigest()


def refresh_row(root: Path, uid: str) -> None:
    """The record's own rows through the sealed writer (`--only <uid>`), so it is searchable and the seal holds."""
    proc = _child(root, REBUILD_REL, "--only", uid, "--vault-path", ".")
    if proc.returncode != 0:
        raise ApplyFailure("refresh-refused", f"the sealed writer did not refresh {uid} (exit {proc.returncode}: "
                                              f"{_said(proc)})")


def check_record(root: Path, uid: str) -> None:
    """The record as written through the type's own checks and the template tier (tropo-check-one)."""
    proc = _child(root, CHECK_ONE_REL, uid, "--vault-path", ".")
    if proc.returncode != 0:
        raise ApplyFailure("check-failed", f"check-one finds {uid} invalid (exit {proc.returncode}: {_said(proc)})")


def undo_by_removal(root: Path, uid: str, rel: Optional[str], born: Optional[str], post: Optional[str]) -> dict:
    """Ruling 4 as replaced and ruling 12: an entry that failed after its birth is undone by removing what it made,
    never by putting bytes back (its own file, then its own rows by uid through the sealed writer's `--remove`), and
    only while the birth holds bytes the run can prove: the text the minter prepared (`born`) or the bytes this run
    wrote (`post`). A file that holds anything else was changed by another writer: the file and its row are kept,
    named in the answer and the receipt, and skipped by the cleanup. A removal the writer refuses is an incomplete
    rollback, kept with the uid and the command."""
    path = Path(root) / rel if rel else None
    on_disk = hashlib.sha256(path.read_bytes()).hexdigest() if path is not None and path.exists() else None
    own = on_disk is not None and on_disk in {born, post} - {None}
    command = f"python3 {REBUILD_REL} --remove {uid}"
    if on_disk is not None and not own:
        return {"uid": uid, "path": rel, "outcome": "kept-changed-by-another-writer", "file_removed": False,
                "rows_removed": False, "commands": []}
    file_removed = False
    if on_disk is not None:
        path.unlink()
        file_removed = True
    proc = _child(root, REBUILD_REL, "--remove", uid, "--vault-path", ".")
    if proc.returncode == 0:
        return {"uid": uid, "path": rel, "outcome": "removed", "file_removed": file_removed, "rows_removed": True,
                "commands": []}
    return {"uid": uid, "path": rel, "outcome": "rows-kept-writer-refused", "file_removed": file_removed,
            "rows_removed": False, "refused": _said(proc), "commands": [command]}


def run_of(data) -> Optional[str]:
    """The manifest's run id when it has the shape plan requires, else None: only a well-formed run id names a
    receipt, so nothing outside .tropo-studio/extraction-runs/ is ever read as one."""
    batch = data.get("batch") if isinstance(data, dict) else None
    run = batch.get("run") if isinstance(batch, dict) else None
    return run if isinstance(run, str) and parties_draft.RUN_ID.match(run) else None


def read_receipt(root: Path, run: str) -> Optional[dict]:
    """The run's receipt; None when it has none; {"unreadable": why} when the file is not a receipt this tool wrote
    (not JSON, no entries, or a snapshot that does not match its digest)."""
    path = receipt_path(root, run)
    if not path.exists():
        return None
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return {"unreadable": f"{type(exc).__name__}: {exc}"}
    if not isinstance(receipt, dict) or not isinstance(receipt.get("entries"), list) \
            or not isinstance(receipt.get("snapshot"), list) \
            or parties_draft.digest(receipt.get("snapshot")) != receipt.get("snapshot_sha256"):
        return {"unreadable": "it is not a receipt this tool wrote, or its snapshot does not match its digest"}
    return receipt


def receipt_answer(run: str, receipt: dict, sha: str) -> Optional[dict]:
    """What an existing receipt answers before anything is written. An unreadable receipt is refused. A different
    manifest under this run id is refused, naming both hashes. A complete run is reported with its entries unchanged,
    and nothing is written: the receipt is immutable once complete. None: a partial run of this same manifest, which
    resumes."""
    receipt_rel = (RUNS_REL / f"{run}.json").as_posix()
    if "unreadable" in receipt:
        return refused("receipt-unreadable", f"Run {run}'s receipt ({receipt_rel}) cannot be read: "
                       f"{receipt['unreadable']}. Nothing was written.",
                       "Give the batch a new run id; the receipt is kept as it is.", EXIT_REFUSED, "apply")
    if receipt.get("manifest_sha256") != sha:
        answer = refused("manifest-changed",
                         f"Run {run} was applied from a manifest whose sha256 is {receipt.get('manifest_sha256')}; "
                         f"this manifest's sha256 is {sha}. A run resumes only the manifest it began with, so nothing "
                         f"was written.",
                         f"Apply this manifest under a new run id, or apply run {run}'s own manifest "
                         f"({receipt.get('manifest')}) to resume it.", EXIT_REFUSED, "apply")
        answer.update(run=run, receipt=receipt_rel)
        return answer
    if receipt.get("complete") is True:
        finished = [entry for entry in receipt["entries"] if entry.get("outcome") == "finished"]
        return {"command": "apply", "status": "APPLIED", "refusal": None, "run": run, "receipt": receipt_rel,
                "already_complete": True, "entries": finished, "minted": [], "complete": True,
                "said": f"Run {run} is already complete: its {len(finished)} entries are finished and unchanged, "
                        f"and nothing was written.", "does_not": APPLY_DOES_NOT}
    return None


def apply(root: Path, manifest: str) -> dict:
    """The one answer of `apply <manifest>`. A run with no receipt: the plan whole first (a refused plan mints
    nothing), then one lock and, entry by entry in the plan's mint order, birth, fill, refresh, check and the receipt
    line; the first failure is undone by removal and stops the run, every earlier finished entry kept. A run with a
    receipt: a different manifest is refused naming both hashes, a complete run is reported unchanged, and a partial
    run of the same manifest resumes from its receipt (`resume`). The receipt is read again under the lock, which is
    held until the run's last receipt write."""
    root = Path(root)
    _data, sha, load_refusals = parties_draft.load(Path(manifest))
    run = None if load_refusals else run_of(_data)
    receipt = read_receipt(root, run) if run else None
    checked = None
    if receipt is None:
        checked = validated(root, manifest, "apply")
        if checked["answer"] is not None:
            return checked["answer"]
    else:
        early = receipt_answer(run, receipt, sha)
        if early is not None:
            return early
    try:
        lock = ExtractionLock(root, run).__enter__()
    except LockHeld as exc:
        return refused("lock-held", f"{exc}; one extraction runs at a time.", "Wait for it to finish, then apply again.",
                       EXIT_REFUSED, "apply")
    try:
        current = read_receipt(root, run)
        if current is None:
            checked = checked or validated(root, manifest, "apply")
            if checked["answer"] is not None:
                return checked["answer"]
            return _apply_fresh(root, run, checked)
        early = receipt_answer(run, current, sha)
        if early is not None:
            return early
        return resume(root, run, current)
    finally:
        lock.__exit__(None, None, None)


def _apply_fresh(root: Path, run: str, checked: dict) -> dict:
    drafted = checked["drafted"]
    batch = checked["data"].get("batch") or {}
    receipt = {"run": run, "executive": str(batch.get("executive")), "manifest": checked["named"]["name"],
               "manifest_path": checked.get("path"),
               "manifest_sha256": checked["sha"], "snapshot": drafted, "snapshot_sha256": parties_draft.digest(drafted),
               "mint_order": parties_draft.mint_order(drafted), "entries": [], "started": None, "complete": False}
    return _run_entries(root, run, receipt, {})


def resume(root: Path, run: str, receipt: dict) -> dict:
    """A partial run of the same manifest, under the lock, from its receipt's own plan: the snapshot the first apply
    validated (the plan is not made again over a Studio the run has since written to). Every finished entry is
    reported unchanged and nothing is written for it; the entry that failed last is cleared first (`clear_failed`);
    then the rest is minted in the plan's order."""
    minted = {entry["key"]: entry["uid"] for entry in receipt["entries"] if entry.get("outcome") == "finished"}
    unchanged = [key for key in receipt["mint_order"] if key in minted]
    if receipt.get("started"):
        settle_started(root, run, receipt)
    last = receipt["entries"][-1] if receipt["entries"] else None
    if last is not None and last.get("outcome") == "failed":
        blocked = clear_failed(root, run, receipt, last)
        if blocked is not None:
            return blocked
    answer = _run_entries(root, run, receipt, minted)
    answer.update(resumed=True, unchanged=unchanged)
    return answer


def clear_failed(root: Path, run: str, receipt: dict, last: dict) -> Optional[dict]:
    """The entry that failed last, before a resume mints it again; None when the resume may go on. Nothing born, or
    its birth removed: nothing to clear. A removal the sealed writer refused is retried: once it succeeds the entry
    is cleared (a line in the receipt); while it is refused the resume stops, writing and minting nothing, and prints
    the command. A record kept because another writer changed it is never touched: the resume stops, writing and
    minting nothing, until the principal has cleared it (its file and its rows are gone), and only then mints the
    entry anew."""
    cleanup = last.get("cleanup") or {}
    outcome, uid, rel = cleanup.get("outcome"), last.get("uid"), cleanup.get("path")
    if not uid or outcome in (None, "removed"):
        return None
    receipt_rel = (RUNS_REL / f"{run}.json").as_posix()
    command = f"python3 {REBUILD_REL} --remove {uid}"
    if outcome == "rows-kept-writer-refused":
        retried = _child(root, REBUILD_REL, "--remove", uid, "--vault-path", ".")
        if retried.returncode != 0:
            answer = refused("rollback-incomplete",
                             f"Run {run} stopped at entry {last['key']}, whose record {uid} is not rolled back: the "
                             f"sealed writer still refuses to remove its rows ({_said(retried)}). The resume writes and "
                             f"mints nothing until that removal is done.",
                             f"Once the unrelated files are committed or set aside, apply the same manifest again (the "
                             f"resume retries `{command}` first), or run `{command}` yourself.", EXIT_REFUSED, "apply")
            answer.update(run=run, receipt=receipt_rel, cleanup=cleanup)
            return answer
        cleared = {"outcome": "removed", "retried": True}
    else:
        path, minter = Path(root) / str(rel), load_minter(root)
        if path.exists() or minter._derived_uid_present(root, uid):
            how = ("was born in this run, which was stopped before the entry finished, and it now holds bytes the run "
                   "cannot prove its own (its fill, or another writer's change)" if last.get("code") == "interrupted"
                   else "was created by the run and then changed by another writer")
            answer = refused("kept-record-not-cleared",
                             f"Run {run} stopped at entry {last['key']}: its record {uid} at {rel} {how}, so it was "
                             f"kept; the resume neither touches it nor mints that entry again until the principal has "
                             f"cleared it. Nothing was written.",
                             f"Review {rel}. If it should go, remove it (`rm {rel}`, then `{command}`) and apply the "
                             f"same manifest again to resume; if it should stay, the rest of this batch needs a new run "
                             f"id.", EXIT_REFUSED, "apply")
            answer.update(run=run, receipt=receipt_rel, cleanup=cleanup)
            return answer
        cleared = {"outcome": outcome, "cleared_by_the_principal": True}
    receipt["entries"].append({"key": last["key"], "type": last.get("type"), "uid": uid, "outcome": "cleared",
                               "cleanup": cleared})
    write_receipt(root, run, receipt)
    return None


def _run_entries(root: Path, run: str, receipt: dict, minted: dict) -> dict:
    """Under the lock, every key of the plan's mint order not finished yet: birth, fill, refresh, check and the
    receipt line; the first failure is undone by removal and stops the run. The receipt is written after each entry
    and once more, complete, at the end."""
    by_key = {entry["key"]: entry for entry in receipt["snapshot"]}
    executive = receipt["executive"]
    pending = [key for key in receipt["mint_order"] if key not in minted]
    for key in pending:
        entry, uid, rel, born, post, minted_as = by_key[key], None, None, None, None, {}
        # Ruling 15: the receipt names each birth BEFORE its sealed transaction (`started`: key, type, prepared uid and
        # path, born), so a stop the rollback does not catch leaves a birth the resume can settle (`settle_started`).
        def started(prepared_uid, prepared_rel, prepared_born, key=key, entry=entry):
            receipt["started"] = {"key": key, "type": entry["type"], "uid": prepared_uid, "path": prepared_rel,
                                  "born": prepared_born, "outcome": "started"}
            write_receipt(root, run, receipt)

        try:
            uid, rel, born, minted_as = mint_entry(root, entry, executive, started)
            minted[key] = uid
            post = fill_record(root, entry, uid, rel, minted, born)
            refresh_row(root, uid)
            check_record(root, uid)
        except Exception as exc:  # noqa: BLE001 -- any failure of the entry is undone and said, never escapes
            cleanup = undo_by_removal(root, uid, rel, born, post) if uid else None
            why = exc.cause if isinstance(exc, ApplyFailure) else f"{type(exc).__name__}: {exc}"
            receipt["entries"].append({"key": key, "type": entry["type"], "uid": uid, "outcome": "failed",
                                       "code": exc.code if isinstance(exc, ApplyFailure) else "error",
                                       "why": why[:400], "cleanup": cleanup})
            receipt["started"] = None
            write_receipt(root, run, receipt)
            return _failed(root, run, key, uid, why, cleanup, receipt)
        receipt["entries"].append({"key": key, "type": entry["type"], "uid": uid, "outcome": "finished", **minted_as})
        receipt["started"] = None
        write_receipt(root, run, receipt)
    receipt["complete"] = True
    write_receipt(root, run, receipt)
    return {"command": "apply", "status": "APPLIED", "refusal": None, "run": run,
            "receipt": (RUNS_REL / f"{run}.json").as_posix(),
            "entries": [entry for entry in receipt["entries"] if entry.get("outcome") == "finished"],
            "minted": [minted[key] for key in pending], "complete": True, "does_not": APPLY_DOES_NOT}


def _failed(root: Path, run: str, key: str, uid: Optional[str], why: str, cleanup: Optional[dict], receipt: dict) -> dict:
    finished = [entry["key"] for entry in receipt["entries"] if entry["outcome"] == "finished"]
    kept = (f" The {len(finished)} entries finished before it are kept: {', '.join(finished)}." if finished else "")
    receipt_rel = (RUNS_REL / (run + ".json")).as_posix()
    outcome = (cleanup or {}).get("outcome")
    rel = (cleanup or {}).get("path")
    if outcome == "kept-changed-by-another-writer":
        answer = refused("birth-changed-by-another-writer",
                         f"Entry {key} failed ({why}). Its record {uid} at {rel} was created by this failed run and then "
                         f"changed by another writer, so its file and its row are kept and never removed; this run is "
                         f"not rolled back for it.{kept}",
                         f"Review {rel}: it holds another writer's change on top of this run's birth. The receipt "
                         f"({receipt_rel}) names it; a resume of this run waits until it is cleared.", EXIT_REFUSED,
                         "apply")
        rolled_back = False
    elif cleanup is not None and not cleanup.get("rows_removed"):
        command = cleanup["commands"][0]
        answer = refused("rollback-incomplete",
                         f"Entry {key} failed after its birth ({why}), and its record {uid} is not rolled back: its "
                         f"file was {'removed' if cleanup.get('file_removed') else 'not found'}, but the sealed writer "
                         f"refused to remove its rows ({cleanup.get('refused')}), so they stay in the index until "
                         f"`{command}` runs.{kept}",
                         f"Once the unrelated files are committed or set aside, run `{command}`, or apply the same "
                         f"manifest again (the resume retries it first); the receipt ({receipt_rel}) keeps the uid and "
                         f"the command.",
                         EXIT_REFUSED, "apply")
        rolled_back = False
    else:
        undone = f" Its record {uid} was removed, file and rows, through the sealed writer." if uid else ""
        answer = refused("apply-failed", f"Entry {key} failed ({why}).{undone}{kept}",
                         f"If the cause lies outside the manifest, apply the same manifest again: the run resumes at "
                         f"entry {key}. A corrected manifest is a new manifest and takes a new run id.",
                         EXIT_REFUSED, "apply")
        rolled_back = True
    answer.update(run=run, receipt=(RUNS_REL / f"{run}.json").as_posix(), entries=receipt["entries"],
                  minted=[entry["uid"] for entry in receipt["entries"] if entry.get("uid")], cleanup=cleanup,
                  rolled_back=rolled_back, does_not=APPLY_DOES_NOT)
    return answer


# ---- verify (AC15, leg 2 checkpoint 3): the records against the receipt's own snapshot, read only ---------------
VERIFY_DOES_NOT = ("verify read the run's receipt, the snapshot stored in it and the records, and wrote nothing; it "
                   "never reads the manifest file, and it does not confirm, merge, repair or guess.")
_ABSENT = object()


def _receipt_defect(run: str, field: str, code: str, cause: str, way_forward: str) -> dict:
    receipt_rel = (RUNS_REL / f"{run}.json").as_posix()
    answer = refused(code, cause, way_forward, EXIT_REFUSED, "verify")
    answer.update(run=run, receipt=receipt_rel, covered=0, does_not=VERIFY_DOES_NOT,
                  defects=[{"entry": "receipt", "record": receipt_rel, "field": field, "code": code, "said": cause}])
    return answer


def verify(root: Path, run: str) -> dict:
    """The one answer of `verify <run>` (AC15). It reads the run's receipt and the snapshot stored in it (never the
    manifest file, which may be gone or edited) and refuses, naming the field, a receipt it cannot read, a snapshot
    that does not match its recorded digest, a receipt not marked complete, and a coverage of zero (a snapshot with
    no entries, or a receipt that finished none of them: `verified 0 entries` is never a pass). Then every entry of
    the snapshot is checked against the record at the receipt's uid (`verify_entry`); every defect names its entry,
    record and field. It writes nothing, and its answer holds nothing that changes between two runs."""
    root = Path(root)
    if not isinstance(run, str) or not parties_draft.RUN_ID.match(run):
        return refused("bad-run-id", f"{run!r} is not a run id ([a-z0-9][a-z0-9_-]{{0,63}}).",
                       "Name the run as its receipt does.", EXIT_USAGE, "verify")
    receipt_rel = (RUNS_REL / f"{run}.json").as_posix()
    path = receipt_path(root, run)
    if not path.exists():
        return _receipt_defect(run, "receipt", "no-receipt", f"Run {run} has no receipt ({receipt_rel}).",
                               "Name a run that was applied in this Studio.")
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        receipt = None
    if not isinstance(receipt, dict) or not isinstance(receipt.get("entries"), list):
        return _receipt_defect(run, "receipt", "receipt-unreadable",
                               f"Run {run}'s receipt ({receipt_rel}) is not a receipt this tool wrote.",
                               "Verify a run whose receipt apply wrote.")
    snapshot = receipt.get("snapshot")
    if parties_draft.digest(snapshot) != receipt.get("snapshot_sha256"):
        return _receipt_defect(run, "snapshot_sha256", "snapshot-digest-mismatch",
                               f"The snapshot stored in run {run}'s receipt does not match its recorded digest "
                               f"({receipt.get('snapshot_sha256')}): it was changed after the run, so no record can be "
                               f"verified against it.", "Nothing is verified against a changed snapshot; the receipt "
                               "is evidence of what was approved, and its owner must restore it.")
    if receipt.get("complete") is not True:
        return _receipt_defect(run, "complete", "receipt-not-complete",
                               f"Run {run}'s receipt is not marked complete: the run stopped before its last entry.",
                               "Resume the run (apply its own manifest again), then verify it.")
    snapshot = snapshot if isinstance(snapshot, list) else []
    lines = {line.get("key"): line for line in receipt["entries"]
             if isinstance(line, dict) and line.get("outcome") == "finished"}
    covered = [entry for entry in snapshot if isinstance(entry, dict) and entry.get("key") in lines]
    if not snapshot or not covered:
        field = "snapshot" if not snapshot else "entries"
        said = "its snapshot holds no entry" if not snapshot else "its receipt finished none of its snapshot's entries"
        return _receipt_defect(run, field, "zero-coverage",
                               f"Run {run} covers nothing ({said}): verified 0 entries is never a pass.",
                               "A run is verified by the entries it finished; this one has none to show.")
    defects = []
    for entry in snapshot:
        defects += verify_entry(root, receipt, entry, lines)
    keys = {entry.get("key") for entry in snapshot if isinstance(entry, dict)}
    for key in sorted((k for k in lines if k not in keys), key=str):
        defects.append({"entry": key, "record": lines[key].get("uid"), "field": "receipt", "code": "not-in-snapshot",
                        "said": f"the receipt finished entry {key}, which the snapshot does not hold"})
    if defects:
        answer = refused("records-differ", f"{len(defects)} defect(s) in run {run}, each naming its entry, record "
                                           f"and field.",
                         "Each record must hold what the run's snapshot and the typed-mint envelope say; review "
                         "each named field.", EXIT_REFUSED, "verify")
        answer.update(run=run, receipt=receipt_rel, covered=len(covered), defects=defects, does_not=VERIFY_DOES_NOT)
        return answer
    return {"command": "verify", "status": "VERIFIED", "refusal": None, "run": run, "receipt": receipt_rel,
            "covered": len(covered), "defects": [],
            "entries": [{"key": entry["key"], "type": entry.get("type"), "uid": lines[entry["key"]].get("uid")}
                        for entry in covered], "does_not": VERIFY_DOES_NOT}


def _strings(value, where: str = ""):
    """(path, text) of every string in a frontmatter value, the path written as verify names a field."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{where}.{key}" if where else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")
    elif isinstance(value, str):
        yield where, value


def _shown(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)[:120]


def stamped_record(root: Path, receipt: dict, line: dict, entry: dict) -> tuple:
    """(frontmatter, body) of the GENERATED ENVELOPE alone: the type's template stamped by the minter's own
    `template_leg.stamp` with the receipt's uid and actor and the date and provenance the minter stamped (the
    receipt's `on` and `activation_uid`), and its `member_of` as the minter grounded it at birth (the receipt's).
    No fill: the authored fields are verify's own reading of the snapshot (`_authored`), never the fill apply uses."""
    from lib import template_leg
    leg = template_leg.load_mint_template(root, entry["type"])
    title = parties_draft.title_of(entry) if template_leg.declares_title(leg) else None
    text = template_leg.stamp(leg, uid=str(line.get("uid")), date=str(line.get("on")),
                              author=str(receipt.get("executive")), activation_uid=line.get("activation_uid"),
                              title=title)
    end = text.find("\n---\n", 3)
    fm = yaml.safe_load(text[4:end]) or {}
    if "member_of" in line and "member_of" in fm:
        fm["member_of"] = line["member_of"]
    return fm, text[end + len("\n---\n"):]


def _resolved(value, uids: dict):
    """`value` with every string that is exactly an @<key> of this run replaced by the uid the receipt maps it to:
    verify's own substitution, written apart from the fill's."""
    if isinstance(value, dict):
        return {k: _resolved(v, uids) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolved(v, uids) for v in value]
    if isinstance(value, str):
        symbol = parties_draft.SYMBOL.match(value)
        if symbol and symbol.group("key") in uids:
            return uids[symbol.group("key")]
    return value


def _authored(entry: dict, uids: dict) -> dict:
    """The snapshot's authored fields as the record must hold them, read by verify alone: every drafted field but
    the manifest's own, each @key resolved through the receipt's map."""
    kind = entry.get("type")
    return {field: _resolved(value, uids) for field, value in (entry.get("fields") or {}).items()
            if field not in parties_draft.MANIFEST_ONLY.get(kind, frozenset())}


def _cited(kind: str, fields: dict) -> list:
    """Every governed uid the drafted (resolved) fields cite, by verify's own reading: each `source` that is a uid,
    an interaction's source record, and an interaction's linked participants."""
    out = []

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "source" and isinstance(item, str) and governed_path.is_governed_uid_shape(item):
                    out.append(item)
                elif key == "source" and isinstance(item, dict) and isinstance(item.get("uid"), str):
                    out.append(item["uid"])
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(fields)
    if kind == "interaction":
        for part in fields.get("participants") or []:
            party = part.get("party") if isinstance(part, dict) else None
            if isinstance(party, str) and governed_path.is_governed_uid_shape(party):
                out.append(party)
    return list(dict.fromkeys(out))


def _sections(body: str) -> tuple:
    """(the text before the first `## ` heading, [(heading, its text)]) of a markdown body."""
    parts = re.split(r"^## (.*)\n?", body, flags=re.MULTILINE)
    return parts[0], [(parts[index].strip(), parts[index + 1]) for index in range(1, len(parts) - 1, 2)]


#: A markdown link: [label](target).
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
#: The body sections in which a drafted record links the records it cites.
_LINKING_SECTIONS = ("Sources", "Intent")


def _dead_links(root: Path, heading: str, text: str) -> list:
    """Verify's own read-back of every link to a governed record in one section (task f015f33ce70d), apart from the
    helper that wrote it. Either name is right, `<uid>.md` or `<slug>-<uid>.md` (the readable-filenames switch named
    the record when it was minted). Refused, naming it: a link whose file name carries another uid (or none), and a
    link to a file that does not exist while the record IS filed in vault/files under another name (a link that
    could have opened). A record with no file in vault/files at all (kept in another governed home, or gone) is linked
    `<uid>.md` as it always was, and that link is not refused: it never opened, before this check or after.
    [(code, said)]."""
    out = []
    files = Path(root) / "vault" / "files"
    for label, target in _LINK.findall(text):
        if not governed_path.is_governed_uid_shape(label):
            continue
        anchored = governed_path.parse_anchored_uid(target) if "/" not in target else None
        if anchored is None or anchored[1] != label:
            out.append(("dead-link", f"the {heading} section links {label} to {target}, a file name that does not "
                                     f"carry that uid"))
        elif not (files / target).is_file():
            filed = [path.name for path in sorted(files.glob(f"*{label}.md"))
                     if path.name == f"{label}.md" or path.name.endswith(f"-{label}.md")]
            if filed:
                out.append(("dead-link", f"the {heading} section links {label} to {target}, which does not exist; "
                                         f"the record is filed as {', '.join(filed)}"))
    return out


def _body_defects(kind: str, fields: dict, body: str, template_body: str, snapshot_fields: Optional[dict] = None,
                  *, root: Path, links) -> list:
    """The body by verify's own reading: the template's opening and its sections, in order, all kept; a section the
    draft does not fill holds exactly the template's text; a section it fills holds what the snapshot drafted (a
    party's description, else its name, under Who; an interaction's summary under What happened; each cited record
    under Sources; a task's source, linked to the file it is named today (`links`), under Intent); and every link to
    a record opens a file that carries it (`_dead_links`). `links` None: the source's link is not expected (verify has
    already said two files claim it). [(code, said)]."""
    opening, got = _sections(body)
    template_opening, want = _sections(template_body)
    if [heading for heading, _text in got] != [heading for heading, _text in want] or \
            opening.rstrip() != template_opening.rstrip():
        return [("altered-field", "the body does not keep the template's opening and its own sections, in order")]
    drafted = {"Sources": _cited(kind, fields)}
    if kind == "task":
        # A task's three sections (AC5), read by verify alone from the SNAPSHOT: its source and its commitment's own
        # words are manifest-only (never frontmatter fields), so they are not in `fields`. The template has no
        # Sources section; the Intent names the source, the What to Do holds the words, the Verification names the
        # method the principal reviews it by.
        source = (snapshot_fields or {}).get("source")
        try:
            expected = [f"[{source}]({links(source)})"] if isinstance(source, str) and links else []
        except parties_draft.AmbiguousLink as exc:
            return [("source-ambiguous", f"the Intent links record {exc.uid}, and {exc}")]
        drafted = {"Intent": expected,
                   "What to Do": [str((snapshot_fields or {}).get("text") or "")],
                   "Verification": ["**Verification method:** manual"]}
    elif kind == "interaction":
        drafted["What happened"] = [str(fields.get("summary"))] if fields.get("summary") else []
    else:
        drafted["Who"] = [str(fields.get("description") or fields.get("name"))]
    out = []
    for (heading, text), (_heading, template_text) in zip(got, want):
        if heading not in drafted:
            if text.rstrip() != template_text.rstrip():
                out.append(("altered-field", f"the {heading} section is not the template's own text"))
            continue
        for wanted in drafted[heading]:
            if wanted not in text:
                out.append(("missing-field", f"a field the snapshot drafted is missing from the record: the "
                                             f"{heading} section does not hold {_shown(wanted)}"))
        if heading in _LINKING_SECTIONS:
            out += _dead_links(root, heading, text)
    return out


def verify_entry(root: Path, receipt: dict, entry, lines: dict) -> list:
    """Every defect of one snapshot entry's record: missing; its type; the AC1 ceilings (status, levels, the record's
    and every item's, no confirmation field, a private scope, no principal_uid on a person); created_by as the
    receipt's actor; no @key left; and, field by field, equality with the snapshot's authored fields after
    substitution, read by verify alone (`_authored`, never the fill), plus the generated envelope (`stamped_record`),
    never ignoring a generated field; the quoted pronouns as a fact citing their source; and the body, both by its own
    reading (`_body_defects`) and byte for byte against the fill's."""
    key = entry.get("key") if isinstance(entry, dict) else None
    line = lines.get(key) or {}
    uid = line.get("uid")
    kind = entry.get("type") if isinstance(entry, dict) else None
    out: list = []

    def defect(field: str, code: str, said: str, what: Optional[str] = None) -> None:
        out.append({"entry": key, "record": uid, "field": field, "code": code, "said": said, "what": what})

    if not isinstance(entry, dict) or not uid:
        defect("receipt", "no-finished-record", f"the receipt holds no finished record for entry {key}")
        return out
    try:
        path = governed_path.resolve_governed_path(uid, root)
    except Exception:  # noqa: BLE001 -- an unresolvable record is a missing one, said as one
        path = None
    if path is None or not Path(path).is_file():
        defect("file", "record-missing", f"no record {uid} is on disk for entry {key}")
        return out
    raw = Path(path).read_text(encoding="utf-8")
    end = raw.find("\n---\n", 3)
    fm = yaml.safe_load(raw[4:end]) if raw.startswith("---\n") and end > 0 else None
    if not isinstance(fm, dict):
        defect("frontmatter", "record-unreadable", f"record {uid} has no frontmatter verify can read")
        return out
    body = raw[end + len("\n---\n"):]
    if fm.get("type") != kind:
        defect("type", "altered-field", f"the record is a {fm.get('type')!r}; the snapshot drafted a {kind!r}")
    ceiling = parties_draft.CEILING_STATUS.get(kind)
    if fm.get("status") != ceiling:
        defect("status", "above-ceiling", f"status {fm.get('status')!r}; a drafted {kind} is born {ceiling!r}")
    if kind == "interaction" and fm.get("level") != parties_draft.CEILING_LEVEL:
        defect("level", "above-ceiling", f"level {fm.get('level')!r}; a draft claims no level above "
                                         f"{parties_draft.CEILING_LEVEL!r}")
    for field in parties_draft.LEVELLED_ITEMS.get(kind, ()):
        items = fm.get(field)
        for index, item in enumerate(items if isinstance(items, list) else []):
            if not isinstance(item, dict):
                continue
            if item.get("level") != parties_draft.CEILING_LEVEL:
                defect(f"{field}[{index}].level", "above-ceiling",
                       f"level {item.get('level')!r}; a draft claims no level above {parties_draft.CEILING_LEVEL!r}")
            for confirmed in parties_draft.CONFIRMED_FIELDS:
                if confirmed in item:
                    defect(f"{field}[{index}].{confirmed}", "above-ceiling", "a draft never records a confirmation")
    for confirmed in parties_draft.CONFIRMED_FIELDS:
        if confirmed in fm:
            defect(confirmed, "above-ceiling", "a draft never records a confirmation")
    scope = fm.get("extraction_scope")
    if scope not in parties_draft.PRIVATE_EXTRACTION_SCOPES or scope != entry.get("extraction_scope"):
        defect("extraction_scope", "above-ceiling", f"scope {scope!r}; the run drafted {entry.get('extraction_scope')!r}, "
                                                    f"and a draft is private")
    if kind == "person" and "principal_uid" in fm:
        defect("principal_uid", "principal-link", "a drafted record carries principal_uid, which makes a person an "
                                                  "authority for the principal's acts; no draft grants it (ruling 11)")
    if fm.get("created_by") != receipt.get("executive"):
        defect("created_by", "altered-field", f"created_by {fm.get('created_by')!r}; the receipt's actor is "
                                              f"{receipt.get('executive')!r}")
    # Ruling 16: the record's contract versions held to the ones the minter stamped at birth (the receipt's); the
    # comparison with today's template below stays as well.
    for field in ("capsule_version", "schema_version"):
        if field in line and fm.get(field) != line[field]:
            defect(field, "altered-field", f"the record's {field} is {_shown(fm.get(field))}; the minter stamped "
                                           f"{_shown(line[field])} at birth (the receipt)", "generated")
    uids = {k: v.get("uid") for k, v in lines.items()}
    for where, text in _strings(fm):
        symbol = parties_draft.SYMBOL.match(text)
        if symbol:
            defect(where, "unresolved-key", f"{where} still names {text}; the receipt's map resolves it to "
                                            f"{uids.get(symbol.group('key'))}")
    try:
        stamped, stamped_body = stamped_record(root, receipt, line, entry)
    except Exception as exc:  # noqa: BLE001 -- an envelope that cannot be rebuilt is a defect, never a pass
        defect("envelope", "envelope-unknown", f"the typed-mint envelope of a {kind} cannot be rebuilt "
                                               f"({type(exc).__name__}: {str(exc)[:120]})")
    else:
        # T115's v1: the authored fields are verify's own reading of the snapshot (`_authored`, its own @key
        # substitution), never the fill apply uses; the stamp gives the generated envelope and nothing else.
        authored = _authored(entry, uids)
        fm = dict(fm)
        pronouns = (entry.get("fields") or {}).get("pronouns") if kind == "person" else None
        if isinstance(pronouns, dict):
            facts = list(fm.get("facts") or [])
            # Job 16: the LAST fact matching text, source and level, because the fill appends the pronouns fact after
            # the drafted facts; a drafted fact with the same three values sits earlier and stays.
            matches = [index for index, item in enumerate(facts)
                       if isinstance(item, dict) and item.get("text") == str(pronouns.get("quote"))
                           and item.get("source") == pronouns.get("source")
                       and item.get("level") == parties_draft.CEILING_LEVEL]
            quoted = matches[-1] if matches else None
            if quoted is None:
                defect("facts", "missing-field", "a field the snapshot drafted is missing from the record: the "
                                                 "pronouns it quotes are not a fact citing their source", "authored")
            else:
                del facts[quoted]
                if facts or "facts" in stamped or "facts" in authored:
                    fm["facts"] = facts
                else:
                    fm.pop("facts", None)
        expected = dict(stamped)
        expected.update(authored)
        expected["extraction_scope"] = entry.get("extraction_scope")
        for field in sorted(set(fm) | set(expected), key=str):
            if fm.get(field, _ABSENT) == expected.get(field, _ABSENT):
                continue
            code = "extra-field" if field not in expected else "missing-field" if field not in fm else "altered-field"
            what = "authored" if field in authored else "generated" if field in expected else "extra"
            said = (f"a field the snapshot drafted is missing from the record: `{field}`"
                    if what == "authored" and code == "missing-field" else
                    f"{what} field `{field}`: the record holds {_shown(fm.get(field))}; the snapshot and the typed-mint "
                    f"envelope say {_shown(expected.get(field))}")
            defect(str(field), code, said, what)
        # Task f015f33ce70d: each linked record named as its file is named today, through the draft's own helper; two
        # files claiming one is said by name, and nothing is compared against a guess.
        links = parties_draft.SourceLinks(root)
        try:
            expected_body = parties_draft.fill_body(stamped_body, entry, uids, links)
        except parties_draft.AmbiguousLink as exc:
            expected_body, links = None, None
            defect("body", "source-ambiguous", f"the body links record {exc.uid}, and {exc}")
        for code, said in _body_defects(kind, authored, body, stamped_body, entry.get("fields") or {},
                                        root=root, links=links):
            defect("body", code, said, "authored" if code == "missing-field" else None)
        if expected_body is not None and body != expected_body:
            defect("body", "altered-field", "the body is not the one the fill writes from the snapshot")
    return out


# ---- the command line --------------------------------------------------------------------------------------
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
    parser = _Parser(prog="tropo-extract-parties.py", description=HELP,
                     formatter_class=argparse.RawDescriptionHelpFormatter)
    _options(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    for name, text in COMMAND_HELP.items():
        command = sub.add_parser(name, help=text, description=text)
        _options(command, suppress=True)
        if name == "read":
            command.add_argument("source_uid", help="the uid of a governed text source")
        if name in ("plan", "apply"):
            command.add_argument("manifest", help="the drafted manifest (YAML)")
        if name == "verify":
            command.add_argument("run", help="the run id whose receipt verify reads")
    return parser


def answer_for(args) -> dict:
    if args.command is None:
        raise UsageError("name a command: " + ", ".join(COMMAND_HELP))
    root = Path(args.studio) if args.studio else STUDIO_ROOT
    if args.command == "read":
        return read(root, args.source_uid)
    if args.command == "plan":
        return plan(root, args.manifest)
    if args.command == "apply":
        return apply(root, args.manifest)
    if args.command == "verify":
        return verify(root, args.run)
    raise UsageError(f"unknown command {args.command!r}")


# ---- the ONE renderer: the object in, text out; it reads nothing else ----------------------------------------
def render(answer: dict) -> str:
    refusal = answer.get("refusal")
    if refusal:
        lines = [f"Refused ({refusal.get('code')}): {refusal.get('cause')} {refusal.get('way_forward')}"]
        for item in answer.get("refusals") or []:
            lines.append(f"  {item.get('entry')} {item.get('key') or ''}: {item.get('code')}: {item.get('cause')}")
        for item in answer.get("defects") or []:
            lines.append(f"  entry {item.get('entry')}, record {item.get('record')}, field {item.get('field')}: "
                         f"{item.get('code')}: {item.get('said')}")
        return "\n".join(lines)
    if answer.get("command") == "plan":
        return _render_plan(answer)
    if answer.get("command") == "verify":
        lines = [f"Verified run {answer.get('run')}: {answer.get('covered')} entries, each record as the run's snapshot "
                 f"and the typed-mint envelope say."]
        lines += [f"  {entry.get('key')}: {entry.get('type')} {entry.get('uid')}" for entry in answer.get("entries") or []]
        lines.append(str(answer.get("does_not") or ""))
        return "\n".join(lines)
    if answer.get("command") == "apply":
        if answer.get("already_complete"):
            lines = [f"{answer.get('said')} The receipt is {answer.get('receipt')}."]
        else:
            lines = [f"Applied run {answer.get('run')}: {len(answer.get('minted') or [])} record(s) born, filled, "
                     f"refreshed and checked; the receipt is {answer.get('receipt')}."]
        if answer.get("resumed"):
            lines.append(f"  resumed: finished before and unchanged: {', '.join(answer.get('unchanged') or []) or 'none'}")
        lines += [f"  {entry.get('key')}: {entry.get('type')} {entry.get('uid')}" for entry in answer.get("entries") or []]
        lines.append(str(answer.get("does_not") or ""))
        return "\n".join(lines)
    src = answer.get("source") or {}
    lines = [f"Read {src.get('uid')} ({src.get('type')}, {src.get('source_kind')}, {src.get('citation_path')}): "
             f"{len(answer.get('identifiers') or [])} identifier(s), {len(answer.get('timeline') or [])} timeline "
             f"line(s), {len(answer.get('lines') or [])} header, attendee, author or speaker line(s).",
             str(answer.get("offsets") or "")]
    for item in answer.get("identifiers") or []:
        lines.append(f"  line {item.get('line')} [{item.get('kind')}] {item.get('value')} "
                     f"({item.get('start')}-{item.get('end')}, quote depth {item.get('quote_depth')})")
    for item in answer.get("timeline") or []:
        when = item.get("date") or "undated"
        if item.get("time"):
            when += f" {item.get('time')}"
        lines.append(f"  line {item.get('line')} timeline, {when}: {item.get('text')}")
    for item in answer.get("lines") or []:
        names = " | ".join(str(n.get("name", "")) for n in item.get("names") or [])
        label = f"[{item.get('time')}] speaker" if item.get("kind") == "speaker" else \
            f"{item.get('kind')} {item.get('field')}:"
        lines.append(f"  line {item.get('line')} (quote depth {item.get('quote_depth')}) {label} {item.get('value')}"
                     + (f"  names: {names}" if names else ""))
    lines.append(str(answer.get("does_not") or ""))
    return "\n".join(lines)


def _render_plan(answer: dict) -> str:
    batch = answer.get("batch") or {}
    lines = [f"Plan of {(answer.get('manifest') or {}).get('name')} (run {batch.get('run')}, executive "
             f"{batch.get('executive')}, scope {batch.get('scope')}): nothing was minted or written."]
    for entry in answer.get("entries") or []:
        lines.append(f"  {entry.get('key')}: apply will create {entry.get('creates')}")
    for row in answer.get("participants") or []:
        said = f"  {row.get('entry')} {row.get('at')} {row.get('name')!r}: {row.get('resolution')}"
        if row.get("party"):
            said += f" -> {row.get('party')}"
        for candidate in row.get("candidates") or []:
            if row.get("resolution") != "MATCH":
                said += f"; possibly {candidate.get('name')} ({candidate.get('uid')}, {candidate.get('basis')}), never linked"
        proposed = row.get("proposed")
        if proposed:
            said += (f"; the drafter proposed {proposed.get('name')!r} ({proposed.get('resolution')}"
                     + (f" {proposed.get('party')}" if proposed.get("party") else "")
                     + ("), linked: the written name agrees" if proposed.get("linked")
                        else "), a proposal and never a link: the written name does not resolve to it"))
        for hint in row.get("same_batch") or []:
            said += (f"; hint: entry {hint.get('key')} of this batch carries this name, never linked (inside a batch "
                     f"only @{hint.get('key')} links)")
        lines.append(said)
    lines.append(f"{len(answer.get('unresolved') or [])} participant(s) left unresolved, listed above for review.")
    tasks = answer.get("tasks")
    if tasks:
        lines.append(f"{tasks.get('asked_of_the_principal')} of {tasks.get('count')} task(s) will be asked of the principal "
                     f"({tasks.get('principal')}); the others name their own recipient; no task has an owner unless "
                     f"its entry names one.")
    lines.append("Mint order: " + ", ".join(answer.get("mint_order") or []))
    lines.append(str(answer.get("does_not") or ""))
    return "\n".join(lines)


def _usage(message: str) -> dict:
    return refused("usage", message, "Run python3 vault/tools/tropo-extract-parties.py --help.", EXIT_USAGE)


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
