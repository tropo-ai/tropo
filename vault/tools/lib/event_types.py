"""EVENT_TYPES — the ONE declared source of registered event types and, per type,
whether an event of that type must name the work it is about.

Governed by dev-spec f0152aba5a10 (argus-a185), built by argus-a188 2026-09-20.

WHY ONE SOURCE. Until this module existed the registry was a literal inside
`tropo-emit-event.py`, and the SECOND emit path — `.tropo/scripts/lib/event_emitter.py`
`auto_emit` — consulted no registry at all. One fact, two readers, one of them
blind: the family this Studio measures as its most expensive. `lib` is a
namespace package spanning `vault/tools/lib` and `.tropo/scripts/lib`, so
`from lib.event_types import …` resolves from either side, which is why this is
the right home rather than a copy on each.

A TYPE ENTERS THE REGISTRY IN THE SAME COMMIT AS ITS WRITER, NEVER BEFORE
(f0159e461f5d, argus-a184's rule, already in the capsule). This module adds the
INVERSE, which was unguarded: a type that is WRITTEN must be registered.
Measured on this Studio's bus 2026-09-20 — `tropo.release.attested_build_authorized`
had 255 live events and appeared in no gate at all.

=============================================================================
THE WORK REFERENCE IS NOT ADDRESSING, and collapsing them is the defect this
contract exists to remove.

    subject / source_uid   WHO is being addressed
    data["work"]           WHAT the event is about

A message to Metis about task X addresses Metis and references X. A reader that
cannot tell those apart cannot answer "what happened to task X" without also
returning every message that merely passed through her.
=============================================================================

HOW THE OBLIGATIONS WERE CHOSEN, and this is the part worth reading before
changing one. They are DERIVED FROM THE LIVE BUS, not from intuition about
what ought to carry what. Measured 2026-09-20 across every stream, counting
events whose `data` carries ANY work-ish key (`work`, `uid`, `dev_spec_uid`,
`task_uid`, …) — **that is the denominator, and stating it matters**, because
the first version of this module used this table to justify a rule about the
single key `work` and would have warned on all 1,076 live recycles:

    tropo.substrate.recycled          1616 events, 1616 carry a work-ish key 100%
    tropo.substrate.created             79 events,   78                       98%
    tropo.cycle.closed                 207 events,  129                       62%
    tropo.substrate.modified          1891 events,  703                       37%
    tropo.message.sent                4265 events,   36                        0%
    tropo.validator.run.completed     3575 events,    0                        0%
    tropo.pipeline.step_completed      439 events,    0                        0%

The key each family actually uses is declared in WORK_REFERENCE_KEY_BY_TYPE
below, checked against real event shapes rather than inferred from this table.

REQUIRED is assigned ONLY where a writer already supplies it. That is what
makes it an enforceable invariant rather than a wish: promoting a type whose
writers do not supply the field converts every one of its emits into a warning,
and a warning nobody can act on is noise that teaches people to ignore the
channel. The spec's own risk #2 names this — "a work reference that is required
everywhere produces either a fake value or a refused emit".

Types that SHOULD carry one and whose writers do not yet are recorded as DEBT
below, which is the "adjudicate, report, do not build" the contract asks for.
Debt is reported by a census, once; it is not warned per emit.
"""

from __future__ import annotations

#: The three obligations. `forbidden` is a legitimate setting, not a gap: a
#: validator run and a heartbeat are not about a work item, and requiring a
#: field there would only ever produce a fabricated value.
REQUIRED = "required"
OPTIONAL = "optional"
FORBIDDEN = "forbidden"
OBLIGATIONS = (REQUIRED, OPTIONAL, FORBIDDEN)

