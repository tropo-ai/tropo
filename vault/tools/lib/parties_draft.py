"""The drafted manifest (ERM B4, dev-spec f0151e47e6f6): its format, its whole-batch validation, its ceilings.

ONE FORMAT, TWO READERS. A drafted manifest is the agent's draft of what a reviewed batch will write, in YAML,
validated whole before anything is written. Conversion (route 2, AC10 and AC11, `lib/route2.py`) reads the
`conversion` kind; extraction (AC1 to AC5, `tropo-extract-parties.py`) reads the `extraction` kind through the
same entry points (`load`, `validate_batch`, `contact_findings`) and its own, `validate_extraction`, at the end of
this file. Leg 1 builds the extraction kind's ceiling (AC1); AC3's checks (unknown fields, references, resolution,
dates, contact details, duplicates) join `validate_extraction` in `plan`. Nothing in the extraction part changes
what a conversion manifest is refused for.

    batch:                         # every kind
      run: <run id>                # [a-z0-9][a-z0-9_-]{0,63}; names the journal and the receipt
      executive: <slug>            # who drafted and runs it: the typed minter's --author
      scope: private               # the default; the only scope a draft writes (CEILINGS)
    conversions:                   # the conversion kind
      - key: <key>                 # optional here; when given, [a-z0-9][a-z0-9_-]{0,39} and unique (AC3's shape)
        old: <uid>                 # the record route 2 supersedes (selected by the manifest, never by its vocabulary)
        type: <type>               # the new record's type: a locked, human-mintable type of this Studio
        fields: {<field>: <value>} # the new record's authored fields, each one its capsule allows
        sections: {<heading>: <text>}   # optional: the text of the template's own `## <heading>` sections
        review: <text>             # the agent's notes for the principal; never written to a record
    cases:                         # optional: extra people-tool questions for the before-and-after comparison
      - [check, "<name>"]          # a question of tropo-people.py: check, show, intro, last, owner or open

Every refusal is ONE dict naming the entry (its key or its old uid, or `batch`), the key that is wrong, a code
and one sentence of cause; `validate` collects every refusal of the batch rather than stopping at the first, so
the principal sees the whole draft's problems at once.

CEILINGS (the part of AC1 and AC13 a conversion shares): the scope is private (`private` or `argo-private`, the
Studio's one set in `lib/private_scope`) unless nothing at all is said, when it is `private`; a record a draft
writes is never born archived, merged, superseded or superseding by an authored field (`supersedes` is route 2's
own generated field); and no generated field (uid, type, provenance, versions, scope) is authored. The level
ceiling of AC1 (every level `unverified`) is extraction's and is not applied to a conversion, which carries the
levels its manifest states (route 2 re-mints what a Studio already holds; the type's own checks still run).

THE CONTACT SCAN (B1's shared scan, `lib/personal_contact`) runs over every authored field and section text of
an entry before anything is written; a finding at ERROR grade refuses the entry naming the field.

CAPSULE FIELDS. `capsule_fields(root, type)` is the set of frontmatter fields the type's capsule declares in its
Required and Optional Frontmatter tables, with those of every capsule it `extends` (core at the root). A capsule
that says in its own words that any additional field is legal (the note capsule: "Any additional fields are
legal") is open, and `None` is returned for it.

THE EXTRACTION KIND (AC1, dev-spec f0151e47e6f6; rulings f015084d94a3).

    batch:   {run, executive, scope}           # the scope ceiling above: private only
    sources: [<uid>, ...]                       # the governed sources the draft was read from
    parties:                                   # each a person or a company
      - key: <key>                             # [a-z0-9][a-z0-9_-]{0,39}, unique in the manifest (AC3)
        type: person | company
        name: <name>
        aliases, not_to_be_confused_with, identifiers, facts, affiliations (person), roles (company),
        relationship_owners                    # every item's level capped at unverified
        pronouns: {quote: <text>, source: <uid>}   # person: only a quote byte-equal to its source's text
        review: <text>                         # the agent's notes for the principal; never written to a record
    interactions:                              # the interaction capsule's authored fields, level capped
      - key: <key>
        title, interaction_type, occurrence, occurred, occurred_time, occurred_note, participants, source, summary
    tasks:                                     # a commitment found in a source (AC5), drafted as a task born `new`
      - key: <key>
        title: <the task's title, at most 120 characters>
        text: <the commitment's own words>      # written under What to Do
        source: <uid>                           # the governed record it was found in; a task never lacks one
        refs: [@<key> | <uid>, ...]             # the interaction and each party it concerns (a person, a company, an interaction)
        requested_of: @<key> | <uid>            # optional: a person or company; else the batch's principal
        owner: @<key> | <uid>                   # optional: only when the manifest names one, never from who spoke
    batch.principal: <slug or uid>              # required when any task is drafted: a human principal (requested_by)

THE CEILING (AC1, `ceiling_refusals`): whatever a manifest says, a person or company is drafted at status
`proposed`, an interaction at `active` and level `unverified`, every item of every record (facts, affiliations,
roles, relationship owners) at level `unverified`, with no `confirmed_by`, `confirmed_on` or `confirmed_source`
on the record or in any item. A level or status left out is drafted at the ceiling; one above it is refused
naming the entry and key. The scope ceiling is the batch's (`validate_batch`).

THE AUTHORED FIELDS (`authored_field_refusals`): the generated envelope (EXTRACTION_GENERATED: what the minter,
the template, the batch, route 2 or a merge writes) is never authored; the closed table of inferred fields
(INFERRED_FIELDS, ruling 8 as corrected) is refused as inferred, except a field in QUOTED_FIELDS that quotes its
source byte for byte. A field in neither is never refused as inferred.

AC3, WHAT PLAN ADDS (`validate_extraction(..., studio=DraftStudio)`): every date in one of the written shapes, or
null with its note; B1's contact scan over every authored field; every key shaped and unique, every `@<key>`
naming an entry of the right kind, no cycle; and, reading the Studio: no unknown field (the type's capsule fields
and the manifest's own), every cited source a governed record, every party uid in the index, a drafted uid only
beside a name B3's resolver MATCHes to it (ruling 1), a name resolved and linked only on MATCH (MAYBE, AMBIGUOUS
and NONE left null, kept, and listed with their candidates), and no identifier an existing record already holds
(reported AMBIGUOUS, never merged). `mint_order` is the order apply will mint in.

RULING 10, WHAT APPLY'S TYPE CHECKS WOULD REFUSE, PLAN REFUSES FIRST (`type_check_refusals`): each drafted record
is built in memory as apply would write it (the type's template stamped by the minter's own `template_leg.stamp`
under an in-memory stand-in uid, the drafted fields filled over it, each @key pointing at its entry's stand-in) and
put through its type's own check family (person_checks, company_checks, interaction_checks: their check_record,
never a copy), with a Ctx of the Studio's records and the batch's drafts; an ERROR is a refusal naming the entry
and the check. What cannot run before apply: NOT_BEFORE_APPLY.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
from pathlib import Path
from typing import Optional

import yaml

from lib import governed_path, personal_contact
from lib.private_scope import PRIVATE_EXTRACTION_SCOPES

#: The manifest kinds and the top-level sections each may carry. A section of another kind is refused by name.
KINDS = {
    "conversion": ("batch", "conversions", "cases"),
    "extraction": ("batch", "sources", "parties", "interactions", "tasks"),   # read by extraction (AC1 to AC5)
}
BATCH_KEYS = ("run", "executive", "scope")
#: An extraction batch may also name the human principal who reviews its drafts (AC5, R1: `requested_by` of every
#: drafted task, and `requested_of` of a task whose entry names nobody). A conversion batch never does.
EXTRACTION_BATCH_KEYS = BATCH_KEYS + ("principal",)
CONVERSION_KEYS = ("key", "old", "type", "fields", "sections", "review")
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")       # AC3's key shape, shared
SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DEFAULT_SCOPE = "private"
#: Fields a draft never authors: the minter, the conversion or the batch writes them.
GENERATED_FIELDS = frozenset({"uid", "type", "supersedes", "superseded_by", "merged_into", "created", "created_by",
                              "created_by_activation_uid", "modified", "modified_by", "schema_version",
                              "capsule_version", "governed_by", "extraction_scope"})
#: A draft's record is born current: these values are refused for `status` and `state`.
TERMINAL_VALUES = frozenset({"archived", "superseded", "retired", "tombstone"})
#: The people tool's questions a case may ask (tropo-people.py's named commands that read and write nothing).
CASE_QUESTIONS = ("check", "show", "intro", "last", "owner", "open")
#: The words by which a capsule says it does not police extra fields.
OPEN_EXTRAS = ("Any additional fields are legal",)
_TABLE_HEADING = re.compile(r"^#{2,3}\s+(Required|Optional) Frontmatter\b")
_FIELD_TOKEN = re.compile(r"`([a-z_][a-z0-9_]*)`")


# ---- refusals ------------------------------------------------------------------------------------------
def refusal(entry: str, key: Optional[str], code: str, cause: str) -> dict:
    """One refusal: the entry (its key or old uid, or `batch`), the key that is wrong, a code, one sentence."""
    return {"entry": entry, "key": key, "code": code, "cause": cause}


def entry_name(index: int, entry) -> str:
    """How a refusal names an entry: its key, else its old uid, else its position."""
    if isinstance(entry, dict):
        for field in ("key", "old"):
            value = entry.get(field)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return f"#{index}"


# ---- loading ---------------------------------------------------------------------------------------------
def load(path) -> tuple:
    """(manifest mapping or None, sha256 of the file's bytes or None, [refusal]) for one YAML manifest file."""
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        return None, None, [refusal("manifest", None, "manifest-unreadable",
                                    f"The manifest {path} cannot be read ({type(exc).__name__}).")]
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeError, yaml.YAMLError) as exc:
        return None, digest, [refusal("manifest", None, "manifest-not-yaml",
                                      f"The manifest is not UTF-8 YAML ({type(exc).__name__}).")]
    if not isinstance(data, dict):
        return None, digest, [refusal("manifest", None, "manifest-not-a-mapping",
                                      "The manifest is not a mapping of sections.")]
    return data, digest, []


