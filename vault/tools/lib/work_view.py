"""lib/work_view.py — the shared human work view's source joins and rendering helpers.

v1.102 C5 first delivery (dev-spec f01537d0e510, AC1-AC3; builder vela-v85).
The renderer owns the page; this module owns the JOINS the page is built from,
so direction, coverage and history cannot drift into a second copy of a
decision the Studio already made somewhere else:

  * the release population is the plan's own `dev_spec_uids`, in declared
    order, read through `release_gate_inputs.plan_frontmatter`/`fan_in_members`
    — never "every record carrying a release label";
  * authored prose (Thesis, Streams) is extracted with `boot_identity
    .extract_section`, the same reader activation uses;
  * each member's CURRENT status is read LIVE from its source front matter
    (`list_rows._Records.front`) — never from vault/00-index.jsonl, which is a
    per-clone derivation that lags every fetch;
  * working positions come from the ONE position reader, `list_rows
    .open_position`, whose basis/provenance semantics this module never
    re-derives;
  * history is the committed event streams joined through `work_activity
    .about_any`/`is_judgment` (spec A's interfaces): a message merely
    ADDRESSED to a uid is not activity on it.

Every fact this module returns passes the caller's `visible(uids)` boundary —
the renderer's ViewerContext, the same mechanism the first slice's section
uses. All source text is escaped by the rendering helpers before it enters
HTML. A missing, unreadable or invisible release plan is an explicit "no
release selected" state, never an empty successful release.

The second delivery adds inline filters and digest-bound managed publication;
the renderer and SessionStart adapter call the same portable refresh path.
"""
from __future__ import annotations

import datetime as _dt
import html
import json
import os
import hashlib
import subprocess
import tempfile
import re
from contextlib import contextmanager
from pathlib import Path

from lib import boot_identity, event_identity, event_types, list_rows, work_activity
from lib import roadmap as R
from lib.release_gate_inputs import GateInputError, fan_in_members, plan_frontmatter

__all__ = [
    "DEFAULT_DAYS", "NO_POSITION", "COVERED",
    "selected_release", "member_facts", "direction_facts",
    "coverage_facts", "history_facts", "load_events",
    "render_direction", "render_recent_work", "coverage_block",
]

#: The history window's default length (AC1: positive integer, default 7).
DEFAULT_DAYS = 7

#: A release member with no visible unfinished working-list row (AC2). The
#: label is exactly "no working position" — never "unowned" and never
#: "incomplete": the first is a claim about ownership this reader cannot make,
#: the second folds paperwork into a verdict about work.
NO_POSITION = "no-working-position"
COVERED = "covered"

_SOURCE_NOTE = ("<p class='meta'>Sources: release plan, members and their status from "
                "<code>vault/files/</code> front matter; positions from each active agent's "
                "working list under <code>vault/lists/</code>; events from the committed "
                "streams under <code>vault/events/streams/</code>. All read live at render "
                "time, through the viewer projection.</p>")


# ---------------------------------------------------------------------------
# AC1 — the selected release: direction, members, live status.
# ---------------------------------------------------------------------------

def selected_release(root: Path, plan_uid: str | None, visible_fn=None) -> dict:
    """Resolve the release plan the page is about, or say which nothing this is.

    States, pairwise distinct on purpose (an empty success is the one forbidden
    outcome, AC1):
      none          no --release-plan was given
      unavailable   the uid does not resolve, does not parse, or is not a
                    release-plan (the reader's reason is carried)
      invisible     the viewer may not see the plan
      unresolved    visibility could not be decided — facts withheld
      selected      the plan, its population in declared order, and each
                    member's front matter read LIVE from source
    """
    root = Path(root)
    if not plan_uid:
        return {"state": "none"}
    if R.resolve_record(str(plan_uid).strip(), root) is None:
        return {"state": "unavailable", "reason": "no governed entry readable for this selection"}
    if visible_fn is not None:
        seen = visible_fn([str(plan_uid).strip()])
        if seen is None:
            return {"state": "unresolved"}
        if str(plan_uid).strip() not in set(seen):
            return {"state": "invisible"}
    try:
        plan = plan_frontmatter(root, str(plan_uid).strip())
    except GateInputError:
        return {"state": "unavailable", "reason": "no governed entry readable for this selection"}
    members = fan_in_members(plan)
    readable_members = members if visible_fn is None else (visible_fn(members) or [])
    return {
        "state": "selected",
        "uid": str(plan.get("uid") or plan_uid),
        "title": str(plan.get("title") or plan_uid),
        "description": str(plan.get("description") or ''),
        "path": R.resolve_record(str(plan_uid).strip(), root),
        "members": members,
        "member_front": member_facts(root, readable_members),
    }


def member_facts(root: Path, members) -> dict:
    """uid -> the member's CURRENT front matter, read LIVE from its source file.

    Never from an index row: the index is a per-clone derived product that
    lags a fetch, and a page that showed a member's status from it would go
    stale exactly when a clone most needs to see a change land. `_read` is the
    records reader's own word (`ok` / `missing` / `unreadable`) and the three
    stay distinct on the page.
    """
    records = list_rows._Records(root)
    facts: dict[str, dict] = {}
    for uid in members:
        front = records.front(uid)
        facts[uid] = front
    return facts


