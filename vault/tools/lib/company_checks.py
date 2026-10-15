"""The company type's checks, behind OS callers (ERM B2, dev-spec f01569bcd334).

PROVENANCE (source credit, not a dependency): ported check for check from company_verify.py,
the reference verifier in Cosmo C24's record kit (MindBridge origin 9307654), for the capsule
draft at MindBridge origin cca66f3. The 17 check ids are unchanged; nothing here imports,
reads or names a file of that Studio.

AMENDED as the company capsule (91c82d1e4d8c) is amended at 1.0:

  A1  portable: no hard-coded identifier length, governance uid or other Studio's name;
  A2  check 5: a proposed company may carry principal null; from active on the principal is
      required; a non-null principal is checked at every status;
  A3  check 11: an owner item flagged superseded or retracted is history and does not count
      toward the one-ultimate rule, so an ownership handover is legal;
  A4  check 12 does not count a retracted confirmed item as an anchor; checks 13 and 16
      compare against CURRENT companies only, and a pair is silenced when either record names
      the other in not_to_be_confused_with;
  A5  the capsule and the checks say the same thing: identifier_sources sources resolve
      (check 7), a confirmed item whose source does not resolve is named (check 8), the
      contact-key list is the capsule's and is matched by whole word (check 9), at most one
      company carries the role self (check 15), and a company holds no list of people
      (check 18, company-no-people-list, the one check this adoption adds);
  A10 check 10 calls the shared scan, lib/personal_contact.scan, with allow_email_work=False;
  A11 a malformed record is a finding, never a traceback.

GRADES. A rule this adoption makes stricter (A2's required principal, check 15's single
self, check 18) is a WARN for a record stamped capsule_version 0.1 and an ERROR for a new
one; 0.1 compatibility is retained, and any later tightening is a separate, approved
migration change (AC15).

ENTRY. `run_all_company_checks(vault, only=None) -> (findings, n, defects)`, the
check-family shape of lib/person_checks.py: tropo-validate's "company records" section and
tropo-check-one's DISPATCHER row both call it. Each finding reads
`[ERROR] <uid> (company): <check>: ...` or `[WARN] ...`; `defects` counts the ERRORs. It
reads only; there is no CLI and no converter (route 2 conversion is B4's).

Records are checked over the current index. Every company and person record in the union
(current and archive) is context: an owner, a merge target or a colliding alias may be
archived. When check-one asks for one uid, that record is checked wherever it is,
including one the index has not caught up with.

The index finds records; the file says what they are (Argus A210, rulings R1 to R3, as in
lib/person_checks.py). A current row of type company whose file cannot be found is
reported unreadable by uid. A record is a company, and a uid is a person, only when its
file is found, its frontmatter parses and it declares that type; a row that still says
company over a file that now says otherwise belongs to that other type's family. A source
resolves only when its file is found and its frontmatter parses: a row alone proves nothing.

Frontmatter parses by the Studio's canonical reader for the file's format: a .py tool's
through lib/python_tool_frontmatter (R6), an mcp-tool's JSON tropo_metadata as
lib/json_tool_metadata parses it, the one parse the indexer's serialization is built on, with
no YAML round trip (R8, R8b), Markdown's through the split. A file under a
company row whose type is missing, null, not a string or empty names no other family, so
it stays a target and is reported malformed by uid (R7).
"""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional

import yaml

TYPE = "company"
ERROR = "ERROR"
WARN = "WARN"

