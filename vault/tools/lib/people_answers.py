"""The people tool's answers (ERM B3, dev-spec f01506d061f0, AC5 to AC10, AC13): plain objects.

    introduction_chain(corpus, query)  AC5  who introduced me to X
    last_discussed(corpus, query)      AC6  what X and I last discussed
    owners(corpus, query)              AC7  who owns the relationship with X
    open_items(corpus, query)          AC8  what is open with X
    profile(corpus, query)                  one party and its statements, with levels and flags (show)
    board(corpus, query)               AC9  the board seats where X holds one, and the seats it cannot place
    briefing(corpus, query, as_of)     AC9  the briefing: a composition of the six answers above
    check(corpus, query, profiles)          who is this: the resolution, and unrecorded names like it
    unresolved(corpus, profiles)       AC13 the names in interactions that have no record
    audit(corpus)                      AC10 the shared check families and the contact scan of tasks

CAVEATS (AC11) travel on every answer: `index_stale`; `flagged` (a statement, an owner or an
interaction carrying contested, superseded or retracted); `contested`; `departed`;
`summary-basis-marked-sourced` and `data` (an unknown level, a missing or malformed required field),
both decided by B2's own `interaction_checks.check_record` and never restated here. A data problem
in one record is a caveat naming it; the answer goes on.

Each takes a loaded corpus (`lib/people_index.load_corpus`) and a query, resolves the query through
`lib/people_resolve`, and returns ONE plain dict: the question, the resolution's `status` and
`basis` (an answer is given only on MATCH; any other status is returned as it is, `answered:
false`), the party and, for AC5 and AC6, the principal, the answer's own fields, a `refusal` when
there is one, and the `index_stale` caveats of every record the answer asserts from. The renderer
and `--json` are the tool's (next phase): this module builds objects and never prints.

DATES (the Implementation Contract). An interaction's `occurred` is kept as recorded (a month stays
a month) and compared through B2's `interaction_checks.period`: the first and last day the value
could mean. One interaction is DEFINITELY LATER than another when its first possible day is after
the other's last possible day. `latest_set` is the set no other is definitely later than, found by
that test and never by grouping tied records (overlap is not transitive), listed by uid as DISPLAY
order only. An undated interaction sorts last and is labelled undated; it is never in a `latest`
set beside a dated one. No free-string time (`occurred_time`) takes part in any ordering: it is
carried for display only. Other lists (`direct`, `closest`, `meeting_set`) are ordered by the latest
possible day, newest first, for display; where two periods overlap that order is not evidence of
which came last, and only `latest` (with `order_established`) makes that claim.

DIRECT CONTACT is `lib/direct_contact.direct_contact`, called through its module, and nothing else
here decides it. Reading a participant's role to build `copied_on`, `invited_only` and the
role-labelled `closest` view is labelling, not that decision.

MERGED PARTIES. Interactions and tasks keep the uid they were recorded with: a party's answer
counts its own records; with `include_archived`, the archived duplicates merged into it are
brought in, each statement labelled `recorded_against` the archived party.
"""
from __future__ import annotations

import collections
import re
from pathlib import Path
from typing import Optional

from lib import company_checks, interaction_checks, people_index, people_resolve, person_checks, personal_contact
from lib import direct_contact as shared_contact

MATCH = people_resolve.MATCH
REFUSED = people_resolve.REFUSED
INTRODUCTION = "introduction"
INTRODUCER, INTRODUCED, INTRODUCED_TO = "introducer", "introduced", "introduced_to"
SCHEDULED = "scheduled"
COPIED_ROLES = frozenset({"cc", "bcc"})
INVITED_ROLE = "invited"
CLOSEST_LIMIT = 3
RANKS = {"ultimate": 0, "second": 1}
NOT_CURRENT_FLAGS = frozenset({"superseded", "retracted"})
NO_OWNER = "No owner declared."
NOT_DECLARED = "not declared"
NAME_MATCH_MIN = 5
GUESS = "found by name, not linked"
LINKED = "refs"
ACTIVE_STATE = "active"
LEVELS = interaction_checks.LEVELS
FLAGS = frozenset({"contested", "superseded", "retracted"})
#: B2's checks whose findings are data caveats on a statement (its own data, never its links):
DATA_CHECKS = frozenset({interaction_checks.CHECK_LEVEL_VALID, interaction_checks.CHECK_OCCURRENCE_VALID,
                         interaction_checks.CHECK_UNDATED_EXPLAINED, interaction_checks.CHECK_SOURCE_VALID,
                         interaction_checks.CHECK_PARTICIPANTS_VALID, interaction_checks.CHECK_KIND_ENUM,
                         interaction_checks.CHECK_FLAGS_VALID})
SUMMARY_SOURCED = interaction_checks.CHECK_SUMMARY_NOT_SOURCED
#: A check family's finding line, "[GRADE] uid (type): check: message".
_FINDING = re.compile(r"^\[(ERROR|WARN)\] (\S+) \(([^)]*)\): ([^:]+): (.*)$")
_AT_FIELD = re.compile(r" at ([A-Za-z_][\w.\[\]-]*)")


# ---- the envelope ------------------------------------------------------------------------------
def _refusal(code: str, cause: str, way_forward: str) -> dict:
    return {"code": code, "cause": cause, "way_forward": way_forward, "exit_code": people_index.REFUSALS[code]}


def _envelope(question: str, query, resolution) -> dict:
    out = {"question": question, "query": query, "status": resolution.status, "basis": resolution.basis,
           "answered": False,
           "matches": [{"uid": m.uid, "name": m.name, "kind": m.kind} for m in resolution.matches],
           "party": None, "principal": None, "resolution": resolution.to_dict(),
           "refusal": resolution.refusal, "caveats": [dict(c) for c in resolution.caveats]}
    if resolution.status == MATCH and resolution.matches:
        out["party"] = resolution.matches[0].to_dict()
    return out


def _add(out: dict, caveats) -> None:
    for caveat in caveats:
        if caveat not in out["caveats"]:
            out["caveats"].append(caveat)


