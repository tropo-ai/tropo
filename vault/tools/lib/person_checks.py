"""The person type's 14 checks, behind OS callers (ERM B1, dev-spec f015e652f0dc).

Ported from MindBridge's reference verifier `person_verify.py` (Cosmo C23, 2026-10-03;
capsule pack of transfer drop 2026-10-03), check for check, with the pack's check ids
unchanged, and amended as the person capsule (91c88f58ba2d) is amended at 1.0:

  A. check 10 is structural, with a defined scan surface and two tiers; the rule lives
     in lib/personal_contact.py, its one home, because company (B2) reuses it;
  B. check 9 accepts any identifier, each with a sibling in identifier_sources carrying
     source, issuer and as_of. A missing sibling is an ERROR, except for the two keys of
     capsule 0.1 (m365_person_id, email_work), where it is a WARN until the ratchet the
     capsule names. The same identifier on two person records is a WARN naming both;
  C. check 6 accepts optional Truth Levels flags on fact, affiliation and owner items.

ENTRY. `run_all_person_checks(vault, only=None) -> (findings, n, defects)`, the
check-family shape: tropo-validate's "person records" section and tropo-check-one's
DISPATCHER row both call it. Each finding reads `[ERROR] <uid> (person): <check>: ...`
or `[WARN] ...`; `defects` counts the ERRORs. It reads only; there is no CLI and no
converter (route 2 conversion is B4's).

Records are checked over the current index. Every person record in the union (current
and archive) is context: an owner, a merge target or a colliding alias may be archived.
When check-one asks for one uid, that record is checked wherever it is, including one
the index has not caught up with.

The index finds records; the file says what they are (Argus A210, rulings R1 to R3). A
current row of type person whose file cannot be found is reported unreadable by uid. A
record is a person, as a target or as context, only when its file is found, its
frontmatter parses and it declares type person; a row that still says person over a file
that now says otherwise belongs to that other type's family. A source resolves only when
its file is found and its frontmatter parses: a row alone proves nothing.

Frontmatter parses by the Studio's canonical reader for the file's format: a .py tool's
through lib/python_tool_frontmatter (R6), an mcp-tool's JSON tropo_metadata as
lib/json_tool_metadata parses it, the one parse the indexer's serialization is built on, with
no YAML round trip (R8, R8b), Markdown's through the split. A file under a
person row whose type is missing, null, not a string or empty names no other family, so it
stays a target and is reported malformed by uid (R7).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yaml

TYPE = "person"
ERROR = "ERROR"
WARN = "WARN"

CHECK_TYPE_LITERAL = "person-type-literal"
CHECK_NAME_PRESENT = "person-name-present"
CHECK_STATUS_ENUM = "person-status-enum"
CHECK_STATE_MATCHES_STATUS = "person-state-matches-status"
CHECK_PRINCIPAL_IS_SELF = "person-principal-is-self"
CHECK_LEVELS_VALID = "person-levels-valid"
CHECK_SOURCES_RESOLVE = "person-sources-resolve"
CHECK_CONFIRMED_CITES_PRINCIPAL = "person-confirmed-cites-principal"
CHECK_IDENTIFIERS_VALID = "person-identifiers-valid"
CHECK_NO_PERSONAL_CONTACT = "person-no-personal-contact"
CHECK_OWNERS_VALID = "person-owners-valid"
CHECK_ACTIVE_HAS_ANCHOR = "person-active-has-anchor"
CHECK_ALIAS_COLLISION = "person-alias-collision"
CHECK_MERGED_INTO_RESOLVES = "person-merged-into-resolves"

#: The capsule's 14 checks, in its order.
CHECK_IDS = (
    CHECK_TYPE_LITERAL, CHECK_NAME_PRESENT, CHECK_STATUS_ENUM, CHECK_STATE_MATCHES_STATUS,
    CHECK_PRINCIPAL_IS_SELF, CHECK_LEVELS_VALID, CHECK_SOURCES_RESOLVE,
    CHECK_CONFIRMED_CITES_PRINCIPAL, CHECK_IDENTIFIERS_VALID, CHECK_NO_PERSONAL_CONTACT,
    CHECK_OWNERS_VALID, CHECK_ACTIVE_HAS_ANCHOR, CHECK_ALIAS_COLLISION, CHECK_MERGED_INTO_RESOLVES,
)

LEVELS = frozenset({"confirmed", "sourced", "unverified"})
STATUSES = frozenset({"proposed", "active", "archived"})
RANKS = frozenset({"ultimate", "second"})
#: Amendment C: the Truth Levels flags an item may carry.
FLAGS = frozenset({"contested", "superseded", "retracted"})
ITEM_LISTS = ("facts", "affiliations", "relationship_owners")
#: Amendment B: the identifier keys of capsule 0.1. An unsourced one is a WARN at 1.0;
#: the capsule names the ratchet (ERROR at the version after MindBridge backfills).
ZERO_ONE_ID_KEYS = frozenset({"m365_person_id", "email_work"})
#: What an identifier_sources sibling carries.
SOURCE_FIELDS = ("source", "issuer", "as_of")
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


@dataclass
class Record:
    uid: str
    fm: dict
    body: str = ""
    frontmatter_text: str = ""


class Ctx:
    """What a check may ask the Studio. Tests inject a fake one, as the pack's did."""

    def __init__(self, people: Optional[dict] = None,
                 resolve: Optional[Callable[[str], object]] = None,
                 source_fm: Optional[Callable[[str], Optional[dict]]] = None) -> None:
        self.people = people or {}                       # uid -> frontmatter of every person record
        self._resolve = resolve or (lambda _uid: None)
        self._source_fm = source_fm or (lambda _uid: None)

    def resolve(self, uid: str):
        return self._resolve(uid)

    def source_fm(self, uid: str) -> Optional[dict]:
        return self._source_fm(uid)


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _one_of(value, allowed: frozenset) -> bool:
    """Enum membership that reports a list or map where a scalar belongs as not a member,
    instead of raising on it: a malformed record is a finding, never a crash of the family."""
    try:
        return value in allowed
    except TypeError:
        return False