def direction_facts(root: Path, plan_path: Path | None) -> dict:
    """The plan's authored Intent, Thesis and Streams (None when absent).

    `boot_identity.extract_section` is the one section extractor (heading
    normalization, best-match ranking, terminator rules); a second copy here
    would disagree with activation about where a section ends.
    """
    if plan_path is None:
        return {"thesis": None, "streams": None}
    try:
        text = Path(plan_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"thesis": None, "streams": None, "unreadable": True}
    return {
        "intent": boot_identity.extract_section(text, ("intent",)),
        "thesis": boot_identity.extract_section(text, ("thesis",)),
        "streams": boot_identity.extract_section(text, ("streams",)),
    }


# ---------------------------------------------------------------------------
# AC2 — coverage: members × the ONE position reader.
# ---------------------------------------------------------------------------

def coverage_facts(root: Path, positions: dict, members, visible_fn=None) -> dict:
    """Which selected-release members a visible unfinished position covers.

    `positions` is `{agent: open_position(vault_root, agent)}` — the caller
    (the renderer's What's next section) already computed it through the ONE
    position reader; this joins it to the release population and decides
    NOTHING about lifecycle states.

    Row states: `covered` (an open row points at the member — including a row
    whose record has closed, because a legitimate follow-up row is not
    finished by its record closing), or `no-working-position`. `unverified` is
    True when some list this viewer may see could not be read, or some active
    agent's list is not visible: neither establishes that no position exists,
    so the page says so instead of asserting the negative.
    """
    root = Path(root)
    member_list = [str(uid) for uid in members]
    names = set(member_list)
    for position in positions.values():
        if position.get("uid"):
            names.add(str(position["uid"]))
    if visible_fn is not None:
        visible = visible_fn(names)
        if visible is None:
            return {"state": "unresolved"}
    else:
        visible = names
    rows: list[dict] = []
    unverified = False
    for position in positions.values():
        list_uid = str(position.get("uid") or "")
        if position["outcome"] == "unreadable" and list_uid in visible:
            unverified = True       # an unreadable list is not an empty one
        if position["outcome"] != "found" or not list_uid or list_uid not in visible:
            if position["outcome"] == "found" and list_uid and list_uid not in visible:
                unverified = True   # a hidden list cannot establish absence either
            continue
    for uid in member_list:
        if uid not in visible:
            continue                # an invisible member appears nowhere, count included
        covers = []
        for agent, position in positions.items():
            if position["outcome"] != "found":
                continue
            list_uid = str(position.get("uid") or "")
            if not list_uid or list_uid not in visible:
                continue            # a hidden list's rows are not this viewer's facts
            for row in position["rows"]:
                if str(row.get("item_record") or "") == uid:
                    covers.append({"agent": agent, "list": position.get("uid"),
                                   "item_id": row.get("item_id"),
                                   "record_closed": bool(row.get("record_closed"))})
        if covers:
            rows.append({"member": uid, "state": COVERED, "covers": covers})
        else:
            rows.append({"member": uid, "state": NO_POSITION, "covers": []})
    return {"state": "ok", "rows": rows, "unverified": unverified}


# ---------------------------------------------------------------------------
# AC3 — history: work-linked activity on the committed bus.
# ---------------------------------------------------------------------------

def load_events(root: Path) -> dict:
    """Every event on the committed bus (legacy + writer streams), read once.

    `{"status": "ok", "events": [...]}` or `{"status": "unavailable",
    "reason": ...}`. A line that does not parse makes the whole read
    unavailable — the same policy `list_rows.load_judgments` keeps: a torn
    tail is a fact about recording, never evidence that nothing happened.
    """
    events = []
    try:
        for source_path, raw in event_identity.iter_raw_event_lines(Path(root)):
            event = json.loads(raw)
            event['_work_view_uid'] = event_identity.immutable_event_uid(event)
            event['_work_view_source'] = source_path
            events.append(event)
    except (OSError, UnicodeError, ValueError) as exc:
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}
    return {"status": "ok", "events": events}


def _event_time(event: dict):
    """The event's UTC time as a datetime, or None when it carries none.

    The bus writes both second and microsecond precision; comparing the raw
    strings would sort `…:00.5Z` before `…:00Z` (a '.' sorts before 'Z') and
    quietly misorder same-second history, so times are parsed, never compared
    as text. An unparseable time is None: it cannot be placed in a window.
    """
    raw = str(event.get("time") or "")
    for pattern in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return _dt.datetime.strptime(raw, pattern).replace(tzinfo=_dt.timezone.utc)
        except ValueError:
            continue
    return None


