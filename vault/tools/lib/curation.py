"""The curation set (ERM B4, dev-spec f0151e47e6f6, AC6 to AC9): plain answer objects.

    find_duplicates(root)        AC6  pairs of person or company records that share evidence; writes nothing
    build_card(root, uid)        AC9  the interview card of one person or company; writes nothing
    unresolved_queue(root, profiles)   B3's unresolved queue (f01506d061f0 AC13), read through it; writes nothing
    principal_act_refusal(root, actor)         the principal-act gate: B2's confirmation rule, reused
    merge_apply(root, dup, survivor, by=, preview=)  AC7  THE merge-apply function: the one writer of merged_into
    merge_plan(root, dup, survivor)            AC7  merge_apply with preview=True: the same change set, no write
    record_statement(root, by, text, refs=, author=)  AC8  the principal's words, verbatim, as a note with surfaced_by
    confirm(root, by, source, attrs)           AC8  the principal's batch: named attributes set to confirmed

Each function takes a Studio root and returns ONE plain dict: the `command`, a `status` (OK, or
REFUSED with a `refusal` naming its code, cause, way forward and exit code) and the answer's own
fields. Nothing here prints; `vault/tools/tropo-curate.py` renders the object or dumps it as JSON.

READING. Records are found through B3's index reader (`lib/people_index.load_corpus`, archived
records included so a refusal can name them) and compared through B3's resolver's own fold
(`lib/people_resolve.fold`: NFKD, case folded, combining marks dropped) and identifier
normalization (`normalize_identifier`). Any other record a line cites (a source note, an
interaction) is read from its file through `lib/governed_path`.

DUPLICATES (AC6) are evidence, never a decision. A pair of current records of the same kind is a
candidate when the two share an identifier value under one key (each holder with its issuer and
source), when their names are equal once folded, or when a name or alias of one equals an alias
of the other once folded. Every pair carries the evidence that made it one. An archived record
(merged, superseded or archived in error) is never a candidate, and the principal's own record is
never paired with the person record that links to it by `principal_uid`: only person and company
records are read as candidates, and a principal record is neither. Nothing here merges.

THE CARD (AC9) prints each attribute of the record (a person's affiliations, facts and owners; a
company's roles, facts and owners) with its level, source and date as written; its flagged
statements as such; the weakest lines, named and ordered as WEAKNESS_ORDER states; and the next
question for each, the first of them to be asked now. The shared contact scan
(`lib/personal_contact`) runs over the card and its text before anything is printed; a card that
would hold an email address or a phone number is refused naming the record's field, and nothing of
it is printed. Identifier values are not printed (an identity key may be contact-shaped); each
identifier's key, issuer, source and date are.

THE PRINCIPAL-ACT GATE. A merge (and, in AC8, a confirmation) is applied only when its actor resolves
to a human principal by B2's confirmation rule: a human principal of this Studio, or a person record
whose `principal_uid` names one. The rule is `lib/interaction_checks.make_confirmer`, called here
and never restated: an agent's slug, a contact (a person with no `principal_uid`) and an unresolved
label are each refused with the rule's own named cause. The gate runs before anything is read for
the act.

THE MERGE (AC7) is the principal's act, previewed. `merge_plan` is `merge_apply` with preview=True:
the change set is computed by the same code, so the preview's bytes are the bytes an apply writes.
Applied, it archives the duplicate (status and state together, as a typed record needs) with
`merged_into: <survivor>`, adds the duplicate's name and aliases to the survivor's aliases (those the
survivor does not already hold once folded), and changes nothing else: facts, affiliations and owners
are not copied and no inbound reference is rewritten (B3 follows `merged_into` for resolution only;
every historical reference keeps the uid it was recorded with). Nothing is deleted. Refused: an actor
that is not a human principal; the principal's own record paired with their person record; the
survivor named as the duplicate; a record that is not a person or company; two kinds; either record
already archived; the pair reversed. A repeat of a merge already applied (the duplicate archived with
`merged_into` naming this survivor, the survivor holding its names) reports 'already merged', writes
nothing and exits 0.

THE STATEMENT AND THE CONFIRMATION (AC8). `record_statement` records a principal's words verbatim as a
`note` minted through the typed minter (`tropo-mint-id.py --type note`), then filled: `surfaced_by`
names the principal record the actor resolves to (the shape the person and company capsules' check 8
reads), `extraction_scope: private`, and `refs` naming the records the statement speaks to when the
caller names them. `confirm` sets each named attribute (a person's or company's statement item by
`<field>[<index>]`, or an interaction's account by `level`) to `confirmed` with `confirmed_by` (the
principal record), `confirmed_on` (today), `confirmed_source` (the note) and a `level_note` naming the
attribute the statement covers, the date and the source, and what it replaces (the earlier level and
source, or the earlier confirmation): a level change is an edit with its note, never a second fact or
a silent overwrite, and no other field is written (the item's own `source` keeps citing what it
cited). Refused: an actor that is not a human principal; a missing source; a source that is not a
note, or carries no `surfaced_by`; a `surfaced_by` that names another principal than the actor's; an
archived record; an attribute that does not exist; and an attribute whose basis is a summary (an
interaction's own `source.basis`, or the interaction an item cites) the note does not cover, a note
covering it when its `refs` name the record, the interaction cited or the summary itself. The tool
checks the shape of the claim, not its truth.

WRITES go through the typed record's own checks: each edited record is checked by its type's check
family (`lib/person_checks`, `lib/company_checks`) before and after the edit, and an edit that would
add an ERROR is refused; every authored value is read by the shared contact scan first. The edit
touches only the named fields' lines of the frontmatter, the result is parsed back and must equal the
record with exactly those fields changed, each file is replaced atomically, and a failure part-way
restores every file already written.

THE INDEX (Argus A214's ruling (b), AC4's sentence applied to curation's writes: "the index row goes
through the sealed writer and the targeted refresh runs"). After merge --apply and confirm have written,
`refresh_index` runs the Studio's own sealed multi-surface writer, `freshen_many` in
`vault/tools/tropo-rebuild-index.py` (one multi-UID upsert across the JSON-lines index, the SQLite
image, the seals and the caches, under the index write lock), for exactly the records written, as the
record-editing writers call it (tropo-lock-dev-spec.py, tropo-roadmap.py, tropo-folder.py,
tropo-activate.py) and with the minter's retry on a concurrent writer. No index row and no seal is
written here. A refresh that fails never undoes the write and never raises: the answer says plainly
that the records are written and their rows were not refreshed, and names the repair commands.
`statement` follows the same ruling: the minter freshens the note's row at its birth, and the note's
row is refreshed again, through `refresh_index`, after the fill (surfaced_by, scope, refs, the words).
"""
from __future__ import annotations

import contextlib
import copy
import datetime
import difflib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

import yaml

from lib import (company_checks, fast_yaml, governed_path, interaction_checks, people_answers, people_index,
                 people_resolve, person_checks, personal_contact, projection_refresh)