def _items(fm: dict):
    for key in ITEM_LISTS:
        value = fm.get(key) or []
        if isinstance(value, list):
            for item in value:
                yield key, item


# ---- the 14 checks -----------------------------------------------------------------------------
def person_type_literal(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("type") != TYPE:
        return [(ERROR, CHECK_TYPE_LITERAL, f"type is {rec.fm.get('type')!r}, not person")]
    return []


def person_name_present(rec: Record, ctx: Ctx) -> list:
    name = rec.fm.get("name")
    if not name or len(str(name)) > 100 or str(name) != str(rec.fm.get("title")):
        return [(ERROR, CHECK_NAME_PRESENT, "name must be present, at most 100 characters and equal to title")]
    return []


def person_status_enum(rec: Record, ctx: Ctx) -> list:
    if not _one_of(rec.fm.get("status"), STATUSES):
        return [(ERROR, CHECK_STATUS_ENUM,
                 f"status {rec.fm.get('status')!r} is not one of {sorted(STATUSES)}")]
    return []


def person_state_matches_status(rec: Record, ctx: Ctx) -> list:
    archived = rec.fm.get("status") == "archived"
    state = rec.fm.get("state")
    if (state == "archived") != archived or not _one_of(state, frozenset({"active", "archived"})):
        return [(ERROR, CHECK_STATE_MATCHES_STATUS,
                 f"state {state!r} does not match status {rec.fm.get('status')!r}")]
    return []


def person_principal_is_self(rec: Record, ctx: Ctx) -> list:
    if str(rec.fm.get("principal")) != rec.uid:
        return [(ERROR, CHECK_PRINCIPAL_IS_SELF,
                 f"principal {rec.fm.get('principal')!r} is not the record's own uid")]
    return []


def person_levels_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        if not isinstance(item, dict) or not _one_of(item.get("level"), LEVELS) or not item.get("source"):
            out.append((ERROR, CHECK_LEVELS_VALID,
                        f"{key} item without a valid level and a source: {str(item)[:70]}"))
            continue
        # Amendment C: optional Truth Levels flags. Absent (or null) is valid.
        flags = item.get("flags")
        if flags is None:
            continue
        if not isinstance(flags, list) or not all(_one_of(flag, FLAGS) for flag in flags):
            out.append((ERROR, CHECK_LEVELS_VALID,
                        f"{key} item flags must be a list of {sorted(FLAGS)}, found {flags!r}"))
    return out


def person_sources_resolve(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        source = item.get("source") if isinstance(item, dict) else None
        if source and not ctx.resolve(str(source)):
            out.append((WARN, CHECK_SOURCES_RESOLVE, f"{key} source {source} does not resolve"))
    return out


def _explicit_confirmation(key: str, item: dict, ctx: Ctx) -> list:
    """Check 8 for a confirmed item that HAS the key confirmed_source (capsule 1.1, decision
    f0152d3afe1e): that reference alone is read. Null, blank, not a plain uid, unresolved, or a
    record without surfaced_by is a WARN naming which; the item's source is never read in its place."""
    from lib import governed_path  # noqa: PLC0415 -- the one admission predicate for a uid

    cited = item["confirmed_source"]
    if cited is None:
        why = "is null"
    elif isinstance(cited, str) and not cited.strip():
        why = "is blank"
    elif not isinstance(cited, str) or not governed_path.is_governed_uid_shape(cited):
        why = f"{cited!r:.60} is not a plain uid"
    else:
        cited_fm = ctx.source_fm(cited)
        if cited_fm is None:
            why = f"{cited} does not resolve"
        elif not cited_fm.get("surfaced_by"):
            why = f"{cited} has no surfaced_by"
        else:
            return []
    return [(WARN, CHECK_CONFIRMED_CITES_PRINCIPAL,
             f"confirmed {key} item's confirmed_source {why}: nothing shows the principal's own words")]


def person_confirmed_cites_principal(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        if isinstance(item, dict) and item.get("level") == "confirmed" and "confirmed_source" in item:
            out.extend(_explicit_confirmation(key, item, ctx))  # 1.1: the explicit reference, alone
            continue
        if isinstance(item, dict) and item.get("level") == "confirmed" and item.get("source"):
            source_fm = ctx.source_fm(str(item["source"]))
            if source_fm is not None and not source_fm.get("surfaced_by"):
                out.append((WARN, CHECK_CONFIRMED_CITES_PRINCIPAL,
                            f"confirmed {key} item cites {item['source']}, which has no surfaced_by"))
    return out


def _sourced(sibling) -> bool:
    return isinstance(sibling, dict) and all(sibling.get(field) for field in SOURCE_FIELDS)


def person_identifiers_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    ids = rec.fm.get("identifiers")
    if ids is None:
        ids = {}
    if not isinstance(ids, dict):
        return [(ERROR, CHECK_IDENTIFIERS_VALID, f"identifiers must be a map, found {type(ids).__name__}")]
    sources = rec.fm.get("identifier_sources")
    if sources is None:
        sources = {}
    if not isinstance(sources, dict):
        out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                    f"identifier_sources must be a map keyed like identifiers, found {type(sources).__name__}"))
        sources = {}
    if "m365_person_id" in ids and not GUID.fullmatch(str(ids["m365_person_id"])):
        out.append((ERROR, CHECK_IDENTIFIERS_VALID, "m365_person_id is not a GUID"))
    if "email_work" in ids and not EMAIL.fullmatch(str(ids["email_work"])):
        out.append((ERROR, CHECK_IDENTIFIERS_VALID, "email_work is not an address"))
    for key in ids:
        if _sourced(sources.get(key)):
            continue
        if key in ZERO_ONE_ID_KEYS:
            out.append((WARN, CHECK_IDENTIFIERS_VALID,
                        f"identifiers.{key} has no identifier_sources.{key} with {', '.join(SOURCE_FIELDS)} "
                        f"(a 0.1 key: WARN at 1.0, ERROR at the version after the backfill)"))
        else:
            out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                        f"identifiers.{key} has no identifier_sources.{key} with {', '.join(SOURCE_FIELDS)}"))
    # The same identifier on two person records: a WARN naming both, never a merge.
    mine = {(str(k), _norm(v)) for k, v in ids.items() if v not in (None, "")}
    for other_uid, other in sorted(ctx.people.items()):
        if other_uid == rec.uid or not isinstance(other, dict):
            continue
        theirs = other.get("identifiers")
        if not isinstance(theirs, dict):
            continue
        for key, value in sorted(mine & {(str(k), _norm(v)) for k, v in theirs.items()}):
            out.append((WARN, CHECK_IDENTIFIERS_VALID,
                        f"identifiers.{key} is also on {other.get('name')} ({other_uid}): "
                        f"the same identifier on {rec.uid} and {other_uid}"))
    return out


