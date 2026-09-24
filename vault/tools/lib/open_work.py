"""OPEN_WORK — the one answer to "is this record open work?", in one place.

Governed by task f0154d5d9753 (metis-g137), rulings by argus-a184 2026-09-18.

Mike's locked vocabulary (63aaea28, v1.89) gives a record TWO lifecycle fields
and they answer different questions:

    status  -- the work, in each type's own words (new, design, draft, done)
    state   -- visibility (active / archived)

Finishing work sets ``status``. The archive gesture sets ``state`` and LEAVES
``status`` ALONE, so an archived design-brief still reads ``status: design``.
**A tool that reads only one of them gets the wrong answer**, and on 2026-09-18
`tropo-backlog.py` did exactly that and carried 63 already-archived records as
open backlog -- 23 percent of the first v1.100 ledger, four of them listed as
questions waiting on the founder.

At least 13 tools each hand-wrote their own "finished" set. This module is the
one declared source they consult, in the shape of ``lib/work_item_types.py``
(argus-a165, 2026-08-31), whose docstring makes the argument this one inherits:
a set with a docstring cannot drift from itself, and copying the literal into a
second reader installs the exact defect the cure was filed against.

``lib`` is a namespace package spanning ``vault/tools/lib`` and
``.tropo/scripts/lib``, so ``from lib.open_work import is_closed`` resolves from
either side. That is why this lives here and not in ``lib/roadmap.py``: being
open is not a roadmap concept, and a tool should not import a feature library to
ask a lifecycle question. ``lib/roadmap.py`` re-exports these names, so its own
callers are unaffected.
"""

#: Terminal work: the record's own status says the work is over.
#:
#: MEASURED against the live index 2026-09-18 by argus-a184, comparing the five
#: sets that existed. Only ``closed``/``done``/``complete`` were unanimous. This
#: set adds the values other readers already treated as terminal, and doing so
#: reclassifies 560 records that the previous shared set (roadmap's) counted as
#: OPEN: 501 ``retired`` (490 agent activations and 5 agent entries -- retired
#: generations), 42 ``superseded`` (charters, documents, boot extensions) and 17
#: ``shipped`` (releases). Every one of those is finished work, so this is a
#: correction, not a widening.
#:
#: ``archived`` is deliberately NOT here. Archival is ``state``, which
#: ``is_closed`` reads directly; a *status* of archived is the ADR-047 disease on
#: ~314 records, and curing those is explicitly out of f0154d5d9753's scope.
CLOSED_STATUSES = frozenset({
    "closed", "done", "complete", "completed",
    "cancelled", "canceled",          # both spellings are in the corpus
    "retired", "superseded", "shipped", "recycled",
})

#: NOT terminal, listed so nobody helpfully adds them.
#:
#: ``tropo-disposition.py`` carries a frozenset ALSO called TERMINAL that
#: contains ``locked``, ``evergreen``, ``published``, ``immutable``, ``tested``
#: and ``deprecated``. **It is not this predicate.** It is applied to BOTH fields
#: and means "settled -- do not auto-disposition this", which is why it holds
#: values that are plainly live work. Merging it into this module would read a
#: locked dev-spec (work about to be built) and an evergreen project (a
#: long-lived home) as finished, and both would vanish from every board.
#:
#: A census that counts that tool as a 13th copy is miscounting: it is a
#: different predicate wearing a colliding name, and the cure there is to rename
#: it, not to move it. [argus-a184, 2026-09-18]
NOT_TERMINAL_DESPITE_LOOKING_SETTLED = frozenset({
    "locked", "evergreen", "published", "immutable", "tested", "deprecated",
})


def is_closed(frontmatter: dict) -> bool:
    """True when this record is terminal work: archived, or a finished status.

    A record with NO ``state`` is treated as NOT archived. That is the
    warn-safe reading and the only safe one: a missing field must never be able
    to hide live work. 913 index rows carried no ``state`` when this was
    measured (argus-a184, 2026-09-18), so the blank case is the common case, not
    an edge. The validator COUNTS that population so it can be seen shrinking;
    it never gates on it, because a missing field is a filing gap and not a
    structural impossibility.
    """
    if str(frontmatter.get("state", "")).strip().casefold() == "archived":
        return True
    return str(frontmatter.get("status", "")).strip().casefold() in CLOSED_STATUSES