PARTY_TYPES = people_index.PARTY_TYPES
#: Exit codes: the curation tool's one table.
EXIT_DONE = 0          # the command did what it says (a list, a card, a plan, an applied act, 'already merged')
EXIT_REFUSED = 1       # refused, with a named cause and the way forward; nothing was written
EXIT_USAGE = 2         # usage
EXIT_UNUSABLE = 3      # the index is missing, unreadable or incomplete
#: Every refusal the curation set gives, and its exit.
REFUSALS = {
    "index-missing": EXIT_UNUSABLE,
    "index-unreadable": EXIT_UNUSABLE,
    "index-incomplete": EXIT_UNUSABLE,
    "task-lifecycle-unavailable": EXIT_UNUSABLE,
    "usage": EXIT_USAGE,
    "not-a-party": EXIT_REFUSED,
    "card-holds-contact-detail": EXIT_REFUSED,
    # the principal-act gate and the merge (AC7)
    "actor-not-a-human-principal": EXIT_REFUSED,
    "principal-pair": EXIT_REFUSED,
    "survivor-is-duplicate": EXIT_REFUSED,
    "kinds-differ": EXIT_REFUSED,
    "record-archived": EXIT_REFUSED,
    "pair-reversed": EXIT_REFUSED,
    # any write
    "holds-contact-detail": EXIT_REFUSED,
    "check-fails": EXIT_REFUSED,
    "cannot-edit": EXIT_REFUSED,
    "write-failed": EXIT_REFUSED,
    # the statement and the confirmation (AC8)
    "empty-statement": EXIT_REFUSED,
    "ref-does-not-resolve": EXIT_REFUSED,
    "mint-failed": EXIT_REFUSED,
    "statement-not-filled": EXIT_REFUSED,
    "source-missing": EXIT_REFUSED,
    "source-not-a-note": EXIT_REFUSED,
    "source-not-surfaced": EXIT_REFUSED,
    "surfaced-by-mismatch": EXIT_REFUSED,
    "not-confirmable": EXIT_REFUSED,
    "no-such-attribute": EXIT_REFUSED,
    "summary-not-covered": EXIT_REFUSED,
}
#: AC8: the limit every confirmation states.
SHAPE_NOT_TRUTH = ("The tool checks the shape of the claim, not its truth: that the principal's own words are on "
                   "record and name the principal, the same limit as a principal's word recorded in a channel.")
CONFIRMABLE_TYPES = ("person", "company", "interaction")
_ATTRIBUTE = re.compile(r"^([a-z_]+)\[(\d+)\]$")
#: What a merge leaves alone, said with every plan and apply.
MERGE_LEAVES = ("Facts, affiliations, roles and owners are not copied (the principal moves what they want in a "
                "separate edit); no inbound reference is rewritten (every reference keeps the uid it was recorded "
                "with; B3 follows merged_into for resolution only); nothing is deleted.")

#: AC6: the evidence kinds, in the order a pair lists them.
EVIDENCE_ORDER = ("shared-identifier", "equal-name", "alias-overlap")

#: AC9: a record's attribute lists, in the order the card reads them.
FIELD_ORDER = {"person": ("affiliations", "facts", "relationship_owners"),
               "company": ("roles", "facts", "relationship_owners")}
#: The date an item of each list is as of, in the order looked for.
DATE_FIELDS = {"affiliations": ("as_of", "since"), "roles": ("as_of",), "facts": ("as_of",),
               "relationship_owners": ("declared_on",)}
#: The record keys of each list an item is described by (printed as written).
SAYS_FIELDS = {"affiliations": ("role", "org", "status", "represents"), "roles": ("role", "note"),
               "facts": ("text", "note"), "relationship_owners": ("rank", "owner", "declared_by")}
#: THE STATED ORDER of the weakest lines (AC9): a line is placed by the first of its weaknesses in
#: this order; among lines whose first weakness is the same, more weaknesses come first; then the
#: card's field order (FIELD_ORDER) and the item's position in its list. The key is total, so the
#: order never rests on the order the record happens to list its items in.
WEAKNESS_ORDER = ("unverified", "summary-basis", "uncited", "undated")
STRONG_LEVELS = frozenset({"confirmed", "sourced"})
#: A statement flagged so is history, kept and shown as flagged, and never asked about as a weak line.
HISTORY_FLAGS = frozenset({"superseded", "retracted"})
FLAGS = ("contested", "superseded", "retracted")


# ---- envelopes -----------------------------------------------------------------------------------
def refused(command: str, code: str, cause: str, way_forward: str, **detail) -> dict:
    """A refusal: one sentence of cause, one of the way forward, the exit from REFUSALS."""
    refusal = {"code": code, "cause": cause, "way_forward": way_forward, "exit_code": REFUSALS[code]}
    refusal.update(detail)
    return {"command": command, "status": "REFUSED", "refusal": refusal}


def exit_for(answer: dict) -> int:
    refusal = answer.get("refusal")
    if refusal:
        return int(refusal.get("exit_code", EXIT_REFUSED))
    return EXIT_DONE


def load(root, command: str):
    """(corpus, None) through B3's index reader, archived records included; or (None, refusal)."""
    corpus = people_index.load_corpus(Path(root), include_archived=True)
    if isinstance(corpus, people_index.Refusal):
        code = corpus.code if corpus.code in REFUSALS else "index-unreadable"
        return None, refused(command, code, corpus.cause, corpus.way_forward)
    return corpus, None


# ---- reading any record by uid -------------------------------------------------------------------
def parse_record(text: str):
    """(frontmatter mapping, frontmatter text, body) through governed_path's fence and the Studio's
    YAML loader; ValueError naming what could not be read."""
    split = governed_path.split_frontmatter(text)
    if split is None:
        raise ValueError("no closed frontmatter")
    fm = fast_yaml.safe_load(split.body)
    if not isinstance(fm, dict):
        raise ValueError("the frontmatter is not a mapping")
    return fm, split.body, split.rest


def record_path(root, uid) -> Optional[Path]:
    """The file that declares `uid`, through governed_path; None when there is none (or it is not a
    governed uid, or the name is ambiguous or unsafe)."""
    uid = str(uid or "").strip()
    if not governed_path.is_governed_uid_shape(uid):
        return None
    try:
        return governed_path.resolve_governed_path(uid, Path(root))
    except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
            governed_path.FrontmatterTooLong, ValueError):
        return None


def reader(root):
    """fm_of(uid) -> the record's frontmatter mapping, or None; cached for one command."""
    cache: dict = {}

    def fm_of(uid) -> Optional[dict]:
        key = str(uid or "").strip()
        if key not in cache:
            cache[key] = None
            path = record_path(root, key)
            if path is not None:
                try:
                    cache[key] = parse_record(path.read_text(encoding="utf-8"))[0]
                except Exception:  # noqa: BLE001 -- an unreadable cited record (I/O, fence, YAML) does not resolve
                    cache[key] = None
        return cache[key]

    return fm_of


def _strings(value) -> list:
    return people_resolve._strings(value)


def _text(value) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


# ---- AC6: duplicates -----------------------------------------------------------------------------
def _labels(rec) -> list:
    """(label, is_name) for a record's name and each alias."""
    out = [(str(rec.fm.get("name") or rec.name), True)]
    out += [(alias, False) for alias in _strings(rec.fm.get("aliases"))]
    return out


def _identifier_holders(rec) -> list:
    ids = rec.fm.get("identifiers")
    if not isinstance(ids, dict):
        return []
    sources = rec.fm.get("identifier_sources")
    sources = sources if isinstance(sources, dict) else {}
    out = []
    for key, value in ids.items():
        sibling = sources.get(key) if isinstance(sources.get(key), dict) else {}
        for raw in _strings(value):
            if people_resolve.normalize_identifier(raw):
                out.append({"uid": rec.uid, "key": str(key), "value": raw, "issuer": _text(sibling.get("issuer")),
                            "source": _text(sibling.get("source")), "as_of": _text(sibling.get("as_of"))})
    return out