def _interaction_caveats(rec) -> list:
    """B2's own checks on one interaction a statement comes from, kept to the statement's own data:
    an unknown level or a missing field is a `data` caveat, a summary basis marked sourced is its own
    kind; a flag on the account is `flagged`. Never raises (B2's check_record never does)."""
    out = []
    # the body is not passed: the checks kept here read the frontmatter alone, and no answer reads a body
    for grade, check, message in interaction_checks.check_record(rec.fm, "", interaction_checks.Ctx(),
                                                                 uid=rec.uid):
        if check == SUMMARY_SOURCED:
            out.append({"kind": "summary-basis-marked-sourced", "uid": rec.uid, "check": check, "detail": message})
        elif check in DATA_CHECKS and grade == interaction_checks.ERROR:
            out.append({"kind": "data", "uid": rec.uid, "check": check, "detail": message})
    flags = _flags(rec.fm)
    if flags:
        out.append({"kind": "flagged", "uid": rec.uid, "flags": flags, "detail": rec.fm.get("flag_note")})
    return out


def _owner_caveats(record_uid: str, owners: list) -> list:
    out = []
    for owner in owners:
        who = owner["owner"]["uid"]
        if owner["contested"]:
            out.append({"kind": "contested", "uid": record_uid, "owner": who, "detail": owner.get("flag_note")})
        if NOT_CURRENT_FLAGS & set(owner["flags"]):
            out.append({"kind": "flagged", "uid": record_uid, "owner": who, "flags": owner["flags"],
                        "detail": owner.get("flag_note")})
        if owner["departed"]:
            out.append({"kind": "departed", "uid": record_uid, "owner": who,
                        "detail": "every affiliation of this owner is former; the ownership needs a new declaration"})
        if owner["level"] not in LEVELS:
            out.append({"kind": "data", "uid": record_uid, "owner": who, "check": "unknown-level",
                        "detail": f"owner level {owner['level']!r} is not one of {sorted(LEVELS)}"})
    return out


def _principal(out: dict, resolver) -> Optional[str]:
    """The principal's person uid, or None after the principal's own status is set on the answer."""
    me = resolver.principal()
    if me.status != MATCH:
        out.update(status=me.status, basis=f"principal: {me.basis}", refusal=me.refusal,
                   principal_resolution=me.to_dict())
        return None
    out["principal"] = me.matches[0].to_dict()
    out["caveats"].extend(c for c in me.caveats if c not in out["caveats"])
    return me.matches[0].uid


def _stale(out: dict, corpus, uids) -> None:
    for caveat in corpus.stale_caveats([u for u in uids if u]):
        if caveat not in out["caveats"]:
            out["caveats"].append(dict(caveat))


def _start(question: str, corpus, query):
    resolver = people_resolve.Resolver(corpus)
    resolution = resolver.resolve(query)
    out = _envelope(question, query, resolution)
    party = resolution.matches[0].uid if resolution.status == MATCH and resolution.matches else None
    return resolver, out, party


# ---- statements ---------------------------------------------------------------------------------
#: B2's own reader of the participant maps, imported and never copied (AC14; the copied-body check
#: found a private copy here in phase 4).
_participants = interaction_checks._participants


def _roles(fm: dict, uid: str) -> list:
    """The roles one party (by uid; never a group) holds in one interaction, sorted."""
    return sorted({p["role"] for p in _participants(fm)
                   if not p.get("group") and isinstance(p.get("role"), str) and str(p.get("party") or "") == uid})


def _people(fm: dict, role: str) -> list:
    return [{"uid": None if p.get("party") is None else str(p.get("party")), "name": p.get("name")}
            for p in _participants(fm) if p.get("role") == role and not p.get("group")]


def _text(value) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _flags(item: dict) -> list:
    flags = item.get("flags")
    return [f for f in flags if isinstance(f, str)] if isinstance(flags, list) else []


#: What a confirmed person or company item may carry beside its source (the capsules at 1.1, decision
#: f0152d3afe1e; the shape ERM B4's confirm writes, f0151e47e6f6 AC8).
CONFIRMATION_KEYS = ("confirmed_by", "confirmed_on", "confirmed_source", "level_note")


def _confirmation(item: dict) -> dict:
    """The confirmation a statement built from a confirmed item carries: each of CONFIRMATION_KEYS the
    item has, confirmed_on as text like every date here. Nothing from an item that is not confirmed, and
    nothing from one confirmed the 1.0 way (the principal's words as its source, none of the four)."""
    if item.get("level") != "confirmed":
        return {}
    return {key: _text(item[key]) if key == "confirmed_on" else item[key] for key in CONFIRMATION_KEYS if key in item}


def interaction_statement(rec, *, recorded_against: Optional[dict] = None, roles: Optional[dict] = None) -> dict:
    """One interaction as a statement: its date as recorded and the period it could mean, its level,
    flags and source basis. `occurred_time` is carried for display and takes part in no ordering."""
    fm = rec.fm
    occurred = fm.get("occurred")
    span = interaction_checks.period(occurred) if occurred is not None else None
    source = fm.get("source") if isinstance(fm.get("source"), dict) else {}
    when = fm.get("occurred_time")
    return {
        "interaction": rec.uid, "title": fm.get("title"), "interaction_type": fm.get("interaction_type"),
        "occurrence": fm.get("occurrence"), "occurred": _text(occurred),
        "occurred_time": when if isinstance(when, str) else None,
        "undated": span is None, "first_day": span[0].isoformat() if span else None,
        "last_day": span[1].isoformat() if span else None,
        "level": fm.get("level"), "level_note": fm.get("level_note"), "flags": _flags(fm),
        "basis": source.get("basis"), "source": source.get("uid"), "where": source.get("where"),
        "summary": fm.get("summary"), "archived": rec.archived,
        "recorded_against": recorded_against, "roles": roles,
    }


def _definitely_later(a: dict, b: dict) -> bool:
    """a's earliest possible day is after b's latest possible day. Undated: never."""
    return bool(a["first_day"] and b["last_day"] and a["first_day"] > b["last_day"])


def latest_set(items: list) -> list:
    """The dated items that no other dated item is definitely later than, in display order by uid.
    Decided by the pairwise test alone, so the same set comes out under every input order."""
    dated = [i for i in items if not i["undated"]]
    out = [a for a in dated if not any(_definitely_later(b, a) for b in dated if b is not a)]
    return sorted(out, key=lambda i: i["interaction"])