def validate_sections(data: dict, kind: str) -> list:
    """The top-level sections: those of `kind` only."""
    allowed = KINDS[kind]
    out = []
    for section in data:
        if section not in allowed:
            other = next((k for k, sections in KINDS.items() if k != kind and section in sections), None)
            why = f"it is a section of an {other} manifest" if other else "no manifest kind has it"
            out.append(refusal("manifest", str(section), "unknown-section",
                               f"The section {section!r} is not one a {kind} manifest carries ({why})."))
    return out


def validate_batch(data: dict, extraction: bool = False) -> tuple:
    """(the normalized batch with its defaults resolved, [refusal]). The scope ceiling is enforced here. An extraction
    batch may also carry `principal` (the one who reviews its drafts); it is kept as written for plan to resolve."""
    batch = data.get("batch")
    out = []
    if not isinstance(batch, dict):
        return None, [refusal("batch", None, "batch-missing", "The manifest has no `batch:` mapping (run, executive).")]
    keys = EXTRACTION_BATCH_KEYS if extraction else BATCH_KEYS
    for key in batch:
        if key not in keys:
            out.append(refusal("batch", str(key), "unknown-field", f"`batch.{key}` is not a batch field "
                               f"({', '.join(keys)})."))
    run = batch.get("run")
    if not isinstance(run, str) or not RUN_ID.match(run):
        out.append(refusal("batch", "run", "bad-run-id", f"`batch.run` {run!r} is not a run id "
                           f"([a-z0-9][a-z0-9_-]{{0,63}})."))
    executive = batch.get("executive")
    if not isinstance(executive, str) or not SLUG.match(executive):
        out.append(refusal("batch", "executive", "bad-executive",
                           f"`batch.executive` {executive!r} is not an executive slug."))
    scope = batch.get("scope", DEFAULT_SCOPE)
    if scope not in PRIVATE_EXTRACTION_SCOPES:
        out.append(refusal("batch", "scope", "scope-above-ceiling",
                           f"`batch.scope` {scope!r} is not private: a draft writes private records only "
                           f"({', '.join(sorted(PRIVATE_EXTRACTION_SCOPES))}); a wider scope is the principal's later edit."))
    normalized = {"run": run, "executive": executive, "scope": scope}
    if extraction and "principal" in batch:
        principal = batch.get("principal")
        if not isinstance(principal, str) or not principal.strip():
            out.append(refusal("batch", "principal", "bad-principal",
                               "`batch.principal` is the slug or uid of the human principal who reviews the drafts."))
        else:
            normalized["principal"] = principal.strip()
    return normalized, out


# ---- the capsule's fields --------------------------------------------------------------------------------
def _capsule_text(root: Path, type_name: str) -> Optional[str]:
    from lib import template_leg
    try:
        path = template_leg.capsule_path_for_type(Path(root), type_name)
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, template_leg.TemplateLegError):
        return None


def _declared(text: str) -> set:
    """The field names in the first cell of each row of the capsule's Required and Optional Frontmatter tables."""
    fields, inside = set(), False
    for line in text.splitlines():
        if line.startswith("#"):
            inside = bool(_TABLE_HEADING.match(line))
            continue
        if inside and line.startswith("|"):
            cells = line.split("|")
            if len(cells) > 2:
                fields.update(_FIELD_TOKEN.findall(cells[1]))
    return fields


def _extends(text: str) -> Optional[str]:
    match = re.search(r"^extends:\s*['\"]?([A-Za-z0-9_-]+)['\"]?\s*$", text.split("\n---", 2)[0], re.MULTILINE)
    value = match.group(1) if match else None
    return None if value in (None, "null", "None") else value


def capsule_fields(root, type_name: str) -> Optional[set]:
    """The fields `type_name`'s capsule allows (its tables and those of every capsule it extends); None when the
    capsule says any additional field is legal; an empty set when no capsule governs the type."""
    seen, fields, name = set(), set(), type_name
    while name and name not in seen:
        seen.add(name)
        text = _capsule_text(Path(root), name)
        if text is None:
            break
        if any(marker in text for marker in OPEN_EXTRAS):
            return None
        fields |= _declared(text)
        name = _extends(text)
    return fields


# ---- the shared contact scan -------------------------------------------------------------------------------
def contact_findings(type_name: str, fields: dict, sections: Optional[dict] = None) -> list:
    """[(field path, message)] at ERROR grade: B1's shared scan over every authored field and section text.
    A person's `identifiers.email_work` is the one place an address is allowed (the person type's rule)."""
    out = []
    record = dict(fields or {})
    for grade, path, message in personal_contact.scan(record, "", None, allow_email_work=(type_name == "person")):
        if grade == personal_contact.ERROR:
            out.append((path, message))
    for heading, text in (sections or {}).items():
        for grade, path, message in personal_contact.scan_text(str(text), f"sections.{heading}"):
            if grade == personal_contact.ERROR:
                out.append((path, message))
    return out


# ---- the conversion kind -----------------------------------------------------------------------------------
def validate_conversion_entries(data: dict) -> tuple:
    """([normalized entry], [refusal]): each entry's shape, before anything about the Studio is read."""
    entries = data.get("conversions")
    out, normalized = [], []
    if not isinstance(entries, list) or not entries:
        return [], [refusal("manifest", "conversions", "no-conversions",
                            "The manifest names no conversion (`conversions:` is an empty or missing list).")]
    keys, olds = {}, {}
    for index, entry in enumerate(entries):
        name = entry_name(index, entry)
        if not isinstance(entry, dict):
            out.append(refusal(name, None, "entry-not-a-mapping", f"Conversion {name} is not a mapping."))
            continue
        for key in entry:
            if key not in CONVERSION_KEYS:
                out.append(refusal(name, str(key), "unknown-field", f"`{key}` is not a conversion field "
                                   f"({', '.join(CONVERSION_KEYS)})."))
        key = entry.get("key")
        if key is not None:
            if not isinstance(key, str) or not KEY.match(key):
                out.append(refusal(name, "key", "bad-key", f"The key {key!r} is not [a-z0-9][a-z0-9_-]{{0,39}}."))
            elif key in keys:
                out.append(refusal(name, "key", "duplicate-key", f"The key {key!r} is also entry {keys[key]}'s."))
            else:
                keys[key] = name
        old = entry.get("old")
        old = str(old).strip() if isinstance(old, (str, int)) and not isinstance(old, bool) else None
        if not old or not governed_path.is_governed_uid_shape(old):   # the one admission predicate (lib/governed_path)
            out.append(refusal(name, "old", "bad-old-uid", f"`old` {entry.get('old')!r} is not a uid."))
            old = None
        elif old in olds:
            out.append(refusal(name, "old", "duplicate-old", f"{old} is also converted by entry {olds[old]}."))
        else:
            olds[old] = name
        type_name = entry.get("type")
        if not isinstance(type_name, str) or not type_name.strip():
            out.append(refusal(name, "type", "no-type", "The entry names no new type."))
            type_name = None
        fields = entry.get("fields", {})
        if not isinstance(fields, dict):
            out.append(refusal(name, "fields", "fields-not-a-mapping", "`fields` is not a mapping."))
            fields = {}
        for field, value in fields.items():
            if field in GENERATED_FIELDS:
                out.append(refusal(name, f"fields.{field}", "generated-field",
                                   f"`{field}` is generated (by the minter, route 2 or the batch scope), never authored."))
            elif field in ("status", "state") and str(value) in TERMINAL_VALUES:
                out.append(refusal(name, f"fields.{field}", "status-above-ceiling",
                                   f"A converted record is born current; `{field}: {value}` is refused."))
        sections = entry.get("sections", {})
        if not isinstance(sections, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                     for k, v in sections.items()):
            out.append(refusal(name, "sections", "sections-not-text", "`sections` maps a heading to its text."))
            sections = {}
        normalized.append({"entry": name, "key": key if isinstance(key, str) else None, "old": old,
                           "type": type_name.strip() if type_name else None,
                           "fields": json.loads(json.dumps(fields, default=str)),
                           "sections": dict(sections)})
    return normalized, out