def history_facts(root: Path, uids, days: int = DEFAULT_DAYS, *, now=None, loaded=None) -> dict:
    """Work-linked activity about `uids` inside the last `days` days.

    The join is `work_activity.about_any` — a work reference or a legacy key,
    never an addressed subject (AC3's control). Entries are deduped by
    immutable event identity, kept only inside the window, and ordered by UTC
    time then event identity. Judgments are marked with `work_activity
    .is_judgment` and carry their own fields. Visibility is NOT applied here:
    the caller holds the boundary and withholds whole events whose referenced
    work it may not see (this returns each event's full reference set for
    that check).
    """
    root = Path(root)
    scope = {str(uid) for uid in uids if uid}
    loaded = loaded if loaded is not None else load_events(root)
    if loaded["status"] != "ok":
        return {"status": "recording-unavailable", "reason": loaded.get("reason"),
                "days": days, "entries": []}
    events = loaded["events"]
    bus = work_activity.bus_state(root, events)
    if not bus["readable"]:
        return {"status": "recording-unavailable", "reason": bus["why"],
                "days": days, "entries": []}
    about = work_activity.about_any(events, scope)
    deduped: dict[str, dict] = {}
    for event in about:
        uid = event['_work_view_uid']
        deduped.setdefault(uid, event)   # multiple references, one row (AC3)
    now_dt = now or _dt.datetime.now(_dt.timezone.utc)
    cutoff_dt = now_dt - _dt.timedelta(days=days)
    cutoff = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = []
    for uid, event in deduped.items():
        refs = work_activity.event_types.references(event)
        # A visible work record does not grant access to its working list's
        # row text. Keep the shared work join, then require its list as well.
        refs = set(refs)
        if event.get('type') == work_activity.ROW_CHANGED and (event.get('data') or {}).get('list'):
            refs.add(str(event['data']['list']))
        time = str(event.get("time") or "")
        parsed = _event_time(event)
        if parsed is None or not cutoff_dt <= parsed <= now_dt:
            continue
        entry = {"uid": uid, "type": str(event.get("type") or ""),
                 "time": time, "author": str(event.get("source") or ""),
                 "refs": sorted(refs)}
        entry['source_path'] = event.get('_work_view_source')
        if work_activity.is_judgment(event):
            entry["judgment"] = True
            judged = work_activity.judgements([event])
            entry["judgement"] = judged[0] if judged else None
        else:
            entry["judgment"] = False
            entry["judgement"] = None
        entry["meaning"] = _event_meaning(event)
        entries.append(entry)
    entries.sort(key=lambda e: (_event_time(e), e["uid"]))
    coverage_from = max(str(bus.get("earliest") or "")[:10], work_activity.CONTRACT_EPOCH)
    return {"status": "ok", "entries": entries, "days": days, "cutoff": cutoff,
            "coverage_from": coverage_from, "cutoff_before_coverage": cutoff < coverage_from}


def _event_meaning(event: dict) -> str:
    """One honest line about what the event did, from its own data.

    Nothing is executed or interpreted (AC3): the payload is summarised as
    text, and only the fields the shared readers already define — a judgment's
    own words, a row change's row/list/status/next.
    """
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    etype = str(event.get("type") or "")
    if etype == work_activity.ROW_CHANGED:
        parts = []
        if data.get("list") or data.get("row"):
            parts.append(f"row {data.get('list') or '?'}/{data.get('row') or '?'}")
        if data.get("status"):
            parts.append(f"status {data.get('status')}")
        if data.get("next"):
            parts.append(f"next: {data.get('next')}")
        if isinstance(data.get('decision'), dict):
            decision = data['decision']
            parts.append(f"decision: {decision.get('call') or ''}; reason: {decision.get('reason') or ''}; by {decision.get('made_by') or ''}")
        return "; ".join(parts) or "row changed"
    if etype == "tropo.ruling.recorded":
        return str(data.get("words") or "ruling recorded")
    if etype == "tropo.decision.made":
        return f"{data.get('call') or 'decision'} — {data.get('reason') or ''}".strip(" —")
    if etype == "tropo.task.closed":
        return "Task close recorded: " + json.dumps(data, ensure_ascii=False, sort_keys=True)
    return etype


# ---------------------------------------------------------------------------
# Rendering helpers — escaped HTML for the renderer's three new sections.
# ---------------------------------------------------------------------------

def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def _link(root: Path, uid: str, label: str, out_dir: Path) -> str:
    """A studio-relative link to the record, the same mechanism the board uses.

    Both sides are resolved first: a symlinked root (/var -> /private/var on
    macOS) otherwise makes relpath thread nine ../ segments out of the studio,
    which is a link that works on the render machine and nowhere else.
    """
    path = R.resolve_record(uid, root)
    text = _esc(label or uid)
    if path is None:
        return text
    try:
        href = os.path.relpath(str(path.resolve()), str(Path(out_dir).resolve()))
    except (ValueError, OSError):
        return text
    return f"<a href='{html.escape(href, quote=True)}'>{text}</a>"


