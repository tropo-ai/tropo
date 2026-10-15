"""The interaction type's checks, behind OS callers (ERM B2, dev-spec f01569bcd334).

PROVENANCE (source credit, not a dependency): ported check for check from interaction_verify.py,
the reference verifier in Cosmo C24's record kit (MindBridge origin 9307654), for the capsule
draft at MindBridge origin cca66f3. The 21 check ids are unchanged; the amendments add five;
nothing here imports, reads or names a file of that Studio.

AMENDED as the interaction capsule (91c8b768f179) is amended at 1.0:

  A1  portable: parties and sources resolve through this Studio's index, at any uid shape;
  A5  the capsule and the checks say the same thing: `occurrence` and `occurred` are
      required (check 5), a null date needs an occurred_note (check 6, now an ERROR), and
      four shape checks are added: a title starts with a date (interaction-title-date-first),
      a summary is one or two sentences (interaction-summary-short), a scheduled record whose
      period has ended is named (interaction-scheduled-not-past). A partial date stays
      partial in every comparison: 2026-03 is the month, never March 1st;
  A6  what counts as two parties having discussed something is lib/direct_contact.py, the
      one definition, which these checks do not restate;
  A7  participants make sense: one party never holds attended and invited on one record,
      an introduction's three roles are three distinct parties (interaction-parties-distinct),
      and a party resolves, through the current-and-archive union, to a person or company
      (check 13 refuses any other type). A party archived or merged after the interaction
      was recorded stays a valid party: the reference is history and is never rewritten;
  A8  a confirmation is a human principal's act (interaction-confirmed-by-principal): a
      human principal of this Studio, or a person whose principal_uid names one, read
      through the existing principal identity; the agent that created the record, any agent
      and any unresolved actor are refused; a confirmed_source that does not resolve is named;
  A10 check 20 calls the shared scan, lib/personal_contact.scan, with allow_email_work=False;
  A11 a malformed record is a finding, never a traceback.

GRADES. A rule this adoption makes stricter (A5's required occurrence and occurred and the
occurred_note, A7, A8) is a WARN for a record stamped capsule_version 0.1 and an ERROR for a
new one; 0.1 compatibility is retained, and any later tightening is a separate, approved
migration change (AC15).

ENTRY. `run_all_interaction_checks(vault, only=None) -> (findings, n, defects)`, the
check-family shape of lib/person_checks.py, called by tropo-validate's "interaction records"
section and tropo-check-one's DISPATCHER row. It reads only; no CLI, no converter.

The index finds records; the file says what they are (Argus A210, rulings R1 to R3, as in
lib/person_checks.py). A current row of type interaction whose file cannot be found is
reported unreadable by uid. A record is an interaction, and a party is a person or a
company, only when its file is found, its frontmatter parses and it declares that type; a
row that still says interaction over a file that now says otherwise belongs to that other
type's family. A source or party resolves only when its file is found and its frontmatter
parses: a row alone proves nothing.

Frontmatter parses by the Studio's canonical reader for the file's format: a .py tool's
through lib/python_tool_frontmatter (R6), an mcp-tool's JSON tropo_metadata as
lib/json_tool_metadata parses it, the one parse the indexer's serialization is built on, with
no YAML round trip (R8, R8b), Markdown's through the split, so a
tool named as a party is a record of the wrong type, not an unresolved one. A file under an interaction
row whose type is missing, null, not a string or empty names no other family, so it stays
a target and is reported malformed by uid (R7).
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yaml

TYPE = "interaction"
ERROR = "ERROR"
WARN = "WARN"

CHECK_TYPE_LITERAL = "interaction-type-literal"
CHECK_STATUS_ENUM = "interaction-status-enum"
CHECK_TITLE_PRESENT = "interaction-title-present"
CHECK_KIND_ENUM = "interaction-kind-enum"
CHECK_OCCURRENCE_VALID = "interaction-occurrence-valid"
CHECK_UNDATED_EXPLAINED = "interaction-undated-explained"
CHECK_FUTURE_NOT_OCCURRED = "interaction-future-not-occurred"
CHECK_SCHEDULED_NO_ATTENDANCE = "interaction-scheduled-no-attendance"
CHECK_PARTICIPANTS_VALID = "interaction-participants-valid"
CHECK_ROLES_FIT_TYPE = "interaction-roles-fit-type"
CHECK_REQUIRED_ROLES = "interaction-required-roles"
CHECK_PARTIES_RESOLVE = "interaction-parties-resolve"
CHECK_PARTY_KIND = "interaction-party-kind"
CHECK_SOURCE_VALID = "interaction-source-valid"
CHECK_SOURCE_RESOLVES = "interaction-source-resolves"
CHECK_LEVEL_VALID = "interaction-level-valid"
CHECK_CONFIRMED_COMPLETE = "interaction-confirmed-complete"
CHECK_CONFIRMED_CITES_PRINCIPAL = "interaction-confirmed-cites-principal"
CHECK_SUMMARY_NOT_SOURCED = "interaction-summary-not-sourced"
CHECK_NO_PERSONAL_CONTACT = "interaction-no-personal-contact"
CHECK_FLAGS_VALID = "interaction-flags-valid"
CHECK_TITLE_DATE_FIRST = "interaction-title-date-first"
CHECK_SUMMARY_SHORT = "interaction-summary-short"
CHECK_SCHEDULED_NOT_PAST = "interaction-scheduled-not-past"
CHECK_PARTIES_DISTINCT = "interaction-parties-distinct"
CHECK_CONFIRMED_BY_PRINCIPAL = "interaction-confirmed-by-principal"

#: The capsule's checks, in its order: the reference kit's 21, then the five the amendments add.
CHECK_IDS = (
    CHECK_TYPE_LITERAL, CHECK_STATUS_ENUM, CHECK_TITLE_PRESENT, CHECK_KIND_ENUM,
    CHECK_OCCURRENCE_VALID, CHECK_UNDATED_EXPLAINED, CHECK_FUTURE_NOT_OCCURRED,
    CHECK_SCHEDULED_NO_ATTENDANCE, CHECK_PARTICIPANTS_VALID, CHECK_ROLES_FIT_TYPE,
    CHECK_REQUIRED_ROLES, CHECK_PARTIES_RESOLVE, CHECK_PARTY_KIND, CHECK_SOURCE_VALID,
    CHECK_SOURCE_RESOLVES, CHECK_LEVEL_VALID, CHECK_CONFIRMED_COMPLETE,
    CHECK_CONFIRMED_CITES_PRINCIPAL, CHECK_SUMMARY_NOT_SOURCED, CHECK_NO_PERSONAL_CONTACT,
    CHECK_FLAGS_VALID, CHECK_TITLE_DATE_FIRST, CHECK_SUMMARY_SHORT, CHECK_SCHEDULED_NOT_PAST,
    CHECK_PARTIES_DISTINCT, CHECK_CONFIRMED_BY_PRINCIPAL,
)

#: Each check's grade for a new (1.0) record, as the capsule's check list declares it.
CHECK_GRADES = {
    CHECK_TYPE_LITERAL: ERROR, CHECK_STATUS_ENUM: ERROR, CHECK_TITLE_PRESENT: ERROR,
    CHECK_KIND_ENUM: ERROR, CHECK_OCCURRENCE_VALID: ERROR, CHECK_UNDATED_EXPLAINED: ERROR,
    CHECK_FUTURE_NOT_OCCURRED: ERROR, CHECK_SCHEDULED_NO_ATTENDANCE: ERROR,
    CHECK_PARTICIPANTS_VALID: ERROR, CHECK_ROLES_FIT_TYPE: ERROR, CHECK_REQUIRED_ROLES: ERROR,
    CHECK_PARTIES_RESOLVE: WARN, CHECK_PARTY_KIND: ERROR, CHECK_SOURCE_VALID: ERROR,
    CHECK_SOURCE_RESOLVES: WARN, CHECK_LEVEL_VALID: ERROR, CHECK_CONFIRMED_COMPLETE: ERROR,
    CHECK_CONFIRMED_CITES_PRINCIPAL: WARN, CHECK_SUMMARY_NOT_SOURCED: WARN,
    CHECK_NO_PERSONAL_CONTACT: ERROR, CHECK_FLAGS_VALID: ERROR, CHECK_TITLE_DATE_FIRST: WARN,
    CHECK_SUMMARY_SHORT: WARN, CHECK_SCHEDULED_NOT_PAST: WARN, CHECK_PARTIES_DISTINCT: ERROR,
    CHECK_CONFIRMED_BY_PRINCIPAL: ERROR,
}

LEVELS = frozenset({"confirmed", "sourced", "unverified"})
#: The interaction state machine has two states and no others (AC1: no new state).
STATUSES = frozenset({"active", "archived"})
STATES = frozenset({"active", "archived"})
OCCURRENCES = frozenset({"occurred", "scheduled"})
BASES = frozenset({"primary", "summary"})
FLAGS = frozenset({"contested", "superseded", "retracted"})
TYPE_ROLES = {
    "email": frozenset({"author", "recipient", "cc", "bcc", "mentioned"}),
    "message": frozenset({"author", "recipient", "mentioned"}),
    "meeting": frozenset({"attended", "invited", "mentioned"}),
    "call": frozenset({"attended", "invited", "mentioned"}),
    "conversation": frozenset({"attended", "invited", "mentioned"}),
    # an introduction is often an email that others are copied on
    "introduction": frozenset({"introducer", "introduced", "introduced_to", "recipient", "cc", "bcc", "mentioned"}),
    "mention": frozenset({"author", "mentioned"}),
}
KINDS = frozenset(TYPE_ROLES)
ROLES = frozenset().union(*TYPE_ROLES.values())
REQUIRED_ROLES = {"email": ("author",), "message": ("author",),
                  "introduction": ("introducer", "introduced", "introduced_to")}
INTRODUCTION_ROLES = ("introducer", "introduced", "introduced_to")
#: A7: what a party resolves to. A record of any other type is refused.
PARTY_TYPES = frozenset({"person", "company"})
TITLE_MAX = 160
SUMMARY_MAX_SENTENCES = 2
ZERO_ONE = "0.1"
_REQUIRED_PLACEHOLDER = "<!-- REQUIRED"
#: A date as YYYY, YYYY-MM or YYYY-MM-DD: a partial date stays partial.
_PARTIAL_DATE = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")
#: A title that starts with such a date.
_DATE_FIRST = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?(?![\d-])")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


def _utc_today() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()


@dataclass
class Record:
    uid: str
    fm: dict
    body: str = ""
    frontmatter_text: str = ""


class Malformed(Exception):
    """A field in the wrong shape. Raised inside the check that owns the field and turned
    into that check's named finding by check_record, never past it (A11)."""