def _declared_distinct(a, b) -> bool:
    """One of the pair names the other in not_to_be_confused_with (kept visible, never a reason to hide)."""
    def names(rec):
        return {people_resolve.fold(label) for label, _n in _labels(rec)} - {""}

    def declared(rec):
        return {people_resolve.fold(x) for x in _strings(rec.fm.get("not_to_be_confused_with"))} - {""}
    return bool(declared(a) & names(b)) or bool(declared(b) & names(a))


def find_duplicates(root) -> dict:
    """AC6: every pair of current person or company records of the same kind that share an
    identifier value, have equal folded names, or have overlapping aliases, each with the evidence
    that made it a candidate. Writes nothing; merges nothing."""
    corpus, refusal = load(root, "duplicates")
    if refusal is not None:
        return refusal
    current = [rec for rec in corpus.party_records() if not rec.archived]
    by_label: dict = {}       # (kind, folded label) -> {uid: [(label, is_name)]}
    by_identifier: dict = {}  # (kind, folded key, normalized value) -> {uid: holder}
    for rec in current:
        for label, is_name in _labels(rec):
            folded = people_resolve.fold(label)
            if folded:
                by_label.setdefault((rec.type, folded), {}).setdefault(rec.uid, []).append((label, is_name))
        for holder in _identifier_holders(rec):
            slot = (rec.type, holder["key"].casefold(), people_resolve.normalize_identifier(holder["value"]))
            by_identifier.setdefault(slot, {}).setdefault(rec.uid, holder)
    found: dict = {}

    def add(a: str, b: str, evidence: dict) -> None:
        pair = (a, b) if a < b else (b, a)
        if evidence not in found.setdefault(pair, []):
            found[pair].append(evidence)

    for (_kind, _key, value), holders in sorted(by_identifier.items()):
        uids = sorted(holders)
        for i, a in enumerate(uids):
            for b in uids[i + 1:]:
                add(a, b, {"kind": "shared-identifier", "key": holders[a]["key"], "value": value,
                           "holders": [dict(holders[a]), dict(holders[b])]})
    for (_kind, folded), held in sorted(by_label.items()):
        uids = sorted(held)
        for i, a in enumerate(uids):
            for b in uids[i + 1:]:
                both_names = any(n for _l, n in held[a]) and any(n for _l, n in held[b])
                add(a, b, {"kind": "equal-name" if both_names else "alias-overlap", "folded": folded,
                           "labels": [{"uid": uid, "label": label, "as": "name" if is_name else "alias"}
                                      for uid in (a, b) for label, is_name in held[uid]]})
    pairs = []
    for (a, b), evidence in sorted(found.items(), key=lambda item: (corpus.get(item[0][0]).type, item[0])):
        ra, rb = corpus.get(a), corpus.get(b)
        evidence.sort(key=lambda e: (EVIDENCE_ORDER.index(e["kind"]), json.dumps(e, sort_keys=True, ensure_ascii=False)))
        pairs.append({"kind": ra.type, "a": {"uid": a, "name": ra.name}, "b": {"uid": b, "name": rb.name},
                      "evidence": evidence, "declared_distinct": _declared_distinct(ra, rb)})
    uids = [uid for pair in pairs for uid in (pair["a"]["uid"], pair["b"]["uid"])]
    return {"command": "duplicates", "status": "OK", "refusal": None, "count": len(pairs), "pairs": pairs,
            "merged": 0, "written": [],
            "note": ("Possible duplicates, reported and never merged. A merge is the principal's act: "
                     "merge --plan <duplicate> <survivor>, then merge --apply --by <principal>."),
            "caveats": corpus.stale_caveats(uids)}


# ---- the queue: B3's, read through it ------------------------------------------------------------------
def unresolved_queue(root, profiles=None) -> dict:
    """The names in interactions that have no record: B3's unresolved queue (`people_answers.unresolved`,
    f01506d061f0 AC13: keyed by folded name, ranked by distinct sources; a possible match named, never
    merged), over the corpus as the people tool loads it. Writes nothing; links, merges and confirms
    nothing."""
    corpus = people_index.load_corpus(Path(root))
    if isinstance(corpus, people_index.Refusal):
        code = corpus.code if corpus.code in REFUSALS else "index-unreadable"
        return refused("queue", code, corpus.cause, corpus.way_forward)
    answer = people_answers.unresolved(corpus, profiles=profiles)
    return {"command": "queue", "status": "OK", "refusal": None, "entries": answer.get("entries") or [],
            "profiles_read": answer.get("profiles_read"), "merged": 0, "linked": 0, "written": [],
            "note": ("Names in interactions that no record holds, most sources first: B3's queue. A possible match "
                     "is named and never linked or merged; a record is created, or a participant linked, only "
                     "by a reviewed act."),
            "caveats": list(answer.get("caveats") or [])}


# ---- AC9: the card ---------------------------------------------------------------------------------
def _items(fm: dict, field: str) -> list:
    value = fm.get(field)
    return list(value) if isinstance(value, list) else []


def _flags(item: dict) -> list:
    flags = item.get("flags")
    return [f for f in flags if isinstance(f, str)] if isinstance(flags, list) else []


def _summary_source(fm_of, source) -> Optional[str]:
    """The uid of the summary a cited record rests on, when the cited record is an interaction
    whose own source is marked `basis: summary`; else None."""
    cited = fm_of(source) if source else None
    if isinstance(cited, dict) and cited.get("type") == "interaction":
        own = cited.get("source")
        if isinstance(own, dict) and own.get("basis") == "summary":
            return _text(own.get("uid")) or str(source)
    return None


def _attribute(fm_of, field: str, index: int, item) -> dict:
    """One item of a record's attribute list, as the card shows it, with its weaknesses."""
    if not isinstance(item, dict):
        return {"attribute": f"{field}[{index}]", "field": field, "index": index, "level": None, "source": None,
                "date": None, "date_field": None, "basis": None, "flags": [], "flag_note": None,
                "level_note": None, "weaknesses": ["unverified", "uncited", "undated"],
                "detail": "the item is not a mapping"}
    out = {"attribute": f"{field}[{index}]", "field": field, "index": index}
    for key in SAYS_FIELDS[field]:
        if item.get(key) is not None:
            out[key] = _text(item.get(key))
    level = item.get("level")
    source = _text(item.get("source"))
    date_field = next((key for key in DATE_FIELDS[field] if item.get(key) not in (None, "")), None)
    flags = _flags(item)
    summary = _summary_source(fm_of, source)
    out.update(level=_text(level), source=source, date=_text(item.get(date_field)) if date_field else None,
               date_field=date_field, basis="summary" if summary else None, flags=flags,
               flag_note=_text(item.get("flag_note")), level_note=_text(item.get("level_note")))
    for key in ("confirmed_by", "confirmed_on", "confirmed_source"):
        if item.get(key) is not None:
            out[key] = _text(item.get(key))
    weaknesses = []
    if level not in STRONG_LEVELS:
        weaknesses.append("unverified")
    if summary:
        weaknesses.append("summary-basis")
    if not source:
        weaknesses.append("uncited")
    elif fm_of(source) is None:
        weaknesses.append("uncited")
        out["detail"] = f"its source {source} does not resolve to a record"
    if date_field is None:
        weaknesses.append("undated")
    out["weaknesses"] = weaknesses
    return out


def _says(attr: dict, names: dict) -> str:
    """The attribute in a few words, from the record's own text."""
    field = attr["field"]
    if field == "affiliations":
        text = f"{attr.get('role') or 'a role'} at {attr.get('org') or 'an organization'}"
        return text + (" (former)" if attr.get("status") == "former" else "")
    if field == "roles":
        return f"role {attr.get('role') or 'not stated'}"
    if field == "facts":
        return str(attr.get("text") or "a fact with no text")
    owner = attr.get("owner")
    return f"{attr.get('rank') or 'an'} owner {names.get(owner) or owner or 'not named'}"