def validate_cases(data: dict) -> tuple:
    """([[question, name]], [refusal]) for the optional extra people-tool questions."""
    cases = data.get("cases", [])
    out, normalized = [], []
    if not isinstance(cases, list):
        return [], [refusal("cases", None, "cases-not-a-list", "`cases` is a list of [question, name] pairs.")]
    for index, case in enumerate(cases):
        if (not isinstance(case, list) or len(case) != 2 or case[0] not in CASE_QUESTIONS
                or not isinstance(case[1], str) or not case[1].strip()):
            out.append(refusal("cases", f"cases[{index}]", "bad-case",
                               f"Case {case!r} is not [question, name] with a question of {', '.join(CASE_QUESTIONS)}."))
            continue
        normalized.append([case[0], case[1].strip()])
    return normalized, out


def digest(snapshot) -> str:
    """The sha256 of a normalized snapshot, as a receipt records it."""
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


# ---- the extraction kind: AC1's ceiling (leg 1); AC3's checks join validate_extraction in plan ---------------
#: The entry sections of an extraction manifest and what each entry is.
EXTRACTION_SECTIONS = ("parties", "interactions", "tasks")
PARTY_TYPES = ("person", "company")
#: AC1: the one level a draft claims, on the record and on every item.
CEILING_LEVEL = "unverified"
#: AC1: the status each drafted type is born at, and may not be drafted above.
CEILING_STATUS = {"person": "proposed", "company": "proposed", "interaction": "active", "task": "new"}
#: AC1: the fields of a confirmation, never drafted (on the record or in an item).
CONFIRMED_FIELDS = ("confirmed_by", "confirmed_on", "confirmed_source")
#: The item lists that carry a level, by type: every item is capped too ("fact items included", Metis concurs).
LEVELLED_ITEMS = {"person": ("facts", "affiliations", "relationship_owners"),
                  "company": ("facts", "roles", "relationship_owners"),
                  "interaction": (), "task": ()}
#: The generated envelope, by type (AC15; Metis's 1879: metadata a draft may not author, NOT inferences): the
#: minter's, the template's, the batch's, route 2's and the merge's fields; a party's title and principal (from
#: its name and identity); an interaction's type (its section says it). A party authors its own `type`.
EXTRACTION_GENERATED = {
    "person": frozenset((GENERATED_FIELDS - {"type"}) | {"title", "principal", "member_of"}),
    "company": frozenset((GENERATED_FIELDS - {"type"}) | {"title", "principal", "member_of"}),
    "interaction": frozenset(GENERATED_FIELDS | {"member_of"}),
    # A task's `requested_by` is the batch's principal on every task, never authored (ruling of f015084d94a3 at 175);
    # its `member_of` is the minter's. `requested_of`, `owner` and `refs` are authored, by reference.
    "task": frozenset(GENERATED_FIELDS | {"member_of", "requested_by"}),
}
#: AC1's "any inferred field", CLOSED (rulings 8 and 5 of f015084d94a3): a field is here only when its capsule says
#: its value is computed from other records or from the index. Ruling 5's test over the person, company and
#: interaction capsules (92 fields: 29, 29 and 34) found none, so the one row is pronouns without a byte-equal quote
#: (ruling 2). A field outside it is never refused as inferred (AC3 may refuse it as unknown). `principal_uid` is not
#: here: it makes a person an authority for the principal's acts, which a draft cannot grant, so it is refused under
#: the ceiling (ruling 11, its reason corrected), and verify's envelope (AC15) does not expect it on a drafted record.
INFERRED_FIELDS = {
    ("person", "pronouns"): (
        "pronouns are a sourced fact, never inferred from a name (person capsule, rule 6): a draft states them only "
        "as a quote byte-equal to its source's text, and anything else is an inference"),
}
#: An inferred field a draft may hold when, and only when, it quotes its source byte for byte.
QUOTED_FIELDS = frozenset({("person", "pronouns")})


def quoted_in_source(value, source_text) -> bool:
    """Whether `value` is {quote, source} and the quote is byte-equal to text its source holds (source_text(uid)
    is that source's text, or None when it holds none)."""
    if not isinstance(value, dict) or source_text is None:
        return False
    quote, source = value.get("quote"), value.get("source")
    if not isinstance(quote, str) or not quote.strip() or not isinstance(source, str):
        return False
    text = source_text(source)
    return isinstance(text, str) and quote in text


def ceiling_refusals(name: str, kind: str, entry: dict) -> list:
    """AC1's ceiling over one entry: status, levels (the record's and every item's) and confirmations."""
    out = []
    status = entry.get("status")
    if status is not None and status != CEILING_STATUS[kind]:
        out.append(refusal(name, "status", "status-above-ceiling",
                           f"A drafted {kind} is born `{CEILING_STATUS[kind]}`; `status: {status}` is the principal's "
                           f"later act, never a draft's."))
    state = entry.get("state")
    if state is not None and str(state) in TERMINAL_VALUES:     # the rule drafts share with conversion
        out.append(refusal(name, "state", "status-above-ceiling",
                           f"A drafted {kind} is born current; `state: {state}` is refused."))
    level = entry.get("level")
    if level is not None and level != CEILING_LEVEL:
        out.append(refusal(name, "level", "level-above-ceiling",
                           f"A draft claims no level above `{CEILING_LEVEL}`; `level: {level}` is raised only by the "
                           f"principal's review (tropo-curate.py confirm)."))
    for field in CONFIRMED_FIELDS:
        if field in entry:
            out.append(refusal(name, field, "confirmed-field",
                               f"`{field}` records a principal's confirmation, which a draft never makes."))
    if kind == "person" and "principal_uid" in entry:
        # Ruling 11, its reason corrected (f015084d94a3): neither generated (the minter does not write it) nor inferred
        # (nobody computes it). It is what turns a person record from a contact into an authority for the principal's
        # acts (lib/interaction_checks.make_confirmer, lib/curation.principal_uid_of), and a draft cannot grant that.
        # Presence is authoring: the key with no value is refused too.
        out.append(refusal(name, "principal_uid", "principal-link",
                           "`principal_uid` makes a person an authority for the principal's acts (it is what lets a "
                           "person record confirm or merge as the principal), and a draft cannot grant that; the link "
                           "is added to the record by hand after review. Leave it out."))
    for field in LEVELLED_ITEMS[kind]:
        items = entry.get(field)
        for index, item in enumerate(items if isinstance(items, list) else []):
            if not isinstance(item, dict):
                continue
            if item.get("level") is not None and item.get("level") != CEILING_LEVEL:
                out.append(refusal(name, f"{field}[{index}].level", "level-above-ceiling",
                                   f"A draft claims no level above `{CEILING_LEVEL}`; `{field}[{index}].level: "
                                   f"{item.get('level')}` is raised only by the principal's review."))
            for confirmed in CONFIRMED_FIELDS:
                if confirmed in item:
                    out.append(refusal(name, f"{field}[{index}].{confirmed}", "confirmed-field",
                                       f"`{confirmed}` records a principal's confirmation, which a draft never makes."))
    return out


def summary_basis_refusals(name: str, kind: str, entry: dict) -> list:
    """AC1's "a summary-basis source can never be marked sourced", the check of its own: an interaction whose source
    is a summary written afterwards and whose level is `sourced`. The ceiling refuses any level above `unverified`
    whatever the basis, so this reason would otherwise go unnamed (the interaction capsule's
    `interaction-summary-not-sourced` is not run over an entry plan has already refused); here it is named, under its
    own code, beside the ceiling's."""
    source = entry.get("source")
    if kind == "interaction" and isinstance(source, dict) and source.get("basis") == "summary" \
            and entry.get("level") == "sourced":
        return [refusal(name, "level", "summary-basis-sourced",
                        "The source is a summary written afterwards, and a summary of items not held is never "
                        "`sourced` (the interaction capsule's interaction-summary-not-sourced): a draft leaves it "
                        "`unverified` and the principal raises it by review.")]
    return []


def authored_field_refusals(name: str, kind: str, entry: dict, source_text=None) -> list:
    """The generated envelope, never authored; the closed table of inferred fields, refused as inferred unless a
    quoted field quotes its source byte for byte."""
    out = []
    for field in entry:
        if field in EXTRACTION_GENERATED[kind]:
            out.append(refusal(name, field, "generated-field",
                               f"`{field}` is generated (by the minter, the template, the batch, route 2 or the "
                               f"principal's merge), never authored by a draft."))
        elif (kind, field) in INFERRED_FIELDS and not ((kind, field) in QUOTED_FIELDS
                                                       and quoted_in_source(entry.get(field), source_text)):
            out.append(refusal(name, field, "inferred-field",
                               f"`{field}` would be an inference: {INFERRED_FIELDS[(kind, field)]}."))
    return out