class Ctx:
    """What a check may ask the Studio. Tests inject a fake one, as the reference kit did.

    `parties` maps the uid of every person and company record in the union (current and
    archive) whose file declares that type to the type (A7). `confirmer(label)` answers A8:
    None when the label resolves to a human principal of this Studio or to a person linked
    to one, else why not."""

    def __init__(self, parties: Optional[dict] = None,
                 resolve: Optional[Callable[[str], object]] = None,
                 source_fm: Optional[Callable[[str], Optional[dict]]] = None,
                 today: Optional[_dt.date] = None,
                 confirmer: Optional[Callable[[str], Optional[str]]] = None) -> None:
        self.parties = parties or {}
        self._resolve = resolve or (lambda _uid: None)
        self._source_fm = source_fm or (lambda _uid: None)
        self.today = today or _utc_today()
        self._confirmer = confirmer or (
            lambda _label: "cannot be read through a principal identity here (none was given)")

    def resolve(self, uid: str):
        return self._resolve(uid)

    def source_fm(self, uid: str) -> Optional[dict]:
        return self._source_fm(uid)

    def confirmer_refusal(self, label: str) -> Optional[str]:
        return self._confirmer(label)


def _norm(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def _one_of(value, allowed) -> bool:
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


def period(value) -> Optional[tuple]:
    """(first day, last day) of a YYYY, YYYY-MM or YYYY-MM-DD value (a date object counts),
    or None when it is not one. The value itself is never rewritten: a month stays a month,
    and every comparison asks the whole period (A5)."""
    if isinstance(value, _dt.datetime):
        return value.date(), value.date()
    if isinstance(value, _dt.date):
        return value, value
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)                       # YAML reads an unquoted 2026 as a number
    if not isinstance(value, str):
        return None
    match = _PARTIAL_DATE.fullmatch(value.strip())
    if not match:
        return None
    year, month, day = int(match.group(1)), match.group(2), match.group(3)
    try:
        if day:
            one = _dt.date(year, int(month), int(day))
            return one, one
        if month:
            first = _dt.date(year, int(month), 1)
            following = _dt.date(year + (int(month) == 12), int(month) % 12 + 1, 1)
            return first, following - _dt.timedelta(days=1)
        return _dt.date(year, 1, 1), _dt.date(year, 12, 31)
    except ValueError:
        return None