#: Every registered type, with its work-reference obligation. THE ONLY LIST.
#: A type absent from here is unregistered, and both emit paths refuse or warn
#: on it — see `is_registered`.
WORK_REFERENCE: dict = {
    # --- The five primitives (events.capsule §3) --------------------------- #
    # Addressing and aboutness are different questions and a message answers
    # both: it is sent TO someone, and it is usually ABOUT something. Optional
    # rather than required because 4,265 live messages carry no reference and
    # demanding one retroactively would warn on nearly every message emitted.
    "tropo.message.sent": OPTIONAL,
    "tropo.message.acked": OPTIONAL,
    "tropo.message.replied": OPTIONAL,
    "tropo.cycle.opened": OPTIONAL,
    "tropo.cycle.closed": OPTIONAL,

    # --- Substrate writes -------------------------------------------------- #
    # The two REQUIRED entries in this file. Both earned it on the bus: the
    # record being written IS the work, and their writers already say which.
    "tropo.substrate.created": REQUIRED,
    "tropo.substrate.recycled": REQUIRED,
    "tropo.substrate.modified": OPTIONAL,
    "tropo.substrate.inboxed": OPTIONAL,
    "tropo.substrate.archived": OPTIONAL,

    # --- Entry state flips (v1.100, f0157ac98ce8) -------------------------- #
    # RESTORED, having been dropped in this module's first cut. I transcribed
    # the registry by hand from a truncated view of the old literal instead of
    # deriving it, and lost these two — the "typed from memory instead of read"
    # class, in the commit that moves a list precisely so it stops being
    # transcribed. Caught by the parity test on its first run, which is the
    # whole reason that test exists.
    "tropo.entry.archived": REQUIRED,
    "tropo.entry.unarchived": REQUIRED,

    # --- Studio-level, not about a work item ------------------------------- #
    "tropo.validator.run.completed": FORBIDDEN,
    "tropo.distill.usage.recorded": FORBIDDEN,

    # --- Pipeline lifecycle ------------------------------------------------- #
    # Every one of these IS about a work item — a dev-spec, its run, its steps
    # — and not one of the 785 live pipeline events carries a reference. They
    # are OPTIONAL with declared debt rather than REQUIRED, because promoting
    # them today would warn on every pipeline emit in the Studio while
    # changing nothing about what the writers send.
    "tropo.pipeline.activated": OPTIONAL,
    "tropo.pipeline.bootstrapped": OPTIONAL,
    "tropo.pipeline.step_completed": OPTIONAL,
    "tropo.pipeline.closed": OPTIONAL,

    # --- Release lifecycle --------------------------------------------------- #
    "tropo.release.shipped": OPTIONAL,
    "tropo.release.published": OPTIONAL,
    "tropo.release.scope_locked": OPTIONAL,
    # REGISTERED HERE BECAUSE IT IS ALREADY WRITTEN. 255 live events and no
    # gate anywhere knew the type existed — the exact inverse this module
    # guards. Registering a type that already has a writer is not the same
    # gesture as registering one that does not; this is the former.
    "tropo.release.attested_build_authorized": OPTIONAL,

    # --- Cycle coordination --------------------------------------------------- #
    "tropo.cycle.activated": OPTIONAL,
    "tropo.cycle.ship_gate_progress": OPTIONAL,

    # --- Crew ------------------------------------------------------------------ #
    "tropo.broadcast.crew": OPTIONAL,

    # --- Agent lifecycle --------------------------------------------------- #
    "tropo.agent.activated": OPTIONAL,
    "tropo.agent.retired": OPTIONAL,

    # --- Judgement (f0152aba5a10 AC5) -------------------------------------- #
    # REQUIRED from their first day, because their only writer
    # (tropo-judgement.py, same commit) cannot run without --work. A ruling or
    # a decision that names no work is the free-text sentence this replaces.
    "tropo.ruling.recorded": REQUIRED,
    "tropo.decision.made": REQUIRED,

    # --- Working position (v1.102 slice f015ead18727) ---------------------- #
    # One writer, registered in the same commit: vault/tools/tropo-list.py
    # (add | set | rank | done | drop on a working list). OPTIONAL because a row
    # need not point at a record — 10 of 51 open rows named none when this was
    # sized — and a record-less row still leaves history, just no stale mark.
    "tropo.list.row_changed": OPTIONAL,

    # --- Task close (v1.102 spec B f0153c38450b) --------------------------- #
    # One writer, registered in the same commit: vault/tools/tropo-close-task.py,
    # which always sends the task it closed as data.work. REQUIRED from its first
    # day, like the judgement types: a close that names no task is not a close.
    "tropo.task.closed": REQUIRED,

    # --- A project's decision check (f0152774be54 AC9 as amended) ----------- #
    # One writer, registered in the same commit: vault/tools/tropo-project.py
    # `decisions <project> checked` (lib/project_decisions.checked). REQUIRED
    # from its first day: the receipt is ABOUT the project, and its writer always
    # sends the project as data.work. Its data keys are declared below.
    "tropo.project.decisions_checked": REQUIRED,

    # --- Concierge --------------------------------------------------------- #
    "tropo.concierge.companion_offer_made": OPTIONAL,
    "tropo.concierge.companion_offer_declined": OPTIONAL,
}