CHECK_TYPE_LITERAL = "company-type-literal"
CHECK_NAME_PRESENT = "company-name-present"
CHECK_STATUS_ENUM = "company-status-enum"
CHECK_STATE_MATCHES_STATUS = "company-state-matches-status"
CHECK_PRINCIPAL_VALID = "company-principal-valid"
CHECK_LEVELS_VALID = "company-levels-valid"
CHECK_SOURCES_RESOLVE = "company-sources-resolve"
CHECK_CONFIRMED_CITES_PRINCIPAL = "company-confirmed-cites-principal"
CHECK_IDENTIFIERS_VALID = "company-identifiers-valid"
CHECK_NO_CONTACT_DETAILS = "company-no-contact-details"
CHECK_OWNERS_VALID = "company-owners-valid"
CHECK_ACTIVE_HAS_ANCHOR = "company-active-has-anchor"
CHECK_ALIAS_COLLISION = "company-alias-collision"
CHECK_MERGED_INTO_RESOLVES = "company-merged-into-resolves"
CHECK_ROLES_VALID = "company-roles-valid"
CHECK_IDENTIFIER_COLLISION = "company-identifier-collision"
CHECK_FLAGS_VALID = "company-flags-valid"
CHECK_NO_PEOPLE_LIST = "company-no-people-list"

#: The capsule's checks, in its order: the reference kit's 17, then the one A5 adds.
CHECK_IDS = (
    CHECK_TYPE_LITERAL, CHECK_NAME_PRESENT, CHECK_STATUS_ENUM, CHECK_STATE_MATCHES_STATUS,
    CHECK_PRINCIPAL_VALID, CHECK_LEVELS_VALID, CHECK_SOURCES_RESOLVE,
    CHECK_CONFIRMED_CITES_PRINCIPAL, CHECK_IDENTIFIERS_VALID, CHECK_NO_CONTACT_DETAILS,
    CHECK_OWNERS_VALID, CHECK_ACTIVE_HAS_ANCHOR, CHECK_ALIAS_COLLISION,
    CHECK_MERGED_INTO_RESOLVES, CHECK_ROLES_VALID, CHECK_IDENTIFIER_COLLISION,
    CHECK_FLAGS_VALID, CHECK_NO_PEOPLE_LIST,
)

#: Each check's grade for a new (1.0) record, as the capsule's check list declares it.
CHECK_GRADES = {
    CHECK_TYPE_LITERAL: ERROR, CHECK_NAME_PRESENT: ERROR, CHECK_STATUS_ENUM: ERROR,
    CHECK_STATE_MATCHES_STATUS: ERROR, CHECK_PRINCIPAL_VALID: ERROR, CHECK_LEVELS_VALID: ERROR,
    CHECK_SOURCES_RESOLVE: WARN, CHECK_CONFIRMED_CITES_PRINCIPAL: WARN,
    CHECK_IDENTIFIERS_VALID: ERROR, CHECK_NO_CONTACT_DETAILS: ERROR, CHECK_OWNERS_VALID: ERROR,
    CHECK_ACTIVE_HAS_ANCHOR: WARN, CHECK_ALIAS_COLLISION: WARN, CHECK_MERGED_INTO_RESOLVES: ERROR,
    CHECK_ROLES_VALID: ERROR, CHECK_IDENTIFIER_COLLISION: WARN, CHECK_FLAGS_VALID: ERROR,
    CHECK_NO_PEOPLE_LIST: ERROR,
}