# ---- AC3: the checks plan adds (whole batch, nothing written; rulings 1 and 6 of f015084d94a3) -----------------
#: The fields an entry carries for the manifest's own sake: `key` names it, `review` is the agent's notes for the
#: principal (never written to a record), a person's `pronouns` is drafted as a quoted fact.
MANIFEST_ONLY = {"person": frozenset({"key", "review", "pronouns"}), "company": frozenset({"key", "review"}),
                 "interaction": frozenset({"key", "review"}),
                 # a task's commitment text and its source are written into its body and its `refs`, not as fields
                 "task": frozenset({"key", "review", "text", "source"})}
#: The task capsule (locked, 4.10) does not list `refs` or `extraction_scope`, yet 430 and 441 of this Studio's 1,122
#: tasks carry them and the people tool reads a task's `refs`; a drafted task's `refs` is therefore legal, and plan's
#: unknown-field check is told so here (the capsule is not changed).
TASK_EXTRA_FIELDS = frozenset({"refs"})
#: The task capsule's title limit.
TASK_TITLE_LIMIT = 120
#: AC3's date shapes: YYYY-MM-DD, YYYY-MM or YYYY (a partial date stays partial), or null with a note.
DATE_SHAPE = re.compile(r"^[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?$")
#: The date fields of an item, and the note a null one needs.
ITEM_DATE_FIELDS = ("as_of", "since", "declared_on")
#: The item lists whose items cite a `source`.
SOURCE_ITEM_LISTS = ("facts", "affiliations", "roles", "relationship_owners")
SYMBOL = re.compile(r"^@(?P<key>[a-z0-9][a-z0-9_-]{0,39})$")


class DraftStudio:
    """What plan reads of a Studio for AC3: its governed records (the index's rows, current and archive), B3's
    resolver over its people and companies, each type's capsule fields, and a source's text through the Studio's
    body reader. The tool builds it (lib/people_index, lib/people_resolve, lib/orient_stage_c); this file only
    asks it questions, and nothing here writes."""

    def __init__(self, root, records: dict, resolver, source_text, fm_of=None) -> None:
        self.root = Path(root)
        self.records = records
        self.resolver = resolver
        self.source_text = source_text
        #: a governed record's frontmatter (the type checks' `source_fm`), or None
        self.fm_of = fm_of or (lambda _uid: None)
        self._fields: dict = {}

    def governed(self, uid) -> bool:
        return isinstance(uid, str) and uid in self.records

    def human_principal(self, label) -> Optional[str]:
        """The uid of the human principal `label` (a slug or a uid) names, or None: through the Studio's one principal
        resolver, never restated here: B2's rule (`curation.principal_act_refusal`, which is
        `interaction_checks.make_confirmer`) says whether it is a human principal, and `curation.principal_uid_of`
        says which principal record it stands for (AC5, R1)."""
        from lib import curation
        if curation.principal_act_refusal(self.root, label) is not None:
            return None
        return curation.principal_uid_of(self.root, str(label).strip(), self.fm_of)

    def fields(self, kind: str) -> Optional[set]:
        if kind not in self._fields:
            self._fields[kind] = capsule_fields(self.root, kind)
        return self._fields[kind]


def date_refusals(name: str, kind: str, entry: dict) -> list:
    """Every date as written: one of AC3's shapes and a real date, or null with its note."""
    out = []

    def check(path: str, value, noted: bool, note: str) -> None:
        if value is None:
            if not noted:
                out.append(refusal(name, path, "bad-date", f"`{path}` is null with no `{note}` saying why."))
            return
        if isinstance(value, datetime.date):
            value = value.isoformat()
        elif isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or not DATE_SHAPE.match(value) or not _real_date(value):
            out.append(refusal(name, path, "bad-date", f"`{path}` {value!r} is not YYYY-MM-DD, YYYY-MM or YYYY "
                               f"(a partial date stays partial, never a first day), or null with a note."))

    if kind == "interaction" and "occurred" in entry:
        check("occurred", entry.get("occurred"), bool(entry.get("occurred_note")), "occurred_note")
    for field in LEVELLED_ITEMS[kind]:
        for index, item in enumerate(_items(entry, field)):
            for date_field in ITEM_DATE_FIELDS:
                if isinstance(item, dict) and date_field in item:
                    check(f"{field}[{index}].{date_field}", item.get(date_field), bool(item.get("note")), "note")
    sources = entry.get("identifier_sources")
    sources = sources if isinstance(sources, dict) else {}
    for key, sibling in sources.items():
        if isinstance(sibling, dict) and sibling.get("as_of") is not None:
            check(f"identifier_sources.{key}.as_of", sibling.get("as_of"), True, "")
    exempt = identifier_date_exceptions(kind)
    ids = entry.get("identifiers")
    for key in (ids if isinstance(ids, dict) else {}):
        if key in exempt:
            continue                 # the type's own exceptions, neither widened nor narrowed
        sibling = sources.get(key)
        if isinstance(sibling, dict) and sibling.get("as_of") is None:     # left out, or null
            # Ruling 6 as corrected: the person and company capsules' check 9 require the sibling to carry
            # `source`, `issuer` and `as_of`, and nothing can carry a note: an identifier without its date is
            # refused. (An identifier with no sibling at all is the type's check 9, run by ruling 10.)
            out.append(refusal(name, f"identifier_sources.{key}.as_of", "identifier-without-date",
                               f"The identifier `{key}` has no date: its source must state the date it shows the "
                               f"identifier as of (the capsule's check 9 requires source, issuer and as_of), and "
                               f"this tool supplies no date of any kind. Give the date the source itself states, or "
                               f"take the identifier out of the draft and write it in that entry's review text; until "
                               f"then it is in the source and the manifest's review text only."))
    return out


def identifier_date_exceptions(kind: str) -> frozenset:
    """The identifier keys whose source the type's own check 9 does not require to be complete (ruling 6, Metis
    G153's 1906 precision: extraction neither widens nor narrows them): the person check's two legacy keys, which
    only warn, and the company check's grandfathered keys (its email_domain). Read from those checks, never copied."""
    if kind == "person":
        from lib import person_checks
        return frozenset(person_checks.ZERO_ONE_ID_KEYS)
    if kind == "company":
        from lib import company_checks
        return frozenset(company_checks.GRANDFATHERED_ID_KEYS)
    return frozenset()


def _items(entry: dict, field: str) -> list:
    """An entry's item list, or none when the field is absent or not a list."""
    items = entry.get(field)
    return items if isinstance(items, list) else []


def _real_date(text: str) -> bool:
    try:
        if len(text) == 10:
            datetime.date.fromisoformat(text)
        elif len(text) == 7:
            return 1 <= int(text[5:7]) <= 12
        return True
    except ValueError:
        return False


def contact_refusals(name: str, kind: str, entry: dict) -> list:
    """B1's shared scan over every authored field of the entry, the review included (it goes into the receipt)."""
    fields = {k: v for k, v in entry.items() if k != "key"}
    return [refusal(name, path.replace(" (key)", ""), "contact-detail",
                    f"{message}: a contact detail is never drafted; it stays in the source.")
            for path, message in contact_findings(kind, fields)]


def source_refs(kind: str, entry: dict):
    """(path, uid) for every source an entry cites."""
    for field in SOURCE_ITEM_LISTS:
        for index, item in enumerate(_items(entry, field)):
            if isinstance(item, dict) and item.get("source") is not None:
                yield f"{field}[{index}].source", item.get("source")
    source = entry.get("source")
    if kind == "interaction" and isinstance(source, dict) and source.get("uid") is not None:
        yield "source.uid", source.get("uid")
    if kind == "task" and source is not None:           # a task's one source (AC5): a governed record, or refused
        yield "source", source
    sources = entry.get("identifier_sources")
    for key, sibling in (sources.items() if isinstance(sources, dict) else []):
        if isinstance(sibling, dict) and sibling.get("source") is not None:
            yield f"identifier_sources.{key}.source", sibling.get("source")
    pronouns = entry.get("pronouns")
    if isinstance(pronouns, dict) and pronouns.get("source") is not None:
        yield "pronouns.source", pronouns.get("source")


def source_list_refusals(sources, studio) -> list:
    """The manifest's `sources`: a list of governed records (checked against the index when plan passes it)."""
    if sources is None:
        return []
    if not isinstance(sources, list):
        return [refusal("sources", None, "sources-not-a-list", "`sources` is a list of governed source uids.")]
    if studio is None:
        return []
    return [refusal("sources", f"sources[{index}]", "source-not-governed",
                    f"{uid!r} is not a governed record of this Studio (the index holds no row for it): a draft is "
                    f"read from governed sources only.")
            for index, uid in enumerate(sources) if not studio.governed(uid)]


def studio_refusals(name: str, kind: str, entry: dict, studio) -> list:
    """AC3's checks that read the Studio: an unknown field, a source that is not a governed record, and a
    duplicate of an existing record by shared identifier (reported AMBIGUOUS, never merged)."""
    out = []
    allowed = studio.fields(kind)
    if allowed is not None:
        known = (set(allowed) | MANIFEST_ONLY[kind] | EXTRACTION_GENERATED[kind] | set(CONFIRMED_FIELDS)
                 | {field for (of, field) in INFERRED_FIELDS if of == kind}
                 | (TASK_EXTRA_FIELDS if kind == "task" else set()))
        for field in entry:
            if field not in known:
                out.append(refusal(name, str(field), "unknown-field",
                                   f"`{field}` is not a field a drafted {kind} carries (its capsule's fields, and the "
                                   f"manifest's own: {', '.join(sorted(MANIFEST_ONLY[kind]))})."))
    for path, uid in source_refs(kind, entry):
        if not studio.governed(uid):
            out.append(refusal(name, path, "source-not-governed",
                               f"{uid!r} is not a governed record of this Studio (the index holds no row for it): a "
                               f"draft cites governed sources only."))
    if kind in PARTY_TYPES:
        out += identifier_refusals(name, entry, studio)
    return out