def _prose(heading: str, found) -> str:
    """One authored section, escaped, paragraphs on blank lines.

    Authored Markdown is NOT rendered (no executable HTML, no interpreter):
    the words are shown as written inside a preserved block, which is the
    conservative rendering the contract asks for.
    """
    if found is None or not str(found[1]).strip():
        return (f"<h3>{_esc(heading)}</h3><p class='dim'>— The plan carries no "
                f"{_esc(heading.lower())} section. —</p>")
    body = found[1]
    paragraphs = [_esc(p) for p in body.split("\n\n") if p.strip()]
    return (f"<h3>{_esc(heading)}</h3><div class='prose'><p>"
            + "</p><p>".join(paragraphs).replace("\n", "<br>")
            + "</p></div>")


def _no_release(selection: dict, viewer, what: str) -> str | None:
    """The shared 'no release selected' family, or None when the section renders.

    With NO plan asked for, the state is "no release selected" whatever the
    viewer — there are no facts to withhold, and the rest of the page (the
    all-active-agents next view) must stay usable (AC1). The withheld sentence
    belongs only to a plan that WAS asked for and cannot be shown.
    """
    state = selection.get("state")
    if state == "selected":
        return None
    if state == "unresolved":
        return ("<p class='warn'>Release facts withheld: viewer visibility is "
                "unavailable. Render with an authorized viewer.</p>")
    if state == "invisible":
        return ("<p class='warn'>No release selected: that release plan is not "
                "visible to this viewer.</p>")
    if state == "unavailable":
        return f"<p class='warn'>No release selected: {_esc(selection.get('reason'))}</p>"
    return (f"<p class='dim'>— No release selected. Pass <code>--release-plan UID</code> "
            f"to name the release whose {what} this section shows. —</p>")


def render_direction(section: dict, root: Path, out_dir: Path, selection: dict,
                     viewer) -> str:
    """Where we're headed: the selected plan's authored direction and members.

    Every member's status is the live front matter resolved in
    `selected_release` at render time; the page names the release and links
    each VISIBLE member and source (invisible members appear nowhere).
    """
    fallback = _no_release(selection, viewer, "direction")
    if fallback is not None:
        return fallback + _SOURCE_NOTE
    members = list(selection.get("members") or [])
    fronts = selection.get("member_front") or {}
    visible = (viewer.visible(members) if viewer is not None else set(members))
    if visible is None:
        return ("<p class='warn'>Release facts withheld: viewer visibility is "
                "unavailable. Render with an authorized viewer.</p>" + _SOURCE_NOTE)
    shown = [uid for uid in members if uid in set(visible)]
    parts = [
        f"<p class='meta'>Selected release: {_link(root, selection['uid'], selection['title'], out_dir)} "
        f"<code>{_esc(selection['uid'])}</code> · {len(shown)} visible member(s)</p>",
    ]
    direction = direction_facts(root, selection.get("path"))
    if direction.get("unreadable"):
        if viewer is not None:
            viewer.failed_sources = True
        parts.append("<p class='warn'>The plan's body could not be read; authored "
                     "sections are unavailable.</p>")
    description = str(selection.get('description') or '').strip()
    intent = direction.get('intent')
    authored = description or (str(intent[1]).strip() if intent else '')
    label = 'Description' if description else 'Intent'
    if authored:
        paragraph = authored.split('\n\n', 1)[0].strip()
        excerpt = paragraph
        if len(excerpt) > 480:
            excerpt = excerpt[:480].rsplit(' ', 1)[0]
        shortened = excerpt != authored
        parts.append(f"<div class='direction-overview'><p class='eyebrow'>{label}"
                     + (' · opening excerpt' if shortened else '') + '</p>'
                     + f"<p class='direction-lede'>{_esc(excerpt)}</p></div>")
        if shortened:
            parts.append("<details class='direction-context'><summary>Full authored "
                         + label.lower() + '</summary>' + _prose(label, (label, authored)) + '</details>')
    elif direction.get('unreadable'):
        parts.append("<p class='warn direction-overview'>Authored overview unavailable: the plan body could not be read.</p>")
    else:
        parts.append("<p class='dim direction-overview'>No authored description or Intent is available in this plan.</p>")
    parts.append("<div class='direction-contexts'>")
    for heading, key in (('Thesis', 'thesis'), ('Streams', 'streams')):
        found = direction.get(key)
        availability = ('unavailable' if direction.get('unreadable') else
                        'full authored context' if found and str(found[1]).strip() else 'not authored')
        context = ("<p class='warn'>Authored context unavailable: the plan body could not be read.</p>"
                   if direction.get('unreadable') else _prose(heading, found))
        parts.append(f"<details class='direction-context'><summary>{heading} · {availability}</summary>"
                     + context + '</details>')
    parts.append("</div><h3 class='direction-members'>Release members</h3>")
    parts.append("<table><tr><th>Member</th><th>Type</th><th>Live status</th>"
                 "<th>State</th><th>Owner</th></tr>")
    for uid in shown:
        front = fronts.get(uid) or {}
        if front.get("_read") != "ok":
            if front.get('_read') == 'unreadable' and viewer is not None:
                viewer.failed_sources = True  # member-read retention boundary
            word = ("record does not resolve" if front.get("_read") == "missing"
                    else "record unreadable")
            parts.append(f"<tr><td><code>{_esc(uid)}</code></td>"
                         f"<td colspan='4'><span class='warn'>{word}</span></td></tr>")
            continue
        parts.append(
            f"<tr {row_attributes(front.get('owner') or front.get('assigned_to'), front.get('status'), uid)}><td>{_link(root, uid, front.get('title') or uid, out_dir)} "
            f"<span class='dim'><code>{_esc(uid)}</code></span></td>"
            f"<td class='dim'>{_esc(front.get('type') or '?')}</td>"
            f"<td>{_esc(front.get('status') or '')}</td>"
            f"<td class='dim'>{_esc(front.get('state') or '')}</td>"
            f"<td class='dim'>{_esc(front.get('owner') or front.get('assigned_to') or '')}</td></tr>")
    parts.append("</table>")
    parts.append(_SOURCE_NOTE)
    return "".join(parts)