def _new_rule_grade(rec: "Record") -> str:
    """WARN for a record stamped 0.1, ERROR for a new one (AC15)."""
    return WARN if str(rec.fm.get("capsule_version")) == ZERO_ONE else ERROR


def _participants(fm: dict) -> list:
    """The participant maps, for every check but the one that owns the field's shape."""
    parts = fm.get("participants")
    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []


def _source(fm: dict) -> dict:
    source = fm.get("source")
    return source if isinstance(source, dict) else {}


def _occurrence(fm: dict):
    return fm.get("occurrence", "occurred")


# ---- the checks ----------------------------------------------------------------------------------
def interaction_type_literal(rec: Record, ctx: Ctx) -> list:
    out = []
    if rec.fm.get("type") != TYPE:
        out.append((ERROR, CHECK_TYPE_LITERAL, f"type is {rec.fm.get('type')!r}, not interaction"))
    if rec.fm.get("uid") in (None, ""):
        out.append((ERROR, CHECK_TYPE_LITERAL,
                    f"the record carries no uid in its frontmatter (it is known here as {rec.uid})"))
    return out


def interaction_status_enum(rec: Record, ctx: Ctx) -> list:
    status, state = rec.fm.get("status"), rec.fm.get("state")
    if not _one_of(status, STATUSES):
        return [(ERROR, CHECK_STATUS_ENUM, f"status {status!r} is not one of {sorted(STATUSES)}")]
    if (state == "archived") != (status == "archived") or not _one_of(state, STATES):
        return [(ERROR, CHECK_STATUS_ENUM, f"state {state!r} does not match status {status!r}")]
    return []