def _oldest_first(items: list) -> list:
    dated = sorted((i for i in items if not i["undated"]),
                   key=lambda i: (i["first_day"], i["last_day"], i["interaction"]))
    return dated + sorted((i for i in items if i["undated"]), key=lambda i: i["interaction"])


def _newest_first(items: list) -> list:
    dated = sorted((i for i in items if not i["undated"]), key=lambda i: i["interaction"])
    dated.sort(key=lambda i: (i["last_day"], i["first_day"]), reverse=True)
    return dated + sorted((i for i in items if i["undated"]), key=lambda i: i["interaction"])


def _latest_or_undated(items: list) -> list:
    """The latest set; when nothing is dated, the undated ones (their order not established)."""
    dated = [i for i in items if not i["undated"]]
    return latest_set(dated) if dated else sorted(items, key=lambda i: i["interaction"])


def _against(corpus, party: str) -> dict:
    """The uids an answer counts for a party: its own, and, with include_archived, each archived
    duplicate merged into it (one hop), labelled as the archived party's."""
    against = {party: None}
    if corpus.include_archived:
        for rec in corpus.party_records():
            if rec.archived and rec.fm.get("merged_into") and corpus.merge_target(rec.uid).survivor == party:
                against[rec.uid] = {"uid": rec.uid, "name": rec.name, "archived": True, "merged_into": party}
    return against


# ---- AC5: who introduced me to X ----------------------------------------------------------------
def _intro_step(rec, label: Optional[dict]) -> dict:
    step = interaction_statement(rec, recorded_against=label)
    introduced = _people(rec.fm, INTRODUCED)
    step.update(introducer=_people(rec.fm, INTRODUCER), introduced=introduced[0] if introduced else None,
                introduced_to=_people(rec.fm, INTRODUCED_TO))
    return step


def _uids(people: list) -> set:
    return {p["uid"] for p in people if p.get("uid")}


def _walk_back(step: dict, steps: list, seen: frozenset) -> list:
    """Every chain ending at `step`, extended back while an earlier step's introduced-to is this
    step's introducer (by uid; an unrecorded name connects nothing). Never loops."""
    preds = [t for t in steps if t is not step and t["interaction"] not in seen
             and _uids(t["introduced_to"]) & _uids(step["introducer"]) and not _definitely_later(t, step)]
    if not preds:
        return [[step]]
    paths = []
    for pred in _oldest_first(preds):
        for path in _walk_back(pred, steps, seen | {step["interaction"]}):
            paths.append(path + [step])
    return paths


def _names(people: list) -> str:
    return " and ".join(str(p.get("name") or p.get("uid")) for p in people) or "someone"


def introduction_chain(corpus, query) -> dict:
    """AC5. A step counts only when the interaction is an introduction with X in the `introduced`
    role; a chain runs step to step while step N's introduced-to is step N+1's introducer and ends
    with the principal introduced to; a step that does not connect is a gap, never joined."""
    resolver, out, party = _start("introduction_chain", corpus, query)
    if party is None:
        return out
    principal = _principal(out, resolver)
    if principal is None:
        return out
    steps = []
    for rec in corpus.interactions:
        if rec.fm.get("interaction_type") != INTRODUCTION:
            continue
        for uid, label in _against(corpus, party).items():
            if INTRODUCED in _roles(rec.fm, uid):
                steps.append(_intro_step(rec, label))
                break
    ends = [s for s in steps if principal in _uids(s["introduced_to"])]
    chains = [path for end in _oldest_first(ends) for path in _walk_back(end, steps, frozenset())]
    chains.sort(key=lambda c: (c[0]["undated"], c[0]["first_day"] or "", c[0]["last_day"] or "", c[0]["interaction"]))
    in_chain = {s["interaction"] for chain in chains for s in chain}
    gaps = []
    for chain in chains:
        first = chain[0]
        for other in _oldest_first(steps):
            if other["interaction"] in in_chain or _definitely_later(other, first):
                continue
            gaps.append({"before": first["interaction"], "unjoined": other["interaction"],
                         "message": (f"{_names(other['introduced_to'])} is not {_names(first['introducer'])}: how "
                                     f"the introduction reached {_names(first['introducer'])} is not on record, and "
                                     f"the two introductions are not joined")})
    elsewhere = [s for s in _oldest_first(steps) if s["interaction"] not in in_chain]
    others = {}
    for step in elsewhere:
        for person in step["introduced_to"]:
            if person.get("uid") != principal:
                others.setdefault(person.get("uid") or person.get("name"), person)
    out.update(answered=True, chains=[{"steps": chain} for chain in chains], gaps=gaps, elsewhere=elsewhere,
               introduced_to_principal=bool(chains), introduced_to_others=list(others.values()))
    for step in steps:
        _add(out, _interaction_caveats(corpus.get(step["interaction"])))
    _stale(out, corpus, [party, principal] + [s["interaction"] for s in steps])
    return out


# ---- AC6: what X and I last discussed ------------------------------------------------------------
def last_discussed(corpus, query) -> dict:
    """AC6. Direct contact is the shared function's verdict; a cc is copied on; a scheduled record and
    an invitation alone never count; `latest` is the undominated set, by uid for display."""
    resolver, out, party = _start("last_discussed", corpus, query)
    if party is None:
        return out
    principal = _principal(out, resolver)
    if principal is None:
        return out
    if party == principal:
        out.update(status=REFUSED, refusal=_refusal(
            "party-is-the-principal",
            "The question names the principal themself, and direct contact needs two distinct parties.",
            "Ask about another person or company."))
        return out
    direct, copied, meeting_set, invited_only, pool = [], [], [], [], []
    for rec in corpus.interactions:
        principal_roles = _roles(rec.fm, principal)
        if not principal_roles:
            continue
        for uid, label in _against(corpus, party).items():
            party_roles = _roles(rec.fm, uid)
            if not party_roles:
                continue
            statement = interaction_statement(rec, recorded_against=label,
                                              roles={"principal": principal_roles, "party": party_roles})
            if shared_contact.direct_contact(rec.fm, principal, uid):
                direct.append(statement)
            else:
                pool.append(statement)
                if rec.fm.get("occurrence") == SCHEDULED:
                    meeting_set.append(statement)
                elif COPIED_ROLES & (set(principal_roles) | set(party_roles)):
                    copied.append(statement)
                elif INVITED_ROLE in principal_roles and INVITED_ROLE in party_roles:
                    invited_only.append(statement)
            break
    latest = _latest_or_undated(direct)
    out.update(answered=True, no_direct_contact=not direct, direct=_newest_first(direct), latest=latest,
               order_established=len(latest) <= 1, display_order="uid",
               undated=sorted((s for s in direct if s["undated"]), key=lambda s: s["interaction"]),
               copied_on=_latest_or_undated(copied), meeting_set=_newest_first(meeting_set),
               invited_only=_newest_first(invited_only),
               closest=[] if direct else _newest_first(pool)[:CLOSEST_LIMIT])
    for statement in direct + pool:
        _add(out, _interaction_caveats(corpus.get(statement["interaction"])))
    _stale(out, corpus, [party, principal] + [s["interaction"] for s in direct + pool])
    return out