def render_recent_work(section: dict, root: Path, out_dir: Path, selection: dict,
                       viewer, days: int = DEFAULT_DAYS) -> str:
    """What happened: visible work-linked activity about the selected release.

    An event is shown only when EVERY uid it references is visible to the
    viewer (the same subset rule the first slice's basis column keeps); the
    row names its work links, author, original time, judgment fields when it
    is one, and the bus's own event identity. Recording problems and empty
    windows are different sentences.
    """
    fallback = _no_release(selection, viewer, "history")
    if fallback is not None:
        return fallback + _SOURCE_NOTE
    members = list(selection.get("members") or [])
    facts = history_facts(root, [selection["uid"], *members], days,
                          loaded=getattr(viewer, 'events', None))
    if facts["status"] == "recording-unavailable":
        if viewer is not None:
            viewer.failed_sources = True
        return (f"<p class='warn'>Event recording could not be read: "
                f"recording unavailable — this is NOT the same as no matching "
                f"activity.</p>" + _SOURCE_NOTE)
    entries = facts["entries"]
    if entries:
        names: set[str] = set()
        for entry in entries:
            names.update(entry["refs"])
        visible = (viewer.visible(names) if viewer is not None else names)
        if visible is None:
            return ("<p class='warn'>Activity withheld: viewer visibility is "
                    "unavailable. Render with an authorized viewer.</p>" + _SOURCE_NOTE)
        shown = [entry for entry in entries if set(entry["refs"]) <= set(visible)]
    else:
        shown = []
    if not shown:
        note = (f"<p class='dim'>— No matching work-linked activity in the last "
                f"{facts['days']} day(s). —</p>")
        if facts.get("cutoff_before_coverage"):
            note += (f"<p class='dim'>Historical coverage is incomplete: recording "
                     f"speaks for work only from {_esc(facts['coverage_from'])}, so "
                     f"earlier activity may exist and not appear.</p>")
        return note + _SOURCE_NOTE
    rows = []
    for entry in shown:
        works = " ".join(_link(root, uid, uid, out_dir) for uid in entry["refs"])
        source_path = Path(str(entry.get('source_path') or ''))
        if not source_path.is_absolute():
            source_path = root / source_path
        source_link = ''
        if source_path.is_file() and source_path.resolve().is_relative_to(root.resolve() / 'vault/events'):
            source_link = f" · <a href='{_esc(os.path.relpath(source_path.resolve(), out_dir.resolve()))}'>event source</a>"
        judgment = (" <span class='closed'>judgment</span>" if entry["judgment"] else "")
        rows.append(
            f"<li {row_attributes(entry['author'].rsplit('/', 1)[-1], entry['type'], ' '.join(uid for uid in entry['refs'] if uid in members))}><code>{_esc(entry['time'])}</code> — {_esc(entry['author'])} "
            f"<span class='dim'>({_esc(entry['type'])})</span>{judgment}<br>"
            f"{_esc(entry['meaning'])}<br>"
            f"<details><summary>Evidence</summary><span class='dim'>work: {works} · event <code>{_esc(entry['uid'])}</code>{source_link}</span></details></li>")
    return (f"<ul class='timeline'>{''.join(rows)}</ul>"
            f"<p class='dim'>{len(shown)} event(s), ordered by UTC time then event "
            f"identity; multiple references to one event never duplicate it.</p>"
            "<p class='dim'>Events record what was said or changed; a close event does not certify completion when the current record disagrees.</p>"
            + (f"<p class='dim'>Historical coverage is incomplete: recording speaks for work only from {_esc(facts['coverage_from'])}; earlier activity may exist and not appear.</p>"
               if facts.get('cutoff_before_coverage') else '')
            + _SOURCE_NOTE)