def identifier_refusals(name: str, entry: dict, studio) -> list:
    """A drafted identifier an existing record already holds (B3's identifier map, any key): the draft may be
    that party, so it is reported AMBIGUOUS with each holder and refused; nothing is ever merged."""
    out = []
    ids = entry.get("identifiers")
    for key, value in (ids.items() if isinstance(ids, dict) else []):
        for raw in (value if isinstance(value, list) else [value]):
            if not isinstance(raw, (str, int)) or isinstance(raw, bool) or not str(raw).strip():
                continue
            answer = studio.resolver.resolve(str(raw))
            holders = [m for m in answer.matches
                       if m.identifier or str(m.basis).startswith("shares identifier")]
            if not holders:
                continue
            item = refusal(name, f"identifiers.{key}", "duplicate-by-identifier",
                           f"{key} {raw!r} is already held by {', '.join(f'{m.name} ({m.uid})' for m in holders)}: "
                           f"the draft may be the same party, so it is reported AMBIGUOUS and never merged. Leave the "
                           f"identifier out and say so in the review, for the principal to decide.")
            item["status"] = "AMBIGUOUS"
            item["holders"] = [{"uid": m.uid, "name": m.name, "basis": m.basis} for m in holders]
            out.append(item)
    return out


def _symbol_refusals(name: str, path: str, value: str, keys: dict, kinds: tuple) -> list:
    match = SYMBOL.match(value)
    if match is None:
        return [refusal(name, path, "bad-party-reference", f"{value!r} is not @<key> ([a-z0-9][a-z0-9_-]{{0,39}}).")]
    key = match.group("key")
    if key not in keys:
        return [refusal(name, path, "unknown-key", f"@{key} names no entry of this manifest.")]
    section, kind = keys[key]
    if kind not in kinds:
        return [refusal(name, path, "wrong-kind-key",
                        f"@{key} names a {kind} ({section}), and only a {' or '.join(kinds)} can stand here.")]
    return []


def three_way(studio, query) -> dict:
    """B3's resolver on one name: linked only on MATCH (ruling 1); the candidates kept for the principal's review."""
    answer = studio.resolver.resolve(query)
    linked = answer.status == "MATCH"
    return {"status": answer.status, "party": answer.matches[0].uid if linked and answer.matches else None,
            "candidates": [{"uid": m.uid, "name": m.name, "basis": m.basis} for m in answer.matches]}


def party_names(data: dict) -> dict:
    """{folded name: [{key, name}]}: the names and aliases of the parties drafted in this batch, for the review
    column's hint (ruling 7: inside a batch only @key links; a name equal to a drafted party is a hint, never a link)."""
    from lib.people_resolve import fold
    out: dict = {}
    entries = data.get("parties")
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str):
            continue
        aliases = entry.get("aliases")
        labels = [entry.get("name")] + (list(aliases) if isinstance(aliases, list) else [])
        for label in labels:
            folded = fold(label) if isinstance(label, str) else ""
            hint = {"key": entry["key"], "name": entry.get("name")}
            if folded and hint not in out.setdefault(folded, []):
                out[folded].append(hint)
    return out


def same_batch_hints(query, batch_names: Optional[dict]) -> list:
    """The parties of this batch that carry `query` as their name or an alias (folded as B3 folds names)."""
    if not batch_names or not isinstance(query, str):
        return []
    from lib.people_resolve import fold
    return [dict(hint) for hint in batch_names.get(fold(query), [])]


def participant_refusals(name: str, entry: dict, keys: dict, studio, batch_names: Optional[dict] = None) -> tuple:
    """([refusal], [resolution row], participants as drafted) for one interaction. A group carrying any `party` is
    refused (ruling 9: the interaction capsule's check 9, "a group has `party: null`"). An `@<key>` is symbolic and
    never resolved; a uid is checked against the index and must be the MATCH of the participant's name (ruling 1);
    a participant is resolved by its own written name: linked on MATCH, otherwise left null with the name kept and
    listed with its candidates. A bare name in `party` is a proposal (ruling 8): resolved too, and the link stands
    only when it MATCHes the same record as the written name; it shows in the review column either way. When a party
    of this batch carries the name, a hint names its key in the review column (ruling 7), never a link; a group is
    not a party."""
    out, rows, drafted = [], [], []
    parts = entry.get("participants")
    if not isinstance(parts, list):
        return out, rows, parts
    for index, item in enumerate(parts):
        at = f"participants[{index}]"
        if not isinstance(item, dict):
            drafted.append(item)
            continue
        item = dict(item)
        written, party = item.get("name"), item.get("party")
        row = {"entry": name, "at": at, "name": written, "role": item.get("role"), "resolution": None,
               "party": None, "candidates": [], "same_batch": [], "proposed": None}
        if item.get("group") and party is not None:
            out.append(refusal(name, f"{at}.party", "group-with-a-party",
                               f"A group is not one party, and the interaction capsule's check 9 says \"a group has "
                               f"`party: null`\"; this group carries {party!r}. Leave `party` out of the group, and "
                               f"draft any member as a participant of their own."))
            row["resolution"] = "group"
            drafted.append(item)
            rows.append(row)
            continue
        if isinstance(party, str) and party.startswith("@"):
            out += _symbol_refusals(name, f"{at}.party", party, keys, PARTY_TYPES)
            row.update(resolution="symbolic", party=party)
        elif party is not None and not isinstance(party, str):
            out.append(refusal(name, f"{at}.party", "bad-party-reference",
                               f"{party!r} is neither a uid in the index nor an @<key> of this manifest."))
        elif item.get("group") and party is None:
            row["resolution"] = "group"
        elif studio is None:
            row["resolution"] = "not resolved: no Studio"
        elif party is not None and governed_path.is_governed_uid_shape(party):
            if not studio.governed(party):
                out.append(refusal(name, f"{at}.party", "bad-party-reference",
                                   f"{party} is neither a uid in the index nor an @<key> of this manifest."))
            else:
                answer = three_way(studio, written)
                if answer["party"] != party:
                    out.append(refusal(name, f"{at}.party", "party-not-matched",
                                       f"{written!r} resolves {answer['status']}"
                                       + (f" to {answer['party']}" if answer["party"] else "")
                                       + f", not to {party}: a uid beside a name that does not resolve to it is a guess "
                                       f"presented as a link. Leave `party` out, and the plan resolves the name."))
                row.update(resolution=answer["status"], party=party, candidates=answer["candidates"])
        else:
            # Ruling 8 (f015084d94a3): the resolver is asked about the participant's own WRITTEN name. A bare name in
            # `party` is the drafter's proposal: it is resolved too, and a link is made only when both resolve MATCH
            # to the same record; otherwise `party` stays null and the proposal shows in the review column.
            answer_written = three_way(studio, written)
            proposal = three_way(studio, party) if isinstance(party, str) else None
            hints = same_batch_hints(written, batch_names)
            hints += [hint for hint in same_batch_hints(party, batch_names) if hint not in hints]
            linked = answer_written["party"]
            if proposal is not None and proposal["party"] != linked:
                linked = None
            item["party"] = linked
            row.update(resolution=answer_written["status"], party=linked, candidates=answer_written["candidates"],
                       same_batch=hints)
            if proposal is not None:
                row["proposed"] = {"name": party, "resolution": proposal["status"], "party": proposal["party"],
                                   "candidates": proposal["candidates"], "linked": linked is not None}
        drafted.append(item)
        rows.append(row)
    return out, rows, drafted


def owner_refusals(name: str, kind: str, entry: dict, keys: dict, studio) -> tuple:
    """([refusal], [(path, @key)]) for a party's relationship owners: each a person's uid in the index or the
    @<key> of a person of this manifest."""
    out, symbols = [], []
    items = entry.get("relationship_owners")
    for index, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict) or "owner" not in item:
            continue
        path, owner = f"relationship_owners[{index}].owner", item.get("owner")
        if isinstance(owner, str) and owner.startswith("@"):
            found = _symbol_refusals(name, path, owner, keys, ("person",))
            out += found
            if not found:
                symbols.append((path, SYMBOL.match(owner).group("key")))
        elif not isinstance(owner, str) or not governed_path.is_governed_uid_shape(owner):
            out.append(refusal(name, path, "bad-party-reference",
                               f"{owner!r} is neither a person's uid nor an @<key> of this manifest."))
        elif studio is not None and not studio.governed(owner):
            out.append(refusal(name, path, "bad-party-reference",
                               f"{owner} is neither a uid in the index nor an @<key> of this manifest."))
    return out, symbols


