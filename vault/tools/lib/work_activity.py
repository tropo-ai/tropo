"""WORK_ACTIVITY — what the bus says happened to one piece of work, and WHICH
KIND OF NOTHING when it says nothing.

Governed by dev-spec f0152aba5a10 AC4 (argus-a185), built by argus-a189
2026-09-20. The spec calls this the criterion that matters.

WHY IT EXISTS. Asked about a task filed an hour earlier, orient's activity
block returned 7,133 events on this Studio — one of them about the task, 6,551
merely ADDRESSED to somebody in its neighbourhood. And asked about work the bus
knows nothing of, it returned an empty list whether the work was untouched, the
bus was missing (`load_event_union` returns [] for a Studio with no event store
at all), the work predated the bus, or the record said "done" while no event
recorded anyone doing it. Four different facts, one output: `[]`.

An empty list is the most expensive answer this Studio produces, because it is
also what success looks like (crew pin f015a7546c60; metis-g141's empty-state
class, f01537fce4f1). So the answer here is never a bare list. It is a STATE
with the evidence that decided it, and the five states are pairwise unequal on
every field a machine reads, not merely in their prose.

PRECEDENCE when no event is about the work — the first that applies wins, and
the order is the point: each later state is only meaningful if the earlier ones
have been ruled out.

    recording-unavailable   nothing can be concluded at all
    partial-coverage        the bus cannot speak for this work's whole life
    disagreement            the bus could have spoken, and the source says
                            something happened that no event records
    zero-activity           genuinely nothing: readable, covering, agreeing

A source record is read FROM ITS FILE, never from the index (Mike's ruling of
2026-08-27: derived reads find, frontmatter asserts).
"""
from __future__ import annotations

from pathlib import Path

from lib import event_identity, event_types
from lib.open_work import is_closed

FOUND = "found"
ZERO_ACTIVITY = "zero-activity"
RECORDING_UNAVAILABLE = "recording-unavailable"
PARTIAL_COVERAGE = "partial-coverage"
DISAGREEMENT = "disagreement"
STATES = (FOUND, ZERO_ACTIVITY, RECORDING_UNAVAILABLE, PARTIAL_COVERAGE, DISAGREEMENT)

#: The first day an event could name its work under the declared key. Before
#: it, SOME writers named work under other keys (substrate gestures did, 98%;
#: messages did not, 0% of 4,265) — so silence about older work is not evidence
#: that nothing happened, and this module refuses to read it as such.
CONTRACT_EPOCH = "2026-09-20"

#: The joins that mean ABOUT. An event merely addressed to a uid is not
#: activity on it — that collapse is what buried one event under 6,551.
ABOUT_KINDS = (event_types.JOIN_WORK_REFERENCE, event_types.JOIN_LEGACY_KEY)


def about(events, work_uid: str) -> list:
    """The events that are ABOUT this work, in the order given."""
    return [event for event in events
            if event_types.references(event).get(work_uid) in ABOUT_KINDS]


def about_any(events, uids) -> list:
    """The events that are ABOUT any uid in `uids`, in the order given: about()'s rule,
    over a scope (dev-spec f0151830c105 item 3). The one join every scope reader uses;
    list_rows keeps no join of its own."""
    wanted = set(uids)
    return [event for event in events
            if any(kind in ABOUT_KINDS and uid in wanted
                   for uid, kind in event_types.references(event).items())]


#: A row change is a judgment only when it carries a decision (f0151830c105 item 3).
ROW_CHANGED = "tropo.list.row_changed"

#: The raw-line prefilter a judgment load uses before it parses a line: EXACTLY the three
#: type names, never a payload key. Every row_changed line reaches is_judgment, so the
#: payload gate lives there alone; a payload-keyed hint would drop every ordinary change
#: before the predicate saw it, and no test could see an over-reaching predicate.
JUDGMENT_TYPE_HINTS = ("tropo.ruling.recorded", "tropo.decision.made", ROW_CHANGED)


def _folded_decision(event):
    data = event.get("data")
    decision = data.get("decision") if isinstance(data, dict) else None
    call = decision.get("call") if isinstance(decision, dict) else None
    return decision if isinstance(call, str) and call.strip() else None


def is_judgment(event) -> bool:
    """A ruling, a standalone decision, or a row change whose data.decision has a call."""
    event_type = event.get("type")
    if event_type in ("tropo.ruling.recorded", "tropo.decision.made"):
        return True
    return event_type == ROW_CHANGED and _folded_decision(event) is not None


def bus_state(root: Path, events) -> dict:
    """Can this Studio's bus be concluded from? Says why not when it cannot."""
    store = Path(root) / "vault" / "events"
    files = sorted(store.rglob("*.jsonl")) if store.is_dir() else []
    times = sorted(str(event.get("time")) for event in events
                   if isinstance(event.get("time"), str) and event.get("time"))
    if not store.is_dir():
        why = "this Studio has no vault/events/ — nothing is being recorded here"
    elif not files:
        why = "vault/events/ holds no event log — nothing has ever been recorded here"
    elif not times:
        why = ("the event store holds no readable event — an empty bus cannot be told "
               "apart from one that is not recording")
    else:
        why = None
    return {"readable": why is None, "why": why, "event_count": len(times),
            "earliest": times[0] if times else None}