def coverage_block(root: Path, positions: dict, selection: dict, viewer,
                   out_dir: Path) -> str:
    """The release-coverage rows appended to What's next (AC2).

    A member with no visible unfinished position gets an explicit
    no-working-position row. A closed record may retain a legitimate open
    follow-up row; the marker says the record closed, never that the work is
    complete. An unreadable or hidden list never becomes proof that no
    position exists.
    """
    if selection.get("state") != "selected":
        return ""
    members = list(selection.get("members") or [])
    fronts = selection.get("member_front") or {}
    facts = coverage_facts(root, positions, members,
                           viewer.visible if viewer is not None else None)
    if facts.get("state") == "unresolved":
        return ("<h3 class='grouph'>Release coverage</h3><p class='warn'>Coverage "
                "withheld: viewer visibility is unavailable.</p>")
    parts = [f"<h3 class='grouph'>Release coverage — {_esc(selection.get('title') or '')}</h3>"]
    if not facts["rows"]:
        parts.append("<p class='dim'>— No visible members to cover. —</p>")
        return "".join(parts)
    parts.append("<table><tr><th>Member</th><th>Working position</th><th>Held by</th></tr>")
    for row in facts["rows"]:
        uid = row["member"]
        front = fronts.get(uid) or {}
        member_cell = _link(root, uid, front.get("title") or uid, out_dir)
        if row["state"] == NO_POSITION:
            position_cell = ("<span class='warn'>no working position</span> "
                             "<span class='dim'>— no visible unfinished working-list row points at "
                             "this member" + ("; position remains unconfirmed" if facts.get('unverified') else '') + "</span>")
            holder = "<span class='dim'>—</span>"
        else:
            holds = []
            for cover in row["covers"]:
                marker = (" <span class='closed'>record closed; row still open</span>"
                          if cover.get("record_closed") else "")
                holds.append(f"<code>{_esc(cover.get('item_id'))}</code> on "
                             f"{_esc(cover.get('agent'))}'s list{marker}")
            position_cell = "<br>".join(holds)
            holder = _esc(", ".join(sorted({str(c["agent"]) for c in row["covers"]})))
        parts.append(f"<tr {row_attributes(' '.join(str(c['agent']) for c in row['covers']), row['state'], uid)}><td>{member_cell}</td><td>{position_cell}</td>"
                     f"<td class='dim'>{holder}</td></tr>")
    parts.append("</table>")
    if facts.get("unverified"):
        parts.append("<p class='warn'>Position could not be confirmed for every "
                     "active agent's list (an unreadable or hidden list does not "
                     "establish that no position exists).</p>")
    return "".join(parts)


# A pure predicate is shared by the page's DOM adapter and executable controls.
FILTER_SCRIPT = r"""
function matchesWorkRow(row, filters) {
  return ['agent','state','member'].every(key => !filters[key] ||
    (row[key] || '').split(' ').includes(filters[key]));
}
if (typeof document !== 'undefined') {
  const rows = Array.from(document.querySelectorAll('[data-work-row]'));
  const controls = {};
  for (const key of ['agent','state','member']) {
    const select = document.getElementById('filter-' + key);
    controls[key] = select;
    const values = [...new Set(rows.flatMap(row => (row.dataset[key] || '').split(' ').filter(Boolean)))].sort();
    for (const value of values) {
      const option = document.createElement('option');
      option.value = value; option.textContent = value; select.appendChild(option);
    }
    select.addEventListener('change', applyWorkFilters);
  }
  function applyWorkFilters() {
    const filters = Object.fromEntries(Object.entries(controls).map(([k,v]) => [k,v.value]));
    let count = 0;
    for (const row of rows) { row.hidden = !matchesWorkRow(row.dataset, filters); if (!row.hidden) count++; }
    document.getElementById('filter-count').textContent = count + ' of ' + rows.length + ' entries';
  }
  document.getElementById('filter-reset').addEventListener('click', () => {
    for (const select of Object.values(controls)) select.value = ''; applyWorkFilters();
  });
  applyWorkFilters();
}
"""

WORK_STYLE = """<style>
:root{color-scheme:light;font-family:system-ui,sans-serif;color:#203337;background:#edf2ef}
body{max-width:1200px;margin:40px auto;padding:0 24px;line-height:1.6}h1{font-size:2.5rem;letter-spacing:-.04em;margin-bottom:28px}
h2{font-size:clamp(1.65rem,3vw,2.15rem);line-height:1.2;letter-spacing:-.035em;margin:0 0 20px}h3{font-size:1.1rem}section,.section{background:#fffefa;border:1px solid #d5dfd9;border-radius:17px;padding:32px;margin:28px 0;box-shadow:0 12px 35px #23372a08}
.eyebrow{font-size:.72rem;text-transform:uppercase;letter-spacing:.09em;font-weight:700;color:#52615a;margin:0 0 10px}
.direction-overview{max-width:76ch;margin:24px 0;padding:20px 24px;border-left:3px solid #174d3d;background:#e4eee5;border-radius:0 10px 10px 0}
.direction-lede{font-size:1.15rem;line-height:1.6;margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.direction-contexts{margin:20px 0 28px}.direction-context{border-top:1px solid #d5dfd9;padding:14px 0;margin:0}
.direction-context summary{font-weight:650;color:#174d3d;line-height:1.5}.direction-context[open]{padding-bottom:24px}
.direction-context .prose{margin-top:18px;overflow-wrap:anywhere}.direction-members{margin:28px 0 12px}
summary:focus-visible,a:focus-visible,button:focus-visible,select:focus-visible{outline:3px solid #b58439;outline-offset:4px}
table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid #dbe2dd}
a{color:#176b64}code{overflow-wrap:anywhere}.dim,.meta{color:#536663}.warn{color:#8e4513}.closed{color:#226d48}
.prose{max-width:80ch}.timeline{padding-left:24px}.timeline li{margin-bottom:20px}details{margin:8px 0}summary{cursor:pointer}
.filters{display:flex;flex-wrap:wrap;gap:16px;align-items:center;background:#dce8df;padding:16px;border-radius:12px}
select,button{font:inherit;padding:6px;border:1px solid #a7b9ae;border-radius:6px;background:white}[hidden]{display:none!important}
@media(max-width:750px){body{padding:0 12px}table{display:block;overflow:auto}section{padding:14px}}
</style>"""