#: Types that SHOULD name their work and whose writers do not yet. Declared,
#: not enforced. This is the contract's "adjudicate, report, do not build":
#: a census can say how far the bus is from the intent without a single emit
#: being warned about something its caller cannot fix today.
#:
#: Promoting one out of this set means changing its writer IN THE SAME COMMIT
#: and moving it to REQUIRED above — never one without the other, which is the
#: rule this whole module exists to make mechanical.
WORK_REFERENCE_DEBT = frozenset({
    "tropo.pipeline.activated",
    "tropo.pipeline.bootstrapped",
    "tropo.pipeline.step_completed",
    "tropo.pipeline.closed",
    "tropo.cycle.closed",
    "tropo.substrate.modified",
})

#: Where a work reference lives in an event. ONE DEFAULT, declared, because the
#: census that motivated this module had to guess at seven possible spellings
#: and got a different answer for each.
WORK_REFERENCE_KEY = "work"

#: Families that ALREADY name their work under a different key, declared here
#: rather than migrated. THIS MAP EXISTS BECAUSE I GOT IT WRONG FIRST.
#:
#: I chose the REQUIRED entries above from a census of "work-ish keys" — a set
#: that included `uid` — and then declared `work` as the one key. Those are two
#: different measurements, and using the first to justify the second meant that
#: ZERO of 1,076 live `tropo.substrate.recycled` events would have satisfied
#: the rule I derived from them. Every recycle in the Studio would have warned.
#:
#: A measurement taken is not a measurement read. Caught by checking the actual
#: key before trusting my own number, which is the only reason this is a map
#: and not an incident.
#:
#: Migrating those writers to `work` would be a rename across 1,085 historical
#: events for no gain: `data["uid"]` on a substrate gesture IS the record the
#: gesture is about. The reference is present and correct; only its spelling
#: differs, so the spelling is declared.
WORK_REFERENCE_KEY_BY_TYPE = {
    "tropo.substrate.created": "uid",
    "tropo.substrate.recycled": "uid",
    "tropo.substrate.modified": "uid",
    "tropo.substrate.archived": "uid",
    "tropo.substrate.inboxed": "uid",
    "tropo.entry.archived": "uid",
    "tropo.entry.unarchived": "uid",
}


#: The types THIS CONTRACT relies on, each with the one writer that proves it
#: (f0152aba5a10 AC6). "Has a writer" means an event of that type LANDS when the
#: writer is exercised — never that the type appears in source. The acceptance
#: suite exercises every writer named here on a scratch bus and counts what
#: landed; a type listed here whose writer lands nothing fails the criterion.
#: Adding a type here without a writer that lands it is the trap the spec names:
#: it converts a loud refusal into a silent no-op.
CONTRACT_WRITERS = {
    "tropo.message.sent": "vault/tools/tropo-emit-event.py",
    "tropo.broadcast.crew": ".tropo/scripts/lib/event_emitter.py:auto_emit",
    "tropo.ruling.recorded": "vault/tools/tropo-judgement.py ruling",
    "tropo.decision.made": "vault/tools/tropo-judgement.py decision",
}


#: Data keys an event of a type must carry, every one present on every event (a
#: value may be null or empty where its writer says so). Declared for the types
#: whose readers depend on the shape; `check` complains when one is missing.
REQUIRED_DATA_KEYS = {
    # f0152774be54 AC9 as amended: the project, the source and the content version
    # checked, the list (null when the project names none), the accepted rows and
    # the proposals filed for that source (both possibly empty), and which AC10
    # notification case applied (null when nothing was proposed).
    "tropo.project.decisions_checked": ("project", "source", "source_sha256", "list", "accepted_rows",
                                        "proposals", "notified"),
}


def required_data_keys(event_type: str) -> tuple:
    """The data keys an event of this type must carry; empty when none are declared."""
    return tuple(REQUIRED_DATA_KEYS.get(event_type, ()))


def reference_key(event_type: str) -> str:
    """Which key carries the work reference for this type."""
    return WORK_REFERENCE_KEY_BY_TYPE.get(event_type, WORK_REFERENCE_KEY)

#: Keys that are ADDRESSING, never aboutness. Listed so a reader joining events
#: to work cannot reach for one of these by accident.
ADDRESSING_KEYS = ("subject", "source_uid", "source")