def source_facts(root: Path, record) -> dict:
    """status / state / created, read from the record's own file.

    Three top-level scalars, read directly. NOT the shared frontmatter parser,
    knowingly: it keeps YAML inline comments (f015bfb20062, filed by argus-a188),
    so `status: done  # why` reads as live and would turn every such record from
    a disagreement into a zero. Move this onto the shared parser when that lands.
    """
    facts = {"read_from": None, "status": None, "state": None, "created": None, "why": None}
    path = (record or {}).get("path")
    if not path:
        facts["why"] = "the index row for this work names no source file"
        return facts
    try:
        text = (Path(root) / path).read_text(encoding="utf-8")
    except OSError as error:
        facts["why"] = f"source file unreadable: {error}"
        return facts
    facts["read_from"] = str(path)
    if text.startswith("---"):
        for line in text.split("\n---", 1)[0].splitlines()[1:]:
            key, sep, value = line.partition(":")
            if sep and key.strip() in ("status", "state", "created") and not line[:1].isspace():
                # Strip a trailing YAML comment and quotes; nothing here needs a parser.
                facts[key.strip()] = value.split(" #", 1)[0].strip().strip("'\"") or None
    return facts


def classify(root: Path, *, work_uid: str, record, events, load_error: str | None = None) -> dict:
    """The one answer. `events` is every event VISIBLE to the asker."""
    answer = {"work": work_uid, "state": None, "why": None, "events": [], "judgements": [],
              "bus": None, "source": None, "coverage_from": None}
    if load_error is not None:
        answer.update(state=RECORDING_UNAVAILABLE,
                      why=f"the event store could not be read: {load_error}",
                      bus={"readable": False, "why": load_error, "event_count": None,
                           "earliest": None})
        return answer

    bus = bus_state(root, events)
    source = source_facts(root, record)
    answer.update(bus=bus, source=source)
    found = about(events, work_uid)
    if found:
        answer.update(state=FOUND, events=[event_key(event) for event in found],
                      judgements=judgements(found),
                      why=f"{len(found)} event(s) name this work")
    if not bus["readable"]:
        if not found:
            answer.update(state=RECORDING_UNAVAILABLE, why=bus["why"])
        return answer

    # The bus speaks for this work only from the later of: its own first event,
    # and the day events could first name their work.
    coverage_from = max(str(bus["earliest"])[:10], CONTRACT_EPOCH)
    answer["coverage_from"] = coverage_from
    created = (source.get("created") or "")[:10]
    covered = bool(created) and created >= coverage_from
    if found:
        if not covered:
            answer["why"] += (f"; events before {coverage_from} did not reliably name their "
                              f"work, so earlier activity may exist and not appear")
        return answer
    if not covered:
        answer.update(state=PARTIAL_COVERAGE, why=(
            f"this work began {created or 'at an unreadable date'} and the bus can speak for "
            f"work only from {coverage_from}: no event names it, which does NOT mean nothing "
            f"happened" + (f" ({source['why']})" if source.get("why") else "")))
        return answer
    # The Studio's ONE answer to 'is this finished?' (lib/open_work), not a second one.
    if is_closed({"status": source.get("status") or "", "state": source.get("state") or ""}):
        answer.update(state=DISAGREEMENT, why=(
            f"the source record reads status={source.get('status')!r} state="
            f"{source.get('state')!r} — someone finished or archived this — and no event "
            f"records anyone doing it. The gesture that changed it did not name its work."))
        return answer
    answer.update(state=ZERO_ACTIVITY, why=(
        f"the bus is readable, covers this work's whole life (created {created}), the "
        f"source agrees it is untouched, and no event names it"))
    return answer


#: What was RULED or DECIDED about the work (AC5), and the fields each carries.
#: Copied out verbatim: the principal's words are never trimmed, capped or
#: normalised on the way back, any more than on the way in.
JUDGEMENT_FIELDS = {
    "tropo.ruling.recorded": ("words", "said_by", "recorded_by"),
    "tropo.decision.made": ("call", "reason", "made_by"),
}


def judgements(events) -> list:
    """Every ruling and decision among these events, attributed, citing its event.

    A decision folded into a row change (f0151830c105) reads as a standalone decision
    does: call, reason and made_by at the top level. Nothing else of the event's data
    comes with it, never data.list or data.row: the packet's activity block shows these
    rows to every viewer who may see the record, whether or not it may see the list."""
    rows = []
    for event in events:
        if not is_judgment(event):
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        event_type = event.get("type")
        if event_type == ROW_CHANGED:
            source, fields = _folded_decision(event), JUDGEMENT_FIELDS["tropo.decision.made"]
        else:
            source, fields = data, JUDGEMENT_FIELDS[event_type]
        rows.append({"event": event_key(event), "type": event_type,
                     "time": event.get("time"),
                     **{field: source.get(field) for field in fields}})
    return rows


def event_key(event) -> str:
    """The bus's own identity for an event — the same one the activity rows cite."""
    return event_identity.immutable_event_uid(event)