def interaction_title_present(rec: Record, ctx: Ctx) -> list:
    title = rec.fm.get("title")
    if not title or len(str(title)) > TITLE_MAX:
        return [(ERROR, CHECK_TITLE_PRESENT, f"title must be present and at most {TITLE_MAX} characters")]
    return []


def interaction_kind_enum(rec: Record, ctx: Ctx) -> list:
    kind = rec.fm.get("interaction_type")
    if _unfilled(kind):
        return [(ERROR, CHECK_KIND_ENUM, "interaction_type is unfilled: it still holds the template's REQUIRED placeholder")]
    if not _one_of(kind, KINDS):
        return [(ERROR, CHECK_KIND_ENUM, f"interaction_type {str(kind)[:60]!r} is not one of {sorted(KINDS)}")]
    return []


def interaction_occurrence_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    grade = _new_rule_grade(rec)
    if "occurrence" not in rec.fm:
        out.append((grade, CHECK_OCCURRENCE_VALID, "occurrence is missing: it is required (occurred or scheduled)"))
    elif not _one_of(rec.fm["occurrence"], OCCURRENCES):
        out.append((ERROR, CHECK_OCCURRENCE_VALID,
                    f"occurrence {str(rec.fm['occurrence'])[:40]!r} is not one of {sorted(OCCURRENCES)}"))
    if "occurred" not in rec.fm:
        out.append((grade, CHECK_OCCURRENCE_VALID,
                    "occurred is missing: it is required (a date, a month, a year, or null with an occurred_note)"))
    else:
        when = rec.fm["occurred"]
        if _unfilled(when):
            out.append((ERROR, CHECK_OCCURRENCE_VALID, "occurred is unfilled: it still holds the template's REQUIRED placeholder"))
        elif when is not None and period(when) is None:
            out.append((ERROR, CHECK_OCCURRENCE_VALID, f"occurred {str(when)[:60]!r} is not YYYY, YYYY-MM, YYYY-MM-DD or null"))
    if rec.fm.get("occurred_time") is not None and not isinstance(rec.fm.get("occurred_time"), str):
        out.append((ERROR, CHECK_OCCURRENCE_VALID, "occurred_time must be a string"))
    return out


def interaction_undated_explained(rec: Record, ctx: Ctx) -> list:
    if "occurred" in rec.fm and rec.fm["occurred"] is None and not rec.fm.get("occurred_note"):
        return [(_new_rule_grade(rec), CHECK_UNDATED_EXPLAINED, "no date and no occurred_note saying why")]
    return []


def interaction_future_not_occurred(rec: Record, ctx: Ctx) -> list:
    span = period(rec.fm.get("occurred"))
    if _occurrence(rec.fm) == "occurred" and span and span[0] > ctx.today:
        return [(ERROR, CHECK_FUTURE_NOT_OCCURRED,
                 f"occurred {rec.fm.get('occurred')} begins after {ctx.today}; mark it scheduled")]
    return []


def interaction_scheduled_no_attendance(rec: Record, ctx: Ctx) -> list:
    if _occurrence(rec.fm) == "scheduled" and any(p.get("role") == "attended" for p in _participants(rec.fm)):
        return [(ERROR, CHECK_SCHEDULED_NO_ATTENDANCE, "scheduled, but a participant is marked attended")]
    return []