def is_open(frontmatter: dict) -> bool:
    """True when this record is still open work. The complement of is_closed."""
    return not is_closed(frontmatter)


# ---------------------------------------------------------------------------
# WHOSE work is it? — the ownership predicate, beside the status predicate
# ---------------------------------------------------------------------------
#
# Ruled by argus-a191 2026-09-20 on finding f01577646714, built by talos-t88.
#
# WHY IT LIVES HERE, next to `is_open`. Two instruments answer "what is this
# agent's open work?": the boot packet (`lib/orient_boot_current.py`) and
# `tropo-studio-status.py`. They AGREED about `status` and DISAGREED about
# ownership, and the reason is visible in this module: both already import
# `is_open`, and there was no equivalent for ownership, so each hand-wrote one.
#
#     orient_boot_current  ->  fm.get('owner') in owners          OWNER ONLY
#     tropo-studio-status  ->  _owner_slug(owner) or assigned_to  EITHER
#
# Measured at talos-t88's boot 2026-09-20: the packet returned 38 items and the
# agent's p1 assigned task was not among them, because `assigned_to` is never
# read. 25 open work records were assigned to that agent and invisible to his
# own boot orientation. A requester owning a record and assigning the build is
# the shape this Studio WANTS; the reader was wrong, not the records.
#
# TWO BLOCKS, NOT A UNION, and the reason is not taste: THE TWO LISTS CARRY
# DIFFERENT ACTIONS. Assigned to me -> I build it. Owned by me and assigned
# elsewhere -> I chase, verify or unblock it, and I must NOT build it, because
# building it collides with the assignee. One list cannot tell those apart
# without opening every record: one output, two states.

OWNER = "owner"
ASSIGNED = "assigned"
EITHER = "either"
SCOPES = (OWNER, ASSIGNED, EITHER)


def identities(agent: str, *, party_uid: str = None, generations=()) -> frozenset:
    """Every value that names THIS agent in an `owner:` or `assigned_to:` field.

    ONE builder, because the two readers normalized the same field two different
    ways and that is a divergence waiting to happen:

        the packet     ENUMERATED generation-qualified variants from births
        studio-status  NORMALIZED by splitting on the first '-'

    MEASURED before this existed (talos-t88, 2026-09-20): on the live index the
    two strategies agreed exactly — 38 and 38, zero disagreement — because all
    eight `talos-*` owner values in the index name real births. So this is not a
    cure for a live defect; it is the removal of a latent one. The divergence
    appears the moment an owner names a generation that never existed (a typo, a
    fork, an unreadable lineage file): split-on-'-' matches it, enumeration does
    not. There is already ONE live instance of the mirror case — a record whose
    `owner` is a bare party UID, which the packet matches and the split does not.

    Enumeration is the strategy kept, because it is the one that can say NO. A
    split matches `talos-anything`, including values that name nothing.
    `generations` is passed in rather than read here so this module stays free of
    lineage I/O and remains a set with a docstring.
    """
    out = {str(agent).strip().casefold()}
    if party_uid:
        out.add(str(party_uid).strip().casefold())
    for gen in generations:
        g = str(gen).strip()
        if g:
            out.add(f"{agent}-{g}".casefold())
    return frozenset(out)


def _field(frontmatter: dict, key: str):
    raw = frontmatter.get(key)
    if raw is None:
        return None
    value = str(raw).strip().casefold()
    return value or None


def in_scope(frontmatter: dict, who: frozenset, scope: str = OWNER) -> bool:
    """Does this record belong to `who` under `scope`?

    `scope` is EXPLICIT and has no default that guesses: `owner` is what the
    agent requested and someone else may be building, `assigned` is what the
    agent must build, `either` is both. A caller that does not say which one it
    means is asking a question it has not decided, and that is how 38 and 70
    became two answers to one question.

    Membership is exact against `who` (see `identities`), never a prefix or a
    split, so a value naming nothing matches nothing.
    """
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}, not {scope!r}")
    owner_hit = _field(frontmatter, "owner") in who
    assigned_hit = _field(frontmatter, "assigned_to") in who
    if scope == OWNER:
        return owner_hit
    if scope == ASSIGNED:
        return assigned_hit
    return owner_hit or assigned_hit