def row_attributes(agent, state, member):
    return (f"data-work-row data-agent='{_esc(agent)}' data-state='{_esc(state)}' "
            f"data-member='{_esc(member)}'")


def event_source_link(root, event_uid, out_dir, events):
    if not event_uid:
        return ''
    for event in events:
        if event.get('_work_view_uid') != event_uid:
            continue
        path = root / str(event.get('_work_view_source') or '')
        if path.is_file() and path.resolve().is_relative_to(root.resolve() / 'vault/events'):
            return f" <a href='{_esc(os.path.relpath(path.resolve(), out_dir.resolve()))}'>event source</a>"
    return ''


def filter_controls():
    return ("<div class='filters' aria-label='Work filters'>" + ''.join(
        f"<label>{key.title()} <select id='filter-{key}'><option value=''>All</option></select></label>"
        for key in ('agent', 'state', 'member')) +
        "<button id='filter-reset' type='button'>Reset to all</button>"
        "<output id='filter-count' aria-live='polite'>All authorized entries</output></div>"
        "<noscript>All authorized content is shown. Filters require JavaScript.</noscript>")


SCHEMA = 2


class RefreshNotIntegrated(RuntimeError):
    """The supported fetch succeeded, but its checkout could not integrate."""


class SupersededRefresh(RuntimeError):
    """A newer request published while this request was preparing its page."""