def _reference_refusals(name: str, path: str, value, keys: dict, kinds: tuple, studio) -> list:
    """One reference of a task (`refs[i]`, `requested_of`, `owner`): an @<key> naming an entry of one of `kinds`, or a
    uid the index holds. A bare name is never a reference and is never sent to the resolver (nothing is assigned by
    guess)."""
    if isinstance(value, str) and value.startswith("@"):
        return _symbol_refusals(name, path, value, keys, kinds)
    if not isinstance(value, str) or not governed_path.is_governed_uid_shape(value):
        return [refusal(name, path, "bad-party-reference",
                        f"{value!r} is neither a uid in the index nor an @<key> of this manifest: a task names who "
                        f"it concerns by reference, never by a name.")]
    if studio is not None and not studio.governed(value):
        return [refusal(name, path, "bad-party-reference",
                        f"{value} is neither a uid in the index nor an @<key> of this manifest.")]
    return []


def _uid_kind_refusals(name: str, path: str, value, studio) -> list:
    """A uid named as a task's `requested_of` or `owner` is the uid of an entity: a person or a company record, or a
    human principal (the recipient of a task whose entry names nobody, so naming that principal outright is as valid).
    The index holding the uid is not enough (Argus 3347, Metis 1999's uid-kind pair): a note, an interaction, a task or an
    agent principal is refused, naming the kind it is. An @<key> is checked by `_symbol_refusals`, not here."""
    if studio is None or not isinstance(value, str) or value.startswith("@"):
        return []
    kind = (studio.fm_of(value) or {}).get("type")
    if kind in PARTY_TYPES or studio.human_principal(value) is not None:
        return []
    return [refusal(name, path, "not-an-entity",
                    f"{value} is {('a ' + str(kind)) if kind else 'a record of no type'}, not a person, a company or a human "
                    f"principal: a task is asked of, and owned by, one of them.")]


def task_refusals(name: str, entry: dict, keys: dict, studio) -> list:
    """AC5, what plan checks of one drafted task beyond the checks every entry meets: a title (the task capsule's
    limit), the commitment's own words in `text`, and its source (a task is never created without one: the shared
    source check then refuses a record the Studio does not hold); `refs` a non-empty list naming the interaction and
    each party, an @<key> of this manifest or a uid the index holds; `requested_of` and `owner`, when the entry names
    one, a person or a company by the same two kinds of reference, never a bare name. `requested_by` is the batch's
    principal and is refused as authored (it is generated: EXTRACTION_GENERATED)."""
    out = []
    title = entry.get("title")
    if not isinstance(title, str) or not title.strip():
        out.append(refusal(name, "title", "task-without-title", "A drafted task carries the title it is minted with."))
    elif len(title) > TASK_TITLE_LIMIT:
        out.append(refusal(name, "title", "title-too-long", f"A task's title is at most {TASK_TITLE_LIMIT} characters "
                                                           f"(the task capsule's limit); this one is {len(title)}."))
    text = entry.get("text")
    if not isinstance(text, str) or not text.strip():
        out.append(refusal(name, "text", "task-without-text", "A drafted task carries the commitment's own words in "
                                                            "`text`; it is what the task asks."))
    source = entry.get("source")
    if not isinstance(source, str) or not governed_path.is_governed_uid_shape(source):
        out.append(refusal(name, "source", "task-without-source",
                           "A task is never created without its source: `source` is the uid of the governed record "
                           "the commitment was found in."))
    refs = entry.get("refs")
    if not isinstance(refs, list) or not refs:
        out.append(refusal(name, "refs", "task-without-refs",
                           "A drafted task's `refs` name the interaction and each party it concerns (an @<key> of "
                           "this manifest or a uid the index holds)."))
    else:
        for index, ref in enumerate(refs):
            out += _reference_refusals(name, f"refs[{index}]", ref, keys, ("person", "company", "interaction"), studio)
    for field in ("requested_of", "owner"):
        if entry.get(field) is not None:
            found = _reference_refusals(name, field, entry.get(field), keys, ("person", "company"), studio)
            out += found
            if not found:
                out += _uid_kind_refusals(name, field, entry.get(field), studio)
    return out


def cycle_refusals(edges: dict) -> list:
    """A reference that leads back to the entry holding it cannot be minted in any order: each is refused."""
    def reaches(start: str, goal: str) -> bool:
        seen, stack = set(), [start]
        while stack:
            node = stack.pop()
            if node == goal:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(target for _path, target in edges.get(node, []))
        return False

    return [refusal(source, path, "reference-cycle",
                    f"@{target} leads back to {source}: references inside one batch may not form a cycle.")
            for source, refs in edges.items() for path, target in refs if reaches(target, source)]


def entry_keys(data: dict) -> tuple:
    """({key: (section, kind)}, [refusal]): every entry's key, its shape and uniqueness (AC3), before any reference
    is read, so an @<key> may name an entry further down."""
    keys, out = {}, []
    for section in ("parties", "interactions", "tasks"):
        entries = data.get(section)
        for index, entry in enumerate(entries if isinstance(entries, list) else []):
            if not isinstance(entry, dict):
                continue
            name, key = entry_name(index, entry), entry.get("key")
            if not isinstance(key, str) or not KEY.match(key):
                out.append(refusal(name, "key", "bad-key", f"The key {key!r} is not [a-z0-9][a-z0-9_-]{{0,39}}."))
            elif key in keys:
                out.append(refusal(name, "key", "duplicate-key",
                                   f"The key {key!r} is also used by an entry of {keys[key][0]}."))
            else:
                keys[key] = (section, _entry_kind(section, entry))
    return keys, out


# ---- ruling 10: whatever apply's type checks would refuse, plan refuses first --------------------------------
#: The type check families apply runs on a drafted record, by type (each module's own check_record: no copy).
TYPE_CHECK_FAMILIES = {"person": "person_checks", "company": "company_checks", "interaction": "interaction_checks"}
#: What cannot run before apply, and why (plan's help says it in one line).
NOT_BEFORE_APPLY = ("the template tier of tropo-check-one (placeholder survival, sections present, stray mint token, "
                    "body readable) reads the file the minter renders and apply fills, which plan does not write")


def _stand_ins(drafted: list, studio) -> dict:
    """{key: uid}: an in-memory stand-in for the uid apply will mint, one per entry, uid-shaped and held by no
    record of this Studio; never minted, never written, never printed (a message naming one names the @key)."""
    out, n = {}, 0
    for entry in drafted:
        if not entry.get("key"):
            continue
        while True:
            n += 1
            uid = f"{n:012x}"
            if not studio.governed(uid):
                break
        out[entry["key"]] = uid
    return out


def _substituted(fields: dict, stand_ins: dict) -> dict:
    """The fields with each @<key> replaced by its entry's stand-in, as apply replaces it by the minted uid."""
    def swap(value):
        match = SYMBOL.match(value) if isinstance(value, str) else None
        return stand_ins.get(match.group("key"), value) if match else value
    out = json.loads(json.dumps(fields, default=str))
    for part in out.get("participants") or []:
        if isinstance(part, dict) and "party" in part:
            part["party"] = swap(part["party"])
    for owner in out.get("relationship_owners") or []:
        if isinstance(owner, dict) and "owner" in owner:
            owner["owner"] = swap(owner["owner"])
    for field in ("requested_of", "owner"):                 # a task's recipient and owner, when it names one by @key
        if isinstance(out.get(field), str):
            out[field] = swap(out[field])
    if isinstance(out.get("refs"), list):                    # a task's refs
        out["refs"] = [swap(item) for item in out["refs"]]
    return out


def title_of(entry: dict) -> str:
    """The title the minter stamps (--title): a party's name; an interaction's title, else its summary."""
    fields = entry["fields"]
    title = fields.get("name") if entry["type"] in PARTY_TYPES else (fields.get("title") or fields.get("summary"))
    return str(title or entry.get("key"))


def fill_frontmatter(fm: dict, entry: dict, uids: dict) -> dict:
    """THE FILL, shared by plan (over the in-memory stamp) and apply (over the file the minter wrote): the drafted
    fields over the stamped envelope, each @key replaced by the uid minted (or standing in) for it, the manifest's
    own fields left out, a person's quoted pronouns drafted as an unverified fact citing their source, and the
    batch's scope."""
    kind, out = entry["type"], dict(fm)
    for field, value in _substituted(entry["fields"], uids).items():
        if field not in MANIFEST_ONLY[kind]:
            out[field] = value
    pronouns = entry["fields"].get("pronouns")
    if kind == "person" and isinstance(pronouns, dict):
        facts = list(out.get("facts") or [])
        facts.append({"text": str(pronouns.get("quote")), "level": CEILING_LEVEL, "source": pronouns.get("source"),
                      "as_of": None, "note": "pronouns, quoted from the source byte for byte"})
        out["facts"] = facts
    out["extraction_scope"] = entry["extraction_scope"]
    return out