def interaction_participants_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    parts = rec.fm.get("participants")
    if parts is not None and not isinstance(parts, list):
        raise Malformed(f"participants must be a list of participant maps, found {type(parts).__name__}")
    if not parts:
        return [(ERROR, CHECK_PARTICIPANTS_VALID, "at least one participant is required")]
    for i, part in enumerate(parts):
        if not isinstance(part, dict):
            out.append((ERROR, CHECK_PARTICIPANTS_VALID,
                        f"participants[{i}] must be a map with name, party and role, found {type(part).__name__}"))
            continue
        unfilled = [field for field in ("name", "role", "party") if _unfilled(part.get(field))]
        if unfilled:
            out.append((ERROR, CHECK_PARTICIPANTS_VALID,
                        f"participants[{i}] is unfilled: {', '.join(unfilled)} still hold the template's REQUIRED placeholder"))
            continue
        party = part.get("party")
        if (not str(part.get("name") or "").strip() or not _one_of(part.get("role"), ROLES) or "party" not in part
                or (party is not None and not _scalar(party))):
            out.append((ERROR, CHECK_PARTICIPANTS_VALID,
                        f"a participant needs name, party (a uid or null) and a role in {sorted(ROLES)}: {str(part)[:60]}"))
        elif part.get("group") not in (None, True) or (part.get("group") and party is not None):
            out.append((ERROR, CHECK_PARTICIPANTS_VALID,
                        f"group is true or absent, and a group has party null: {str(part.get('name'))[:40]}"))
    return out


def interaction_roles_fit_type(rec: Record, ctx: Ctx) -> list:
    out = []
    kind = rec.fm.get("interaction_type")
    if not _one_of(kind, KINDS):
        return []
    for part in _participants(rec.fm):
        role = part.get("role")
        if _one_of(role, ROLES) and role not in TYPE_ROLES[kind]:
            out.append((ERROR, CHECK_ROLES_FIT_TYPE,
                        f"role {role} does not fit a {kind} (allowed: {sorted(TYPE_ROLES[kind])})"))
    return out


def interaction_required_roles(rec: Record, ctx: Ctx) -> list:
    kind = rec.fm.get("interaction_type")
    if not _one_of(kind, KINDS):
        return []
    held = {p.get("role") for p in _participants(rec.fm) if _scalar(p.get("role"))}
    return [(ERROR, CHECK_REQUIRED_ROLES, f"a {kind} needs a participant with role {need}")
            for need in REQUIRED_ROLES.get(kind, ()) if need not in held]


def _named_parties(fm: dict):
    """(participant, party) for each participant that is one party, not a group."""
    for part in _participants(fm):
        if part.get("group") or _unfilled(part.get("party")) or _unfilled(part.get("name")):
            continue
        yield part, part.get("party")


def interaction_parties_resolve(rec: Record, ctx: Ctx) -> list:
    out = []
    for part, party in _named_parties(rec.fm):
        if party is None:
            out.append((WARN, CHECK_PARTIES_RESOLVE, f"no record yet for {str(part.get('name'))[:40]}"))
        elif _scalar(party) and str(party) not in ctx.parties and not ctx.resolve(str(party)):
            out.append((WARN, CHECK_PARTIES_RESOLVE, f"party {party} ({str(part.get('name'))[:30]}) does not resolve"))
    return out


def interaction_party_kind(rec: Record, ctx: Ctx) -> list:
    out = []
    for part, party in _named_parties(rec.fm):
        if _scalar(party) and str(party) not in ctx.parties and ctx.resolve(str(party)):
            out.append((_new_rule_grade(rec), CHECK_PARTY_KIND,
                        f"party {party} ({str(part.get('name'))[:30]}) is a record but not a person or a company"))
    return out


def interaction_source_valid(rec: Record, ctx: Ctx) -> list:
    source = rec.fm.get("source")
    if source is not None and not isinstance(source, dict):
        raise Malformed(f"source must be a map with uid, where and basis, found {type(source).__name__}")
    source = source or {}
    unfilled = [f"source.{field}" for field in ("uid", "where", "basis") if _unfilled(source.get(field))]
    if unfilled:
        return [(ERROR, CHECK_SOURCE_VALID,
                 f"source is unfilled: {', '.join(unfilled)} still hold the template's REQUIRED placeholder")]
    if not source.get("uid") or not _scalar(source.get("uid")) or not source.get("where") \
            or not _one_of(source.get("basis"), BASES):
        return [(ERROR, CHECK_SOURCE_VALID,
                 f"source needs uid, where and basis in {sorted(BASES)}: {str(rec.fm.get('source'))[:70]}")]
    return []


def interaction_source_resolves(rec: Record, ctx: Ctx) -> list:
    uid = _source(rec.fm).get("uid")
    if _scalar(uid) and uid and not _unfilled(uid) and not ctx.resolve(str(uid)):
        return [(WARN, CHECK_SOURCE_RESOLVES, f"source {uid} does not resolve")]
    return []