# ---- AC7: who owns the relationship -------------------------------------------------------------
def _departed(person) -> bool:
    """Every affiliation of the owner is former (and there is at least one)."""
    if person is None:
        return False
    affs = [a for a in (person.fm.get("affiliations") or []) if isinstance(a, dict) and a.get("org")]
    return bool(affs) and all(a.get("status") == "former" for a in affs)


def _owner_items(corpus, rec) -> list:
    items = rec.fm.get("relationship_owners") if rec is not None else None
    owners = []
    for position, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            continue
        flags = _flags(item)
        uid = str(item.get("owner") or "")
        person = corpus.get(uid) if uid else None
        owners.append((RANKS.get(item.get("rank"), len(RANKS)), position, {
            "rank": item.get("rank"), "owner": {"uid": uid or None, "name": person.name if person else None},
            "level": item.get("level"), "declared_by": item.get("declared_by"),
            "declared_on": _text(item.get("declared_on")), "source": item.get("source"), "flags": flags,
            "flag_note": item.get("flag_note"), "current": not (NOT_CURRENT_FLAGS & set(flags)),
            "contested": "contested" in flags, "departed": _departed(person)}))
        owners[-1][2].update(_confirmation(item))
    return [owner for _rank, _position, owner in sorted(owners, key=lambda o: (o[0], o[1]))]


def owners(corpus, query) -> dict:
    """AC7. The declared owners, ranked; else the organization's, labelled through it; else none.
    Nothing is inferred: no interaction is read here."""
    resolver, out, party = _start("owners", corpus, query)
    if party is None:
        return out
    rec = corpus.get(party)
    declared = _owner_items(corpus, rec)
    through, seen = [], set()
    if not declared:
        for aff in rec.fm.get("affiliations") or []:
            if not isinstance(aff, dict) or not isinstance(aff.get("org"), str) or aff.get("status") == "former":
                continue
            if "retracted" in _flags(aff):
                continue
            found = resolver.resolve(aff["org"])
            if found.status != MATCH or found.matches[0].kind != "company" or found.matches[0].uid in seen:
                continue
            seen.add(found.matches[0].uid)
            company = corpus.get(found.matches[0].uid)
            items = _owner_items(corpus, company)
            if items:
                through.append({"org": aff["org"], "company": {"uid": company.uid, "name": company.name},
                                "basis": found.basis, "owners": items, "covers_this_person": NOT_DECLARED})
    kind = "declared" if declared else ("through-organization" if through else "none")
    out.update(answered=True, kind=kind, owners=declared,
               current_owners=[o["owner"]["uid"] for o in declared if o["current"]], through=through,
               statement=NO_OWNER if kind == "none" else None)
    _add(out, _owner_caveats(party, declared))
    for org in through:
        _add(out, _owner_caveats(org["company"]["uid"], org["owners"]))
    _stale(out, corpus, [party] + [o["owner"]["uid"] for o in declared]
           + [t["company"]["uid"] for t in through] + [o["owner"]["uid"] for t in through for o in t["owners"]])
    return out


# ---- AC8: what is open --------------------------------------------------------------------------
def _name_terms(corpus, rec) -> list:
    """(label, folded tokens) for each name or alias of five letters or more, never a single first
    name that two current records share."""
    labels = [str(rec.fm.get("name") or rec.name)]
    aliases = rec.fm.get("aliases")
    labels += [str(a) for a in aliases if isinstance(a, (str, int))] if isinstance(aliases, list) else []
    firsts = collections.Counter()
    for other in corpus.party_records():
        tokens = people_resolve.tokens(other.fm.get("name") or other.name)
        if tokens and not other.archived:
            firsts[tokens[0]] += 1
    terms = []
    for label in labels:
        tokens = people_resolve.tokens(label)
        if len(label.strip()) < NAME_MATCH_MIN or not tokens:
            continue
        if len(tokens) == 1 and firsts[tokens[0]] >= 2:
            continue
        terms.append((label, tokens))
    return terms


def _whole_words(title_tokens: tuple, term_tokens: tuple) -> bool:
    size = len(term_tokens)
    return any(title_tokens[i:i + size] == term_tokens for i in range(len(title_tokens) - size + 1))


def _task_statement(rec, link: str, matched: Optional[str], recorded_against: Optional[dict] = None) -> dict:
    return {"task": rec.uid, "title": rec.fm.get("title"), "status": rec.fm.get("status"),
            "state": rec.fm.get("state"), "link": link, "matched": matched, "archived": rec.archived,
            "recorded_against": recorded_against}