def _question(kind: str, says: str, attr: dict) -> str:
    if kind == "unverified":
        return (f"Is this right: \"{says}\"? If it is, say it in your own words and it can be recorded "
                f"as your statement.")
    if kind == "summary-basis":
        return (f"\"{says}\" rests on a summary ({attr.get('source')}). Did you see or say it yourself, "
                f"or is the summary all there is?")
    if kind == "uncited":
        return f"Where does \"{says}\" come from? Name the record it is written in."
    return f"As of when is \"{says}\" true?"


def _weak_order(line: dict) -> tuple:
    """WEAKNESS_ORDER's stated order: first weakness, then more weaknesses first, then field order
    and position."""
    first = line["weaknesses"][0]
    return (WEAKNESS_ORDER.index(first), -len(line["weaknesses"]),
            FIELD_ORDER[line["kind"]].index(line["field"]), line["index"])


def _kind_of(rec, fm_of, uid) -> str:
    """What a uid names, for a refusal: a loaded record's type, a file's declared type, or nothing."""
    if rec is not None:
        return f"a {rec.type} record"
    fm = fm_of(uid)
    if isinstance(fm, dict):
        return f"a {fm.get('type') or 'typeless'} record"
    return "no record of this Studio"


_CARD_PATH = re.compile(r"^(attributes|weakest|flagged)\[(\d+)\](?:\.([A-Za-z_]+))?")


def _card_field(card: dict, path: str) -> str:
    """The record field a scanned path of the card came from."""
    match = _CARD_PATH.match(path)
    if not match:
        return path.split(" (key)")[0]
    group, index, key = match.group(1), int(match.group(2)), match.group(3)
    try:
        attribute = card[group][index]["attribute"]
    except (KeyError, IndexError, TypeError):
        return path
    if group == "attributes" and key in {k for keys in SAYS_FIELDS.values() for k in keys} | {
            "level_note", "flag_note", "detail"}:
        return f"{attribute}.{key}"
    return attribute


def card_contact_refusal(card: dict, text: str) -> Optional[dict]:
    """The shared contact scan over the card object and its rendered text; the refusal naming each
    record field that holds an email address or a phone number, or None when the card is clean."""
    fields = []
    for grade, path, message in personal_contact.scan(card, "", None, allow_email_work=False):
        if grade == personal_contact.ERROR:
            entry = {"record": card.get("uid"), "field": _card_field(card, path), "detail": message}
            if entry not in fields:
                fields.append(entry)
    if not fields:
        fields = [{"record": card.get("uid"), "field": "the card text", "detail": message}
                  for grade, _path, message in personal_contact.scan_text(text, "the card text")
                  if grade == personal_contact.ERROR]
    if not fields:
        return None
    named = "; ".join(sorted({f["field"] for f in fields}))
    return refused("card", "card-holds-contact-detail",
                   f"The card of {card.get('uid')} would hold an email address or a phone number (at {named}), "
                   f"so it is not printed.",
                   "Remove the contact detail from the record's field named (a record about a person holds none), "
                   "then ask for the card again.", uid=card.get("uid"), fields=fields)


def build_card(root, uid, render=None) -> dict:
    """AC9: the card of one person or company record. `render` turns the card into the text that
    would be printed; the contact scan reads both before anything is returned to print."""
    corpus, refusal = load(root, "card")
    if refusal is not None:
        return refusal
    fm_of = reader(root)
    rec = corpus.get(str(uid or "").strip())
    if rec is None or rec.type not in PARTY_TYPES:
        return refused("card", "not-a-party", f"{uid} is {_kind_of(rec, fm_of, uid)}; a card is made of a person "
                       f"or a company record.", "Name a person or company uid (tropo-people.py check '<name>' finds it).")
    names = {r.uid: r.name for r in corpus.party_records()}
    attributes = []
    for field in FIELD_ORDER[rec.type]:
        for index, item in enumerate(_items(rec.fm, field)):
            attr = _attribute(fm_of, field, index, item)
            attr["says"] = _says(attr, names)
            attributes.append(attr)
    weakest = []
    for attr in attributes:
        if not attr["weaknesses"] or HISTORY_FLAGS & set(attr["flags"]):
            continue
        weakest.append({"attribute": attr["attribute"], "kind": rec.type, "field": attr["field"],
                        "index": attr["index"], "says": attr["says"], "weaknesses": list(attr["weaknesses"]),
                        "question": _question(attr["weaknesses"][0], attr["says"], attr)})
    weakest.sort(key=_weak_order)
    flagged = [{"attribute": attr["attribute"], "says": attr["says"], "flags": list(attr["flags"]),
                "flag_note": attr.get("flag_note")} for attr in attributes if attr["flags"]]
    identifiers = [{"key": h["key"], "issuer": h["issuer"], "source": h["source"], "as_of": h["as_of"]}
                   for h in _identifier_holders(rec)]
    card = {"command": "card", "status": "OK", "refusal": None, "uid": rec.uid, "name": rec.name, "kind": rec.type,
            "record_status": _text(rec.fm.get("status")), "archived": rec.archived,
            "archived_reason": rec.archived_reason, "aliases": _strings(rec.fm.get("aliases")),
            "identifiers": identifiers, "attributes": attributes, "flagged": flagged,
            "weakness_order": list(WEAKNESS_ORDER), "weakest": weakest,
            "next_question": weakest[0]["question"] if weakest else None,
            "written": [], "caveats": corpus.stale_caveats([rec.uid])}
    text = render(card) if render is not None else json.dumps(card, ensure_ascii=False)
    refusal = card_contact_refusal(card, text)
    if refusal is not None:
        return refusal
    return card


# ---- the principal-act gate ------------------------------------------------------------------------------
def principal_act_refusal(root, actor) -> Optional[str]:
    """None when `actor` resolves to a human principal of this Studio, or to a person record whose
    `principal_uid` names one; else why not. B2's confirmation rule, `interaction_checks.make_confirmer`,
    called and never restated (its causes: an agent principal, a contact, an unresolved actor)."""
    label = str(actor or "").strip()
    if not label:
        return "names no actor"
    return interaction_checks.make_confirmer(Path(root), reader(root))(label)


# ---- editing a record's frontmatter: only the named fields' lines ----------------------------------------
class EditRefused(Exception):
    """The record cannot be edited in place by this tool; the message says why."""


def _key_line(lines: list, key: str) -> Optional[int]:
    hits = [i for i, line in enumerate(lines)
            if line.startswith(f"{key}:") and (len(line) == len(key) + 1 or line[len(key) + 1] in " \t")]
    if len(hits) > 1:
        raise EditRefused(f"the key {key} appears {len(hits)} times in the frontmatter")
    return hits[0] if hits else None


def _block_end(lines: list, start: int) -> int:
    """The line after a top-level key's block: its value's indented or `- ` continuation lines."""
    end = start + 1
    while end < len(lines) and lines[end][:1] in (" ", "\t", "-"):
        end += 1
    return end


def _trailing_comment(rest: str) -> Optional[str]:
    """The `# ...` comment after a key's value on its own line, outside quotes; None when there is none."""
    quote, previous = None, " "
    for index, char in enumerate(rest):
        if quote:
            if char == quote:
                quote = None
        elif char in ("'", '"') and previous in " \t:[{,-":
            quote = char
        elif char == "#" and previous in " \t":
            return rest[index:].rstrip()
        previous = char
    return None