# ---- the link to a cited record (task f015f33ce70d) ------------------------------------------------------------
class AmbiguousLink(Exception):
    """More than one file in vault/files claims a record the draft links (a half-done rename). A link names one file,
    so none is written: the draft is refused and verify refuses, each naming every claimant."""

    def __init__(self, uid: str, names: list) -> None:
        self.uid, self.names = uid, sorted(names)
        super().__init__(f"{len(self.names)} files claim record {uid}: {', '.join(self.names)}; a link names one "
                         f"file, and a guess between them is never written. Keep the one that is the record and set "
                         f"the other aside, then run this again.")


class SourceLinks:
    """THE LINK HELPER (task f015f33ce70d): `links(uid)` is the file name a drafted record links for the governed
    record `uid`, the file as it is named TODAY, which is how the readable-filenames switch stood when that record was
    minted, never how it stands now (a record minted with the switch on keeps `<slug>-<uid>.md` after it is turned
    off; a bare one keeps `<uid>.md` after it is turned on). The draft (`body_sections`: plan in memory, apply's fill)
    and verify (its own reading of a task's Intent, and its byte-for-byte comparison) all name a link through it.

    The file on disk decides, through the Studio's one resolver (`governed_path.resolve_governed_path`, home
    vault/files, the folder a drafted record is written to and links from: every candidate frontmatter-verified). Two
    files claiming the uid raise AmbiguousLink naming both: never a guess. No file in vault/files (a record kept in
    another governed home, such as vault/playbooks, or none at all): `<uid>.md`, the bytes the draft always wrote, so
    such a link is exactly what it was before this helper. A bare record is linked byte for byte as it always was, in
    either switch state, archived or not (archiving changes a record's state, never its file). The index row's `path`
    is not consulted: a row can only name a file that is in vault/files (the resolver finds it) or one that is not
    (the link stays as it was)."""

    def __init__(self, root) -> None:
        self.root = Path(root)
        self._named: dict = {}

    def __call__(self, uid: str) -> str:
        if uid not in self._named:
            self._named[uid] = self._target(uid)
        return self._named[uid]

    def _target(self, uid: str) -> str:
        try:
            found = governed_path.resolve_governed_path(uid, self.root, home="vault/files")
        except governed_path.AmbiguousGovernedPath:
            raise AmbiguousLink(uid, self._claimants(uid)) from None
        except governed_path.UnsafeGovernedPath:
            found = None                  # not a uid: no file can carry it, so it is linked as it always was
        return Path(found).name if found is not None else f"{uid}.md"

    def _claimants(self, uid: str) -> list:
        """The names of every file in vault/files that carries `uid` in its name and declares it."""
        files = self.root / "vault" / "files"
        return [path.name for path in sorted(files.glob(f"*{uid}.md"))
                if (path.name == f"{uid}.md" or path.name.endswith(f"-{uid}.md"))
                and governed_path._frontmatter_uid(path) == uid]


def linked_refs(kind: str, fields: dict) -> list:
    """[(path, uid)] of every record a drafted record's body links, in the order it lists them, each uid once: each
    source it cites and, for an interaction, each linked participant."""
    out, seen = [], set()
    for path, uid in source_refs(kind, fields):
        if isinstance(uid, str) and uid not in seen:
            seen.add(uid)
            out.append((path, uid))
    if kind == "interaction":
        for index, part in enumerate(fields.get("participants") or []):
            party = part.get("party") if isinstance(part, dict) else None
            if isinstance(party, str) and governed_path.is_governed_uid_shape(party) and party not in seen:
                seen.add(party)
                out.append((f"participants[{index}].party", party))
    return out


def link_refusals(drafted: list, links: SourceLinks) -> list:
    """Every record a drafted entry would link that more than one file claims: refused by entry and field, naming each
    file (task f015f33ce70d). An @key is not linked here: it is not a record yet."""
    out = []
    for entry in drafted:
        for path, uid in linked_refs(entry["type"], entry["fields"]):
            try:
                links(uid)
            except AmbiguousLink as exc:
                out.append(refusal(entry["entry"], path, "source-ambiguous", str(exc)))
    return out


def body_sections(entry: dict, uids: dict, links: SourceLinks) -> dict:
    """{heading: text} for the template's own sections, from the drafted fields only (nothing is added the draft
    does not hold): who or what happened, from the drafted description or summary; and a link to each record the
    draft cites (and, for an interaction, each linked participant), to the file it is named today (`links`)."""
    kind, fields = entry["type"], _substituted(entry["fields"], uids)
    if kind == "task":
        # The task template's own three sections (the task capsule's standard body): the source named and the record
        # said to be an unverified draft; the commitment's own words; how the principal reviews it. Nothing else is
        # added that the draft does not hold.
        source = fields.get("source")
        link = f"[{source}]({links(source)})" if isinstance(source, str) else "(no source)"
        return {"Intent": ("A commitment found in the source below, drafted as a task. This record is an unverified "
                           f"draft: the principal reviews it against its source before anyone acts on it.\n\nSource: {link}"),
                "What to Do": str(fields.get("text") or ""),
                "Verification": ("The principal reviews this draft against its source, then accepts it, re-requests it "
                                 "of the right person, or closes it.\n\n**Verification method:** manual")}
    cited = [uid for _path, uid in linked_refs(kind, fields)]
    listed = "\n".join(f"- [{uid}]({links(uid)})" for uid in cited) or "- (the draft cites no record)"
    if kind == "interaction":
        return {"What happened": str(fields.get("summary") or ""), "Sources": listed}
    who = fields.get("description") or (f"{fields.get('name')}, drafted from the records below; every statement "
                                        f"here is unverified until the principal reviews it.")
    return {"Who": str(who), "Sources": listed}