def person_no_personal_contact(rec: Record, ctx: Ctx) -> list:
    from lib import personal_contact  # noqa: PLC0415 -- the rule's one home

    return [(grade, CHECK_NO_PERSONAL_CONTACT, message)
            for grade, _path, message in personal_contact.scan(rec.fm, rec.body, rec.frontmatter_text)]


def person_owners_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    owners = rec.fm.get("relationship_owners") or []
    if not isinstance(owners, list):
        return [(ERROR, CHECK_OWNERS_VALID, "relationship_owners must be a list")]
    if sum(1 for o in owners if isinstance(o, dict) and o.get("rank") == "ultimate") > 1:
        out.append((ERROR, CHECK_OWNERS_VALID, "more than one ultimate owner"))
    for owner in owners:
        if not isinstance(owner, dict) or not _one_of(owner.get("rank"), RANKS):
            out.append((ERROR, CHECK_OWNERS_VALID, f"owner rank must be one of {sorted(RANKS)}"))
        elif str(owner.get("owner")) not in ctx.people:
            out.append((ERROR, CHECK_OWNERS_VALID, f"owner {owner.get('owner')} does not resolve to a person"))
    return out


def person_active_has_anchor(rec: Record, ctx: Ctx) -> list:
    ids = rec.fm.get("identifiers") or {}
    confirmed = any(isinstance(i, dict) and i.get("level") == "confirmed" for _k, i in _items(rec.fm))
    if rec.fm.get("status") == "active" and not ids and not confirmed:
        return [(WARN, CHECK_ACTIVE_HAS_ANCHOR, "active, but no identity key and no confirmed item")]
    return []