def open_items(corpus, query) -> dict:
    """AC8. Open: a status the task capsule's lifecycle does not mark terminal and the state active.
    Linked: the party's uid in refs. Otherwise a whole-word mention in the title is a labelled guess."""
    _resolver, out, party = _start("open_items", corpus, query)
    if party is None:
        return out
    lifecycle = corpus.task_lifecycle
    if lifecycle is None:
        why = "; ".join(c.get("detail") or "" for c in corpus.caveats if c.get("kind") == "task-lifecycle-unavailable")
        out.update(status=REFUSED, refusal=_refusal(
            "task-lifecycle-unavailable",
            f"The task capsule's lifecycle could not be read, so which tasks are open is not known ({why}).",
            "Repair the task capsule's lifecycle_machine declaration, then rebuild the index: "
            f"{people_index.REFRESH_COMMAND}"))
        return out
    statuses = {value for value, _terminal in lifecycle.statuses}
    rec = corpus.get(party)
    terms = _name_terms(corpus, rec)
    # Talos T110's ruling 4, the one rule of AC5 and AC6: a task naming a merged duplicate in its refs
    # comes in only with include_archived, labelled recorded_against the archived party.
    against = _against(corpus, party)
    linked, guessed = [], []
    for task in corpus.tasks:
        status, state = task.fm.get("status"), task.fm.get("state")
        if status not in statuses:
            out["caveats"].append({"kind": "task-status-unknown", "uid": task.uid,
                                   "detail": f"status {status!r} is not in the task capsule's lifecycle; not listed"})
            continue
        if status in lifecycle.terminal or state != ACTIVE_STATE or ACTIVE_STATE not in lifecycle.states:
            continue
        refs = task.fm.get("refs")
        refs = [str(r) for r in refs if r is not None] if isinstance(refs, list) else []
        named = next((uid for uid in against if uid in refs), None)
        if named is not None:
            linked.append(_task_statement(task, LINKED, None, recorded_against=against[named]))
            continue
        title = people_resolve.tokens(task.fm.get("title") or "")
        matched = next((label for label, tokens in terms if _whole_words(title, tokens)), None)
        if matched:
            guessed.append(_task_statement(task, GUESS, matched))
    out.update(answered=True, linked=linked, found_by_name=guessed,
               lifecycle={"capsule": lifecycle.capsule, "open": sorted(lifecycle.open),
                          "terminal": sorted(lifecycle.terminal), "states": list(lifecycle.states)})
    _stale(out, corpus, [party] + [t["task"] for t in linked + guessed])
    return out


# ---- show: one party and its statements ----------------------------------------------------------
def _items(fm: dict, field: str) -> list:
    items = fm.get(field)
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _statements(record_uid: str, fm: dict, field: str, keys: tuple):
    """One list field's items as statements (level, flags, source kept), and their caveats."""
    statements, caveats = [], []
    for position, item in enumerate(_items(fm, field)):
        flags = _flags(item)
        statement = {key: _text(item.get(key)) if key in ("as_of", "since") else item.get(key) for key in keys}
        statement.update(level=item.get("level"), flags=flags, source=item.get("source"))
        statement.update(_confirmation(item))
        statements.append(statement)
        where = f"{field}[{position}]"
        if "contested" in flags:
            caveats.append({"kind": "contested", "uid": record_uid, "field": where, "detail": item.get("flag_note")})
        if NOT_CURRENT_FLAGS & set(flags):
            caveats.append({"kind": "flagged", "uid": record_uid, "field": where, "flags": flags,
                            "detail": item.get("flag_note")})
        if item.get("level") not in LEVELS:
            caveats.append({"kind": "data", "uid": record_uid, "field": where, "check": "unknown-level",
                            "detail": f"level {item.get('level')!r} is not one of {sorted(LEVELS)}"})
    return statements, caveats


def profile(corpus, query) -> dict:
    """`show`: one party's record as statements, each with its level and flags, its identifiers with
    their issuer and source, and who owns the relationship (AC7's answer)."""
    _resolver, out, party = _start("profile", corpus, query)
    if party is None:
        return out
    rec = corpus.get(party)
    fm = rec.fm
    ids = fm.get("identifiers") if isinstance(fm.get("identifiers"), dict) else {}
    sources = fm.get("identifier_sources") if isinstance(fm.get("identifier_sources"), dict) else {}
    identifiers = []
    for key, value in ids.items():
        sibling = sources.get(key) if isinstance(sources.get(key), dict) else {}
        identifiers.append({"key": str(key), "value": value, "issuer": sibling.get("issuer"),
                            "source": sibling.get("source"), "as_of": _text(sibling.get("as_of"))})
    affiliations, aff_caveats = _statements(party, fm, "affiliations",
                                            ("org", "role", "status", "since", "represents", "as_of"))
    facts, fact_caveats = _statements(party, fm, "facts", ("text", "as_of", "note"))
    roles, role_caveats = _statements(party, fm, "roles", ("role", "as_of", "note"))
    owned = owners(corpus, party)
    out.update(answered=True,
               record={"uid": rec.uid, "name": rec.name, "kind": rec.type, "status": fm.get("status"),
                       "state": fm.get("state"), "aliases": people_resolve._strings(fm.get("aliases")),
                       "not_to_be_confused_with": people_resolve._strings(fm.get("not_to_be_confused_with")),
                       "description": fm.get("description"), "archived": rec.archived,
                       "archived_reason": rec.archived_reason},
               identifiers=identifiers, affiliations=affiliations, facts=facts, roles=roles,
               owners={key: owned.get(key) for key in ("kind", "owners", "current_owners", "through", "statement")})
    _add(out, aff_caveats + fact_caveats + role_caveats + owned.get("caveats", []))
    _stale(out, corpus, [party])
    return out


# ---- AC9: the board -------------------------------------------------------------------------------
#: A board seat (AC9): a current affiliation whose role names one of these as whole words, any case.
SEAT_WORDS = ("director", "board member", "chair", "observer")
_SEAT = re.compile(r"\b(?:director|board\s+member|chair|observer)\b", re.IGNORECASE)
#: The one value that labels a representation inferred, read from the affiliation's own level or
#: flags (Talos T110's ruling 3), never from the free `represents` string. The person capsule's levels
#: (confirmed, sourced, unverified) and flags (contested, superseded, retracted) do not include it, so
#: no legal record carries it today: the label appears only where a record says so in those fields.
INFERRED = "inferred"


def is_seat(role) -> bool:
    """A role that names a board seat: director, board member, chair or observer, as whole words."""
    return isinstance(role, str) and _SEAT.search(role) is not None


def _current_affiliation(item: dict) -> bool:
    return (isinstance(item.get("org"), str) and item.get("status") != "former"
            and not (NOT_CURRENT_FLAGS & set(_flags(item))))