def fill_body(body: str, entry: dict, uids: dict, links: SourceLinks) -> str:
    """THE BODY FILL, shared by plan and apply: each of the template's own sections given its text, every other byte
    kept. A section the template does not hold is left out (the type checks and check-one judge the result). `links`
    names each linked record's file as it is named today (raises AmbiguousLink when two files claim one)."""
    for heading, value in body_sections(entry, uids, links).items():
        pattern = re.compile(rf"(^## {re.escape(heading)}[ \t]*\n)(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
        match = pattern.search(body)
        if match is not None:
            body = body[:match.start(2)] + value.rstrip("\n") + "\n\n" + body[match.end(2):]
    return body.rstrip("\n") + "\n"


def as_apply_would_write(entry: dict, uid: str, stand_ins: dict, studio, executive: str, today: str,
                         links: SourceLinks) -> tuple:
    """(frontmatter, body, frontmatter text) of one drafted record as apply would write it, in memory: the type's own
    template stamped by the minter's own `template_leg.stamp` (the stand-in uid, today, the executive), then THE FILL
    (`fill_frontmatter`, `fill_body`) that apply runs over the minted file. Nothing is written."""
    from lib import template_leg
    leg = template_leg.load_mint_template(studio.root, entry["type"])
    text = template_leg.stamp(leg, uid=uid, date=today, author=executive, activation_uid=None, title=title_of(entry))
    end = text.find("\n---\n", 3)
    fm_text, body = text[4:end], text[end + len("\n---\n"):]
    fm = fill_frontmatter(yaml.safe_load(fm_text) or {}, entry, stand_ins)
    return fm, fill_body(body, entry, stand_ins, links), fm_text


def type_check_refusals(drafted: list, refused: set, studio, batch: Optional[dict],
                        links: Optional[SourceLinks] = None) -> list:
    """Ruling 10: each drafted record, as apply would write it, through its type's own check family (person,
    company, interaction: the same check_record apply's checks run), with a Ctx of the Studio's records and this
    batch's drafts. An ERROR is a plan refusal naming the entry and the check. An entry already refused by plan's
    own checks is not checked again here (its own refusals come first; the next plan checks it). The template tier
    of tropo-check-one cannot run before apply (NOT_BEFORE_APPLY)."""
    import importlib
    from lib import interaction_checks
    stand_ins = _stand_ins(drafted, studio)
    links = links if links is not None else SourceLinks(studio.root)
    executive = str((batch or {}).get("executive") or "unknown")
    today = datetime.date.today().isoformat()
    written, out = {}, []
    for entry in drafted:
        uid = stand_ins.get(entry.get("key"))
        if uid is None:
            continue
        try:
            written[uid] = (entry,) + as_apply_would_write(entry, uid, stand_ins, studio, executive, today, links)
        except AmbiguousLink:
            continue          # refused by name already (link_refusals); its body cannot be built without a guess
        except Exception as exc:  # the template could not be stamped: apply could not birth it either
            out.append(refusal(entry["entry"], None, "type-check",
                               f"The {entry['type']} template could not be stamped in memory "
                               f"({type(exc).__name__}: {str(exc)[:120]}), so apply could not birth this record."))
    corpus = studio.resolver.corpus
    current = {rec.uid: rec for rec in corpus.party_records()}
    people = {u: r.fm for u, r in current.items() if r.type == "person"}
    companies = {u: r.fm for u, r in current.items() if r.type == "company"}
    for uid, (entry, fm, _body, _text) in written.items():
        (people if entry["type"] == "person" else companies if entry["type"] == "company" else {})[uid] = fm
    parties = {u: r.type for u, r in current.items()}
    parties.update({uid: item[0]["type"] for uid, item in written.items() if item[0]["type"] in PARTY_TYPES})

    def resolve(u):
        return studio.governed(u) or u in written

    def source_fm(u):
        return written[u][1] if u in written else studio.fm_of(u)

    named = {uid: f"@{key}" for key, uid in stand_ins.items()}
    for uid, (entry, fm, body, fm_text) in written.items():
        if entry["entry"] in refused or entry["type"] not in TYPE_CHECK_FAMILIES:
            continue          # a task has no check family of its own: its template stamped above, check-one at apply
        family = importlib.import_module(f"lib.{TYPE_CHECK_FAMILIES[entry['type']]}")
        if entry["type"] == "person":
            ctx = family.Ctx(people=people, resolve=resolve, source_fm=source_fm)
        elif entry["type"] == "company":
            ctx = family.Ctx(people=people, companies=companies, resolve=resolve, source_fm=source_fm)
        else:
            ctx = family.Ctx(parties=parties, resolve=resolve, source_fm=source_fm,
                             confirmer=interaction_checks.make_confirmer(studio.root, source_fm))
        for grade, check, message in family.check_record(fm, body, ctx, frontmatter_text=fm_text, uid=uid):
            if grade != "ERROR":
                continue
            for stand_in, key in named.items():
                message = message.replace(stand_in, key)
            out.append(refusal(entry["entry"], check, "type-check",
                               f"{message} (the {entry['type']} capsule's {check}: apply's type checks would refuse "
                               f"this record, so plan refuses it first)."))
    return out


def mint_order(drafted: list) -> list:
    """The keys in the order apply will mint: parties (one an owner's @key names before the party that names it),
    then interactions (and, in a later leg, tasks)."""
    parties = [d["key"] for d in drafted if d["section"] == "parties" and d["key"]]
    needs = {}
    for d in drafted:
        owners = d["fields"].get("relationship_owners") if d["section"] == "parties" else None
        needs[d["key"]] = [SYMBOL.match(item["owner"]).group("key") for item in (owners if isinstance(owners, list) else [])
                           if isinstance(item, dict) and isinstance(item.get("owner"), str) and SYMBOL.match(item["owner"])]
    placed: list = []
    while len(placed) < len(parties):
        ready = next((k for k in parties if k not in placed
                      and all(t in placed or t not in parties for t in needs.get(k, []))), None)
        if ready is None:                  # a cycle, which plan has refused
            placed += [k for k in parties if k not in placed]
            break
        placed.append(ready)
    return (placed + [d["key"] for d in drafted if d["section"] == "interactions" and d["key"]]
            + [d["key"] for d in drafted if d["section"] == "tasks" and d["key"]])


def _entry_kind(section: str, entry: dict) -> Optional[str]:
    if section == "parties":
        kind = entry.get("type")
        return kind if kind in PARTY_TYPES else None
    if section == "tasks":
        return "task"
    return "interaction"


def _drafted(name: str, section: str, kind: str, entry: dict, scope: str, participants=None,
             resolutions=None) -> dict:
    """The entry as apply will write it: its authored fields, a level or status left out drafted at the ceiling,
    the participants as resolved (a MATCH linked, an @key kept for apply to substitute), the batch's scope, and the
    review and the resolutions kept beside the fields (neither is written to a record)."""
    fields = json.loads(json.dumps({k: v for k, v in entry.items() if k not in ("key", "review")}, default=str))
    if participants is not None:
        fields["participants"] = json.loads(json.dumps(participants, default=str))
    if fields.get("status") is None:
        fields["status"] = CEILING_STATUS[kind]
    if kind == "interaction" and fields.get("level") is None:
        fields["level"] = CEILING_LEVEL
    for field in LEVELLED_ITEMS[kind]:
        for item in fields.get(field) if isinstance(fields.get(field), list) else []:
            if isinstance(item, dict) and item.get("level") is None:
                item["level"] = CEILING_LEVEL
    key = entry.get("key")
    return {"entry": name, "key": key if isinstance(key, str) else None, "section": section, "type": kind,
            "fields": fields, "review": entry.get("review"), "extraction_scope": scope,
            "resolutions": list(resolutions or [])}


def _task_generated(entry: dict, principal_uid: Optional[str]) -> None:
    """What plan writes into a drafted task's fields, never the manifest (AC5, R1): `requested_by` is the batch's
    principal on every task; `requested_of` is the entry's named entity or, when it names none, that same principal
    (the entry is marked `asked_of_the_principal`, which plan counts and prints); the source joins `refs`, so the
    people tool and the work view, which read a task's `refs`, reach it. `owner` is never set here: it is the
    manifest's own word or absent, and is never taken from who spoke."""
    fields = entry["fields"]
    refs = list(fields.get("refs") or [])
    source = fields.get("source")
    if isinstance(source, str) and source not in refs:
        refs.append(source)
    fields["refs"] = refs
    entry["asked_of_the_principal"] = not fields.get("requested_of")
    if principal_uid is not None:
        fields["requested_by"] = principal_uid
        if not fields.get("requested_of"):
            fields["requested_of"] = principal_uid


def validate_extraction(data: dict, *, source_text=None, studio=None) -> tuple:
    """([drafted entry], [refusal]) for one extraction manifest, validated whole: its sections, its batch (the scope
    ceiling), each entry's key and type, the authored fields (envelope and inferred table), AC1's ceiling, and AC3's
    dates, contact scan, @key references (existing, of the right kind, no cycle) and, when plan passes `studio`
    (a DraftStudio), its unknown fields, governed sources, party references, three-way resolution and duplicates
    by shared identifier. `source_text(uid)` is a source's text for the byte-equal quote check (the studio's when
    not given). Every refusal of the batch is collected, never only the first; nothing is written."""
    if source_text is None and studio is not None:
        source_text = studio.source_text
    out = validate_sections(data, "extraction")
    batch, batch_refusals = validate_batch(data, extraction=True)
    out += batch_refusals
    scope = batch.get("scope") if batch else DEFAULT_SCOPE
    out += source_list_refusals(data.get("sources"), studio)
    keys, key_refusals = entry_keys(data)
    out += key_refusals
    # AC5, R1: a batch that holds any task names a human principal (`requested_by` of every task, and `requested_of`
    # of a task whose entry names nobody), resolved through the Studio's one principal resolver; the tool never
    # supplies one, and a name that resolves to no human principal is refused naming the batch.
    principal_uid = None
    tasks = data.get("tasks")
    if isinstance(tasks, list) and tasks:
        label = (batch or {}).get("principal")
        if not label:
            out.append(refusal("batch", "principal", "task-without-principal",
                               "A batch that holds a task names the human principal who reviews its drafts "
                               "(`batch.principal`: a slug or a uid): `requested_by` is that principal on every task, "
                               "and `requested_of` of a task whose entry names nobody. The tool never supplies one."))
        elif studio is not None:
            principal_uid = studio.human_principal(label)
            if principal_uid is None:
                out.append(refusal("batch", "principal", "principal-not-human",
                                   f"`batch.principal` {label!r} does not resolve, through the Studio's principal "
                                   f"resolver, to a human principal; a task is asked of a person, never of a guess."))
    batch_names = party_names(data) if studio is not None else {}
    drafted, edges = [], {}
    for section in EXTRACTION_SECTIONS:
        entries = data.get(section)
        if entries is None:
            continue
        if not isinstance(entries, list):
            out.append(refusal(section, None, "section-not-a-list", f"`{section}` is a list of entries."))
            continue
        for index, entry in enumerate(entries):
            name = entry_name(index, entry)
            if not isinstance(entry, dict):
                out.append(refusal(name, None, "entry-not-a-mapping", f"Entry {name} of `{section}` is not a mapping."))
                continue
            kind = _entry_kind(section, entry)
            if kind is None:
                out.append(refusal(name, "type", "bad-type",
                                   f"A party is a person or a company; `type: {entry.get('type')!r}` is neither."))
                continue
            out += authored_field_refusals(name, kind, entry, source_text)
            out += ceiling_refusals(name, kind, entry)
            out += summary_basis_refusals(name, kind, entry)
            out += date_refusals(name, kind, entry)
            out += contact_refusals(name, kind, entry)
            if studio is not None:
                out += studio_refusals(name, kind, entry, studio)
            participants, resolutions = None, []
            if kind == "interaction":
                found, resolutions, participants = participant_refusals(name, entry, keys, studio, batch_names)
            else:
                found, symbols = owner_refusals(name, kind, entry, keys, studio)
                edges.setdefault(name, []).extend(symbols)
            out += found
            if kind == "task":
                out += task_refusals(name, entry, keys, studio)
            drafted.append(_drafted(name, section, kind, entry, scope, participants, resolutions))
            if kind == "task":
                _task_generated(drafted[-1], principal_uid)
    out += cycle_refusals(edges)
    if studio is not None:
        links = SourceLinks(studio.root)
        out += link_refusals(drafted, links)
        out += type_check_refusals(drafted, {item.get("entry") for item in out}, studio, batch, links)
    return drafted, out