def _names(value) -> Optional[list]:
    """A list of names, [] when absent, or None when the value is not a list: a malformed
    record is a finding, never a TypeError that takes down the family. (A string iterates by
    character and an int does not iterate at all; either way it is not a list of names.)"""
    if value is None:
        return []
    return value if isinstance(value, list) else None


def person_alias_collision(rec: Record, ctx: Ctx) -> list:
    out = []
    for field in ("aliases", "not_to_be_confused_with"):
        if _names(rec.fm.get(field)) is None:
            out.append((WARN, CHECK_ALIAS_COLLISION,
                        f"{field} must be a list of names, found {type(rec.fm.get(field)).__name__}"))
    declared = {_norm(x) for x in (_names(rec.fm.get("not_to_be_confused_with")) or [])}
    mine = {_norm(a) for a in (_names(rec.fm.get("aliases")) or [])}
    for other_uid, other in ctx.people.items():
        if other_uid == rec.uid or not isinstance(other, dict):
            continue
        # A neighbour's malformed aliases are that record's finding, not a reason to stop here.
        theirs = {_norm(other.get("name", ""))} | {_norm(a) for a in (_names(other.get("aliases")) or [])}
        clash = (mine & theirs) - declared
        if clash and _norm(other.get("name", "")) not in declared:
            out.append((WARN, CHECK_ALIAS_COLLISION,
                        f"alias {sorted(clash)[0]} is also used by {other.get('name')} ({other_uid})"))
    return out


def person_merged_into_resolves(rec: Record, ctx: Ctx) -> list:
    if "merged_into" not in rec.fm:
        return []
    if rec.fm.get("status") != "archived":
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES, "merged_into is legal only when status is archived")]
    if str(rec.fm["merged_into"]) not in ctx.people:
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES,
                 f"merged_into {rec.fm['merged_into']} does not resolve to a person")]
    return []