def _org_index(corpus) -> dict:
    """{organization as written: what it resolves to} for every organization a person's affiliation
    names, resolved ONCE per corpus and kept on it (Talos T110's ruling 2). A company only on MATCH;
    anything else is kept with its status and possible matches, so it can be named as not known."""
    cached = getattr(corpus, "_people_org_index", None)
    if cached is not None:
        return cached
    resolver = people_resolve.Resolver(corpus)
    index = {}
    for person in corpus.persons:
        for item in _items(person.fm, "affiliations"):
            org = item.get("org")
            if not isinstance(org, str) or org in index:
                continue
            found = resolver.resolve(org)
            top = found.matches[0] if found.status == MATCH and found.matches else None
            company = {"uid": top.uid, "name": top.name} if top is not None and top.kind == "company" else None
            index[org] = {"company": company, "status": found.status, "basis": found.basis,
                          "possible": [] if company else [{"uid": m.uid, "name": m.name, "basis": m.basis}
                                                          for m in found.matches]}
    corpus._people_org_index = index
    return index


def _seat(person, position: int, item: dict) -> dict:
    flags = _flags(item)
    level = item.get("level")
    seat = {"holder": {"uid": person.uid, "name": person.name}, "org": item.get("org"), "role": item.get("role"),
            "represents": item.get("represents"),          # exactly as recorded, never parsed (ruling 3)
            "level": level, "flags": flags, "inferred": level == INFERRED or INFERRED in flags,
            "source": item.get("source"), "since": _text(item.get("since")), "as_of": _text(item.get("as_of")),
            "field": f"affiliations[{position}]", "archived": person.archived}
    seat.update(_confirmation(item))
    return seat


def board(corpus, query) -> dict:
    """AC9's board. At each organization where the party holds a seat (a current affiliation whose
    role is a seat word), every current seat: holder, role, `represents` exactly as recorded, level and
    flags. A seat is held on the holder's own record (the company capsule's rule 8), so every person's
    affiliations are read; an organization is a company only on MATCH, resolved once per corpus. What
    it cannot see is named: every seat whose organization resolves to no company (`unresolved_seats`),
    so a missing board member never reads as no board member."""
    _resolver, out, party = _start("board", corpus, query)
    if party is None:
        return out
    orgs = _org_index(corpus)
    every = [(_seat(person, position, item), orgs[item["org"]]) for person in corpus.persons
             for position, item in enumerate(_items(person.fm, "affiliations"))
             if _current_affiliation(item) and is_seat(item.get("role"))]
    held = [(seat, org) for seat, org in every if seat["holder"]["uid"] == party]
    boards, seen = [], set()
    for seat, org in held:
        company = org["company"]
        if company is None or company["uid"] in seen:
            continue
        seen.add(company["uid"])
        seats = [s for s, o in every if o["company"] is not None and o["company"]["uid"] == company["uid"]]
        seats.sort(key=lambda s: (s["holder"]["name"].casefold(), s["holder"]["uid"], s["field"]))
        boards.append({"org": seat["org"], "company": company, "seats": seats})
    unresolved = [dict(seat, resolution=org["status"], possible=org["possible"])
                  for seat, org in every if org["company"] is None] if held else []
    out.update(answered=True, holds_seat=bool(held), boards=boards, unresolved_seats=unresolved)
    shown = [s for b in boards for s in b["seats"]] + unresolved
    for seat in shown:
        where = {"uid": seat["holder"]["uid"], "field": seat["field"]}
        if "contested" in seat["flags"]:
            _add(out, [dict(where, kind="contested", detail=None)])
        if seat["level"] not in LEVELS:
            _add(out, [dict(where, kind="data", check="unknown-level",
                            detail=f"level {seat['level']!r} is not one of {sorted(LEVELS)}")])
    _stale(out, corpus, [party] + [s["holder"]["uid"] for s in shown] + [b["company"]["uid"] for b in boards])
    return out


# ---- AC9: the briefing ----------------------------------------------------------------------------
#: The briefing's sections, in the spec's order; `board` only when the party holds a seat.
BRIEF_SECTIONS = ("who", "organization", "board", "how_you_met", "where_you_stand", "what_is_open",
                  "who_owns", "recent_history", "copied_on", "flagged_statements", "not_known")
#: The six answers a briefing is composed from, and nothing else (Talos T110's ruling 1).
BRIEF_ANSWERS = ("profile", "board", "introduction_chain", "last_discussed", "owners", "open_items")
RECENT_LIMIT = 5
FLAGGED_KINDS = ("flagged", "contested")


def briefing(corpus, query, as_of: str) -> dict:
    """AC9: what I need before calling X. A COMPOSITION of six answer objects (the party's profile,
    its board, the introduction chain, the last direct contact, the owners, the open items) and of the
    profile of each organization the party belongs to. This function and its `_brief*` helpers pass the
    corpus only INTO those answers: they read no record and no index (a static test holds them to it).
    `as_of` is the caller's date, carried and printed; nothing here reads a clock."""
    who = profile(corpus, query)
    out = _brief_envelope(who, query, as_of)
    if not who.get("answered"):
        return out
    intro = introduction_chain(corpus, query)
    last = last_discussed(corpus, query)
    for needs_the_principal in (intro, last):
        if not needs_the_principal.get("answered"):
            return _brief_refused(out, needs_the_principal)
    owned = owners(corpus, query)
    opened = open_items(corpus, query)
    seats = board(corpus, query)
    about = {}
    for org in _brief_orgs(who):
        if org not in about:
            about[org] = profile(corpus, org)
    return _brief_compose(out, who, about, seats, intro, last, owned, opened)


def _brief_envelope(who: dict, query, as_of: str) -> dict:
    return {"question": "brief", "query": query, "as_of": as_of, "status": who.get("status"),
            "basis": who.get("basis"), "answered": False, "matches": who.get("matches") or [],
            "party": who.get("party"), "principal": None, "resolution": who.get("resolution"),
            "refusal": who.get("refusal"), "caveats": list(who.get("caveats") or []), "sections": [],
            "built_from": []}