class _Dumper(yaml.SafeDumper):
    """safe_dump, except that a string shaped like a date or a partial date stays quoted, as the
    records write it, so re-emitting a list does not churn its untouched items' dates."""


_DATE_SHAPED = re.compile(r"^\d{4}(?:-\d{2}){0,2}$")


def _represent_str(dumper, value):
    style = "'" if _DATE_SHAPED.match(value) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _represent_str)


def _field_lines(key: str, value, comment: Optional[str]) -> list:
    dumped = yaml.dump({key: value}, Dumper=_Dumper, default_flow_style=False, allow_unicode=True, sort_keys=False,
                       width=4096)
    lines = dumped.rstrip("\n").split("\n")
    if comment:
        lines[0] = f"{lines[0]}  {comment}"
    return lines


def edit_frontmatter(text: str, changes: dict, after: Optional[dict] = None) -> str:
    """`text` with each top-level field in `changes` set to its value, touching only that field's lines
    (a trailing comment on its key line is kept). A field the record lacks is inserted after the first
    present key of `after[field]`, else at the end of the frontmatter. Everything else, the body
    included, is kept byte for byte. EditRefused when the record is not in the plain form edited here."""
    split = governed_path.split_frontmatter(text)
    if split is None:
        raise EditRefused("the record has no closed frontmatter")
    if f"---\n{split.body}\n---{split.rest}" != text:
        raise EditRefused("the record's frontmatter fence is not in the plain form this tool edits (LF line ends)")
    lines = split.body.split("\n")
    for key, value in changes.items():
        start = _key_line(lines, key)
        if start is not None:
            comment = _trailing_comment(lines[start][len(key) + 1:])
            lines[start:_block_end(lines, start)] = _field_lines(key, value, comment)
            continue
        position = len(lines)
        for anchor in (after or {}).get(key, ()):
            found = _key_line(lines, anchor)
            if found is not None:
                position = _block_end(lines, found)
                break
        lines[position:position] = _field_lines(key, value, None)
    return f"---\n{chr(10).join(lines)}\n---{split.rest}"


def _jsonable(value):
    return json.loads(json.dumps(value, default=_text))


def _planned_edit(root: Path, uid: str, rel: str, changes: dict, after: dict) -> dict:
    """One record's edit: the old and new text, both frontmatters, and the change list. Refuses (by
    EditRefused) unless the new frontmatter equals the old with exactly `changes` applied."""
    path = Path(root) / rel
    old_bytes = path.read_bytes()
    old_text = old_bytes.decode("utf-8")
    old_fm, _fm_text, body = parse_record(old_text)
    new_text = edit_frontmatter(old_text, changes, after)
    new_fm = parse_record(new_text)[0]
    expected = copy.deepcopy(old_fm)
    expected.update(copy.deepcopy(changes))
    if new_fm != expected:
        extra = sorted(k for k in set(new_fm) | set(expected) if new_fm.get(k) != expected.get(k))
        raise EditRefused(f"the edit of {uid} would not change exactly {sorted(changes)} (it differs at {extra})")
    fields = [{"field": key, "before": _jsonable(old_fm.get(key)), "after": _jsonable(value)}
              for key, value in changes.items()]
    diff = "".join(difflib.unified_diff(old_text.splitlines(True), new_text.splitlines(True),
                                        fromfile=f"a/{rel}", tofile=f"b/{rel}"))
    return {"uid": uid, "path": rel, "abs": path, "old_bytes": old_bytes, "new_bytes": new_text.encode("utf-8"),
            "old_fm": old_fm, "new_fm": new_fm, "body": body, "fields": fields, "diff": diff,
            "sha256_before": hashlib.sha256(old_bytes).hexdigest(),
            "sha256_after": hashlib.sha256(new_text.encode("utf-8")).hexdigest()}


def _public(edit: dict) -> dict:
    return {key: edit[key] for key in ("uid", "path", "fields", "sha256_before", "sha256_after", "diff")}