#: (check id, function), in the capsule's order. One function per check.
CHECKS = (
    (CHECK_TYPE_LITERAL, person_type_literal),
    (CHECK_NAME_PRESENT, person_name_present),
    (CHECK_STATUS_ENUM, person_status_enum),
    (CHECK_STATE_MATCHES_STATUS, person_state_matches_status),
    (CHECK_PRINCIPAL_IS_SELF, person_principal_is_self),
    (CHECK_LEVELS_VALID, person_levels_valid),
    (CHECK_SOURCES_RESOLVE, person_sources_resolve),
    (CHECK_CONFIRMED_CITES_PRINCIPAL, person_confirmed_cites_principal),
    (CHECK_IDENTIFIERS_VALID, person_identifiers_valid),
    (CHECK_NO_PERSONAL_CONTACT, person_no_personal_contact),
    (CHECK_OWNERS_VALID, person_owners_valid),
    (CHECK_ACTIVE_HAS_ANCHOR, person_active_has_anchor),
    (CHECK_ALIAS_COLLISION, person_alias_collision),
    (CHECK_MERGED_INTO_RESOLVES, person_merged_into_resolves),
)


def check_record(fm: dict, body: str, ctx: Ctx, *, frontmatter_text: str = "",
                 uid: Optional[str] = None) -> list:
    """[(grade, check, message)] for one record. Grades are ERROR or WARN, as the capsule
    declares them."""
    rec = Record(uid=str(uid if uid is not None else fm.get("uid")), fm=fm, body=body or "",
                 frontmatter_text=frontmatter_text or "")
    out = []
    for _check_id, check in CHECKS:
        out.extend(check(rec, ctx))
    return out


# ---- records in a Studio -----------------------------------------------------------------------
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---[ \t]*\n?(.*)\Z", re.S)


def split(text: str):
    """(frontmatter mapping or None, frontmatter text, body)."""
    match = _FRONTMATTER.match(text)
    if not match:
        return None, "", text
    fm = yaml.safe_load(match.group(1))
    return (fm if isinstance(fm, dict) else None), match.group(1), match.group(2)


def _split_tool(text: str):
    """(frontmatter mapping or None, frontmatter text, body) of a .py tool, read by the Studio's
    one reader of tool frontmatter, lib/python_tool_frontmatter (the module docstring, parsed and
    never executed). A tool's record is its frontmatter; its code is no body to check."""
    from lib import python_tool_frontmatter  # noqa: PLC0415 -- the canonical reader for .py

    fm_text = python_tool_frontmatter.tool_frontmatter(text)
    if fm_text is None:
        return None, "", text
    fm = yaml.safe_load(fm_text)
    return (fm if isinstance(fm, dict) else None), fm_text, ""


def _split_json_tool(text: str):
    """(frontmatter mapping or None, frontmatter text, body) of an mcp-tool's JSON file: its
    top-level tropo_metadata object as lib/json_tool_metadata parses it, the one parse the
    indexer's serialization is built on (A210 R8b). No YAML round trip; never executed. A JSON
    file without that object is no record, as before."""
    from lib import json_tool_metadata  # noqa: PLC0415 -- the canonical reader for .json

    fm = json_tool_metadata.parse_tropo_metadata(text)
    if fm is None:
        return None, "", text
    return fm, "", ""


#: The Studio's canonical frontmatter reader for each governed file format (A210 R6, R8); every
#: other file is Markdown and is read by the split.
_READERS = {".py": _split_tool, ".json": _split_json_tool}


def _read(path: Path):
    """(fm, fm_text, body), or raise ValueError naming what could not be read. The frontmatter
    is read by the Studio's canonical reader for the file's format: a .py tool's through
    lib/python_tool_frontmatter (R6), an mcp-tool's JSON through lib/json_tool_metadata (R8),
    Markdown's through the split."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"unreadable: {exc}") from exc
    try:
        fm, fm_text, body = _READERS.get(path.suffix.lower(), split)(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"frontmatter does not parse: {str(exc).splitlines()[0]}") from exc
    if fm is None:
        raise ValueError("no frontmatter mapping")
    return fm, fm_text, body


def _no_file(uid: str, row: dict) -> str:
    """Why an indexed record is unreadable when no file can be found for it."""
    named = row.get("path")
    return f"no file was found for {uid}" + (f"; its index row names {named}" if named else "")


def _no_type(fm: dict) -> Optional[str]:
    """Why a record's type names no type at all, or None when it names one. A missing, null,
    non-string or empty type says no family, unlike another type's name (A210 R7)."""
    kind = fm.get("type")
    if isinstance(kind, str):
        return None if kind.strip() else "its type is empty"
    if "type" not in fm:
        return "it declares no type"
    if kind is None:
        return "its type is null"
    return f"its type is a {type(kind).__name__} ({str(kind)[:40]}), not a type name"