@contextmanager
def publication_guard(root, expected=None, enabled=True):
    """Serialize the context comparison AND both final replacements.

    The slow render is outside this lock. Every managed publisher (including
    manual renders and outcome annotations) uses the same lock, preventing the
    old worker/new caller race rather than merely narrowing its write window.
    """
    if not enabled:
        yield
        return
    import fcntl
    local = root / 'boards/local'
    if local.resolve() != local:
        raise ValueError('managed context symlink escape')
    local.mkdir(parents=True, exist_ok=True)
    fd = os.open(local / 'work-publish.lock', os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if expected is not None and read_json(local / 'work-request.json') != expected:
            raise SupersededRefresh('a newer work-view request superseded this render')
        yield


def git_fact(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        result = subprocess.run(['git', *args], cwd=root, env=env,
                                capture_output=True, text=True, timeout=15)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def atomic_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.work-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def managed_path(root, path):
    boundary = root.resolve() / 'boards' / 'local'
    # A symlinked boundary must not turn external storage into managed state.
    return boundary.resolve() == boundary and path.resolve().is_relative_to(boundary)


def freshness(root, rendered):
    fetched = read_json(root / 'boards/local/work-fetch.json')
    return (f"<aside class='meta' data-render-clock='utc'>Rendered-at: {_esc(rendered)}<br>"
            f"Last successful fetch: {_esc(fetched.get('at') or 'unavailable')}<br>"
            f"Local HEAD: {_esc(git_fact(root, 'rev-parse', 'HEAD') or 'unavailable')}<br>"
            f"Fetched origin tip: {_esc(fetched.get('tip') or 'unavailable')}<br>"
            "Automatic trigger: Claude SessionStart after successful current or fast-forward integration. "
            "Other harnesses use <code>python3 vault/tools/tropo-render-roadmap.py --refresh-work-view</code>. "
            "Raw Git commands are not observed.</aside>")


def publish(root, out, identity, viewer, build, expected=None):
    """Bind the prepared document to exact context and authority before replacement.

    The digest intentionally makes a crash between replacements fail closed.
    No exported page is a cache. Retention checks the complete contributor set
    again through a freshly constructed local viewer projection.
    """
    managed = managed_path(root, out)
    context_path = root / 'boards/local/work-request.json'
    saved = (expected if expected is not None else read_json(context_path)) if managed else {}
    try:
        document = build()
        if viewer.visible([]) is None:
            if saved.get('identity') == identity:
                raise ValueError('viewer authority unavailable')
            with publication_guard(root, saved, managed):
                atomic_text(out, document)
                if managed:
                    atomic_text(context_path, json.dumps({'unconfigured': True}))
            return out
        sources = sorted(viewer.contributors)
        metadata = {'identity': identity, 'as_agent': viewer.as_agent, 'sources': sources,
                    'digest': hashlib.sha256(document.encode()).hexdigest()}
        # Prepare both serializations before touching either final path.
        encoded = json.dumps(metadata, sort_keys=True, indent=2)
        with publication_guard(root, saved, managed):
            atomic_text(out, document)
            if managed:
                atomic_text(context_path, encoded)
        return out
    except SupersededRefresh:
        raise
    except Exception as failure:
        if managed:
            with publication_guard(root, saved):
                old = out.read_text(encoding='utf-8') if out.is_file() else ''
                sources = saved.get('sources')
                try:
                    allowed = viewer.visible(sources) if isinstance(sources, list) else None
                except Exception:
                    allowed = None
                retain = (saved.get('identity') == identity and allowed is not None
                          and set(sources) <= allowed and bool(old)
                          and saved.get('digest') == hashlib.sha256(old.encode()).hexdigest())
                if retain:
                    old = re.sub(r"<p id='work-refresh-failure'.*?</p>", '', old)
                    notice = (' Fetch succeeded but local checkout was not integrated.'
                              if isinstance(failure, RefreshNotIntegrated) else '')
                    document = old.replace('<body>', "<body><p id='work-refresh-failure' class='warn' role='alert'>Refresh failed. Stale last successful content; timestamps below are unchanged." + notice + "</p>", 1)
                    saved['digest'] = hashlib.sha256(document.encode()).hexdigest()
                    atomic_text(out, document)
                    atomic_text(context_path, json.dumps(saved, sort_keys=True, indent=2))
                else:
                    atomic_text(out, "<!doctype html><html><body><h1>Work view unavailable</h1><p>Refresh failed; previous content withheld because its request or current authority could not be verified.</p></body></html>")
        else:
            atomic_text(out, '<!doctype html><html><body><h1>Work view unavailable</h1><p>Export failed; previous content withheld.</p></body></html>')
        raise


def note_refresh_outcome(root, outcome):
    """Attach the worker's outcome only to the document its context binds.

    This runs after normal publication/retention, which already checked the
    viewer. It introduces only operational timing, never source/error payloads.
    """
    with publication_guard(root):
        _note_refresh_outcome_locked(root, outcome)


def request_digest(saved):
    return hashlib.sha256(json.dumps(saved.get('identity'), sort_keys=True).encode()).hexdigest()


def _note_refresh_outcome_locked(root, outcome):
    context = root / 'boards/local/work-request.json'
    saved = read_json(context)
    if outcome.get('request') != request_digest(saved):
        return
    identity = saved.get('identity')
    output = identity.get('output') if isinstance(identity, dict) else None
    if not isinstance(output, str) or not managed_path(root, Path(output)):
        return
    path = Path(output)
    body = path.read_text(encoding='utf-8') if path.is_file() else ''
    if saved.get('digest') != hashlib.sha256(body.encode()).hexdigest():
        return
    body = re.sub(r"<aside id='work-refresh-outcome'.*?</aside>\n?", '', body)
    note = ("<aside id='work-refresh-outcome' class='meta' data-render-clock='utc'>"
            f"Automatic refresh {_esc(outcome['state'])}; {_esc(outcome['elapsed_seconds'])} seconds.</aside>\n")
    body = body.replace('</body>', note + '</body>', 1)
    saved['digest'] = hashlib.sha256(body.encode()).hexdigest()
    atomic_text(path, body)
    atomic_text(context, json.dumps(saved, sort_keys=True, indent=2))


def background_refresh(root, callback):
    """One worker per checkout. OS flock releases on exit/crash, so an old
    lock file or a reused PID never suppresses the next refresh."""
    import fcntl
    import time
    root = Path(root).resolve()
    local = root / 'boards/local'
    if local.resolve() != local:
        raise ValueError('managed context symlink escape')
    local.mkdir(parents=True, exist_ok=True)
    lock_path = local / 'work-refresh.lock'
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('work-view: refresh already active')
            return None
        started = __import__('time').monotonic()
        outcome = {'state': 'running', 'pid': os.getpid(),
                   'request': request_digest(read_json(local / 'work-request.json')),
                   'started_at': _dt.datetime.now(_dt.timezone.utc).isoformat()}
        status = local / 'work-refresh-status.json'
        atomic_text(status, json.dumps(outcome))
        try:
            result = callback()
        except SupersededRefresh:
            outcome['state'] = 'superseded'
            return None
        except Exception:
            outcome['state'] = 'failed'
            raise
        else:
            outcome['state'] = 'completed' if result is not None else 'unconfigured'
            return result
        finally:
            outcome['elapsed_seconds'] = round(time.monotonic() - started, 3)
            atomic_text(status, json.dumps(outcome, sort_keys=True))
            note_refresh_outcome(root, outcome)