def _brief_refused(out: dict, answer: dict) -> dict:
    """The briefing needs the principal (AC4): a question that could not be answered refuses it."""
    out.update(status=answer.get("status"), basis=answer.get("basis"), refusal=answer.get("refusal"),
               principal_resolution=answer.get("principal_resolution"))
    _add(out, answer.get("caveats") or [])
    return out


def _brief_current(item: dict) -> bool:
    return item.get("status") != "former" and not (NOT_CURRENT_FLAGS & set(item.get("flags") or []))


def _brief_orgs(who: dict) -> list:
    """The organizations to describe: a company party itself, else each current affiliation's org."""
    party = who.get("party") or {}
    if party.get("kind") == "company":
        return []
    return [item.get("org") for item in who.get("affiliations") or []
            if isinstance(item.get("org"), str) and _brief_current(item)]


def _brief_about(answer: dict) -> dict:
    record = answer.get("record") or {}
    return {"uid": record.get("uid"), "name": record.get("name"), "description": record.get("description"),
            "facts": answer.get("facts") or [], "roles": answer.get("roles") or []}


def _brief_organization(who: dict, about: dict) -> list:
    party = who.get("party") or {}
    if party.get("kind") == "company":
        return [{"org": party.get("name"), "role": None, "level": None, "flags": [], "since": None,
                 "represents": None, "company": {"uid": party.get("uid"), "name": party.get("name")},
                 "about": _brief_about(who), "resolution": who.get("status")}]
    out = []
    for item in who.get("affiliations") or []:
        if not isinstance(item.get("org"), str) or not _brief_current(item):
            continue
        found = about.get(item["org"]) or {}
        record = found.get("record") or {}
        company = ({"uid": record.get("uid"), "name": record.get("name")}
                   if found.get("answered") and record.get("kind") == "company" else None)
        out.append({"org": item["org"], "role": item.get("role"), "level": item.get("level"),
                    "flags": item.get("flags") or [], "since": item.get("since"), "represents": item.get("represents"),
                    "company": company, "about": _brief_about(found) if company else None,
                    "resolution": found.get("status")})
        out[-1].update({key: item[key] for key in CONFIRMATION_KEYS if key in item})
    return out


def _brief_not_known(name: str, organization: list, seats: dict, intro: dict, last: dict, owned: dict,
                     opened: dict) -> list:
    """What the answers say is not on record, each in its own words: never left for the reader to infer."""
    out = []
    if not intro.get("introduced_to_principal"):
        out.append({"kind": "introduction", "detail": f"No introduction of {name} to you is on record.",
                    "introduced_to_others": intro.get("introduced_to_others") or []})
    for gap in intro.get("gaps") or []:
        out.append({"kind": "gap", "detail": gap.get("message")})
    if last.get("no_direct_contact"):
        out.append({"kind": "direct-contact", "detail": f"No direct contact with {name} is on record."})
    elif not last.get("order_established"):
        out.append({"kind": "order", "detail": "Which of the latest direct contacts came last is not established."})
    if last.get("undated"):
        out.append({"kind": "undated", "detail": f"{len(last['undated'])} direct contact(s) carry no date."})
    if owned.get("kind") == "none":
        out.append({"kind": "owner", "detail": owned.get("statement") or NO_OWNER})
    for org in owned.get("through") or []:
        out.append({"kind": "owner-coverage", "org": org.get("org"),
                    "detail": f"Whether the owners of {org.get('org')} cover {name} is {org.get('covers_this_person')}."})
    for item in organization:
        if item.get("company") is None:
            out.append({"kind": "organization", "org": item.get("org"),
                        "detail": f"{item.get('org')} resolves to no company record ({item.get('resolution')}), "
                                  "so what it is is not known."})
    unresolved = seats.get("unresolved_seats") or []
    if unresolved:
        out.append({"kind": "board-seats-unresolved", "count": len(unresolved), "seats": unresolved,
                    "detail": f"{len(unresolved)} board seat(s) name an organization that resolves to no company "
                              "record, so whether they sit on this board is not known."})
    if not opened.get("answered"):
        out.append({"kind": "open-items", "detail": (opened.get("refusal") or {}).get("cause")})
    return out


def _brief_compose(out: dict, who: dict, about: dict, seats: dict, intro: dict, last: dict, owned: dict,
                   opened: dict) -> dict:
    party = who.get("party") or {}
    name = str(party.get("name"))
    out.update(answered=True, principal=intro.get("principal"), built_from=list(BRIEF_ANSWERS))
    for answer in (seats, intro, last, owned, opened) + tuple(about.values()):
        _add(out, answer.get("caveats") or [])
    record = who.get("record") or {}
    organization = _brief_organization(who, about)
    direct = last.get("direct") or []
    out.update(
        who={"party": party, "description": record.get("description"), "aliases": record.get("aliases") or [],
             "not_to_be_confused_with": record.get("not_to_be_confused_with") or [], "archived": record.get("archived")},
        organization=organization,
        board=seats.get("boards") if seats.get("holds_seat") else None,
        how_you_met={key: intro.get(key) for key in ("chains", "gaps", "introduced_to_principal",
                                                     "introduced_to_others")},
        where_you_stand={key: last.get(key) for key in ("latest", "order_established", "display_order",
                                                        "no_direct_contact", "undated", "meeting_set", "invited_only")},
        what_is_open=({key: opened.get(key) for key in ("linked", "found_by_name")} if opened.get("answered") else None),
        who_owns={key: owned.get(key) for key in ("kind", "owners", "current_owners", "through", "statement")},
        recent_history={"direct": direct[:RECENT_LIMIT], "more": max(0, len(direct) - RECENT_LIMIT),
                        "closest": last.get("closest") or []},
        copied_on=last.get("copied_on") or [])
    out["flagged_statements"] = [c for c in out["caveats"] if c.get("kind") in FLAGGED_KINDS]
    out["not_known"] = _brief_not_known(name, organization, seats, intro, last, owned, opened)
    out["sections"] = [s for s in BRIEF_SECTIONS if s != "board" or out["board"] is not None]
    return out