def interaction_level_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    if not _one_of(rec.fm.get("level"), LEVELS):
        out.append((ERROR, CHECK_LEVEL_VALID, f"level {rec.fm.get('level')!r} is not one of {sorted(LEVELS)}"))
    if not str(rec.fm.get("summary") or "").strip():
        out.append((ERROR, CHECK_LEVEL_VALID, "summary is missing"))
    return out


def interaction_confirmed_complete(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("level") != "confirmed":
        return []
    if not rec.fm.get("confirmed_by") or _as_date(rec.fm.get("confirmed_on")) is None \
            or not rec.fm.get("confirmed_source"):
        return [(ERROR, CHECK_CONFIRMED_COMPLETE,
                 "confirmed needs confirmed_by, confirmed_on (a date) and confirmed_source")]
    return []


def interaction_confirmed_cites_principal(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("level") != "confirmed":
        return []
    source = rec.fm.get("confirmed_source")
    if not _scalar(source) or not source:
        return []
    source_fm = ctx.source_fm(str(source))
    if source_fm is None:
        # A8: the reference was silent when the source did not resolve; it is named.
        return [(WARN, CHECK_CONFIRMED_CITES_PRINCIPAL,
                 f"confirmed_source {source} does not resolve: nothing shows the principal's own words")]
    if not source_fm.get("surfaced_by"):
        return [(WARN, CHECK_CONFIRMED_CITES_PRINCIPAL, f"confirmed_source {source} has no surfaced_by")]
    return []


def interaction_summary_not_sourced(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("level") == "sourced" and _source(rec.fm).get("basis") == "summary":
        return [(WARN, CHECK_SUMMARY_NOT_SOURCED,
                 "level is sourced but the basis is a summary; a summary of items not held is unverified")]
    return []


def interaction_no_personal_contact(rec: Record, ctx: Ctx) -> list:
    from lib import personal_contact  # noqa: PLC0415 -- the rule's one home (A10)

    return [(grade, CHECK_NO_PERSONAL_CONTACT, message)
            for grade, _path, message in personal_contact.scan(
                rec.fm, rec.body, rec.frontmatter_text, allow_email_work=False)]


def interaction_flags_valid(rec: Record, ctx: Ctx) -> list:
    out = []
    if "flags" in rec.fm:
        flags = rec.fm.get("flags")
        if not isinstance(flags, list) or not flags or not all(_one_of(flag, FLAGS) for flag in flags):
            out.append((ERROR, CHECK_FLAGS_VALID,
                        f"flags must be a non-empty list from {sorted(FLAGS)}, found {str(flags)[:40]}"))
    if "flag_note" in rec.fm and not isinstance(rec.fm["flag_note"], str):
        out.append((ERROR, CHECK_FLAGS_VALID, "flag_note must be a string"))
    return out


def interaction_title_date_first(rec: Record, ctx: Ctx) -> list:
    title = rec.fm.get("title")
    if isinstance(title, str) and title.strip() and not _DATE_FIRST.match(title.strip()):
        return [(WARN, CHECK_TITLE_DATE_FIRST, "title does not start with a date (YYYY-MM-DD, YYYY-MM or YYYY)")]
    return []


def interaction_summary_short(rec: Record, ctx: Ctx) -> list:
    summary = rec.fm.get("summary")
    if not isinstance(summary, str):
        return []
    sentences = [s for s in _SENTENCE_BREAK.split(summary.strip()) if s.strip()]
    if len(sentences) > SUMMARY_MAX_SENTENCES:
        return [(WARN, CHECK_SUMMARY_SHORT,
                 f"summary runs to {len(sentences)} sentences; it is one or two, and the source holds the rest")]
    return []


def interaction_scheduled_not_past(rec: Record, ctx: Ctx) -> list:
    span = period(rec.fm.get("occurred"))
    if _occurrence(rec.fm) == "scheduled" and span and span[1] < ctx.today:
        return [(WARN, CHECK_SCHEDULED_NOT_PAST,
                 f"scheduled for {rec.fm.get('occurred')}, a period that ended before {ctx.today}: "
                 f"amend it in place to say what happened (Rule 3)")]
    return []


def _who(part: dict) -> tuple:
    party = part.get("party")
    if _scalar(party) and str(party).strip():
        return ("party", str(party))
    return ("name", _norm(part.get("name")))


def interaction_parties_distinct(rec: Record, ctx: Ctx) -> list:
    out = []
    grade = _new_rule_grade(rec)
    parts = [part for part, _party in _named_parties(rec.fm)]
    attended = {_who(p) for p in parts if p.get("role") == "attended"}
    invited = {_who(p) for p in parts if p.get("role") == "invited"}
    both = sorted(attended & invited)
    for _kind, who in both:
        out.append((grade, CHECK_PARTIES_DISTINCT,
                    f"{who} holds both attended and invited: an invitation is not attendance, and one party is one or the other"))
    if rec.fm.get("interaction_type") == "introduction":
        roles_of: dict = {}
        for part in parts:
            if part.get("role") in INTRODUCTION_ROLES:
                roles_of.setdefault(_who(part), set()).add(part.get("role"))
        for (_kind, who), roles in sorted(roles_of.items()):
            if len(roles) > 1:
                out.append((grade, CHECK_PARTIES_DISTINCT,
                            f"{who} holds {', '.join(sorted(roles))}: introducer, introduced and introduced_to "
                            f"are three distinct parties"))
    return out


def interaction_confirmed_by_principal(rec: Record, ctx: Ctx) -> list:
    if rec.fm.get("level") != "confirmed":
        return []
    confirmer = rec.fm.get("confirmed_by")
    if confirmer in (None, ""):
        return []                        # check 17 names a missing confirmed_by
    if not _scalar(confirmer):
        return [(ERROR, CHECK_CONFIRMED_BY_PRINCIPAL, f"confirmed_by must be one actor, found {type(confirmer).__name__}")]
    grade = _new_rule_grade(rec)
    actor = str(confirmer).strip()
    created_by = str(rec.fm.get("created_by") or "").strip()
    refusal = ctx.confirmer_refusal(actor)
    if created_by and actor == created_by and refusal is not None:
        return [(grade, CHECK_CONFIRMED_BY_PRINCIPAL,
                 f"confirmed_by {actor!r} is the agent that created this record: an agent never confirms its own claim")]
    if refusal is not None:
        return [(grade, CHECK_CONFIRMED_BY_PRINCIPAL, f"confirmed_by {actor!r} {refusal}")]
    return []


#: (check id, function), in the capsule's order. One function per check.
CHECKS = (
    (CHECK_TYPE_LITERAL, interaction_type_literal),
    (CHECK_STATUS_ENUM, interaction_status_enum),
    (CHECK_TITLE_PRESENT, interaction_title_present),
    (CHECK_KIND_ENUM, interaction_kind_enum),
    (CHECK_OCCURRENCE_VALID, interaction_occurrence_valid),
    (CHECK_UNDATED_EXPLAINED, interaction_undated_explained),
    (CHECK_FUTURE_NOT_OCCURRED, interaction_future_not_occurred),
    (CHECK_SCHEDULED_NO_ATTENDANCE, interaction_scheduled_no_attendance),
    (CHECK_PARTICIPANTS_VALID, interaction_participants_valid),
    (CHECK_ROLES_FIT_TYPE, interaction_roles_fit_type),
    (CHECK_REQUIRED_ROLES, interaction_required_roles),
    (CHECK_PARTIES_RESOLVE, interaction_parties_resolve),
    (CHECK_PARTY_KIND, interaction_party_kind),
    (CHECK_SOURCE_VALID, interaction_source_valid),
    (CHECK_SOURCE_RESOLVES, interaction_source_resolves),
    (CHECK_LEVEL_VALID, interaction_level_valid),
    (CHECK_CONFIRMED_COMPLETE, interaction_confirmed_complete),
    (CHECK_CONFIRMED_CITES_PRINCIPAL, interaction_confirmed_cites_principal),
    (CHECK_SUMMARY_NOT_SOURCED, interaction_summary_not_sourced),
    (CHECK_NO_PERSONAL_CONTACT, interaction_no_personal_contact),
    (CHECK_FLAGS_VALID, interaction_flags_valid),
    (CHECK_TITLE_DATE_FIRST, interaction_title_date_first),
    (CHECK_SUMMARY_SHORT, interaction_summary_short),
    (CHECK_SCHEDULED_NOT_PAST, interaction_scheduled_not_past),
    (CHECK_PARTIES_DISTINCT, interaction_parties_distinct),
    (CHECK_CONFIRMED_BY_PRINCIPAL, interaction_confirmed_by_principal),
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


# ---- the principal identity (A8) ---------------------------------------------------------------
def _identity_module():
    """The Studio's own principal resolver, `.tropo/scripts/lib/_identity.py`, loaded by path
    from the Studio this library runs in. None when it cannot be loaded, and then every
    confirmer is refused: a resolver that is missing never reads as a pass."""
    path = Path(__file__).resolve().parents[3] / ".tropo" / "scripts" / "lib" / "_identity.py"
    try:
        spec = importlib.util.spec_from_file_location("_interaction_checks_identity", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:  # noqa: BLE001 -- fail closed, see above
        return None


def _human_refusal(fm: Optional[dict], identity) -> Optional[str]:
    """None when `fm` is an active human principal record, else why not."""
    if fm is None:
        return "does not resolve"
    active = (identity._is_active_principal(fm) if identity is not None
              else fm.get("type") in ("principal", "human")
              and fm.get("status") not in ("superseded", "tombstone", "retired"))
    if not active:
        return "is not an active principal record"
    if fm.get("principal_class") != "human":
        return (f"is a {fm.get('principal_class') or 'class-less'} principal, not a human principal: "
                f"an agent never confirms")
    return None


def make_confirmer(vault: Path, fm_of: Callable[[str], Optional[dict]]) -> Callable[[str], Optional[str]]:
    """A8, through the existing principal identity: a human principal of this Studio, or a
    person record whose principal_uid names one (the person-to-principal link). A person with
    no such link is a contact, not an authority. A slug (the legacy 0.1 value) is read
    through the principal registry, the active principal records and their slug_aliases."""
    identity = _identity_module()

    def refusal(label: str) -> Optional[str]:
        fm = fm_of(label)
        if fm is not None:
            kind = fm.get("type")
            if kind in ("principal", "human"):
                why = _human_refusal(fm, identity)
                return None if why is None else f"names principal {label}, which {why}"
            if kind == "person":
                linked = fm.get("principal_uid")
                if not linked:
                    return "names a person record with no principal_uid: a contact, not an authority"
                why = _human_refusal(fm_of(str(linked)), identity)
                return None if why is None else f"names a person whose principal_uid {linked} {why}"
            return f"names a {kind} record, not a human principal"
        if identity is None:
            return "cannot be read through the principal identity (it could not be loaded here)"
        resolved = identity._resolve_principal_uid(label, vault)
        if resolved is None:
            return "does not resolve to a principal of this Studio: an unresolved actor"
        why = _human_refusal(fm_of(str(resolved)), identity)
        return None if why is None else f"resolves to principal {resolved}, which {why}"

    return refusal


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


def run_all_interaction_checks(vault, only=None, *, today: Optional[_dt.date] = None) -> tuple:
    """check-one / validator entry point for `type: interaction`: (findings, n, defects)."""
    from lib import governed_path, index_surfaces  # noqa: PLC0415

    vault = Path(vault)
    union = index_surfaces.load_index_records(vault, include_archive=True)
    rows = {str(r.get("uid")): r for r in union if r.get("uid")}
    current_rows = {str(r.get("uid")): r for r in index_surfaces.load_index_records(vault) if r.get("uid")}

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

    # A7: an archived or merged person or company stays a party of the history it is in. A party
    # is a record whose file is found, parses and declares person or company; a row alone is no
    # party (A210 R2).
    parties = {}
    for uid, row in rows.items():
        if row.get("type") in PARTY_TYPES:
            fm = fm_of(uid)
            if fm is not None and _one_of(fm.get("type"), PARTY_TYPES):
                parties[uid] = str(fm["type"])

    loaded: dict = {}
    unreadable: dict = {}
    malformed: dict = {}
    wanted = {str(u) for u in only} if only else set()
    candidates = sorted({u for u, r in rows.items() if r.get("type") == TYPE} | wanted)
    for uid in candidates:
        path = path_of(uid)
        if path is None:
            # An indexed interaction whose file cannot be found is a finding, never a record
            # that silently stops existing (A210 R1).
            if rows.get(uid, {}).get("type") == TYPE:
                unreadable[uid] = _no_file(uid, rows[uid])
            continue
        try:
            fm, fm_text, body = _read(path)
        except ValueError as exc:
            if rows.get(uid, {}).get("type") == TYPE:
                unreadable[uid] = str(exc)
            continue
        # The file says what the record is: a row that still says interaction over a file that
        # now declares another type is that type's record, checked by its own family (A210 R3).
        if fm.get("type") != TYPE:
            # A type that names no type at all is no other family's: under an interaction row
            # the record stays a target, malformed, and is counted (A210 R7).
            why = _no_type(fm)
            if why and rows.get(uid, {}).get("type") == TYPE:
                malformed[uid] = f"{why}; its index row says {TYPE}"
            continue
        loaded[uid] = Record(uid=uid, fm=fm, body=body, frontmatter_text=fm_text)

    # A source or party resolves only when its file is found and its frontmatter parses; an
    # index row alone proves nothing (A210 R2).
    ctx = Ctx(parties=parties,
              resolve=lambda uid: fm_of(uid) is not None,
              source_fm=fm_of,
              today=today,
              confirmer=make_confirmer(vault, fm_of))

    targets = sorted(wanted & (set(loaded) | set(unreadable) | set(malformed))) if only else \
        sorted(u for u in current_rows if u in loaded or u in unreadable or u in malformed)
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