def _atomic_write(path: Path, data: bytes) -> None:
    mode = path.stat().st_mode & 0o7777 if path.exists() else 0o644
    handle, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".curate", dir=str(path.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def write_edits(edits: list) -> list:
    """Write every planned edit, or none: each file must still hold the bytes it was planned from, each
    is replaced atomically, and a failure part-way puts back every file already written. Returns the
    relative paths written; raises RuntimeError naming the file on a failure."""
    done = []
    try:
        for edit in edits:
            if edit["abs"].read_bytes() != edit["old_bytes"]:
                raise RuntimeError(f"{edit['path']} changed after it was read")
            _atomic_write(edit["abs"], edit["new_bytes"])
            done.append(edit)
            if edit["abs"].read_bytes() != edit["new_bytes"]:
                raise RuntimeError(f"{edit['path']} does not hold the bytes written")
    except Exception as exc:
        for edit in reversed(done):
            _atomic_write(edit["abs"], edit["old_bytes"])
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    return [edit["path"] for edit in edits]


#: The two diagnostics of a concurrent writer that tropo-mint-id.py retries a freshen on; retried the same way.
_TRANSIENT = ("changed outside the owned projections", "source inventory incomplete")
#: When a targeted refresh is refused because other sources changed since the trusted snapshot.
FULL_REBUILD = "python3 vault/tools/tropo-rebuild-index.py --apply"


def _rebuild_module(root: Path):
    """The Studio's own tropo-rebuild-index.py (the sealed multi-surface writer), loaded by path once per
    process, its module-level output kept off this tool's stdout."""
    path = (Path(root) / "vault" / "tools" / "tropo-rebuild-index.py").resolve()
    name = f"_curation_rebuild_{hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:16]}"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load the index writer from {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    return module


def refresh_index(root, uids) -> dict:
    """AC4's targeted refresh through the sealed writer for the records just written: `freshen_many`
    of the Studio's own tropo-rebuild-index.py, retried as the minter retries a concurrent writer.
    Never raises. A failure is said plainly, with the repair commands; the write stands."""
    targets = sorted({str(u) for u in uids if u})
    if not targets:
        return {"refreshed": True, "uids": [], "warning": None, "repair": []}
    code, said = None, ""
    for attempt in range(4):
        out = io.StringIO()
        try:
            module = _rebuild_module(Path(root))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = module.freshen_many(targets, Path(root).resolve())
            said = out.getvalue().strip()
        except (Exception, SystemExit) as exc:  # noqa: BLE001 -- a refresh failure is reported, never raised
            code, said = None, f"{out.getvalue().strip()} {type(exc).__name__}: {exc}".strip()
        if code == 0 or not any(t in said for t in _TRANSIENT) or attempt == 3:
            break
        time.sleep(0.05 * (attempt + 1))
    if code == 0:
        return {"refreshed": True, "uids": targets, "warning": None, "repair": []}
    why = f"exit {code}" if code is not None else "the refresh crashed"
    return {"refreshed": False, "uids": targets,
            "warning": (f"The records are written, but their index rows were NOT refreshed ({why}: "
                        f"{said[-300:] or 'no diagnostic'}). Search and the people tool read them as stale until "
                        f"the repair runs."),
            "repair": [projection_refresh.REPAIR_COMMAND.format(uid=u) for u in targets]
            + [f"{FULL_REBUILD} (when a targeted refresh is refused because other sources changed)"]}


def _type_errors(corpus, root: Path, fm_of, uid: str, kind: str, fm: dict, overrides: dict) -> set:
    """The ERROR findings of `kind`'s own check family on one record, with `overrides` (uid -> frontmatter)
    standing in for records about to change. The body is not checked here: no edit changes it."""
    def fm_for(rec):
        return overrides.get(rec.uid, rec.fm)
    people = {r.uid: fm_for(r) for r in corpus.party_records() if r.type == "person"}
    if kind == "person":
        ctx = person_checks.Ctx(people=people, resolve=lambda u: fm_of(u) is not None, source_fm=fm_of)
        findings = person_checks.check_record(fm, "", ctx, uid=uid)
    elif kind == "company":
        companies = {r.uid: fm_for(r) for r in corpus.party_records() if r.type == "company"}
        ctx = company_checks.Ctx(people=people, companies=companies, resolve=lambda u: fm_of(u) is not None,
                                 source_fm=fm_of)
        findings = company_checks.check_record(fm, "", ctx, uid=uid)
    elif kind == "interaction":
        ctx = interaction_checks.Ctx(parties={r.uid: r.type for r in corpus.party_records()},
                                     resolve=lambda u: fm_of(u) is not None, source_fm=fm_of,
                                     confirmer=interaction_checks.make_confirmer(Path(root), fm_of))
        findings = interaction_checks.check_record(fm, "", ctx, uid=uid)
    else:
        return set()
    return {(check, message) for grade, check, message in findings if grade == "ERROR"}


def check_edits(command: str, corpus, root: Path, fm_of, edits: list, kinds: dict) -> Optional[dict]:
    """The typed record's checks over every planned edit: refused when the edit adds an ERROR."""
    before = {edit["uid"]: edit["old_fm"] for edit in edits}
    after = {edit["uid"]: edit["new_fm"] for edit in edits}
    for edit in edits:
        kind = kinds[edit["uid"]]
        added = (_type_errors(corpus, root, fm_of, edit["uid"], kind, edit["new_fm"], after)
                 - _type_errors(corpus, root, fm_of, edit["uid"], kind, edit["old_fm"], before))
        if added:
            named = "; ".join(f"{check}: {message}" for check, message in sorted(added))
            return refused(command, "check-fails", f"The edit of {edit['uid']} would fail the {kind} checks ({named}).",
                           "Repair the record so the edit passes its type's checks, then run the command again.",
                           uid=edit["uid"], findings=[{"check": c, "message": m} for c, m in sorted(added)])
    return None


def contact_refusal(command: str, uid: str, values: list) -> Optional[dict]:
    """The shared contact scan over authored values [(field, text)] before any write."""
    fields = [{"record": uid, "field": field, "detail": message}
              for field, text in values
              for grade, _path, message in personal_contact.scan_text(str(text), field)
              if grade == personal_contact.ERROR]
    if not fields:
        return None
    named = "; ".join(sorted({f["field"] for f in fields}))
    return refused(command, "holds-contact-detail",
                   f"What would be written to {uid} holds an email address or a phone number (at {named}), so "
                   f"nothing is written.", "Remove the contact detail where it comes from, then run the command again.",
                   uid=uid, fields=fields)


# ---- AC7: the merge ----------------------------------------------------------------------------------------
def _principal_pair(a, b) -> bool:
    """One of the pair is a principal record and the other the person record linked to it."""
    if a is None or b is None:
        return False
    for principal, person in ((a, b), (b, a)):
        if principal.type in people_index.REGISTRY_TYPES and person.type == "person" \
                and str(person.fm.get("principal_uid") or "") == principal.uid:
            return True
    return False


def _held(fm: dict) -> set:
    return {people_resolve.fold(label) for label in [str(fm.get("name") or "")] + _strings(fm.get("aliases"))} - {""}


def merge_plan(root, duplicate, survivor) -> dict:
    """AC7: `merge --plan`: the exact change set merge --apply would write, and nothing written."""
    return merge_apply(root, duplicate, survivor, preview=True)


def merge_apply(root, duplicate, survivor, *, by=None, preview: bool = False) -> dict:
    """AC7: THE merge-apply function, the one place `merged_into` is written. With preview=True it is
    `merge --plan`: the same change set, computed by the same lines, and nothing written."""
    command = "merge-plan" if preview else "merge-apply"
    root = Path(root)
    dup_uid, surv_uid = str(duplicate or "").strip(), str(survivor or "").strip()
    if not preview:
        actor_refusal = principal_act_refusal(root, by)
        if actor_refusal is not None:
            return refused(command, "actor-not-a-human-principal",
                           f"The actor {by!r} {actor_refusal}; a merge is the principal's act.",
                           "Show the principal the plan (merge --plan); the principal runs merge --apply --by "
                           "<their principal uid or slug>.", actor=by)
    corpus, refusal = load(root, command)
    if refusal is not None:
        return refusal
    dup, surv = corpus.get(dup_uid), corpus.get(surv_uid)
    if _principal_pair(dup, surv):
        return refused(command, "principal-pair",
                       f"{dup_uid} and {surv_uid} are a principal's own record and the person record that links to "
                       f"it by principal_uid: they are linked, never merged.", "Leave the pair as it is.")
    if dup_uid == surv_uid:
        return refused(command, "survivor-is-duplicate", f"The survivor {surv_uid} is the duplicate.",
                       "Name the duplicate first and the record that survives second.")
    fm_of = reader(root)
    for uid, rec in ((dup_uid, dup), (surv_uid, surv)):
        if rec is None or rec.type not in PARTY_TYPES:
            return refused(command, "not-a-party", f"{uid} is {_kind_of(rec, fm_of, uid)}; only person and company "
                           f"records are merged.", "Name two person records or two company records.")
    if dup.type != surv.type:
        return refused(command, "kinds-differ", f"{dup_uid} is a {dup.type} and {surv_uid} a {surv.type}; a record "
                       f"is merged only into one of its own kind.", "Name two records of the same kind.")
    held = _held(surv.fm)
    dup_labels = [str(dup.fm.get("name") or dup.name)] + _strings(dup.fm.get("aliases"))
    already = (dup.archived and str(dup.fm.get("merged_into") or "") == surv_uid and not surv.archived
               and all(people_resolve.fold(label) in held for label in dup_labels if people_resolve.fold(label)))
    if already:
        return {"command": command, "status": "ALREADY", "refusal": None, "already_merged": True,
                "duplicate": {"uid": dup_uid, "name": dup.name}, "survivor": {"uid": surv_uid, "name": surv.name},
                "changes": [], "written": [], "by": by,
                "message": f"already merged: {dup.name} ({dup_uid}) is archived with merged_into {surv_uid}, "
                           f"and {surv.name} holds its names. Nothing is written."}
    if surv.archived and str(surv.fm.get("merged_into") or "") == dup_uid:
        return refused(command, "pair-reversed", f"{surv_uid} was merged into {dup_uid}: this is that pair reversed.",
                       f"Nothing to do; {dup_uid} is the survivor.")
    for rec in (dup, surv):
        if rec.archived:
            return refused(command, "record-archived", f"{rec.name} ({rec.uid}) is already archived "
                           f"({rec.archived_reason}); archived is terminal, so it is neither merged nor merged into.",
                           "Name two current records.")
    added, seen = [], set(held)
    for label in dup_labels:
        folded = people_resolve.fold(label)
        if folded and folded not in seen:
            added.append(label)
            seen.add(folded)
    refusal = contact_refusal(command, surv_uid, [(f"aliases (from {dup_uid})", label) for label in added])
    if refusal is not None:
        return refusal
    aliases = _strings(surv.fm.get("aliases")) + added
    duplicate_changes = {"status": "archived", "state": "archived", "merged_into": surv_uid}
    survivor_changes = {"aliases": aliases}
    try:
        edits = [_planned_edit(root, dup_uid, dup.path, duplicate_changes, {"merged_into": ("state", "status")})]
        if any(surv.fm.get(key) != value for key, value in survivor_changes.items()):
            edits.append(_planned_edit(root, surv_uid, surv.path, survivor_changes, {"aliases": ("name", "title")}))
    except (EditRefused, ValueError, OSError) as exc:
        return refused(command, "cannot-edit", f"The merge cannot be written in place: {exc}.",
                       "Edit the record by hand, or repair its frontmatter and plan again.")
    # CENSUS (Talos T114's M6, for Argus): with the guards above standing, this call cannot change a merge's
    # outcome today. A merge writes four fields: the duplicate's status, state and merged_into, the survivor's
    # aliases. Of the person checks (14) and company checks (18) that read them, state-matches-status is met
    # (status and state are set together), status-enum is met (archived is legal), merged-into-resolves is met
    # (not-a-party and kinds-differ above ensure a loaded survivor of the same kind; survivor-is-duplicate rules
    # out the own uid), the contact checks scan the carried aliases with the same personal_contact.scan_text
    # that contact_refusal above already ran, alias collision is a WARN for both kinds, and company
    # principal-valid and roles-valid can only lose a finding when the duplicate is archived. Every other check
    # reads a field the merge does not write. It is kept as the last line against a regression of the change
    # set (status without state passes everything else) and against a check family that later grows an ERROR.
    refusal = check_edits(command, corpus, root, fm_of, edits, {dup_uid: dup.type, surv_uid: surv.type})
    if refusal is not None:
        return refusal
    out = {"command": command, "status": "PLAN" if preview else "MERGED", "refusal": None,
           "duplicate": {"uid": dup_uid, "name": dup.name}, "survivor": {"uid": surv_uid, "name": surv.name},
           "changes": [_public(edit) for edit in edits], "leaves": MERGE_LEAVES, "written": [], "by": by}
    if preview:
        return out
    try:
        out["written"] = write_edits(edits)
    except RuntimeError as exc:
        return refused(command, "write-failed", f"The merge was not written ({exc}); every file is as it was.",
                       "Run merge --plan again and retry.")
    out["index_refresh"] = refresh_index(root, [edit["uid"] for edit in edits])
    return out


# ---- AC8: the statement and the confirmation ----------------------------------------------------------------
def principal_uid_of(root, label, fm_of) -> Optional[str]:
    """The principal record a label stands for, read in the order B2's rule reads it (a principal
    record's own uid, a person's `principal_uid`, a slug or name through the Studio's principal identity),
    or None. It ACCEPTS nothing: the gate (principal_act_refusal) decides who may act; this only says
    which principal two labels that may act name, so a note's `surfaced_by` can be compared with the
    actor."""
    label = str(label or "").strip()
    if not label:
        return None
    fm = fm_of(label)
    if fm is not None:
        if fm.get("type") in people_index.REGISTRY_TYPES:
            return label
        if fm.get("type") == "person" and fm.get("principal_uid"):
            return str(fm.get("principal_uid"))
        return None
    identity = interaction_checks._identity_module()
    resolved = identity._resolve_principal_uid(label, Path(root)) if identity is not None else None
    return str(resolved) if resolved else None


def _principal_name(fm_of, principal: str) -> str:
    fm = fm_of(principal) or {}
    return str(fm.get("title") or fm.get("name") or principal).split(" — ")[0].strip()


def record_statement(root, by, text, *, refs=(), author=None) -> dict:
    """AC8: the principal's words, verbatim, as a note minted through the typed minter and carrying
    `surfaced_by` (the principal record), `extraction_scope: private` and the `refs` named."""
    command = "statement"
    root = Path(root)
    not_principal = principal_act_refusal(root, by)
    if not_principal is not None:
        return refused(command, "actor-not-a-human-principal",
                       f"The actor {by!r} {not_principal}; a statement records a principal's own words.",
                       "Record what the principal said with --by <their principal uid or slug>.", actor=by)
    fm_of = reader(root)
    principal = principal_uid_of(root, by, fm_of)
    text = "" if text is None else str(text)
    if not text.strip():
        return refused(command, "empty-statement", "The statement holds no words.",
                       "Give the principal's words in --text-file.")
    refusal = contact_refusal(command, "the statement", [("the statement text", text)])
    if refusal is not None:
        return refusal
    refs = [str(r).strip() for r in refs or () if str(r).strip()]
    for ref in refs:
        if fm_of(ref) is None:
            return refused(command, "ref-does-not-resolve", f"--refs names {ref}, which is no record of this Studio.",
                           "Name the uid of each record the statement speaks to.")
    minter = root / "vault" / "tools" / "tropo-mint-id.py"
    proc = subprocess.run([sys.executable, str(minter), "--type", "note", "--author", str(author or by).strip()],
                          cwd=str(root), capture_output=True, text=True)
    lines = (proc.stdout or "").strip().splitlines()
    uid = lines[0].strip() if lines else ""
    path = record_path(root, uid) if proc.returncode == 0 else None
    if path is None:
        return refused(command, "mint-failed", f"The typed minter did not mint the note (exit {proc.returncode}: "
                       f"{((proc.stderr or '') + (proc.stdout or '')).strip()[-300:]}).",
                       "Run tropo-mint-id.py --type note --author <you> by hand to see why.")
    today = datetime.date.today().isoformat()
    name = _principal_name(fm_of, principal)
    changes = {"title": f"Statement of {name}, {today}",
               "description": f"{name}'s own words, recorded verbatim on {today}.",
               "surfaced_by": principal, "extraction_scope": "private"}
    if refs:
        changes["refs"] = refs
    after = {"title": ("type",), "description": ("title",), "surfaced_by": ("captured_by",),
             "extraction_scope": ("state",), "refs": ("member_of", "state")}
    try:
        edit = _planned_edit(root, uid, path.relative_to(root).as_posix(), changes, after)
        head = edit["new_bytes"].decode("utf-8")
        split = governed_path.split_frontmatter(head)
        body = (f"\n\n# Statement of {name}, {today}\n\nRecorded verbatim by tropo-curate.py statement: the words "
                f"below are {name}'s own.\n\n{text}" + ("" if text.endswith("\n") else "\n"))
        edit["new_bytes"] = f"---\n{split.body}\n---{body}".encode("utf-8")
        if text.encode("utf-8") not in edit["new_bytes"] or parse_record(edit["new_bytes"].decode("utf-8"))[0] != edit["new_fm"]:
            raise EditRefused("the filled note does not hold the words verbatim under the planned frontmatter")
        written = write_edits([edit])
    except (EditRefused, ValueError, OSError, RuntimeError) as exc:
        return refused(command, "statement-not-filled", f"The note {uid} was minted but not filled ({exc}); it holds "
                       f"the template's empty capture.", f"Fill or archive {uid} by hand, then record the statement again.",
                       uid=uid)
    note_refresh = refresh_index(root, [uid])
    return {"command": command, "status": "RECORDED", "refusal": None, "uid": uid, "path": written[0],
            "surfaced_by": principal, "by": by, "refs": refs, "extraction_scope": "private", "written": written,
            "index_refresh": note_refresh, "limit": SHAPE_NOT_TRUTH}


def _covers(note: dict, uids) -> bool:
    """A note covers a summary-basis attribute when its refs name the record, the interaction an item
    cites, or the summary itself."""
    refs = set(_strings(note.get("refs")))
    return bool(refs & {u for u in uids if u})


def _was(item: dict) -> str:
    """What a confirmation replaces, said in its level note."""
    if item.get("level") == "confirmed" and item.get("confirmed_source"):
        said = (f"it was confirmed before by {item.get('confirmed_by')} on {_text(item.get('confirmed_on'))} from "
                f"{item.get('confirmed_source')}")
    else:
        cited = item.get("source")
        cited = cited.get("uid") if isinstance(cited, dict) else cited       # an interaction's source is a map
        said = f"it was {item.get('level') or 'without a level'} (source {_text(cited) or 'none'})"
    if item.get("level_note"):
        said += f"; its earlier note: {item.get('level_note')}"
    return said


def confirm(root, by, source, attrs) -> dict:
    """AC8: the principal's batch. Each named attribute is set to confirmed with confirmed_by,
    confirmed_on, confirmed_source and a level_note; nothing else is written."""
    command = "confirm"
    root = Path(root)
    refused_actor = principal_act_refusal(root, by)
    if refused_actor is not None:
        return refused(command, "actor-not-a-human-principal",
                       f"The actor {by!r} {refused_actor}; a confirmation is the principal's act.",
                       "The principal runs confirm --by <their principal uid or slug>.", actor=by)
    fm_of = reader(root)
    principal = principal_uid_of(root, by, fm_of)
    source = str(source or "").strip()
    note = fm_of(source)
    if note is None:
        return refused(command, "source-missing", f"The source note {source or '(none)'} is not a record of this Studio.",
                       "Record the principal's words first (statement --by <principal> --text-file <path>) and "
                       "name the note it mints.")
    if note.get("type") != "note":
        return refused(command, "source-not-a-note", f"The source {source} is a {note.get('type')} record, not a note.",
                       "Name the note that holds the principal's words.")
    surfaced = str(note.get("surfaced_by") or "").strip()
    if not surfaced:
        return refused(command, "source-not-surfaced", f"The note {source} carries no surfaced_by, so nothing says "
                       f"whose words it holds.", "Record the principal's words with statement, which writes surfaced_by.")
    if principal_uid_of(root, surfaced, fm_of) != principal:
        return refused(command, "surfaced-by-mismatch",
                       f"The note {source} was surfaced by {surfaced}, not by the actor's principal {principal}: it "
                       f"holds someone else's words.", "Confirm only from a note of the principal's own words.",
                       surfaced_by=surfaced, principal=principal)
    corpus, refusal = load(root, command)
    if refusal is not None:
        return refusal
    wanted: dict = {}
    for spec in dict.fromkeys(str(a).strip() for a in attrs or () if str(a).strip()):
        uid, _sep, attribute = spec.partition(":")
        rec = corpus.get(uid.strip())
        kind = _kind_of(rec, fm_of, uid.strip())
        if rec is None or rec.type not in CONFIRMABLE_TYPES:
            return refused(command, "not-confirmable", f"{uid} is {kind}; a person's, a company's or an interaction's "
                           f"statement is confirmed.", "Name <record>:<attribute> of a person, company or interaction.")
        if rec.archived:
            return refused(command, "record-archived", f"{rec.name} ({rec.uid}) is archived ({rec.archived_reason}); "
                           f"its statements are history.", "Confirm the attribute on the current record.")
        attribute = attribute.strip()
        if rec.type == "interaction":
            if attribute != "level":
                return refused(command, "no-such-attribute", f"{spec}: an interaction's confirmable attribute is its "
                               f"account, `level`.", f"Name {rec.uid}:level.")
            own = rec.fm.get("source") if isinstance(rec.fm.get("source"), dict) else {}
            summary = own.get("basis") == "summary"
            covering = (rec.uid, _text(own.get("uid")))
        else:
            match = _ATTRIBUTE.match(attribute)
            items = _items(rec.fm, match.group(1)) if match and match.group(1) in FIELD_ORDER[rec.type] else []
            if not match or int(match.group(2)) >= len(items) or not isinstance(items[int(match.group(2))], dict):
                return refused(command, "no-such-attribute", f"{spec}: {rec.name} has no attribute {attribute!r}.",
                               f"Name one of {', '.join(FIELD_ORDER[rec.type])} by position, e.g. {rec.uid}:facts[0] "
                               f"(card {rec.uid} lists them).")
            cited = _text(items[int(match.group(2))].get("source"))
            summary_uid = _summary_source(fm_of, cited)
            summary = summary_uid is not None
            covering = (rec.uid, cited, summary_uid)
        if summary and not _covers(note, covering):
            return refused(command, "summary-not-covered",
                           f"{spec} rests on a summary, and the note {source} does not cover it (its refs name none "
                           f"of {', '.join(u for u in covering if u)}).",
                           "Record the principal's words about it with statement --refs <the record or the summary>, "
                           "and confirm from that note.")
        wanted.setdefault(rec.uid, []).append(attribute)
    if not wanted:
        return refused(command, "no-such-attribute", "No attribute was named.", "Name --attr <record>:<attribute>.")
    today = datetime.date.today().isoformat()
    edits, kinds, confirmed = [], {}, []
    try:
        for uid, attributes in wanted.items():
            rec = corpus.get(uid)
            kinds[uid] = rec.type
            notes = []
            if rec.type == "interaction":
                level_note = (f"level confirmed {today} by {principal} from {source}, which covers {uid}:level; "
                              f"{_was(rec.fm)}")
                changes = {"level": "confirmed", "confirmed_by": principal, "confirmed_on": today,
                           "confirmed_source": source, "level_note": level_note}
                confirmed.append({"record": uid, "attribute": "level", "level_before": _text(rec.fm.get("level"))})
                notes.append(("level_note", level_note))
                after = {"confirmed_by": ("level",), "confirmed_on": ("confirmed_by",),
                         "confirmed_source": ("confirmed_on",), "level_note": ("confirmed_source",)}
            else:
                changes, after = {}, {}
                for attribute in attributes:
                    match = _ATTRIBUTE.match(attribute)
                    field, index = match.group(1), int(match.group(2))
                    items = changes.setdefault(field, copy.deepcopy(_items(rec.fm, field)))
                    item = items[index]
                    confirmed.append({"record": uid, "attribute": attribute, "level_before": _text(item.get("level"))})
                    level_note = (f"{attribute} confirmed {today} by {principal} from {source}, which covers it; "
                                  f"{_was(item)}")
                    item.update(level="confirmed", confirmed_by=principal, confirmed_on=today,
                                confirmed_source=source, level_note=level_note)
                    notes.append((f"{attribute}.level_note", level_note))
            refusal = contact_refusal(command, uid, notes)
            if refusal is not None:
                return refusal
            edits.append(_planned_edit(root, uid, rec.path, changes, after))
    except (EditRefused, ValueError, OSError) as exc:
        return refused(command, "cannot-edit", f"The confirmation cannot be written in place: {exc}.",
                       "Edit the record by hand, or repair its frontmatter and confirm again.")
    refusal = check_edits(command, corpus, root, fm_of, edits, kinds)
    if refusal is not None:
        return refusal
    try:
        written = write_edits(edits)
    except RuntimeError as exc:
        return refused(command, "write-failed", f"The confirmation was not written ({exc}); every file is as it was.",
                       "Run confirm again.")
    index_refresh = refresh_index(root, [edit["uid"] for edit in edits])
    return {"command": command, "status": "CONFIRMED", "refusal": None, "by": by, "principal": principal,
            "source": source, "confirmed_on": today, "confirmed": confirmed,
            "changes": [_public(edit) for edit in edits], "written": written, "index_refresh": index_refresh,
            "limit": SHAPE_NOT_TRUTH}