# ---- check: who is this ---------------------------------------------------------------------------
def check(corpus, query, profiles=None) -> dict:
    """The resolution, and, when it is not a MATCH, the unrecorded names in interactions (and the stub
    profiles) the query could mean: named, never guessed into a record."""
    _resolver, out, party = _start("check", corpus, query)
    out["answered"] = party is not None
    tokens = set(people_resolve.fold(query or "").split())
    unrecorded = []
    if party is None and tokens:
        unrecorded = [e for e in unresolved(corpus, profiles)["entries"] if tokens <= set(e["key"].split())]
    out["unrecorded"] = unrecorded
    return out


# ---- AC13: the unresolved queue -------------------------------------------------------------------
def unresolved(corpus, profiles=None) -> dict:
    """The names in interactions with no record: a participant without a party (never a group), and,
    when a profiles folder is given, a stub profile with no content. One entry per person, keyed by
    the folded name with its spellings; counts of interactions and DISTINCT sources; the first and
    latest dates as recorded; the roles. A name that resolves (an archived or merged record included)
    is never listed; a MAYBE is listed with its possible match, never merged. Writes nothing.
    Ranked by distinct sources, then interactions, then the folded name."""
    resolver = people_resolve.Resolver(corpus)
    found: dict = {}

    def entry(key: str) -> dict:
        return found.setdefault(key, {"spellings": set(), "interactions": set(), "sources": set(), "roles": set(),
                                      "dated": [], "stub_profiles": set()})

    for rec in corpus.interactions:
        source = rec.fm.get("source")
        source_uid = source.get("uid") if isinstance(source, dict) else None
        statement = None
        for part in _participants(rec.fm):
            name = part.get("name")
            if part.get("group") or part.get("party") not in (None, "") or not isinstance(name, str):
                continue
            key = people_resolve.fold(name)
            if not key:
                continue
            item = entry(key)
            item["spellings"].add(name)
            item["interactions"].add(rec.uid)
            if source_uid:
                item["sources"].add(str(source_uid))
            if isinstance(part.get("role"), str):
                item["roles"].add(part["role"])
            statement = statement or interaction_statement(rec)
            item["dated"].append(statement)
    if profiles is not None and Path(profiles).is_dir():
        for path in sorted(Path(profiles).glob("*.md")):
            try:
                if path.read_text(encoding="utf-8").strip():
                    continue
            except (OSError, UnicodeError):
                continue
            key = people_resolve.fold(path.stem.replace("-", " ").replace("_", " "))
            if key:
                entry(key)["stub_profiles"].add(path.name)
    entries = []
    for key, item in found.items():
        name = sorted(item["spellings"])[0] if item["spellings"] else key
        resolution = resolver.resolve(name)
        if resolution.status in (MATCH, people_resolve.AMBIGUOUS) or resolution.excluded or resolution.findings:
            continue
        dated = [s for s in item["dated"] if not s["undated"]]
        first = min(dated, key=lambda s: (s["first_day"], s["last_day"], s["interaction"]))["occurred"] if dated else None
        latest = max(dated, key=lambda s: (s["last_day"], s["first_day"], s["interaction"]))["occurred"] if dated else None
        entries.append({
            "key": key, "name": name, "spellings": sorted(item["spellings"]),
            "interactions": len(item["interactions"]), "sources": len(item["sources"]),
            "first": first, "latest": latest, "roles": sorted(item["roles"]),
            "stub_profiles": sorted(item["stub_profiles"]),
            "possible_matches": ([{"uid": m.uid, "name": m.name, "basis": m.basis} for m in resolution.matches]
                                 if resolution.status == people_resolve.MAYBE else []),
            "interaction_uids": sorted(item["interactions"])})
    entries.sort(key=lambda e: (-e["sources"], -e["interactions"], e["key"]))
    return dict(_studio_wide("unresolved"), profiles_read=profiles is not None, entries=entries, caveats=[])


#: AC11, as Argus pinned it (evt 2513, agreed by Metis 477, correcting evt 2509): a command that answers
#: for the whole Studio resolves no party. `unresolved` is MATCH when it produced its list (an empty one
#: included); a clean audit is MATCH; an audit WITH violations is REFUSED, its complete report kept and
#: `answered` true; unusable data is REFUSED with its refusal (exit 3), as every refusal is.
STUDIO_WIDE = "studio-wide, no party query"


def _studio_wide(question: str) -> dict:
    return {"question": question, "query": None, "status": MATCH, "basis": STUDIO_WIDE, "answered": True,
            "matches": [], "party": None, "principal": None, "resolution": None, "refusal": None}


# ---- AC10: the audit -------------------------------------------------------------------------------
def audit(corpus) -> dict:
    """The shared person, company and interaction check families over the Studio (their ERRORs are
    the violations), and the shared contact scan over the titles and text of the tasks the tool can
    return, each violation by record and field. Writes nothing; the tool exits 1 on any violation."""
    root = Path(corpus.root)
    violations, checked = [], {}
    for kind, family in (("person", person_checks.run_all_person_checks),
                         ("company", company_checks.run_all_company_checks),
                         ("interaction", interaction_checks.run_all_interaction_checks)):
        findings, count, _defects = family(root)
        checked[kind] = count
        for line in findings:
            parsed = _FINDING.match(line)
            if parsed is None or parsed.group(1) != personal_contact.ERROR:
                continue
            at = _AT_FIELD.search(parsed.group(5))
            violations.append({"uid": parsed.group(2), "kind": parsed.group(3), "check": parsed.group(4),
                               "field": at.group(1) if at else None, "detail": parsed.group(5)})
    tasks = corpus.tasks
    for task in tasks:
        title = task.fm.get("title")
        for grade, field, message in personal_contact.scan({"title": "" if title is None else str(title)}, task.body,
                                                           None, allow_email_work=False):
            if grade == personal_contact.ERROR:
                violations.append({"uid": task.uid, "kind": "task", "check": "task-no-contact-details",
                                   "field": field, "detail": message})
    checked["task"] = len(tasks)
    out = dict(_studio_wide("audit"), result="FAIL" if violations else "PASS", violations=violations,
               checked=checked, caveats=[])
    if violations:
        out["status"] = REFUSED   # Argus evt 2513: the report stays whole; the exit is the table's EXIT_VIOLATIONS
    return out