def run_all_person_checks(vault, only=None) -> tuple:
    """check-one / validator entry point for `type: person`: (findings, n, defects)."""
    from lib import governed_path, index_surfaces  # noqa: PLC0415

    vault = Path(vault)
    union = index_surfaces.load_index_records(vault, include_archive=True)
    current_people = {str(r.get("uid")) for r in index_surfaces.load_index_records(vault)
                      if r.get("type") == TYPE}
    rows = {str(r.get("uid")): r for r in union if r.get("uid")}

    def path_of(uid: str) -> Optional[Path]:
        row = rows.get(uid)
        if row and row.get("path"):
            candidate = vault / str(row["path"])
            if candidate.is_file():
                return candidate
        try:
            return governed_path.resolve_governed_path(uid, vault)
        except Exception:  # noqa: BLE001 -- an ambiguous or unsafe name resolves to nothing here
            return None

    loaded: dict = {}
    unreadable: dict = {}
    malformed: dict = {}
    wanted = {str(u) for u in only} if only else set()
    candidates = sorted({u for u, r in rows.items() if r.get("type") == TYPE} | wanted)
    for uid in candidates:
        path = path_of(uid)
        if path is None:
            # An indexed person whose file cannot be found is a finding, never a record that
            # silently stops existing (A210 R1).
            if rows.get(uid, {}).get("type") == TYPE:
                unreadable[uid] = _no_file(uid, rows[uid])
            continue
        try:
            fm, fm_text, body = _read(path)
        except ValueError as exc:
            if rows.get(uid, {}).get("type") == TYPE:
                unreadable[uid] = str(exc)
            continue
        # The file says what the record is: a row that still says person over a file that now
        # declares another type is that type's record, checked by its own family (A210 R3).
        if fm.get("type") != TYPE:
            # A type that names no type at all is no other family's: under a person row the
            # record stays a target, malformed, and is counted (A210 R7).
            why = _no_type(fm)
            if why and rows.get(uid, {}).get("type") == TYPE:
                malformed[uid] = f"{why}; its index row says {TYPE}"
            continue
        loaded[uid] = Record(uid=uid, fm=fm, body=body, frontmatter_text=fm_text)

    source_cache: dict = {}

    def source_fm(uid: str) -> Optional[dict]:
        if uid not in source_cache:
            path = path_of(uid)
            try:
                source_cache[uid] = _read(path)[0] if path else None
            except ValueError:
                source_cache[uid] = None
        return source_cache[uid]

    # A source resolves only when its file is found and its frontmatter parses; an index row
    # alone proves nothing (A210 R2). The people context is `loaded`: files that declare person.
    ctx = Ctx(people={uid: rec.fm for uid, rec in loaded.items()},
              resolve=lambda uid: source_fm(uid) is not None,
              source_fm=source_fm)

    targets = sorted(wanted & (set(loaded) | set(unreadable) | set(malformed))) if only else \
        sorted(u for u in current_people if u in loaded or u in unreadable or u in malformed)
    findings: list = []
    defects = 0
    for uid in targets:
        if uid in unreadable:
            findings.append(f"[ERROR] {uid} ({TYPE}): record unreadable: {unreadable[uid]}")
            defects += 1
            continue
        if uid in malformed:
            findings.append(f"[ERROR] {uid} ({TYPE}): record malformed: {malformed[uid]}")
            defects += 1
            continue
        rec = loaded[uid]
        for grade, check, message in check_record(rec.fm, rec.body, ctx,
                                                  frontmatter_text=rec.frontmatter_text, uid=uid):
            findings.append(f"[{grade}] {uid} ({TYPE}): {check}: {message}")
            defects += grade == ERROR
    return findings, len(targets), defects