LEVELS = frozenset({"confirmed", "sourced", "unverified"})
STATUSES = frozenset({"proposed", "active", "archived"})
STATES = frozenset({"active", "archived"})
RANKS = frozenset({"ultimate", "second"})
ROLES = frozenset({"self", "investor", "customer", "prospect", "partner", "vendor", "competitor", "other"})
FLAGS = frozenset({"contested", "superseded", "retracted"})
#: A3: an item carrying one of these flags is history. It is kept, and it stops counting.
HISTORY_FLAGS = frozenset({"superseded", "retracted"})
#: A4: a confirmed item that carries this flag is no anchor.
NOT_AN_ANCHOR_FLAGS = frozenset({"retracted"})
ITEM_LISTS = ("roles", "facts", "relationship_owners")
#: The one identifier that needs no identifier_sources entry, so records written before
#: the ruling on identifiers stay valid.
GRANDFATHERED_ID_KEYS = frozenset({"email_domain"})
#: An identifier key: lowercase snake case, a letter then 1 to 40 letters, digits or "_".
IDENTIFIER_KEY = re.compile(r"[a-z][a-z0-9_]{1,40}")
IDENTIFIER_VALUE_MAX = 200
#: A5: the capsule's contact-key list, matched against the whole words of a snake-case key,
#: so excellence_id is an identifier and mobile_phone is not.
CONTACT_KEYS = ("phone", "mobile", "cell", "fax", "email", "address")
#: A bare domain for email_domain: no @, no scheme, no path.
DOMAIN = re.compile(r"(?!-)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
#: A5 (Rule 8): fields that would hold a company's people. None of them belongs here.
PEOPLE_LIST_FIELDS = ("affiliations", "members", "people", "employees", "staff", "contacts")
SELF_ROLE = "self"
#: The capsule version whose records keep the 0.1 grade of every stricter rule (AC15).
ZERO_ONE = "0.1"
_REQUIRED_PLACEHOLDER = "<!-- REQUIRED"


@dataclass
class Record:
    uid: str
    fm: dict
    body: str = ""
    frontmatter_text: str = ""


class Malformed(Exception):
    """A field in the wrong shape. Raised inside the check that owns the field and turned
    into that check's named finding by check_record, never past it (A11)."""


def _archived(fm: object) -> bool:
    return isinstance(fm, dict) and (
        fm.get("state") == "archived" or fm.get("status") in ("archived", "superseded"))


class Ctx:
    """What a check may ask the Studio. Tests inject a fake one, as the reference kit did.

    `current` is the set of company uids on the current index surface; checks 13 and 16
    compare against those only (A4). Left out, it is read from each record's own state."""

    def __init__(self, people: Optional[dict] = None, companies: Optional[dict] = None,
                 current: Optional[set] = None,
                 resolve: Optional[Callable[[str], object]] = None,
                 source_fm: Optional[Callable[[str], Optional[dict]]] = None) -> None:
        self.people = people or {}                       # uid -> frontmatter, every person in the union
        self.companies = companies or {}                 # uid -> frontmatter, every company in the union
        self.current = (set(current) if current is not None
                        else {uid for uid, fm in self.companies.items() if not _archived(fm)})
        self._resolve = resolve or (lambda _uid: None)
        self._source_fm = source_fm or (lambda _uid: None)

    def resolve(self, uid: str):
        return self._resolve(uid)

    def source_fm(self, uid: str) -> Optional[dict]:
        return self._source_fm(uid)


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _one_of(value, allowed) -> bool:
    """Enum membership that reports a list or map where a scalar belongs as not a member,
    instead of raising on it."""
    try:
        return value in allowed
    except TypeError:
        return False


def _scalar(value) -> bool:
    return isinstance(value, (str, int)) and not isinstance(value, bool)


def _unfilled(value) -> bool:
    return isinstance(value, str) and _REQUIRED_PLACEHOLDER in value


def _as_date(value) -> Optional[_dt.date]:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    try:
        return _dt.date.fromisoformat(str(value))
    except ValueError:
        return None


def _new_rule_grade(rec: "Record") -> str:
    """WARN for a record stamped 0.1, ERROR for a new one: the grade of a rule this
    adoption makes stricter (AC15)."""
    return WARN if str(rec.fm.get("capsule_version")) == ZERO_ONE else ERROR


def _need_map(fm: dict, field: str) -> dict:
    value = fm.get(field)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Malformed(f"{field} must be a map, found {type(value).__name__}")
    return value


def _need_list(fm: dict, field: str) -> list:
    value = fm.get(field)
    if value is None:
        return []
    if not isinstance(value, list):
        raise Malformed(f"{field} must be a list, found {type(value).__name__}")
    return value


def _items(fm: dict) -> Iterator[tuple[str, object]]:
    for key in ITEM_LISTS:
        value = fm.get(key)
        if isinstance(value, list):
            for item in value:
                yield key, item


def _flagged(item: object, flags: frozenset) -> bool:
    if not isinstance(item, dict) or not isinstance(item.get("flags"), list):
        return False
    return any(_one_of(flag, flags) for flag in item["flags"])


def _names(value) -> Optional[list]:
    """A list of names, [] when absent, or None when the value is not a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else None


def _contact_key(key: str) -> bool:
    return any(word in CONTACT_KEYS for word in key.split("_"))


# ---- the checks ----------------------------------------------------------------------------------
def company_type_literal(rec: Record, ctx: Ctx) -> list:
    out = []
    if rec.fm.get("type") != TYPE:
        out.append((ERROR, CHECK_TYPE_LITERAL, f"type is {rec.fm.get('type')!r}, not company"))
    if rec.fm.get("uid") in (None, ""):
        out.append((ERROR, CHECK_TYPE_LITERAL,
                    f"the record carries no uid in its frontmatter (it is known here as {rec.uid})"))
    return out


def company_name_present(rec: Record, ctx: Ctx) -> list:
    name = rec.fm.get("name")
    if not name or len(str(name)) > 100 or str(name) != str(rec.fm.get("title")):
        return [(ERROR, CHECK_NAME_PRESENT, "name must be present, at most 100 characters and equal to title")]
    return []


def company_status_enum(rec: Record, ctx: Ctx) -> list:
    if not _one_of(rec.fm.get("status"), STATUSES):
        return [(ERROR, CHECK_STATUS_ENUM,
                 f"status {rec.fm.get('status')!r} is not one of {sorted(STATUSES)}; a new record is proposed")]
    return []


def company_state_matches_status(rec: Record, ctx: Ctx) -> list:
    archived = rec.fm.get("status") == "archived"
    state = rec.fm.get("state")
    if (state == "archived") != archived or not _one_of(state, STATES):
        return [(ERROR, CHECK_STATE_MATCHES_STATUS,
                 f"state {state!r} does not match status {rec.fm.get('status')!r}")]
    return []


def company_principal_valid(rec: Record, ctx: Ctx) -> list:
    principal = rec.fm.get("principal")
    if principal in (None, ""):
        # A2: curation proposes a company from a source before anyone answers for it; from
        # active on, the Studio person who answers for the relationship is required.
        if rec.fm.get("status") == "active":
            return [(_new_rule_grade(rec), CHECK_PRINCIPAL_VALID,
                     "principal is missing: from status active on, the person who answers for this company is required")]
        return []
    if not _scalar(principal):
        return [(ERROR, CHECK_PRINCIPAL_VALID, f"principal must be one person uid, found {type(principal).__name__}")]
    if str(principal) == rec.uid:
        return [(ERROR, CHECK_PRINCIPAL_VALID, "principal is the record's own uid; a company cannot sign for itself")]
    if str(principal) not in ctx.people:
        if _unfilled(principal):
            return [(ERROR, CHECK_PRINCIPAL_VALID, "principal still holds a REQUIRED placeholder; name a person uid or null")]
        return [(ERROR, CHECK_PRINCIPAL_VALID, f"principal {str(principal)[:60]} does not resolve to a person")]
    return []


def company_levels_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    for key in ("roles", "facts"):
        value = rec.fm.get(key)
        if value is not None and not isinstance(value, list):
            out.append((ERROR, CHECK_LEVELS_VALID, f"{key} must be a list of items, found {type(value).__name__}"))
    for key, item in _items(rec.fm):
        if not isinstance(item, dict):
            out.append((ERROR, CHECK_LEVELS_VALID,
                        f"{key} item must be a map with a level and a source, found {type(item).__name__}"))
            continue
        source = item.get("source")
        if source is not None and not _scalar(source):
            out.append((ERROR, CHECK_LEVELS_VALID, f"{key} item source must be one uid, found {type(source).__name__}"))
            continue
        if not _one_of(item.get("level"), LEVELS) or not source:
            out.append((ERROR, CHECK_LEVELS_VALID, f"{key} item without a valid level and a source: {str(item)[:70]}"))
    return out


def company_sources_resolve(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        source = item.get("source") if isinstance(item, dict) else None
        if _scalar(source) and source and not ctx.resolve(str(source)):
            out.append((WARN, CHECK_SOURCES_RESOLVE, f"{key} source {source} does not resolve"))
    # A5: the reference skipped identifier_sources; each of their sources is a source too.
    sources = rec.fm.get("identifier_sources")
    if isinstance(sources, dict):
        for key in sorted(sources, key=str):
            sibling = sources[key]
            source = sibling.get("source") if isinstance(sibling, dict) else None
            if _scalar(source) and source and not ctx.resolve(str(source)):
                out.append((WARN, CHECK_SOURCES_RESOLVE, f"identifier_sources.{key}.source {source} does not resolve"))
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


def company_confirmed_cites_principal(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        if not isinstance(item, dict) or item.get("level") != "confirmed":
            continue
        if "confirmed_source" in item:
            out.extend(_explicit_confirmation(key, item, ctx))  # 1.1: the explicit reference, alone
            continue
        source = item.get("source")
        if not _scalar(source) or not source:
            continue
        source_fm = ctx.source_fm(str(source))
        if source_fm is None:
            # A5/A8: the reference was silent here; a confirmation that cites nothing
            # readable shows no principal's words, and says so.
            out.append((WARN, CHECK_CONFIRMED_CITES_PRINCIPAL,
                        f"confirmed {key} item cites {source}, which does not resolve: nothing shows the principal's own words"))
        elif not source_fm.get("surfaced_by"):
            out.append((WARN, CHECK_CONFIRMED_CITES_PRINCIPAL,
                        f"confirmed {key} item cites {source}, which has no surfaced_by"))
    return out


def company_identifiers_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    ids = _need_map(rec.fm, "identifiers")
    sources = rec.fm.get("identifier_sources")
    if sources is None:
        sources = {}
    if not isinstance(sources, dict):
        out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                    f"identifier_sources must be a map keyed like identifiers, found {type(sources).__name__}"))
        sources = {}
    for key, value in ids.items():
        name = str(key)
        if not IDENTIFIER_KEY.fullmatch(name) or (name not in GRANDFATHERED_ID_KEYS and _contact_key(name)):
            out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                        f"identifier key {name[:40]!r} is malformed or names a contact detail"))
        elif not _scalar(value) or not str(value).strip() or len(str(value)) > IDENTIFIER_VALUE_MAX:
            out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                        f"identifier {name} has an empty, over-long or non-scalar value"))
        elif name == "email_domain" and not DOMAIN.fullmatch(str(value)):
            out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                        "email_domain is not a bare domain (no @, no scheme, no path)"))
        if name not in GRANDFATHERED_ID_KEYS:
            sibling = sources.get(key)
            if (not isinstance(sibling, dict) or not sibling.get("issuer") or not sibling.get("source")
                    or _as_date(sibling.get("as_of")) is None):
                out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                            f"identifier {name} needs identifier_sources.{name} with issuer, source and an as_of date"))
    for key in sources:
        if key not in ids:
            out.append((ERROR, CHECK_IDENTIFIERS_VALID,
                        f"identifier_sources names {key}, which is not in identifiers"))
    return out


def company_no_contact_details(rec: Record, ctx: Ctx) -> list:
    from lib import personal_contact  # noqa: PLC0415 -- the rule's one home (A10)

    return [(grade, CHECK_NO_CONTACT_DETAILS, message)
            for grade, _path, message in personal_contact.scan(
                rec.fm, rec.body, rec.frontmatter_text, allow_email_work=False)]


def company_owners_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    owners = _need_list(rec.fm, "relationship_owners")
    live_ultimates = [o for o in owners if isinstance(o, dict) and o.get("rank") == "ultimate"
                      and not _flagged(o, HISTORY_FLAGS)]
    if len(live_ultimates) > 1:
        out.append((ERROR, CHECK_OWNERS_VALID,
                    "more than one ultimate owner carries neither the superseded nor the retracted flag"))
    for owner in owners:
        if not isinstance(owner, dict) or not _one_of(owner.get("rank"), RANKS):
            out.append((ERROR, CHECK_OWNERS_VALID, f"owner rank must be one of {sorted(RANKS)}"))
        elif not _scalar(owner.get("owner")) or str(owner.get("owner")) not in ctx.people:
            out.append((ERROR, CHECK_OWNERS_VALID, f"owner {str(owner.get('owner'))[:60]} does not resolve to a person"))
    return out


def company_active_has_anchor(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("status") != "active":
        return []
    ids = rec.fm.get("identifiers")
    has_identifier = isinstance(ids, dict) and bool(ids)
    confirmed = any(isinstance(item, dict) and item.get("level") == "confirmed"
                    and not _flagged(item, NOT_AN_ANCHOR_FLAGS)
                    for _key, item in _items(rec.fm))
    if not has_identifier and not confirmed:
        return [(WARN, CHECK_ACTIVE_HAS_ANCHOR, "active, but no identifier and no confirmed item that is not retracted")]
    return []


def _current_companies(rec: Record, ctx: Ctx) -> Iterator[tuple[str, dict]]:
    """A4: the other companies a collision is judged against, current ones only. An archived
    or merged duplicate is history; a survivor stops warning once its duplicate is archived."""
    for other_uid, other in sorted(ctx.companies.items()):
        if other_uid == rec.uid or not isinstance(other, dict):
            continue
        if other_uid not in ctx.current:
            continue
        yield other_uid, other


def _declares(fm: dict, name: str) -> bool:
    return name in {_norm(x) for x in (_names(fm.get("not_to_be_confused_with")) or [])}


def _silenced(rec: Record, other: dict) -> bool:
    """A4: a pair is silenced when either record names the other in not_to_be_confused_with."""
    return (_declares(rec.fm, _norm(other.get("name", "")))
            or _declares(other, _norm(rec.fm.get("name", ""))))


def company_alias_collision(rec: Record, ctx: Ctx) -> list:
    out = []
    for field in ("aliases", "not_to_be_confused_with"):
        if _names(rec.fm.get(field)) is None:
            out.append((WARN, CHECK_ALIAS_COLLISION,
                        f"{field} must be a list of names, found {type(rec.fm.get(field)).__name__}"))
    declared = {_norm(x) for x in (_names(rec.fm.get("not_to_be_confused_with")) or [])}
    mine = {_norm(a) for a in (_names(rec.fm.get("aliases")) or [])}
    for other_uid, other in _current_companies(rec, ctx):
        if _silenced(rec, other):
            continue
        theirs = {_norm(other.get("name", ""))} | {_norm(a) for a in (_names(other.get("aliases")) or [])}
        clash = (mine & theirs) - declared
        if clash:
            out.append((WARN, CHECK_ALIAS_COLLISION,
                        f"alias {sorted(clash)[0]} is also used by {other.get('name')} ({other_uid})"))
    return out


def company_merged_into_resolves(rec: Record, ctx: Ctx) -> list:
    if "merged_into" not in rec.fm:
        return []
    target = rec.fm.get("merged_into")
    if rec.fm.get("status") != "archived":
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES, "merged_into is legal only when status is archived")]
    if not _scalar(target) or not str(target):
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES, f"merged_into must be one company uid, found {type(target).__name__}")]
    if str(target) == rec.uid:
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES,
                 "merged_into is the record's own uid: a record is never merged into itself")]
    if str(target) not in ctx.companies:
        return [(ERROR, CHECK_MERGED_INTO_RESOLVES, f"merged_into {target} does not resolve to a company")]
    return []


def _holds_self(fm: dict) -> bool:
    roles = fm.get("roles")
    return isinstance(roles, list) and any(
        isinstance(role, dict) and role.get("role") == SELF_ROLE and not _flagged(role, HISTORY_FLAGS)
        for role in roles)


def company_roles_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    roles = rec.fm.get("roles")
    for role in (roles if isinstance(roles, list) else []):
        if not isinstance(role, dict) or not _one_of(role.get("role"), ROLES):
            shown = role.get("role") if isinstance(role, dict) else role
            out.append((ERROR, CHECK_ROLES_VALID, f"role {str(shown)[:40]!r} is not one of {sorted(ROLES)}"))
    # A5 (Rule 7): at most one company in a Studio is the organization the Studio works for.
    if _holds_self(rec.fm):
        others = [other_uid for other_uid, other in _current_companies(rec, ctx) if _holds_self(other)]
        if others:
            out.append((_new_rule_grade(rec), CHECK_ROLES_VALID,
                        f"role self is also carried by {', '.join(others)}: at most one company is the Studio's own"))
    return out


def company_identifier_collision(rec: Record, ctx: Ctx) -> list:
    out = []
    ids = rec.fm.get("identifiers")
    if not isinstance(ids, dict):
        return []
    mine = {(str(k), _norm(v)) for k, v in ids.items() if _scalar(v) and _norm(v)}
    for other_uid, other in _current_companies(rec, ctx):
        if _silenced(rec, other):
            continue
        theirs = other.get("identifiers")
        if not isinstance(theirs, dict):
            continue                     # a neighbour's malformed identifiers are its own finding
        for key, _value in sorted(mine & {(str(k), _norm(v)) for k, v in theirs.items() if _scalar(v)}):
            out.append((WARN, CHECK_IDENTIFIER_COLLISION,
                        f"identifiers.{key} is also on {other.get('name')} ({other_uid}): the same identifier on "
                        f"{rec.uid} and {other_uid}; an answer that depends on it is ambiguous, never a merge"))
    return out


def company_flags_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    for key, item in _items(rec.fm):
        if not isinstance(item, dict) or "flags" not in item:
            continue
        flags = item.get("flags")
        if not isinstance(flags, list) or not flags or not all(_one_of(flag, FLAGS) for flag in flags):
            out.append((ERROR, CHECK_FLAGS_VALID,
                        f"{key} item flags must be a non-empty list from {sorted(FLAGS)}, found {str(flags)[:40]}"))
        if "flag_note" in item and not isinstance(item["flag_note"], str):
            out.append((ERROR, CHECK_FLAGS_VALID, f"{key} item flag_note must be a string"))
    return out


def company_no_people_list(rec: Record, ctx: Ctx) -> list:
    out = []
    for field in PEOPLE_LIST_FIELDS:
        if rec.fm.get(field) not in (None, "", [], {}):
            out.append((_new_rule_grade(rec), CHECK_NO_PEOPLE_LIST,
                        f"{field} holds a list of people: who works at a company is derived from each "
                        f"person's affiliations and never stored on the company (Rule 8)"))
    return out


#: (check id, function), in the capsule's order. One function per check.
CHECKS = (
    (CHECK_TYPE_LITERAL, company_type_literal),
    (CHECK_NAME_PRESENT, company_name_present),
    (CHECK_STATUS_ENUM, company_status_enum),
    (CHECK_STATE_MATCHES_STATUS, company_state_matches_status),
    (CHECK_PRINCIPAL_VALID, company_principal_valid),
    (CHECK_LEVELS_VALID, company_levels_valid),
    (CHECK_SOURCES_RESOLVE, company_sources_resolve),
    (CHECK_CONFIRMED_CITES_PRINCIPAL, company_confirmed_cites_principal),
    (CHECK_IDENTIFIERS_VALID, company_identifiers_valid),
    (CHECK_NO_CONTACT_DETAILS, company_no_contact_details),
    (CHECK_OWNERS_VALID, company_owners_valid),
    (CHECK_ACTIVE_HAS_ANCHOR, company_active_has_anchor),
    (CHECK_ALIAS_COLLISION, company_alias_collision),
    (CHECK_MERGED_INTO_RESOLVES, company_merged_into_resolves),
    (CHECK_ROLES_VALID, company_roles_valid),
    (CHECK_IDENTIFIER_COLLISION, company_identifier_collision),
    (CHECK_FLAGS_VALID, company_flags_valid),
    (CHECK_NO_PEOPLE_LIST, company_no_people_list),
)


def check_record(fm: dict, body: str, ctx: Ctx, *, frontmatter_text: str = "",
                 uid: Optional[str] = None) -> list:
    """[(grade, check, message)] for one record. A malformed field is the named finding of
    the check that owns it, and no check's failure stops the others (A11)."""
    rec = Record(uid=str(uid if uid is not None else fm.get("uid")), fm=fm, body=body or "",
                 frontmatter_text=frontmatter_text or "")
    out = []
    for check_id, check in CHECKS:
        try:
            out.extend(check(rec, ctx))
        except Malformed as exc:
            out.append((ERROR, check_id, str(exc)))
        except Exception as exc:  # noqa: BLE001 -- A11: a library never raises on record content
            out.append((ERROR, check_id, f"could not check this record: {type(exc).__name__}: {str(exc)[:80]}"))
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


def run_all_company_checks(vault, only=None) -> tuple:
    """check-one / validator entry point for `type: company`: (findings, n, defects)."""
    from lib import governed_path, index_surfaces  # noqa: PLC0415

    vault = Path(vault)
    union = index_surfaces.load_index_records(vault, include_archive=True)
    current_uids = {str(r.get("uid")) for r in index_surfaces.load_index_records(vault) if r.get("uid")}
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

    fm_cache: dict = {}

    def fm_of(uid: str) -> Optional[dict]:
        if uid not in fm_cache:
            path = path_of(uid)
            try:
                fm_cache[uid] = _read(path)[0] if path else None
            except ValueError:
                fm_cache[uid] = None
        return fm_cache[uid]

    # A person is a record whose file is found, parses and declares person; a row that still
    # says person over a missing or retyped file is no person (A210 R2).
    people = {}
    for uid, row in rows.items():
        if row.get("type") == "person":
            fm = fm_of(uid)
            if fm is not None and fm.get("type") == "person":
                people[uid] = fm

    loaded: dict = {}
    unreadable: dict = {}
    malformed: dict = {}
    wanted = {str(u) for u in only} if only else set()
    candidates = sorted({u for u, r in rows.items() if r.get("type") == TYPE} | wanted)
    for uid in candidates:
        path = path_of(uid)
        if path is None:
            # An indexed company whose file cannot be found is a finding, never a record that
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
        # The file says what the record is: a row that still says company over a file that now
        # declares another type is that type's record, checked by its own family (A210 R3).
        if fm.get("type") != TYPE:
            # A type that names no type at all is no other family's: under a company row the
            # record stays a target, malformed, and is counted (A210 R7).
            why = _no_type(fm)
            if why and rows.get(uid, {}).get("type") == TYPE:
                malformed[uid] = f"{why}; its index row says {TYPE}"
            continue
        loaded[uid] = Record(uid=uid, fm=fm, body=body, frontmatter_text=fm_text)

    # A source resolves only when its file is found and its frontmatter parses; an index row
    # alone proves nothing (A210 R2).
    ctx = Ctx(people=people,
              companies={uid: rec.fm for uid, rec in loaded.items()},
              current={uid for uid in loaded if uid in current_uids},
              resolve=lambda uid: fm_of(uid) is not None,
              source_fm=fm_of)

    targets = sorted(wanted & (set(loaded) | set(unreadable) | set(malformed))) if only else \
        sorted(u for u in current_uids if u in loaded or u in unreadable or u in malformed)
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