#: Reference keys older producers wrote before this contract existed. They
#: lived as a private literal inside `tropo-check-events.read_context_activity`
#: — orient's join — which therefore could NOT see `data["work"]`, the key this
#: module declares: one fact, two readers, disagreeing, a day after the first
#: was written (found by argus-a189 at AC3). History is not backfilled, so the
#: reader keeps honouring these; they are declared HERE so there is one list.
LEGACY_REFERENCE_KEYS = ("task_uid", "record_uid", "subject_uid", "target_uid",
                         "dev_spec_uid", "refs", "task_uids", "record_uids")

#: HOW an event came to be joined to a uid, strongest first. A reader must be
#: able to tell "this event is ABOUT the work" from "this event was ADDRESSED
#: to a uid that happens to be the work" — collapsing those is the defect the
#: contract removes. The subject join is kept because history was written that
#: way, and it is LABELLED so nobody mistakes it for aboutness.
JOIN_WORK_REFERENCE = "work-reference"
JOIN_LEGACY_KEY = "legacy-key"
JOIN_ADDRESSED_SUBJECT = "addressed-subject"
JOIN_KINDS = (JOIN_WORK_REFERENCE, JOIN_LEGACY_KEY, JOIN_ADDRESSED_SUBJECT)


def references(event) -> dict:
    """Every uid this event can be joined to, mapped to HOW. The one join rule.

    Strongest kind wins when an event names the same uid more than one way.
    """
    found: dict = {}
    if not isinstance(event, dict):
        return found
    subject = event.get("subject")
    if isinstance(subject, str) and subject.strip():
        found[subject] = JOIN_ADDRESSED_SUBJECT
    data = event.get("data")
    if isinstance(data, dict):
        for key in LEGACY_REFERENCE_KEYS:
            value = data.get(key)
            values = [value] if isinstance(value, str) else (
                value if isinstance(value, list) else [])
            for item in values:
                if isinstance(item, str) and item.strip():
                    found[item] = JOIN_LEGACY_KEY
        declared = work_reference(data, str(event.get("type") or ""))
        if declared is not None:
            found[declared] = JOIN_WORK_REFERENCE
    return found


def is_registered(event_type: str) -> bool:
    """Is this a type the Studio knows how to write?"""
    return event_type in WORK_REFERENCE


def obligation(event_type: str) -> str:
    """The work-reference obligation for a type. OPTIONAL for unknown types.

    An unregistered type gets the permissive answer on purpose: the REGISTRY
    check is a separate question with its own report, and answering "required"
    here would make one unknown type produce two different complaints.
    """
    return WORK_REFERENCE.get(event_type, OPTIONAL)


def work_reference(data, event_type: str = "") -> str | None:
    """The work this event is about, or None. Never reads an addressing key."""
    if not isinstance(data, dict):
        return None
    value = data.get(reference_key(event_type))
    return value if isinstance(value, str) and value.strip() else None


def check(event_type: str, data) -> list:
    """Every complaint about this event's type and work reference.

    Returns a list of human-readable strings — EMPTY MEANS NOTHING IS WRONG,
    and callers must not treat an empty list as "nothing was checked". The
    distinction matters here more than most places: this module exists because
    a silent no-op wore the face of a successful emit for 2,233 archives.

    Complaints, never refusals. The caller decides what a complaint costs, and
    in this Studio the answer is a loud warning — a machine refuses only the
    structurally impossible (f015cb737702), and an event that names no work is
    not impossible, it is incomplete.
    """
    complaints = []
    if not is_registered(event_type):
        complaints.append(
            f"unregistered event type {event_type!r} — a type that is WRITTEN must be "
            f"registered in lib/event_types.py, in the same commit as its writer")
    rule = obligation(event_type)
    reference = work_reference(data, event_type)
    if rule == REQUIRED and reference is None:
        complaints.append(
            f"{event_type} requires a work reference (data[{reference_key(event_type)!r}]) "
            f"and carries none — its writers supply one on every other emit")
    if rule == FORBIDDEN and reference is not None:
        complaints.append(
            f"{event_type} is declared as not-about-a-work-item and carries "
            f"data[{reference_key(event_type)!r}]={reference!r} — either the type is wrong "
            f"for this event, or the obligation in lib/event_types.py is")
    missing = [key for key in required_data_keys(event_type) if not isinstance(data, dict) or key not in data]
    if missing:
        complaints.append(
            f"{event_type} must carry the data keys {', '.join(required_data_keys(event_type))} and lacks "
            f"{', '.join(missing)}")
    return complaints
