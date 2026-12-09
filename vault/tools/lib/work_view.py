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
    """Every event on the bus AS IT IS IN THE WORKING TREE (legacy + writer streams), read once: committed
    or not. The page is a function of the tree, byte-equal across checkouts when their trees are clean
    (A218, evt_b51c083be28ac6fe_00003478: reading HEAD would make a page lag the write its caller just made).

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


#: A home directory on any of the three machines a Studio lives on: /Users/<name>, /home/<name>, C:\Users\<name>. The
#: name stops at a path separator, whitespace or an HTML delimiter, so it never swallows the markup around it.
_HOME_PREFIX = re.compile(
    r"(?<![\w.~-])(?:/(?:Users|home)/[^/\s<>'\"&;]+|[A-Za-z]:\\Users\\[^\\\s<>'\"&;]+)")


def portable_paths(document: str, studio_root: Path, spelled_root: Path | str | None = None) -> str:
    """The page with every machine-absolute path made environment-independent (task f01523e2dd0a part 2).

    The Studio's own root is `.` and a home directory prefix is `~`, so the same rows read the same bytes whichever
    machine drew them (Mike, 2026-10-01: "if I look at boards/ it will be environment dependent"). Applied to the
    finished document, because the paths come from record and row text the renderer does not own; a path that is
    not under a home directory (`/usr/bin/env`) is left as written. The root goes first: it may itself sit
    under a home directory, and replacing only the home prefix would leave the Studio's own path naming a machine.

    A root has up to three spellings and a row may use any of them: the one `studio_root` names, the one it resolves
    to, and `spelled_root`, the spelling the CALLER used. The renderer resolves its root for containment checks and
    that discards the caller's spelling, so a caller reaching the Studio through a symlink passes it here separately
    (Metis review 312). The page is also HTML and every row is escaped before it is assembled, so each spelling is
    matched in its escaped form too: a root with an ampersand stands in the page as `&amp;`, never as the raw root."""
    spellings = {str(studio_root), str(Path(studio_root).resolve())}
    if spelled_root:
        spellings.add(str(spelled_root))
    spellings |= {html.escape(spelling) for spelling in spellings}
    for root in sorted(spellings, key=len, reverse=True):
        if root and root != "/":
            # whole path segments only: /x/studio must not eat the front of /x/studio-fork
            document = re.sub(re.escape(root) + r"(?![\w.-])", ".", document)
    return _HOME_PREFIX.sub("~", document)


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
            "Other harnesses run <code>python3 vault/tools/tropo-sync.py --as &lt;you&gt;</code>, "
            "which does the same fetch, fast-forward, bus read and refresh. "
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


# ===========================================================================
# Release pages (dev-spec f015075f4be2; Talos T110 builder A).
#
# One committed page per release plan, keyed by the plan's uid, for one declared
# publication audience. This section owns the joins (two populations, decisions,
# evidence and its limits), the page MODEL (plain data: no markup, no styling),
# a deliberately plain VIEW of that model, and the boards/releases publisher with
# its retention rule. The adapter (lib/release_board_refresh.py) decides WHEN and
# for WHOM; nothing here reads a wall clock, an acting agent or an absolute path
# into the page.
#
# Every existing function above is unchanged: the work view (boards/local), its
# `publish` and its retention rule, and `history_facts`' default `now`.
# ===========================================================================

RELEASE_PAGE_SCHEMA = 1
RELEASES_RELATIVE = Path("boards") / "releases"
RELEASE_PUBLISH_LOCK = ".publish.lock"
#: boards/releases/<plan>.html -> boards/_shared/board.css (the shared stylesheet).
RELEASE_STYLESHEET_HREF = "../_shared/board.css"
RELEASE_REPAIR = "python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {uid}"

#: The honest states, verbatim from the contract (AC1, AC3, AC6).
NO_WORK_PLACED = "no work placed"
PLAN_NOT_LOCKED = "plan not locked: no frozen membership"
EMPTY_FAN_IN = "fan-in is empty: the locked plan names no member"
EVIDENCE_NOT_ESTABLISHED = "evidence not established"
WITHHELD_SENTENCE = "withheld: not visible to this audience"
UNCONFIGURED_SENTENCE = ("publication audience not declared; nothing about this plan's records "
                         "is shown here")

#: A plan that still claims its version: the terminal set `tropo-lock-dev-spec.py`
#: `resolve_plan_for_spec` uses to decide which plans are live for a version.
LIVE_PLAN_TERMINAL = frozenset({"done", "closed", "cancelled", "archived", "superseded"})
#: Statuses reached only through the plan lock (release-plan enum: design, specify,
#: locked, active, build, done, cancelled). Before the lock nothing is frozen.
LOCKED_PLAN_STATUSES = frozenset({"locked", "active", "build", "done"})

#: A contributor the audience may see. Anything else is a withheld reason code.
ADMITTED = "admitted"


def release_paths(root, plan_uid) -> tuple:
    """(page, sidecar) for one plan: boards/releases/<plan-uid>.html and .json."""
    folder = Path(root) / RELEASES_RELATIVE
    return folder / f"{plan_uid}.html", folder / f"{plan_uid}.json"


def release_repair(plan_uid) -> str:
    return RELEASE_REPAIR.format(uid=plan_uid)


def _file_digest(path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return "unreadable"


def release_plan_records(root) -> list:
    """Every release-plan record in the governed homes, read from SOURCE, sorted by uid.

    `{"uid", "path", "front", "read"}`; `read` is `ok` or `unreadable` (a file that
    says it is a release plan and whose front matter does not parse is reported,
    never dropped: a plan nobody can read is not a plan that does not exist).
    """
    from lib.governed_path import frontmatter_text
    found = []
    for home in R._governed_homes(Path(root)):
        for path in sorted(home.glob("*.md")):
            try:
                head = frontmatter_text(path)
            except Exception:  # noqa: BLE001 - an over-long block is unreadable, named
                head = ""
            if head is None or "release-plan" not in head:
                continue
            try:
                front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            except (R.UnreadableRoadmap, OSError):
                found.append({"uid": path.stem.rsplit("-", 1)[-1], "path": path, "front": {},
                              "read": "unreadable"})
                continue
            if str(front.get("type") or "").strip() != "release-plan":
                continue
            uid = str(front.get("uid") or "").strip().strip("'\"")
            if uid:
                found.append({"uid": uid, "path": path, "front": front, "read": "ok"})
    return sorted(found, key=lambda plan: (plan["uid"], str(plan["path"])))


def plan_is_live(front) -> bool:
    return (str(front.get("status") or "").strip().lower() not in LIVE_PLAN_TERMINAL
            and str(front.get("state") or "").strip().lower() != "archived")


def plan_version(front) -> str:
    """The plan's `release_version` under the roadmap's one key (`normalize_release`)."""
    return R.normalize_release(front.get("release_version"))[0]


def planned_population(plan_uid, plan_front, roadmap, plans) -> dict:
    """PLANNED work (AC3): the roadmap placements on the plan's version, never guessed.

    Both sides go through `lib/roadmap.normalize_release`. When two or more live plans
    declare the version (this plan counted whether or not it is live), the version's
    placements carry only a version and belong to no plan: they are returned in the
    labelled `shared` block and never as this plan's items. `roadmap` is the selection
    `R.select_active_roadmap` returned (or None when it was not read).
    """
    version = plan_version(plan_front)
    out = {"version": version or None, "state": None, "items": [], "shared": None,
           "roadmap": None, "warnings": []}
    if not version:
        out["state"] = "no-version"
        return out
    if roadmap is None or roadmap.roadmap is None:
        out["state"] = "roadmap-unreadable" if (roadmap is not None and roadmap.unreadable) else "no-roadmap"
        return out
    out["roadmap"] = roadmap.roadmap.uid
    rows = roadmap.roadmap.rows_for(version)          # SOURCE order, never re-sorted
    items = [{"uid": row.record, "tier": row.tier, "size": row.size,
              "builder": (str(row.builder) if row.builder else None)} for row in rows]
    declaring = sorted({plan["uid"] for plan in plans
                        if plan.get("read") == "ok" and plan_is_live(plan["front"])
                        and plan_version(plan["front"]) == version} | {plan_uid})
    ambiguous = len(declaring) > 1
    if ambiguous:
        out["state"] = "shared"
        out["shared"] = {"version": version, "declared_by": len(declaring), "items": items}
        return out
    out["state"] = "placed" if items else "none"
    out["items"] = items
    return out


def _bound_manifest(root, plan_front, members) -> dict:
    """The plan's bound fan-in manifest, checked against the plan (never trusted)."""
    from lib import fan_in
    ref = str(plan_front.get("fan_in_manifest_ref") or "").strip()
    digest = str(plan_front.get("fan_in_digest") or "").strip()
    if not ref:
        return {"state": "missing", "ref": None, "rows": None}
    root = Path(root)
    path = (root / ref)
    try:
        if not path.resolve().is_relative_to(root.resolve()):
            return {"state": "outside-studio", "ref": ref, "rows": None}
        manifest = json.loads(path.read_text(encoding="utf-8"))
        rows = [fan_in.FanInRow(**{field: str(row[field]) for field in fan_in.REQUIRED_ROW_FIELDS})
                for row in manifest.get("rows") or []]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"state": "unreadable", "ref": ref, "rows": None}
    computed = fan_in.manifest_digest(rows)
    order = [row.dev_spec_uid for row in rows]
    if computed != digest or manifest.get("fan_in_digest") != digest:
        state = "digest-mismatch"
    elif order != list(members):
        state = "member-mismatch"
    else:
        state = "bound"
    return {"state": state, "ref": ref, "rows": len(rows)}


def frozen_population(root, plan_front) -> dict:
    """FROZEN membership (AC3): the plan's ordered `dev_spec_uids` and its bound fan-in.

    Only after the lock. Before it, the plan's listed specs are `declared` (shown as not
    frozen) and the state is PLAN_NOT_LOCKED. A `refs` entry is context and never enters
    either list. An empty locked fan-in reads as empty, never as a success.
    """
    try:
        members = fan_in_members(plan_front)
    except GateInputError as error:
        return {"state": "unreadable", "reason": str(error), "members": [], "declared": [],
                "manifest": {"state": "none", "ref": None, "rows": None}}
    status = str(plan_front.get("status") or "").strip().lower()
    locked = status in LOCKED_PLAN_STATUSES or bool(str(plan_front.get("fan_in_digest") or "").strip())
    if not locked:
        return {"state": "unlocked", "members": [], "declared": members,
                "manifest": {"state": "none", "ref": None, "rows": None}}
    return {"state": "frozen" if members else "empty", "members": members, "declared": [],
            "manifest": _bound_manifest(root, plan_front, members)}


def _run_folder(root, front, records) -> tuple:
    """(run folder, why-not) for a dev-spec: spec -> activation -> pipeline_run_uid -> folder."""
    activation = str(front.get("dev_spec_activation_uid") or "").strip().strip("'\"")
    if not activation:
        return None, "no activation is recorded on the spec"
    act = records.front(activation)
    if act.get("_read") != "ok":
        return None, f"its activation record is {act.get('_read')}"
    run_uid = str(act.get("pipeline_run_uid") or "").strip().strip("'\"")
    if not run_uid:
        return None, "its activation names no pipeline run"
    runs = Path(root) / "vault" / "pipeline-runs"
    folders = sorted(path for path in runs.glob(f"*{run_uid}*") if path.is_dir()) if runs.is_dir() else []
    if len(folders) != 1:
        return None, (f"its run {run_uid} has no journal folder" if not folders
                      else f"its run {run_uid} matches {len(folders)} journal folders")
    return folders[0], None


def evidence_facts(root, uid, front, records) -> dict:
    """Accepted evidence and its limits for one item (AC3, AC9).

    The recognized native receipt is the `verification_receipt` event in a dev-spec's
    own run journal (lib/verification_receipt; tropo-verify and the runtime write it).
    Only `pass` reads as a pass (`verification_receipt.is_pass`). A source status of
    done, closed or shipped is shown as the source says it and is NEVER acceptance:
    with no receipt the state is EVIDENCE_NOT_ESTABLISHED.
    """
    from lib import verification_receipt as VR
    out = {"state": "not-established", "status": str(front.get("status") or ""),
           "receipts": [], "limits": [], "unreadable_lines": 0, "journal": None}
    folder = None
    if str(front.get("type") or "") != "dev-spec":
        out["limits"].append(f"no native receipt is recognized for a {front.get('type') or 'record'}")
    else:
        folder, why = _run_folder(root, front, records)
        if folder is None:
            out["limits"].append(why)
    if folder is not None:
        try:
            out["journal"] = os.path.relpath(str(folder.resolve()), str(Path(root).resolve()))
        except ValueError:
            out["journal"] = None
    receipts = []
    for segment, number, line in (VR.journal_lines(folder) if folder is not None else ()):
        try:
            event = json.loads(line)
        except ValueError:
            out["unreadable_lines"] += 1
            continue
        if not isinstance(event, dict) or event.get("event") != "verification_receipt":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        receipts.append({
            "id": str(event.get("span_id") or hashlib.sha256(line.encode()).hexdigest()[:16]),
            "verdict": str(data.get("verdict") or ""),
            "criteria": [{"criterion": str((entry or {}).get("criterion") or ""),
                          "verdict": str((entry or {}).get("verdict") or "")}
                         for entry in data.get("per_criterion") or [] if isinstance(entry, dict)],
            "verifier": str(data.get("verifier") or event.get("actor_label_resolved") or event.get("actor") or ""),
            "author": (str(data["author"]) if data.get("author") else None),
            "verifier_is_author": data.get("verifier_is_author_line"),
            "tested_commit": (str(data["tested_commit_sha"]) if data.get("tested_commit_sha") else None),
            "tree_state": (str(data["tested_tree_state"]) if data.get("tested_tree_state") else None),
            "time": str(event.get("ts") or ""),
            "at": f"{segment}:{number}",
            "_data": data,
        })
    latest = receipts[-1]["_data"] if receipts else None
    # The ONE acceptance decision: a native receipt that says pass. Never the status.
    accepted = VR.is_pass(latest)
    for receipt in receipts:
        receipt.pop("_data", None)
    out["receipts"] = receipts
    out["state"] = "accepted" if accepted else ("receipt-not-pass" if receipts else "not-established")
    if out["unreadable_lines"]:
        out["limits"].append(f"{out['unreadable_lines']} journal line(s) could not be read")
    if not receipts:
        if folder is not None:
            out["limits"].append("no verification receipt in the spec's run journal")
        return out
    last = receipts[-1]
    if not accepted:
        out["limits"].append(f"the latest receipt's verdict is {last['verdict'] or 'missing'}, not pass")
    unpassed = [c["criterion"] for c in last["criteria"] if c["verdict"] != VR.PASS]
    if unpassed:
        out["limits"].append("criteria not passed in the latest receipt: " + ", ".join(unpassed))
    if not last["tested_commit"]:
        out["limits"].append(f"the tested tree is not bound to a commit ({last['tree_state'] or 'state unknown'})")
    if last["verifier_is_author"] is True:
        out["limits"].append("the verifier is on the author line")
    return out


def _is_human_principal(records, uid) -> bool:
    front = records.front(str(uid))
    return (front.get("_read") == "ok" and str(front.get("type") or "") == "principal"
            and str(front.get("principal_class") or "") == "human")


def decision_facts(root, scope, records) -> list:
    """Unresolved principal decisions that name the plan or an item BY `refs` (AC9).

    A non-terminal `decision` record, or a non-terminal task whose `requested_of` is a
    human principal (the requested recipient, never an owner: a request addressed to
    someone is not their acceptance of it). Sorted by uid. A text prefilter keeps the
    walk to the files that mention a scope uid at all.
    """
    scope = {str(uid) for uid in scope if uid}
    files = Path(root) / "vault" / "files"
    found = []
    for path in sorted(files.glob("*.md")) if files.is_dir() and scope else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not any(uid in text for uid in scope):
            continue
        try:
            front = R._split_frontmatter(text)
        except R.UnreadableRoadmap:
            continue
        kind = str(front.get("type") or "")
        if kind not in ("decision", "task") or R.is_closed(front):
            continue
        refs = front.get("refs") or []
        refs = [refs] if isinstance(refs, str) else refs
        named = sorted({str(ref).strip().strip("'\"") for ref in refs if isinstance(ref, (str, int))} & scope)
        if not named:
            continue
        asked = str(front.get("requested_of") or "").strip().strip("'\"") or None
        if kind == "task" and not (asked and _is_human_principal(records, asked)):
            continue
        uid = str(front.get("uid") or "").strip().strip("'\"")
        if uid:
            found.append({"uid": uid, "type": kind, "names": named, "requested_of": asked})
    return sorted(found, key=lambda item: item["uid"])


def _href(root, uid, out_dir):
    path = R.resolve_record(uid, root)
    if path is None:
        return None
    try:
        return os.path.relpath(str(path.resolve()), str(Path(out_dir).resolve()))
    except (ValueError, OSError):
        return None


def _modified_time(front):
    """A record's `modified` as an aware UTC datetime, or None (a date is that day's 00:00Z)."""
    raw = front.get("modified")
    if hasattr(raw, "year") and hasattr(raw, "hour"):           # a datetime, by duck type
        return raw if raw.tzinfo else raw.replace(tzinfo=_dt.timezone.utc)
    if hasattr(raw, "year") and hasattr(raw, "day"):            # a date
        return _dt.datetime(raw.year, raw.month, raw.day, tzinfo=_dt.timezone.utc)
    text = str(raw or "").strip().strip("'\"")
    for pattern in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            return _dt.datetime.strptime(text, pattern).replace(tzinfo=_dt.timezone.utc)
        except ValueError:
            continue
    return None


def _receipt_time(text):
    raw = str(text or "")
    for pattern in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f%z",
                    "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = _dt.datetime.strptime(raw, pattern)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)
        except ValueError:
            continue
    return None


def _iso(moment) -> str | None:
    return moment.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


def _item(root, uid, front, out_dir) -> dict:
    """The displayed facts of one visible record, all read from its own front matter."""
    if front.get("_read") != "ok":
        return {"uid": uid, "read": front.get("_read") or "missing"}
    status = str(front.get("status") or "")
    closed = R.is_closed(front)
    terminal = None
    if closed:
        terminal = ("cancelled — not built" if status.lower() in ("cancelled", "canceled")
                    else status or "archived")
    def declared(key):
        value = front.get(key)
        return str(value).strip().strip("'\"") if value not in (None, "") else None
    depends = front.get("depends_on") or []
    depends = [depends] if isinstance(depends, str) else depends
    return {"uid": uid, "read": "ok", "title": str(front.get("title") or uid),
            "type": str(front.get("type") or ""), "status": status,
            "state": str(front.get("state") or ""), "open": not closed, "terminal": terminal,
            "owner": declared("owner"), "assigned_to": declared("assigned_to"),
            "requested_of": declared("requested_of"),
            "depends_on": [str(d).strip().strip("'\"") for d in depends if str(d).strip()],
            "href": _href(root, uid, out_dir)}


def _source_digest(root, uid) -> str:
    """The bytes a contributor's facts come from: its file, and for a list its row data."""
    path = R.resolve_record(uid, root)
    if path is None:
        return "missing"
    digest = _file_digest(path)
    try:
        front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except (R.UnreadableRoadmap, OSError):
        return digest
    if str(front.get("type") or "") == "list":
        data = Path(root) / str(front.get("data_path") or f"vault/lists/{uid}.jsonl")
        digest = hashlib.sha256((digest + ":" + _file_digest(data)).encode()).hexdigest()
    return digest


def release_page_model(root, plan_uid, *, audience, definition, plans=None, roadmap=None,
                       events=None, days=DEFAULT_DAYS):
    """The page for one plan as a plain structure, and what binds it. Returns (model, binding).

    `model` holds every fact the page shows and nothing else: no markup, no styling, no
    wall clock, no actor, no absolute path, and no uid, title or text of a withheld
    record (a withheld record is a counted placeholder). `render_page(model)` is a pure
    function of it.

    `binding` is the adapter's: `contributors` ({uid: source digest} for every record the
    page shows), `withheld` (uids it may not show), `receipts` (event ids), `events`
    (shown history event ids), `anchor` (the source-derived checkpoint), `roadmap`.

    `audience` answers `admit(uids) -> {uid: ADMITTED | reason}` and carries `label`.
    `definition` is the adapter's loaded release-page definition. `plans`, `roadmap` and
    `events` may be passed in when the caller already read them for several plans.
    """
    root = Path(root)
    out_dir = root / RELEASES_RELATIVE
    plans = release_plan_records(root) if plans is None else plans
    roadmap = R.select_active_roadmap(root) if roadmap is None else roadmap
    records = list_rows._Records(root)
    verdicts: dict = {}

    def admit(uids):
        wanted = [str(uid) for uid in uids if uid and str(uid) not in verdicts]
        if wanted:
            verdicts.update(audience.admit(wanted))
        return {str(uid): verdicts.get(str(uid), "withheld:unasked") for uid in uids if uid}

    def visible(uids):
        return {uid for uid, verdict in admit(uids).items() if verdict == ADMITTED}

    binding = {"contributors": {}, "withheld": set(), "receipts": [], "events": [],
               "anchor": None, "roadmap": None}
    model = {"schema": RELEASE_PAGE_SCHEMA, "kind": "release",
             "definition": {"title": str(definition.get("title") or "Release page"),
                            "sections": [str(s.get("title") or "") for s in definition.get("sections") or []
                                         if isinstance(s, dict)],
                            "source": definition.get("source")},
             "audience": audience.label, "repair": release_repair(plan_uid)}

    plan_front = records.front(plan_uid)
    plan_admitted = admit([plan_uid]).get(plan_uid) == ADMITTED
    if plan_front.get("_read") != "ok" or str(plan_front.get("type") or "") != "release-plan":
        model["plan"] = {"uid": plan_uid, "state": "unavailable",
                         "reason": "no readable release plan carries this uid"}
        binding["withheld"] = set()
        model["withheld"] = {"count": 0}
        return model, _bound(binding, root)
    if not plan_admitted:
        binding["withheld"].add(plan_uid)
        model["plan"] = {"uid": plan_uid, "state": "withheld"}
        model["withheld"] = {"count": 1}
        return model, _bound(binding, root)

    plan = _item(root, plan_uid, plan_front, out_dir)
    plan.update({"state": "shown", "description": str(plan_front.get("description") or ""),
                 "release_version": str(plan_front.get("release_version") or "") or None,
                 "version": plan_version(plan_front) or None, "live": plan_is_live(plan_front)})
    model["plan"] = plan
    binding["contributors"][plan_uid] = None

    planned = planned_population(plan_uid, plan_front, roadmap, plans)
    frozen = frozen_population(root, plan_front)
    if planned.get("roadmap"):
        # The roadmap binds this page by the rows on this version only: a placement on
        # another release is a change to a record this page does not show.
        binding["roadmap"] = planned["roadmap"]
        binding["roadmap_slice"] = json.dumps(
            {"version": planned["version"], "state": planned["state"], "items": planned["items"],
             "shared": planned["shared"]}, sort_keys=True)
        if admit([planned["roadmap"]]).get(planned["roadmap"]) == ADMITTED:
            binding["contributors"][planned["roadmap"]] = None
        else:
            # The placements are the roadmap's rows: no visible roadmap, no planned facts,
            # and no placed record reaches the page through another section either.
            binding["withheld"].add(planned["roadmap"])
            binding.pop("roadmap_slice", None)
            planned = {**planned, "state": "withheld", "items": [], "shared": None}

    # Every record the page could show, then ONE admission per uid.
    placed = [entry["uid"] for entry in planned["items"]]
    shared = [entry["uid"] for entry in ((planned.get("shared") or {}).get("items") or [])]
    members = list(frozen["members"]) + list(frozen["declared"])
    item_uids = list(dict.fromkeys(members + placed + shared))
    fronts = member_facts(root, item_uids)
    admitted_items = visible(item_uids)

    def shown(uid):
        if (fronts.get(uid) or {}).get("_read") == "missing":
            # A uid the (visible) plan or roadmap itself names and no record carries:
            # nothing to withhold, and an unresolved member stays visible (AC3).
            return {"uid": uid, "read": "missing"}
        if uid in admitted_items:
            binding["contributors"][uid] = None
            return _item(root, uid, fronts.get(uid) or {}, out_dir)
        binding["withheld"].add(uid)
        return {"withheld": True}

    items = {uid: shown(uid) for uid in item_uids}

    # Evidence, next actions and dependencies for every visible item. The working lists
    # are scanned once for the page, not once per item (list_rows.working_wrappers).
    wrappers = list_rows.working_wrappers(root)
    for uid in item_uids:
        item = items[uid]
        if item.get("withheld") or item.get("read") != "ok":
            continue
        evidence = evidence_facts(root, uid, fronts[uid], records)
        item["evidence"] = evidence
        binding["receipts"].extend(receipt["id"] for receipt in evidence["receipts"])
        pointing = list_rows.rows_pointing_at(root, uid, cap=None, visible=visible,
                                              wrappers=wrappers)
        rows = []
        for row in pointing.get("rows") or []:
            deps = list_rows.dependency_uids(row.get("item_depends_on"))[0]
            rows.append({"list": str(row.get("list") or ""), "owner": str(row.get("owner") or ""),
                         "item_id": str(row.get("item_id") or ""), "text": str(row.get("item_text") or ""),
                         "status": str(row.get("item_status") or ""), "depends_on": deps,
                         "basis": str(row.get("basis_state") or "")})
            binding["contributors"][str(row.get("list") or "")] = None
        item["next_actions"] = {"outcome": pointing.get("outcome"), "rows": rows,
                                "withheld": int(pointing.get("withheld") or 0) + int(pointing.get("unindexed") or 0),
                                "unreadable": len(pointing.get("unreadable_lists") or [])}
        dependency_uids = list(dict.fromkeys(item["depends_on"] + [d for row in rows for d in row["depends_on"]]))
        dep_fronts = member_facts(root, dependency_uids)
        dep_visible = visible(dependency_uids)
        dependencies = []
        for dep in dependency_uids:
            if dep in dep_visible:
                binding["contributors"][dep] = None
                facts = _item(root, dep, dep_fronts.get(dep) or {}, out_dir)
                dependencies.append({key: facts.get(key) for key in
                                     ("uid", "read", "title", "status", "open", "terminal", "href")})
            else:
                binding["withheld"].add(dep)
                dependencies.append({"withheld": True})
        item["dependencies"] = dependencies

    # The two populations, kept apart (AC3), built from the finished item facts.
    def ordered(uids):
        return [{"position": index + 1, **({"uid": uid} if not items[uid].get("withheld") else {}),
                 **items[uid]} for index, uid in enumerate(uids)]

    def rows_of(rows):
        return [{**row, **items[row["uid"]]} if not items[row["uid"]].get("withheld")
                else {"withheld": True} for row in rows]

    model["planned"] = {"state": planned["state"], "version": planned["version"],
                        "items": rows_of(planned["items"])}
    model["shared"] = (None if not planned.get("shared") else
                       {"version": planned["shared"]["version"],
                        "declared_by": planned["shared"]["declared_by"],
                        "items": rows_of(planned["shared"]["items"])})
    model["frozen"] = {"state": frozen["state"], "reason": frozen.get("reason"),
                       "members": ordered(frozen["members"]), "declared": ordered(frozen["declared"]),
                       "manifest": frozen["manifest"]}

    # Unresolved principal decisions, by refs to the plan or an item.
    scope = [plan_uid] + [uid for uid in item_uids if not items[uid].get("withheld")]
    decisions = []
    candidates = decision_facts(root, scope, records)
    decision_visible = visible([entry["uid"] for entry in candidates])
    for entry in candidates:
        if entry["uid"] not in decision_visible:
            binding["withheld"].add(entry["uid"])
            decisions.append({"withheld": True})
            continue
        binding["contributors"][entry["uid"]] = None
        facts = _item(root, entry["uid"], records.front(entry["uid"]), out_dir)
        decisions.append({**facts, "names": entry["names"], "requested_of": entry["requested_of"]})
    model["decisions"] = decisions

    # The checkpoint: the latest `modified` or event time among the shown contributors.
    shown_uids = sorted(uid for uid in binding["contributors"] if uid)
    stamps = []
    for uid in shown_uids:
        if uid == binding.get("roadmap"):
            continue        # the roadmap's own edits concern every version; its rows bind it
        moment = _modified_time(records.front(uid))
        if moment:
            stamps.append(moment)
    for uid in item_uids:
        for receipt in (items[uid].get("evidence") or {}).get("receipts") or []:
            moment = _receipt_time(receipt["time"])
            if moment:
                stamps.append(moment)
    loaded = events if events is not None else load_events(root)
    if loaded.get("status") == "ok":
        for event in work_activity.about_any(loaded["events"], [plan_uid] + item_uids):
            # The same reference set and subset rule as history_facts/render_recent_work:
            # an event counts only when every uid it references is visible.
            refs = set(work_activity.event_types.references(event))
            if event.get('type') == work_activity.ROW_CHANGED and (event.get('data') or {}).get('list'):
                refs.add(str(event['data']['list']))
            if refs <= set(visible(refs)):
                moment = _event_time(event)
                if moment:
                    stamps.append(moment)
    anchor = max(stamps) if stamps else None
    binding["anchor"] = _iso(anchor)
    model["checkpoint"] = binding["anchor"]

    # History in the window that ENDS at the checkpoint (never the wall clock).
    history = {"status": "no-checkpoint", "entries": [], "days": days, "withheld": 0}
    if anchor is not None:
        facts = history_facts(root, [plan_uid] + item_uids, days, now=anchor, loaded=loaded)
        history = {"status": facts["status"], "days": facts.get("days", days), "entries": [],
                   "withheld": 0, "coverage_from": facts.get("coverage_from"),
                   "cutoff_before_coverage": bool(facts.get("cutoff_before_coverage"))}
        for entry in facts.get("entries") or []:
            refs = set(entry["refs"])
            if not refs <= visible(refs):
                history["withheld"] += 1
                continue
            binding["events"].append(entry["uid"])
            history["entries"].append({"event": entry["uid"], "time": entry["time"], "type": entry["type"],
                                       "author": entry["author"], "meaning": entry["meaning"],
                                       "judgment": bool(entry["judgment"]), "refs": sorted(refs)})
    model["history"] = history

    withheld_items = sum(1 for uid in item_uids if items[uid].get("withheld"))
    model["withheld"] = {"count": len(binding["withheld"]), "items": withheld_items,
                         "decisions": sum(1 for d in decisions if d.get("withheld")),
                         "events": history.get("withheld", 0)}
    model["items"] = {uid: items[uid] for uid in item_uids if not items[uid].get("withheld")}
    model["unfinished"] = [uid for uid in item_uids
                           if not items[uid].get("withheld") and items[uid].get("read") == "ok"
                           and items[uid].get("open")]
    return model, _bound(binding, root)


def _bound(binding, root) -> dict:
    """Finish the binding: digests for every shown contributor; the roadmap's own slice."""
    contributors = {}
    for uid in sorted(uid for uid in binding["contributors"] if uid):
        if uid == binding.get("roadmap") and binding.get("roadmap_slice") is not None:
            contributors[uid] = hashlib.sha256(binding["roadmap_slice"].encode()).hexdigest()
        else:
            contributors[uid] = _source_digest(root, uid)
    binding["contributors"] = contributors
    binding.pop("roadmap_slice", None)
    binding["withheld"] = sorted(binding["withheld"])
    binding["receipts"] = sorted(set(binding["receipts"]))
    binding["events"] = sorted(set(binding["events"]))
    return binding


def unconfigured_model(plan_uid, *, definition, declare) -> dict:
    """The honest page when an installed authority has no valid publication audience (AC1).

    It names the plan by uid only: its title is a fact about the plan's records."""
    return {"schema": RELEASE_PAGE_SCHEMA, "kind": "unconfigured", "plan": {"uid": plan_uid},
            "sentence": UNCONFIGURED_SENTENCE, "declare": declare,
            "definition": {"title": str(definition.get("title") or "Release page"),
                           "source": definition.get("source")},
            "audience": "unconfigured", "repair": release_repair(plan_uid)}


# ---- the release page's view: a pure function of the model -------------------
#
# Talos T110 builder C (dev-spec f015075f4be2, AC9) replaced builder A's deliberately plain
# view with the v1.101 priorities board's presentation: cards, filters, expandable
# evidence, a dated checkpoint, the unfinished work first, print and narrow layouts.
#
# The contract it keeps (A's and B's tests assert it): `render_page(model)` reads ONLY the
# model; one `<body…>` tag; the shared stylesheet linked by relative path; relative links
# only; no wall clock and no actor in the bytes; every honest state shown as a state. It
# invents nothing: a party is shown only when a record declares it, a date only when the
# model carries it, and a withheld record is a counted placeholder whatever else its
# entry holds. No percentage and no `%` character appears anywhere in the page.
#
# Styling does not move other boards: every rule is inline and scoped under the one root
# class `rb` carried by the `<body>`, so `boards/_shared/board.css` is not edited and the
# page reads the same with or without it. The script is progressive enhancement only:
# without JavaScript every section reads and every `<details>` opens.

#: A release page lives at boards/releases/<plan-uid>.html, so the Studio root is two levels
#: up. A root-relative path the model carries (a run journal, a fan-in manifest) is linked
#: as `../../<path>`; RELEASE_STYLESHEET_HREF assumes the same layout.
RELEASE_ROOT_PREFIX = "../../"

_RB_SECTIONS = (("s-unfinished", "Unfinished"), ("s-planned", "Planned"), ("s-frozen", "Frozen"),
                ("s-next", "Next actions"), ("s-decisions", "Decisions"), ("s-evidence", "Evidence"),
                ("s-history", "History"), ("s-sources", "Sources"))

_RB_STYLE = """
.rb{--bg:#f5f4ee;--paper:#fffefa;--ink:#20312d;--sec:#52615a;--mut:#68746c;--line:#dcded3;--green:#174d3d;--soft:#e4eee5;--lime:#dcebac;--amber:#8b5a18;--abg:#f7ecd7;--red:#8a2c1f;--rbg:#f8e4df;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color-scheme:light;margin:0;padding:0;background:var(--bg);color:var(--ink);font:15px/1.6 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.rb[data-theme='dark']{--bg:#151e19;--paper:#1d2922;--ink:#eaf0e5;--sec:#bdcabe;--mut:#9ead9f;--line:#35463a;--green:#a5d5b0;--soft:#2b4031;--abg:#3a3324;--amber:#e5bc79;--red:#f1a99b;--rbg:#40241f;color-scheme:dark}
.rb *{box-sizing:border-box}
.rb h1,.rb h2,.rb h3,.rb p,.rb ul,.rb ol,.rb li,.rb details,.rb summary{margin:0;padding:0}
.rb h1,.rb h2,.rb h3{font-family:inherit;text-transform:none;border:0;color:var(--ink);font-weight:700;letter-spacing:-.035em;line-height:1.12}
.rb h1{font-size:clamp(32px,5vw,58px);letter-spacing:-.05em;line-height:1.04;margin-top:14px}
.rb h2{font-size:clamp(25px,3vw,36px)}
.rb h3{font-size:20px;font-weight:650}
.rb a{color:var(--green);text-decoration:underline;text-underline-offset:3px}
.rb a:hover{text-decoration-thickness:2px}
.rb code{font-family:var(--mono);font-size:.86em;overflow-wrap:anywhere}
.rb h1 code{font-size:.34em;font-weight:500;letter-spacing:0;color:var(--mut);white-space:nowrap}
.rb ul,.rb ol{padding-left:19px}
.rb li+li{margin-top:6px}
.rb p+p{margin-top:10px}
.rb [hidden]{display:none!important}
.rb :focus-visible{outline:3px solid #b58439;outline-offset:3px}
.rb button{font:inherit;color:inherit;cursor:pointer}
.rb summary{cursor:pointer}
.rb .rb-skip{position:fixed;top:-60px;left:14px;padding:10px;background:var(--paper);z-index:20}
.rb .rb-skip:focus{top:10px}
.rb .rb-bar{position:sticky;top:0;z-index:10;display:block;background:var(--bg);border:0;border-bottom:1px solid var(--line)}
.rb .rb-barin{max-width:1180px;margin:auto;padding:10px 28px;display:flex;align-items:center;gap:6px 22px;flex-wrap:wrap}
.rb .rb-brand{font-weight:800;font-size:22px;letter-spacing:-.06em}
.rb .rb-brand small{font:500 10px var(--mono);letter-spacing:.06em;color:var(--mut);margin-left:12px}
.rb .rb-nav{display:flex;flex-wrap:wrap;gap:2px 16px;margin-left:auto}
.rb .rb-nav a{font-size:12px;font-weight:600;text-decoration:none;color:var(--sec)}
.rb .rb-tools{display:flex;gap:6px}
.rb .rb-btn{border:1px solid var(--line);border-radius:8px;padding:6px 10px;font-size:12px;background:none;white-space:nowrap}
.rb .rb-btn:hover{background:var(--soft)}
.rb .rb-wrap{display:block;max-width:1180px;margin:auto;padding:38px 28px 30px}
.rb .rb-tail{padding-top:0;padding-bottom:44px}
.rb .rb-hero{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(280px,.9fr);gap:40px;align-items:start;padding:8px 0 30px}
.rb .rb-kicker{display:flex;align-items:center;gap:12px;color:var(--green)}
.rb .rb-ver{font:500 12px var(--mono);border:1px solid var(--green);border-radius:6px;padding:4px 9px}
.rb .rb-eyebrow{font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.11em;color:var(--green)}
.rb .rb-lede{margin-top:20px;max-width:660px;font-size:18px;line-height:1.55;color:var(--sec)}
.rb .checkpoint{margin-top:22px;font:12px var(--mono);color:var(--mut)}
.rb .checkpoint b{color:var(--ink)}
.rb .rb-now{background:var(--green);color:#f8faf1;padding:26px;border-radius:17px}
.rb[data-theme='dark'] .rb-now{background:#224834}
.rb .rb-now .rb-eyebrow{color:var(--lime)}
.rb .rb-now a{color:var(--lime)}
.rb .rb-big{margin-top:10px;font-size:26px;line-height:1.2;font-weight:700;letter-spacing:-.03em}
.rb .rb-now p{font-size:14px;color:#e1eade;margin-top:12px}
.rb .rb-now .rb-big{color:#f8faf1;font-size:26px;margin-top:10px}
.rb .rb-gaps{margin-top:16px;padding-top:14px;border-top:1px solid #ffffff2b;font-size:13px;color:var(--lime)}
.rb .rb-gaps b{display:block;margin-bottom:6px}
.rb .rb-facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:22px 0;gap:18px 0}
.rb .rb-fact{padding:0 22px;border-left:1px solid var(--line)}
.rb .rb-fact:first-child{padding-left:0;border-left:0}
.rb .rb-fact strong{display:block;font-size:26px;font-weight:650;letter-spacing:-.035em;line-height:1.2}
.rb .rb-fact span{display:block;color:var(--sec);font-size:12px;margin-top:4px}
.rb .rb-fact small{display:block;color:var(--mut);font-size:11px;margin-top:3px}
.rb .rb-sec{display:block;margin-top:50px}
.rb .rb-head{display:flex;gap:28px;justify-content:space-between;align-items:end;margin-bottom:22px}
.rb .rb-head>p{max-width:400px;color:var(--sec);font-size:14px}
.rb .rb-head .rb-eyebrow{margin-bottom:8px}
.rb .rb-filters{display:grid;gap:10px;margin-bottom:18px}
.rb .rb-fgroup{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.rb .rb-flabel{font:600 11px var(--mono);text-transform:uppercase;letter-spacing:.08em;color:var(--mut);min-width:96px}
.rb .rb-fbtn{border:1px solid var(--line);background:var(--paper);padding:7px 13px;border-radius:999px;font-size:12px;font-weight:600}
.rb .rb-fbtn[aria-pressed='true']{background:var(--green);color:#fff;border-color:var(--green)}
.rb[data-theme='dark'] .rb-fbtn[aria-pressed='true']{color:#13251a}
.rb .rb-fbtn:hover:not([aria-pressed='true']){background:var(--soft)}
.rb .rb-fstatus{font:11px var(--mono);color:var(--mut)}
.rb .rb-cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.rb .rb-card{display:flex;flex-direction:column;gap:12px;border:1px solid var(--line);border-radius:17px;background:var(--paper);box-shadow:0 12px 35px #23372a08;padding:22px;scroll-margin-top:90px}
.rb .rb-pills{display:flex;flex-wrap:wrap;gap:6px}
.rb .rb-pill{display:inline-block;padding:3px 8px;border-radius:5px;font:600 10px/1.4 var(--mono);text-transform:uppercase;letter-spacing:.04em;background:var(--soft);color:var(--green)}
.rb .rb-pill.rb-warn{background:var(--abg);color:var(--amber)}
.rb .rb-pill.rb-flat{background:var(--bg);color:var(--sec);border:1px solid var(--line)}
.rb .rb-line{font-size:12px;color:var(--sec)}
.rb .rb-line b{color:var(--ink)}
.rb .rb-res{padding:11px 13px;border-radius:9px;background:var(--bg);font-size:13px}
.rb .rb-res b{display:block;font:600 10px var(--mono);text-transform:uppercase;letter-spacing:.07em;color:var(--green);margin-bottom:3px}
.rb .rb-res.rb-warn b{color:var(--amber)}
.rb .rb-own{display:flex;flex-wrap:wrap;gap:4px 16px;border-top:1px solid var(--line);padding-top:12px;margin-top:auto;font-size:11px;color:var(--sec)}
.rb .rb-own b{color:var(--ink)}
.rb .rb-detail{border-top:1px solid var(--line);padding-top:10px;font-size:12px;color:var(--sec)}
.rb .rb-detail>summary,.rb .rb-evidence>summary{list-style:none}
.rb .rb-detail>summary::-webkit-details-marker,.rb .rb-evidence>summary::-webkit-details-marker{display:none}
.rb .rb-detail>summary{display:flex;justify-content:space-between;gap:12px;font-weight:650;color:var(--green)}
.rb .rb-detail>summary::after{content:'+';font-family:var(--mono)}
.rb .rb-detail[open]>summary::after{content:'\\2212'}
.rb .rb-detail ul{margin-top:10px}
.rb .rb-list{list-style:none;padding:0;border:1px solid var(--line);border-radius:17px;background:var(--paper);overflow:hidden}
.rb .rb-list>li{margin:0}
.rb .rb-row{display:flex;gap:14px;align-items:baseline;padding:13px 18px;border-bottom:1px solid var(--line);scroll-margin-top:90px}
.rb .rb-row:last-child{border-bottom:0}
.rb .rb-row.rb-gone{background:var(--abg);color:var(--amber);font-size:13px}
.rb .rb-pos{font:600 12px var(--mono);color:var(--green);min-width:26px}
.rb .rb-rowbody{flex:1;min-width:0}
.rb .rb-sub{font-size:12px;color:var(--mut)}
.rb .rb-state{padding:14px 18px;border-left:3px solid var(--amber);background:var(--abg);color:var(--sec);font-size:14px;border-radius:0 9px 9px 0}
.rb .rb-state+.rb-list,.rb .rb-state+.rb-state,.rb .rb-list+.rb-state{margin-top:14px}
.rb .rb-evlist{display:grid;gap:10px}
.rb .rb-evidence{border:1px solid var(--line);border-radius:12px;background:var(--paper);padding:13px 16px;scroll-margin-top:90px}
.rb .rb-evidence>summary{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;font-weight:600}
.rb .rb-evbody{margin-top:12px;font-size:13px;color:var(--sec)}
.rb .rb-evbody ul,.rb .rb-evbody ol{margin-top:8px}
.rb .rb-evbody li{scroll-margin-top:90px}
.rb .rb-nx>ul{margin-top:6px;font-size:13px;color:var(--sec)}
.rb .rb-nx p{font-size:13px;color:var(--sec);margin-top:6px}
.rb .rb-timeline li{font-size:13px;color:var(--sec)}
.rb .rb-when{font-family:var(--mono);font-size:11px;color:var(--mut)}
.rb .rb-foot{display:block;margin-top:52px;border-top:1px solid var(--line);padding-top:22px;color:var(--mut);font-size:12px}
.rb .rb-foot h2{font-size:20px;margin-bottom:12px}
.rb .rb-foot p{max-width:860px}
.rb .rb-links{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:14px}
.rb .rb-closing{margin-top:22px;font:10px var(--mono);color:var(--mut)}
.rb>.warn[role='alert']{margin:0;padding:12px 28px;background:var(--rbg);color:var(--red);border-bottom:2px solid var(--red);font-weight:600}
.rb .rb-note{max-width:760px;margin-top:22px}
@media(max-width:1050px){.rb .rb-hero{gap:28px;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr)}.rb .rb-fact{padding:0 16px}}
@media(max-width:760px){.rb .rb-barin{padding:10px 19px}.rb .rb-nav{margin-left:0;flex:1 1 calc(100vw - 38px)}.rb .rb-wrap{padding:24px 19px 28px}.rb .rb-hero{grid-template-columns:minmax(0,1fr);gap:24px;padding-bottom:22px}.rb .rb-facts{grid-template-columns:repeat(2,minmax(0,1fr))}.rb .rb-fact:nth-child(3){border-left:0;padding-left:0}.rb .rb-sec{margin-top:36px}.rb .rb-head{display:block}.rb .rb-head>p{margin-top:12px;max-width:none}.rb .rb-cards{grid-template-columns:minmax(0,1fr)}.rb .rb-card{padding:20px}.rb .rb-row{flex-wrap:wrap;gap:6px 12px;padding:13px 16px}.rb .rb-flabel{min-width:0;flex:1 1 calc(100vw - 38px)}.rb>.warn[role='alert']{padding:12px 19px}}
@media print{.rb{background:#fff;color:#172a22;font-size:10pt}.rb .rb-bar,.rb .rb-filters,.rb .rb-tools,.rb .rb-skip{display:none!important}.rb .rb-wrap{max-width:none;padding:0}.rb .rb-hero{display:block}.rb .rb-now{background:#e4eee5;color:#172a22;margin-top:16px}.rb .rb-now p,.rb .rb-now .rb-big,.rb .rb-gaps,.rb .rb-now a,.rb .rb-now .rb-eyebrow{color:#244632}.rb .rb-facts{grid-template-columns:repeat(2,minmax(0,1fr))}.rb .rb-sec{margin-top:24px}.rb .rb-cards{display:block}.rb .rb-card,.rb .rb-row,.rb .rb-evidence,.rb .rb-state,.rb .rb-fact{break-inside:avoid;box-shadow:none;background:#fff}.rb .rb-card{margin-bottom:12px}.rb a{color:#174d3d}}
"""

_RB_SCRIPT = """
(()=>{
const $=(s,r)=>Array.from((r||document).querySelectorAll(s));
const pick={state:'all',party:'all'};
const bar=document.querySelector('[data-rb-filters]');
const items=$('[data-rb-item]');
const cards=$('.rb-card');
function apply(){
  const seen=new Set();
  items.forEach(el=>{
    const s=pick.state==='all'||el.dataset.state===pick.state;
    const p=pick.party==='all'||(el.dataset.party||'').split(' ').includes(pick.party);
    el.hidden=!(s&&p);
    if(!el.hidden&&el.dataset.uid)seen.add(el.dataset.uid);
  });
  $('[data-rb-group]').forEach(g=>{g.hidden=!g.querySelector('[data-rb-item]:not([hidden])')});
  const none=document.getElementById('rb-nomatch');
  if(none)none.hidden=cards.length===0||cards.some(c=>!c.hidden);
  const out=document.getElementById('rb-count');
  if(out)out.textContent='Showing '+seen.size+(seen.size===1?' item':' items');
}
$('[data-rb-js]').forEach(el=>{el.hidden=false});
if(bar){
  bar.hidden=false;
  bar.addEventListener('click',e=>{
    const b=e.target.closest('[data-rb-filter]');
    if(!b)return;
    pick[b.dataset.rbFilter]=b.dataset.value;
    $('[data-rb-filter="'+b.dataset.rbFilter+'"]',bar).forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
    apply();
  });
}
const act={
  expand(b){const open=b.dataset.open!=='1';$('details').forEach(d=>{d.open=open});b.dataset.open=open?'1':'0';b.textContent=open?'Collapse all':'Expand all'},
  theme(b){const dark=document.body.dataset.theme!=='dark';document.body.dataset.theme=dark?'dark':'light';b.textContent=dark?'Light view':'Dark view';b.setAttribute('aria-pressed',String(dark))},
  print(){window.print()}
};
$('[data-rb-act]').forEach(b=>b.addEventListener('click',()=>act[b.dataset.rbAct](b)));
function reveal(){
  const id=decodeURIComponent(location.hash.slice(1));
  const el=id&&document.getElementById(id);
  if(!el)return;
  for(let d=el.closest('details');d;d=d.parentElement&&d.parentElement.closest('details'))d.open=true;
  if(el.tagName==='DETAILS')el.open=true;
}
addEventListener('hashchange',reveal);reveal();
let was=[],mine=null;
addEventListener('beforeprint',()=>{mine={state:pick.state,party:pick.party};pick.state='all';pick.party='all';apply();was=$('details').map(d=>[d,d.open]);was.forEach(x=>{x[0].open=true})});
addEventListener('afterprint',()=>{if(mine){pick.state=mine.state;pick.party=mine.party;apply()}was.forEach(x=>{x[0].open=x[1]})});
})();
"""


def _v(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


_RB_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_RB_STAMP = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?Z)?$")
_RB_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _rb_when(raw) -> str:
    """'2026-09-30T14:03:22Z' reads '30 Sep 2026, 14:03 UTC'; a date, or midnight, reads '30 Sep 2026'.

    A fixed English month table (never the locale) and no clock: a pure function of the
    string. Anything that is not an ISO UTC stamp is shown as written."""
    text = str(raw or "").strip()
    found = _RB_STAMP.match(text)
    if not found or not 1 <= int(found.group(2)) <= 12:
        return _v(text)
    year, month, day, hour, minute = found.groups()
    stamp = f"{int(day)} {_RB_MONTHS[int(month) - 1]} {year}"
    if hour is not None and (hour, minute) != ("00", "00"):
        stamp += f", {hour}:{minute} UTC"
    return _v(stamp)


def _rb_time(raw) -> str:
    text = str(raw or "").strip()
    if not _RB_STAMP.match(text):
        return _v(text)
    return f"<time datetime='{_v(text)}'>{_rb_when(text)}</time>"


def _rb_slug(value) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")


def _rb_href(href):
    """A link target the page may emit, or None: relative only (AC8).

    A target with a scheme, a leading slash, backslash or tilde, or a control character is
    never linked, whatever the model carries: the page names no machine path."""
    text = str(href or "").strip()
    if (not text or text[0] in "/\\~" or "\\" in text or _RB_SCHEME.match(text)
            or any(ord(char) < 32 for char in text)):
        return None
    return text


def _rb_root_href(path):
    """`../../<path>` for a Studio-root-relative path the model carries, or None when unsafe."""
    text = str(path or "").strip()
    if (not text or text[0] in "/\\~" or "\\" in text or _RB_SCHEME.match(text)
            or any(ord(char) < 32 for char in text) or ".." in text.split("/")):
        return None
    return RELEASE_ROOT_PREFIX + text


def _rb_title(item) -> str:
    """The record's title as a link when the model gives a relative target, else as text."""
    label = _v(item.get("title") or item.get("uid"))
    href = _rb_href(item.get("href"))
    return f"<a href='{_v(href)}'>{label}</a>" if href else label


def _rb_pill(text, tone="") -> str:
    return f"<span class='rb-pill{(' ' + tone) if tone else ''}'>{_v(text)}</span>"


def _rb_state_of(item) -> tuple:
    """(filter slug, label) of one entry: its terminal word or status, or why it has none."""
    if item.get("withheld"):
        return "withheld", "withheld"
    if item.get("read") == "missing":
        return "unresolved", "unresolved"
    if item.get("read") not in (None, "ok"):
        return "unreadable", "unreadable"
    label = str(item.get("terminal") or item.get("status") or "no status")
    return _rb_slug(label) or "no-status", label


def _rb_party_values(item) -> list:
    """[(role label, declared value)] in a fixed order: only what a record declares."""
    if item.get("withheld") or item.get("read") not in (None, "ok"):
        return []
    return [(label, str(item[key]).strip()) for key, label in
            (("owner", "Owner"), ("assigned_to", "Assigned to"), ("requested_of", "Asked of"))
            if str(item.get(key) or "").strip()]


def _rb_attrs(item) -> str:
    """The filter attributes of one entry. A withheld entry carries no party and no uid."""
    state = _rb_state_of(item)[0]
    if item.get("withheld"):
        return f"data-rb-item data-state='{state}' data-party=''"
    parties = " ".join(dict.fromkeys(_rb_slug(value) for _, value in _rb_party_values(item) if _rb_slug(value)))
    if item.get("read") in (None, "ok") and not parties:
        parties = "none-declared"
    uid = f" data-uid='{_v(item.get('uid'))}'" if item.get("uid") else ""
    return f"data-rb-item{uid} data-state='{_v(state)}' data-party='{_v(parties)}'"


_RB_EVIDENCE_WORDS = {"accepted": ("evidence: verification receipt passed", ""),
                      "receipt-not-pass": ("evidence: verification receipt did not pass", "rb-warn")}


def _rb_evidence_word(evidence) -> tuple:
    return _RB_EVIDENCE_WORDS.get((evidence or {}).get("state"), (EVIDENCE_NOT_ESTABLISHED, "rb-warn"))


def _rb_line(item, *, parties=True) -> str:
    """`<code>uid</code> · type · status <b>status</b>` and what the record itself declares."""
    parts = [f"<code>{_v(item.get('uid'))}</code> · {_v(item.get('type'))} · status "
             f"<b>{_v(item.get('status') or 'none')}</b>"]
    if item.get("terminal"):
        parts.append(f" · {_v(item['terminal'])}")
    if parties:
        for label, value in _rb_party_values(item):
            parts.append(f" · {label.lower()} <code>{_v(value)}</code>")
    if item.get("tier"):
        parts.append(f" · tier {_v(item['tier'])}")
    if item.get("size"):
        parts.append(f" · size {_v(item['size'])}")
    if item.get("builder"):
        parts.append(f" · builder (roadmap row) {_v(item['builder'])}")
    return "".join(parts)


def _rb_scan(model) -> dict:
    """What the page needs to know about the model before it draws anything."""
    items = model.get("items") or {}
    frozen, planned = model.get("frozen") or {}, model.get("planned") or {}
    shared = model.get("shared") or {}
    members, declared = list(frozen.get("members") or []), list(frozen.get("declared") or [])
    placed = list(planned.get("items") or [])
    shared_items = list((shared or {}).get("items") or [])
    entries, pops, own, road = {}, {}, [], {}
    for population, label in ((members, "Frozen member {n}"), (declared, "Listed member {n}, not frozen"),
                              (placed, "Placed on {version}")):
        for index, entry in enumerate(population, 1):
            uid = entry.get("uid")
            if entry.get("withheld") or not uid:
                continue
            if population is placed:
                road[uid] = {key: entry[key] for key in ("tier", "size", "builder") if entry.get(key)}
            entries.setdefault(uid, entry)
            if uid not in own:
                own.append(uid)
            pops.setdefault(uid, []).append(label.format(n=entry.get("position") or index,
                                                         version=planned.get("version") or "the plan's version"))
    own_ok = [uid for uid in own if (items.get(uid) or entries[uid]).get("read") == "ok"]
    cards = [uid for uid in (model.get("unfinished") or []) if uid in own_ok]
    withheld_rows = sum(1 for e in members + declared + placed if e.get("withheld"))
    decisions = list(model.get("decisions") or [])
    # The filterable universe: each shown record once, each withheld row once.
    universe = [items.get(uid) or entries[uid] for uid in own] + [d for d in decisions if not d.get("withheld")]
    universe += [{"withheld": True}] * (withheld_rows + sum(1 for d in decisions if d.get("withheld")))
    states, parties = {}, {}
    for entry in universe:
        slug, label = _rb_state_of(entry)
        states.setdefault(slug, [label, 0])[1] += 1
        values = _rb_party_values(entry)
        named = {}
        for _, value in values:
            if _rb_slug(value):
                named[_rb_slug(value)] = min(named.get(_rb_slug(value), value), value)
        for slug_p, value in named.items():
            parties.setdefault(slug_p, [value, 0])
            parties[slug_p][0] = min(parties[slug_p][0], value)
            parties[slug_p][1] += 1
        if not entry.get("withheld") and entry.get("read") in (None, "ok") and not named:
            parties.setdefault("none-declared", ["no declared owner", 0])[1] += 1
    return {"items": items, "entries": entries, "own": own, "own_ok": own_ok, "cards": cards, "pops": pops,
            "road": road,
            "members": members, "declared": declared, "placed": placed, "shared": shared_items,
            "decisions": decisions, "states": states, "parties": parties, "universe": len(universe)}


def _rb_head(eyebrow, title, lead="") -> str:
    return (f"<div class='rb-head'><div><p class='rb-eyebrow'>{_v(eyebrow)}</p><h2>{_v(title)}</h2></div>"
            + (f"<p>{lead}</p>" if lead else "") + "</div>")


def _rb_state_note(text) -> str:
    return f"<p class='rb-state'>{_v(text)}</p>"


def _rb_withheld_row(extra="") -> str:
    return (f"<li class='rb-row rb-gone' data-rb-item data-state='withheld' data-party=''>{extra}"
            f"{_v(WITHHELD_SENTENCE)}</li>")


def _rb_unresolved_row(entry) -> str:
    word = "record does not resolve" if entry.get("read") == "missing" else "record unreadable"
    pos = f"<span class='rb-pos'>{_v(entry['position'])}</span>" if entry.get("position") else ""
    return (f"<li class='rb-row rb-gone' {_rb_attrs(entry)}>{pos}<div class='rb-rowbody'>"
            f"<code>{_v(entry.get('uid'))}</code>: {_v(word)} {_rb_pill(_rb_state_of(entry)[1], 'rb-warn')}"
            "</div></li>")


def _rb_row(entry, scan, *, link_card=True) -> str:
    """One compact line of a population: the pinned `uid · type · status` line, never a second card."""
    if entry.get("withheld"):
        pos = f"<span class='rb-pos'>{_v(entry['position'])}</span>" if entry.get("position") else ""
        return _rb_withheld_row(pos)
    if entry.get("read") != "ok":
        return _rb_unresolved_row(entry)
    uid = entry.get("uid")
    full = scan["items"].get(uid) or entry
    word, tone = _rb_evidence_word(full.get("evidence"))
    pos = f"<span class='rb-pos'>{_v(entry['position'])}</span>" if entry.get("position") else ""
    links = []
    if link_card and uid in scan["cards"]:
        links.append(f"<a href='#i-{_v(uid)}'>work card</a>")
    if full.get("evidence") and uid in scan["own_ok"]:
        links.append(f"<a href='#e-{_v(uid)}'>{_v(word)}</a>")
    return (f"<li class='rb-row' {_rb_attrs(full)}>{pos}<div class='rb-rowbody'>{_rb_title(full)} "
            f"{_rb_pill(_rb_state_of(full)[1], 'rb-flat')}<br><span class='rb-line'>{_rb_line(entry)}</span>"
            + (f"<br><span class='rb-sub'>{' · '.join(links)}</span>" if links else "") + "</div></li>")


def _rb_card(uid, scan) -> str:
    item = {**scan["items"][uid], **(scan["road"].get(uid) or {})}
    label = " · ".join(scan["pops"].get(uid) or [])
    pills = _rb_pill(_rb_state_of(item)[1], "rb-flat") + (_rb_pill(label) if label else "")
    if item.get("tier"):
        pills += _rb_pill(f"tier {item['tier']}", "rb-flat")
    parts = [f"<article class='rb-card' id='i-{_v(uid)}' {_rb_attrs(item)}>",
             f"<div class='rb-pills'>{pills}</div><h3>{_rb_title(item)}</h3>",
             f"<p class='rb-line'>{_rb_line(item, parties=False)}</p>"]
    evidence = item.get("evidence")
    if evidence:
        word, tone = _rb_evidence_word(evidence)
        parts.append(f"<p class='rb-res {tone}'><b>Evidence</b><a href='#e-{_v(uid)}'>{_v(word)}</a> "
                     f"(source status: {_v(evidence.get('status') or 'none')})</p>")
    actions = item.get("next_actions")
    if actions is not None:
        rows = actions.get("rows") or []
        if rows:
            first = rows[0]
            more = f" · {len(rows) - 1} more under Next actions and dependencies" if len(rows) > 1 else ""
            parts.append(f"<p class='rb-res'><b>Next action</b>{_v(first.get('text'))} "
                         f"<span class='rb-sub'>({_v(first.get('owner'))}, {_v(first.get('status'))}){more}</span></p>")
        else:
            parts.append("<p class='rb-res'><b>Next action</b>no unfinished working-list row points here</p>")
    owners = "".join(f"<span><b>{_v(label)}</b> <code>{_v(value)}</code></span>"
                     for label, value in _rb_party_values(item)) or "<span><b>Owner</b> not declared</span>"
    if item.get("builder"):
        owners += f"<span><b>Builder (roadmap row)</b> {_v(item['builder'])}</span>"
    parts.append(f"<p class='rb-own'>{owners}</p>")
    sources = []
    record = _rb_href(item.get("href"))
    if record:
        sources.append(f"<li><a href='{_v(record)}'>Open the record ↗</a></li>")
    journal = _rb_root_href((evidence or {}).get("journal"))
    if journal:
        sources.append(f"<li><a href='{_v(journal)}'>Open the run journal ↗</a></li>")
    if item.get("size") or item.get("tier") or item.get("builder"):
        sources.append("<li>Roadmap row: " + " · ".join(
            f"{name} {_v(item[key])}" for key, name in (("tier", "tier"), ("size", "size"),
                                                          ("builder", "builder")) if item.get(key)) + "</li>")
    if sources:
        parts.append("<details class='rb-detail'><summary>Sources</summary><ul>" + "".join(sources)
                     + "</ul></details>")
    parts.append("</article>")
    return "".join(parts)


_RB_PLANNED_NOTES = {
    "none": NO_WORK_PLACED,
    "shared": NO_WORK_PLACED + " for this plan alone (see the shared block)",
    "no-version": "the plan declares no release_version",
    "no-roadmap": "no roadmap: " + NO_WORK_PLACED,
    "roadmap-unreadable": "the roadmap could not be read: placements unknown",
    "withheld": "placements " + WITHHELD_SENTENCE,
}

_RB_MANIFEST = {
    "bound": "digest and member order match the plan",
    "missing": "the plan names no manifest: not verified",
    "digest-mismatch": "the manifest does not match the plan's recorded digest: not verified",
    "member-mismatch": "the manifest's members differ from the plan's list: not verified",
    "unreadable": "the manifest could not be read: not verified",
    "outside-studio": "the manifest path leaves the Studio: not read, not verified",
    "none": "no manifest to read: not verified",
}


def _rb_sec(anchor, label, head, body) -> str:
    return f"<section class='rb-sec' id='{anchor}' aria-label='{_v(label)}'>{head}{body}</section>"


def _rb_gaps(model, scan) -> list:
    """Every way this page does not know something, as sentences drawn from the model."""
    gaps, withheld = [], model.get("withheld") or {}
    if withheld.get("count"):
        gaps.append(f"{withheld['count']} record(s) {WITHHELD_SENTENCE}")
    shown = [e for e in scan["members"] + scan["declared"] + scan["placed"] + scan["shared"]
             if not e.get("withheld")]
    gone = sum(1 for e in shown if e.get("read") == "missing")
    if gone:
        gaps.append(f"{gone} record(s) do not resolve: no record carries the uid")
    unreadable = sum(1 for e in shown if e.get("read") not in (None, "ok", "missing"))
    if unreadable:
        gaps.append(f"{unreadable} record(s) unreadable")
    states = [((scan["items"].get(uid) or {}).get("evidence") or {}).get("state") for uid in scan["own_ok"]]
    if states.count("not-established"):
        gaps.append(f"{states.count('not-established')} item(s) with {EVIDENCE_NOT_ESTABLISHED}")
    if states.count("receipt-not-pass"):
        gaps.append(f"{states.count('receipt-not-pass')} item(s) whose latest receipt did not pass")
    planned = model.get("planned") or {}
    if planned.get("state") in ("no-version", "no-roadmap", "roadmap-unreadable", "withheld"):
        gaps.append("placements unknown: " + _RB_PLANNED_NOTES[planned["state"]])
    frozen = model.get("frozen") or {}
    if frozen.get("state") == "unreadable":
        gaps.append("membership unreadable")
    manifest = frozen.get("manifest") or {}
    if frozen.get("state") == "frozen" and manifest.get("state") != "bound":
        gaps.append(f"fan-in manifest {manifest.get('state') or 'unknown'}: not verified")
    history = model.get("history") or {}
    if history.get("status") == "recording-unavailable":
        gaps.append("event recording could not be read: history unknown")
    elif history.get("status") == "no-checkpoint":
        gaps.append("no dated source: no history window")
    elif history.get("cutoff_before_coverage"):
        gaps.append(f"history before {history.get('coverage_from') or 'the first recorded event'} was not recorded")
    actions = [(scan["items"].get(uid) or {}).get("next_actions") or {} for uid in scan["own_ok"]]
    if sum(int(a.get("unreadable") or 0) for a in actions):
        gaps.append(f"{sum(int(a.get('unreadable') or 0) for a in actions)} working list(s) could not be read: "
                    "next actions may be missing")
    if sum(int(a.get("withheld") or 0) for a in actions):
        gaps.append(f"{sum(int(a.get('withheld') or 0) for a in actions)} next-action row(s) {WITHHELD_SENTENCE}")
    return gaps


def _rb_hero(model, plan, scan) -> str:
    version = plan.get("release_version")
    checkpoint = model.get("checkpoint")
    kicker = (f"<span class='rb-ver'>{_v(version)}</span>" if version else "") \
        + "<span class='rb-eyebrow'>Release plan</span>"
    stamp = _rb_time(checkpoint) if checkpoint else "none: no dated source"
    line = (f"<p class='checkpoint'>Checkpoint {stamp} · version {_v(version or 'none declared')} · plan status "
            f"<b>{_v(plan.get('status') or 'none')}</b>"
            + (f" · plan owner <code>{_v(plan['owner'])}</code>" if plan.get("owner") else "") + "</p>")
    lede = (f"<p class='rb-lede'>Authored by the plan: {_v(plan['description'])}</p>"
            if plan.get("description") else "")
    cards, decisions = scan["cards"], [d for d in scan["decisions"] if not d.get("withheld")]
    big = (f"{len(cards)} unfinished item{'s' if len(cards) != 1 else ''}" if cards
           else "No visible unfinished item")
    ask = (f"<a href='#s-decisions'>{len(decisions)} decision{'s' if len(decisions) != 1 else ''} "
           "awaiting the principal</a>" if decisions else
           "No unresolved principal decision names this plan or an item")
    gaps = _rb_gaps(model, scan)
    empty = ("" if scan["own"] or scan["members"] + scan["declared"] + scan["placed"] else
             "<p>No work is recorded against this plan in what this page can read.</p>")
    panel = ("<div class='rb-gaps'><b>What this page does not know</b><ul>"
             + "".join(f"<li>{_v(gap)}</li>" for gap in gaps) + "</ul></div>") if gaps else ""
    return ("<section class='rb-hero' aria-label='Checkpoint'><div>"
            f"<div class='rb-kicker'>{kicker}</div>"
            f"<h1>{_rb_title(plan)} <code>{_v(plan.get('uid'))}</code></h1>{lede}{line}</div>"
            "<aside class='rb-now' aria-label='Where this release stands'>"
            "<p class='rb-eyebrow'>Where it stands at the checkpoint</p>"
            f"<p class='rb-big'>{_v(big)}</p><p>{ask}</p>{empty}"
            "<p>The checkpoint is the latest dated source this page reads. It is not a forecast.</p>"
            f"{panel}</aside></section>")


def _rb_facts(model, scan) -> str:
    frozen, planned = model.get("frozen") or {}, model.get("planned") or {}
    decisions = [d for d in scan["decisions"] if not d.get("withheld")]
    state = frozen.get("state")
    if state == "frozen":
        big, note = f"{len(scan['members'])} member{'s' if len(scan['members']) != 1 else ''}", \
            "the plan's ordered list, bound to its fan-in"
    elif state == "unlocked":
        big, note = "not locked", PLAN_NOT_LOCKED
    elif state == "empty":
        big, note = "empty", EMPTY_FAN_IN
    else:
        big, note = "unreadable", f"membership unreadable: {frozen.get('reason') or 'no reason given'}"
    pstate = planned.get("state")
    if pstate == "placed":
        pbig, pnote = f"{len(scan['placed'])} placed", "roadmap placements on the plan's version"
    else:
        pbig, pnote = ("shared" if pstate == "shared" else "none" if pstate == "none" else "unknown"), \
            _RB_PLANNED_NOTES.get(pstate, str(pstate))

    def fact(strong, label, small):
        return f"<div class='rb-fact'><strong>{_v(strong)}</strong><span>{_v(label)}</span><small>{_v(small)}</small></div>"
    return ("<div class='rb-facts' role='group' aria-label='Planning facts'>"
            + fact(len(scan["cards"]), "Unfinished", "Open members and placements, shown first")
            + fact(len(decisions), "Decisions awaiting", "Asked of the principal, or open decision records")
            + fact(big, "Frozen membership", note) + fact(pbig, "Planned work", pnote) + "</div>")


def _rb_filters(scan) -> str:
    if not scan["universe"]:
        return ""

    def group(kind, label, entries):
        buttons = (f"<button class='rb-fbtn' type='button' data-rb-filter='{kind}' data-value='all' "
                   "aria-pressed='true'>All</button>")
        for slug, (name, count) in sorted(entries.items(), key=lambda kv: (kv[1][0].lower(), kv[0])):
            buttons += (f"<button class='rb-fbtn' type='button' data-rb-filter='{kind}' data-value='{_v(slug)}' "
                        f"aria-pressed='false'>{_v(name)} ({count})</button>")
        return (f"<div class='rb-fgroup' role='group' aria-label='Filter by {_v(label)}'>"
                f"<span class='rb-flabel'>{_v(label)}</span>{buttons}</div>")
    total = scan["universe"]
    return ("<div class='rb-filters' data-rb-filters hidden>" + group("state", "state", scan["states"])
            + group("party", "accountable party", scan["parties"])
            + f"<p class='rb-fstatus' id='rb-count' role='status' aria-live='polite'>Showing {total} "
              f"item{'s' if total != 1 else ''}</p></div>"
            "<noscript><p class='rb-state'>Filters and expand-all need JavaScript. Every section and every "
            "detail on this page reads without it.</p></noscript>")


def _rb_unfinished(model, scan) -> str:
    withheld = model.get("withheld") or {}
    head = _rb_head("01 / Checkpoint and unfinished work", "Unfinished work",
                    "Open members, then open placements, in the plan's own order. A status of done is never "
                    "evidence: see Evidence and its limits.")
    if scan["cards"]:
        body = (_rb_filters(scan) + "<div class='rb-cards'>" + "".join(_rb_card(uid, scan) for uid in scan["cards"])
                + "</div><p class='rb-state' id='rb-nomatch' hidden>No unfinished item matches this filter.</p>")
    else:
        extra = (f" {withheld['count']} record(s) {WITHHELD_SENTENCE} are not counted." if withheld.get("count")
                 else "")
        body = _rb_filters(scan) + _rb_state_note("No visible unfinished item." + extra)
    return _rb_sec("s-unfinished", "Unfinished work", head, body)


def _rb_rows(entries, scan) -> str:
    return "<ul class='rb-list'>" + "".join(_rb_row(entry, scan) for entry in entries) + "</ul>"


def _rb_planned(model, scan) -> str:
    planned = model.get("planned") or {}
    head = _rb_head("02 / The roadmap's placements", "Planned work",
                    f"Roadmap placements on version <code>{_v(planned.get('version') or 'none')}</code>. "
                    "A placement alone does not establish scope or delivery.")
    if planned.get("state") == "placed":
        body = _rb_rows(scan["placed"], scan)
    else:
        state = planned.get("state")
        body = _rb_state_note(_RB_PLANNED_NOTES.get(state, str(state)))
    return _rb_sec("s-planned", "Planned work", head, body)


def _rb_shared(model, scan) -> str:
    shared = model.get("shared")
    if not shared:
        return ""
    version = shared.get("version")
    head = _rb_head("02b / Not attributed to any plan", f"Placed on version {version}",
                    "These placements carry only a version, and more than one plan declares it.")
    body = (_rb_state_note(f"placed on version {version}, declared by {shared.get('declared_by')} plans; "
                           "not attributed to any plan") + _rb_rows(scan["shared"], scan))
    return _rb_sec("s-shared", f"Placed on version {version}", head, body)


def _rb_frozen(model, scan) -> str:
    frozen = model.get("frozen") or {}
    state = frozen.get("state")
    head = _rb_head("03 / The plan's own list", "Frozen membership",
                    "The plan's ordered members and its bound fan-in manifest. A refs entry is context, never scope.")
    if state == "unlocked":
        body = _rb_state_note(PLAN_NOT_LOCKED)
        if scan["declared"]:
            body += ("<p class='rb-sub'>Listed in the plan, not frozen until the lock:</p>"
                     + _rb_rows(scan["declared"], scan))
    elif state == "empty":
        body = _rb_state_note(EMPTY_FAN_IN)
    elif state == "unreadable":
        body = _rb_state_note(f"membership unreadable: {frozen.get('reason') or 'no reason given'}")
    else:
        manifest = frozen.get("manifest") or {}
        word = str(manifest.get("state") or "none")
        meaning = _RB_MANIFEST.get(word, "state not recognised: not verified")
        ref = manifest.get("ref")
        href = _rb_root_href(ref) if word != "outside-studio" else None
        where = ""
        if ref:
            # A path the page may not link is a path it does not print: it could name a machine.
            shown = f"<a href='{_v(href)}'><code>{_v(ref)}</code></a>" if href else "path not shown"
            where = f" ({shown}" + (f", {_v(manifest.get('rows'))} rows)" if manifest.get("rows") is not None else ")")
        line = f"Fan-in manifest: <b>{_v(word)}</b> — {_v(meaning)}{where}"
        body = (f"<p class='rb-state'>{line}</p>" if word != "bound" else f"<p class='rb-sub'>{line}</p>")
        body += _rb_rows(scan["members"], scan)
    return _rb_sec("s-frozen", "Frozen membership", head, body)


def _rb_dependency(dep) -> str:
    if dep.get("withheld"):
        return _v(WITHHELD_SENTENCE)
    if dep.get("read") not in (None, "ok"):
        word = "record does not resolve" if dep.get("read") == "missing" else "record unreadable"
        return f"<code>{_v(dep.get('uid'))}</code>: {_v(word)}"
    return f"{_rb_title(dep)} ({_v(dep.get('terminal') or dep.get('status') or 'unknown')})"


def _rb_next(model, scan) -> str:
    head = _rb_head("04 / What happens next", "Next actions and dependencies",
                    "Working-list rows that point at a shown item, and the items it depends on. "
                    "A row is a next action, never proof that the work is done.")
    entries = []
    for uid in scan["own_ok"]:
        item = scan["items"].get(uid) or {}
        actions = item.get("next_actions") or {}
        rows, deps = actions.get("rows") or [], item.get("dependencies") or []
        hidden, unread = int(actions.get("withheld") or 0), int(actions.get("unreadable") or 0)
        if not (rows or deps or hidden or unread):
            continue
        parts = [f"<li class='rb-nx' {_rb_attrs(item)}><b>{_rb_title(item)}</b> <code>{_v(uid)}</code>"]
        if rows:
            parts.append("<ul>" + "".join(
                f"<li><code>{_v(row.get('list'))}/{_v(row.get('item_id'))}</code> ({_v(row.get('owner'))}, "
                f"{_v(row.get('status'))}): {_v(row.get('text'))}"
                + (" · depends on " + ", ".join(f"<code>{_v(d)}</code>" for d in row.get("depends_on") or [])
                   if row.get("depends_on") else "") + "</li>" for row in rows) + "</ul>")
        if hidden:
            parts.append(f"<p>{_v(hidden)} next-action row(s) {_v(WITHHELD_SENTENCE)}</p>")
        if unread:
            parts.append(f"<p>{_v(unread)} working list(s) could not be read: next actions may be missing</p>")
        if deps:
            parts.append("<p>Depends on: " + "; ".join(_rb_dependency(dep) for dep in deps) + "</p>")
        entries.append("".join(parts) + "</li>")
    body = ("<ul class='rb-list rb-nxlist'>" + "".join(entries) + "</ul>" if entries
            else _rb_state_note("No unfinished working-list row points here."))
    return _rb_sec("s-next", "Next actions and dependencies", head, body)


def _rb_decisions(model, scan) -> str:
    head = _rb_head("05 / What the principal must decide", "Decisions awaiting the principal",
                    "Open decision records and tasks asked of the principal that name this plan or a shown item. "
                    "A request names who was asked, never an owner.")
    rows = []
    for decision in scan["decisions"]:
        if decision.get("withheld"):
            rows.append(_rb_withheld_row())
            continue
        names = ", ".join(f"<code>{_v(n)}</code>" for n in decision.get("names") or [])
        rows.append(f"<li class='rb-row' {_rb_attrs(decision)}><div class='rb-rowbody'>{_rb_title(decision)} "
                    f"{_rb_pill(_rb_state_of(decision)[1], 'rb-flat')}<br><span class='rb-line'>"
                    f"{_rb_line(decision)}" + (f" · names {names}" if names else "") + "</span></div></li>")
    body = ("<ul class='rb-list'>" + "".join(rows) + "</ul>" if rows
            else _rb_state_note("No unresolved principal decision names this plan or an item."))
    return _rb_sec("s-decisions", "Decisions awaiting the principal", head, body)


def _rb_receipt(receipt, journal) -> str:
    at = str(receipt.get("at") or "")
    segment, _, number = at.rpartition(":")
    href = _rb_root_href(f"{journal}/{segment}") if journal and re.fullmatch(r"[\w][\w.-]*", segment or "") else None
    where = (f"<a href='{_v(href)}'>{_v(segment)} line {_v(number)} ↗</a>" if href
             else f"<code>{_v(at)}</code>")
    criteria = ", ".join(f"<code>{_v(c.get('criterion'))}</code> {_v(c.get('verdict'))}"
                         for c in receipt.get("criteria") or [])
    return (f"<li>{_v(receipt.get('verdict') or 'no verdict')} · verifier {_v(receipt.get('verifier') or 'unknown')}"
            + (f" · author {_v(receipt['author'])}" if receipt.get("author") else "")
            + f" · {_rb_time(receipt.get('time'))} · commit <code>{_v(receipt.get('tested_commit') or 'none')}</code>"
            f" · tree {_v(receipt.get('tree_state') or 'unknown')}"
            + (f" · criteria {criteria}" if criteria else "") + f" · {where}</li>")


def _rb_evidence(model, scan) -> str:
    head = _rb_head("06 / What is established", "Evidence and its limits",
                    "Accepted means a passing verification receipt in the spec's own run journal. A source status "
                    "of done, closed or shipped is shown as the record says it and is never acceptance.")
    singles, groups, counts = [], {}, {"accepted": 0, "receipt-not-pass": 0, "not-established": 0}
    for uid in scan["own_ok"]:
        item = scan["items"].get(uid) or {}
        evidence = item.get("evidence")
        if not evidence:
            continue
        state = evidence.get("state")
        counts[state if state in counts else "not-established"] += 1
        if state in ("accepted", "receipt-not-pass"):
            singles.append(item)
        else:
            groups.setdefault(tuple(evidence.get("limits") or ()), []).append(item)
    if not (singles or groups):
        return _rb_sec("s-evidence", "Evidence and its limits", head,
                       _rb_state_note(EVIDENCE_NOT_ESTABLISHED + ": no shown item carries evidence."))
    tally = " · ".join(text for text in (
        f"{counts['accepted']} accepted by a passing receipt" if counts["accepted"] else "",
        f"{counts['receipt-not-pass']} with a receipt that did not pass" if counts["receipt-not-pass"] else "",
        f"{counts['not-established']} with {EVIDENCE_NOT_ESTABLISHED}" if counts["not-established"] else "") if text)
    blocks = []
    for item in singles:
        uid, evidence = item["uid"], item["evidence"]
        word, tone = _rb_evidence_word(evidence)
        journal = evidence.get("journal")
        record, run = _rb_href(item.get("href")), _rb_root_href(journal)
        links = ((f"<a href='{_v(record)}'>Open the record ↗</a>",) if record else ()) \
            + ((f"<a href='{_v(run)}'>Open the run journal ↗</a>",) if run else ())
        limits = ("<p class='rb-sub'><b>Limits</b></p><ul>"
                  + "".join(f"<li>{_v(limit)}</li>" for limit in evidence.get("limits") or []) + "</ul>"
                  if evidence.get("limits") else "<p class='rb-sub'>No limit is recorded for this receipt.</p>")
        receipts = ("<p class='rb-sub'><b>Receipts</b></p><ol>"
                    + "".join(_rb_receipt(r, journal) for r in evidence.get("receipts") or []) + "</ol>"
                    if evidence.get("receipts") else "")
        blocks.append(
            f"<details class='rb-evidence' id='e-{_v(uid)}' {_rb_attrs(item)}><summary><span>{_rb_title(item)}</span> "
            f"{_rb_pill(word, tone)}</summary><div class='rb-evbody'><p class='rb-sub'>Source status "
            f"<b>{_v(evidence.get('status') or 'none')}</b></p>{limits}{receipts}"
            f"<p>{' · '.join(links)}</p></div></details>")
    for limits, members in groups.items():
        reason = "; ".join(limits) or "no reason recorded"
        blocks.append(
            f"<details class='rb-evidence' data-rb-group><summary><span>{len(members)} item"
            f"{'s' if len(members) != 1 else ''}</span> {_rb_pill(EVIDENCE_NOT_ESTABLISHED, 'rb-warn')}"
            f"<span class='rb-sub'>{_v(reason)}</span></summary><div class='rb-evbody'><ul>"
            + "".join(f"<li id='e-{_v(m['uid'])}' {_rb_attrs(m)}>{_rb_title(m)} <code>{_v(m['uid'])}</code>"
                      f" · source status <b>{_v((m.get('evidence') or {}).get('status') or 'none')}</b></li>"
                      for m in members) + "</ul></div></details>")
    return _rb_sec("s-evidence", "Evidence and its limits", head,
                   f"<p class='rb-sub'>{_v(tally)}</p><div class='rb-evlist'>{''.join(blocks)}</div>")


def _rb_history(model, scan) -> str:
    history = model.get("history") or {}
    head = _rb_head("07 / What changed", "History",
                    f"{_v(history.get('days'))} day(s) ending at the checkpoint.")
    items, status = scan["items"], history.get("status")
    body = ""
    if status == "recording-unavailable":
        body += _rb_state_note("Event recording could not be read; this is not the same as no activity.")
    elif status == "no-checkpoint":
        body += _rb_state_note("No dated source: no window to show.")
    elif history.get("entries"):
        def ref(uid):
            href = _rb_href((items.get(uid) or {}).get("href"))
            return (f"<a href='{_v(href)}'><code>{_v(uid)}</code></a>" if href else f"<code>{_v(uid)}</code>")
        body += "<ol class='rb-timeline'>" + "".join(
            f"<li><span class='rb-when'>{_rb_time(e.get('time'))}</span> {_v(e.get('author'))} ({_v(e.get('type'))})"
            + (" " + _rb_pill("judgment", "rb-flat") if e.get("judgment") else "")
            + f": {_v(e.get('meaning'))} · work {', '.join(ref(r) for r in e.get('refs') or [])}"
            f" · event <code>{_v(e.get('event'))}</code></li>"
            for e in reversed(history["entries"])) + "</ol>"
    else:
        body += _rb_state_note("No work-linked activity in the window.")
    if history.get("cutoff_before_coverage"):
        body += _rb_state_note(f"The window starts before event coverage begins ({history.get('coverage_from')}): "
                               "activity before that date was not recorded, so a short window may be missing history.")
    if history.get("withheld"):
        body += _rb_state_note(f"{history['withheld']} event(s) {WITHHELD_SENTENCE}")
    return _rb_sec("s-history", "History", head, body)


def _rb_footer(model, plan) -> str:
    links = []
    plan_href = _rb_href(plan.get("href"))
    if plan_href:
        links.append(f"<a href='{_v(plan_href)}'>The release plan record ↗</a>")
    manifest = (model.get("frozen") or {}).get("manifest") or {}
    manifest_href = (_rb_root_href(manifest.get("ref"))
                     if manifest.get("ref") and manifest.get("state") != "outside-studio" else None)
    if manifest_href:
        links.append(f"<a href='{_v(manifest_href)}'>The fan-in manifest ↗</a>")
    # The checkpoint line below keeps the exact text and indentation builder A's `clock-in-footer`
    # control anchors on, so that control still reads this view.
    footer = ("<footer class='rb-foot' id='s-sources'><h2>Sources and freshness</h2><p>Release-page schema "
              f"{_v(model.get('schema'))} · audience <code>{_v(model.get('audience'))}</code> · definition "
              f"{_v((model.get('definition') or {}).get('source'))}"
              f" · checkpoint {_v(model.get('checkpoint') or 'none')}</p>"
              "<p>Generated from the release plan, its members and placements, working-list rows, "
              "verification receipts in each spec's run journal and the committed event streams. "
              f"This page is not a source of work state. Regenerate: <code>{_v(model.get('repair'))}</code></p>"
              "<p>Freshness: every fact is read as of the checkpoint. If a later refresh failed, a Stale banner "
              "at the top of the page says so and names the repair command.</p>"
              + (f"<div class='rb-links'>{''.join(links)}</div>" if links else "")
              + "<p class='rb-closing'>TROPO / RELEASE PAGE</p></footer>")
    return footer


def _rb_bar(*, shown) -> str:
    nav = tools = skip = ""
    if shown:
        skip = "<a class='rb-skip' href='#s-unfinished'>Skip to unfinished work</a>"
        nav = ("<nav class='rb-nav' aria-label='Page sections'>"
               + "".join(f"<a href='#{anchor}'>{_v(label)}</a>" for anchor, label in _RB_SECTIONS) + "</nav>")
        tools = ("<span class='rb-tools' data-rb-js hidden>"
                 "<button class='rb-btn' type='button' data-rb-act='expand'>Expand all</button>"
                 "<button class='rb-btn' type='button' data-rb-act='theme' aria-pressed='false'>Dark view</button>"
                 "<button class='rb-btn' type='button' data-rb-act='print'>Print / PDF</button></span>")
    return (skip + "<header class='rb-bar'><div class='rb-barin'><span class='rb-brand'>tropo"
            "<span aria-hidden='true'>.</span><small>RELEASE PAGE</small></span>" + nav + tools + "</div></header>")


def _rb_frame(title, bar, body, footer, *, script) -> str:
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{_v(title)}</title><link rel='stylesheet' href='{RELEASE_STYLESHEET_HREF}'>"
            f"<style>{_RB_STYLE}</style></head><body class='rb'>" + bar
            + f"<main class='rb-wrap' id='top'>{body}</main><div class='rb-wrap rb-tail'>{footer}</div>"
            + (f"<script>{_RB_SCRIPT}</script>" if script else "") + "</body></html>")


def render_page(model) -> str:
    """The release page for one model: the benchmark's cards, filters and expandable evidence.

    A pure function of `model`: no clock, no actor, no path. Links the shared stylesheet by
    relative path and carries its own scoped style and progressive-enhancement script. The
    publisher inserts its stale banner after the `<body…>` tag, so a replacement view must keep
    exactly one `<body…>` tag. See the comment above for what it keeps and invents."""
    plan = model.get("plan") or {}
    definition = model.get("definition") or {}
    title = str(definition.get("title") or "Release page")
    footer = _rb_footer(model, plan)
    if model.get("kind") == "unconfigured":
        body = ("<p class='rb-eyebrow'>Release plan · not configured</p>"
                f"<h1>Release plan <code>{_v(plan.get('uid'))}</code></h1>"
                f"<p class='rb-state rb-note'>{_v(model.get('sentence'))}.</p>"
                f"<p class='rb-note'>Declare it: {_v(model.get('declare'))}</p>")
        return _rb_frame(title, _rb_bar(shown=False), body, footer, script=False)
    if plan.get("state") in ("withheld", "unavailable"):
        sentence = WITHHELD_SENTENCE if plan.get("state") == "withheld" else plan.get("reason")
        body = (f"<p class='rb-eyebrow'>Release plan · {_v(plan.get('state'))}</p>"
                f"<h1>Release plan <code>{_v(plan.get('uid'))}</code></h1>"
                f"<p class='rb-state rb-note'>The plan: {_v(sentence)}.</p>")
        return _rb_frame(title, _rb_bar(shown=False), body, footer, script=False)
    scan = _rb_scan(model)
    body = (_rb_hero(model, plan, scan) + _rb_facts(model, scan) + _rb_unfinished(model, scan)
            + _rb_planned(model, scan) + _rb_shared(model, scan) + _rb_frozen(model, scan)
            + _rb_next(model, scan) + _rb_decisions(model, scan) + _rb_evidence(model, scan)
            + _rb_history(model, scan))
    withheld = model.get("withheld") or {}
    if withheld.get("count"):
        body += f"<p class='rb-state'>{_v(withheld['count'])} record(s) {_v(WITHHELD_SENTENCE)}</p>"
    return _rb_frame(f"{plan.get('title') or plan.get('uid')} · {title}", _rb_bar(shown=True), body, footer,
                     script=True)


# ---- the boards/releases publisher ------------------------------------------

def _releases_dir(root) -> Path:
    folder = Path(root) / RELEASES_RELATIVE
    lexical = Path(root).resolve() / RELEASES_RELATIVE
    if folder.exists() and folder.resolve() != lexical:
        raise ValueError("boards/releases is a symlink out of the Studio")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@contextmanager
def release_publication_lock(root):
    """boards/releases/.publish.lock, held only around a decision and its replacements.

    Never taken while the workspace lock or the index write lock is held (the adapter's
    nesting guard refuses first), and nothing slow runs inside it."""
    import fcntl
    folder = _releases_dir(root)
    fd = os.open(folder / RELEASE_PUBLISH_LOCK,
                 os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def read_release_sidecar(root, plan_uid) -> dict:
    return read_json(release_paths(root, plan_uid)[1])


def _sidecar_text(sidecar) -> str:
    return json.dumps(sidecar, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def publish_release_page(root, plan_uid, document, sidecar) -> dict:
    """Replace one plan's page and sidecar atomically, page first, under the lock.

    Both serializations are prepared before either replacement. The sidecar records the
    page digest, so a crash between the two replacements leaves a page whose digest does
    not match: the retention rule then withholds it instead of trusting it."""
    page, side = release_paths(root, plan_uid)
    _releases_dir(root)
    sidecar = dict(sidecar)
    sidecar["page_sha256"] = hashlib.sha256(document.encode("utf-8")).hexdigest()
    encoded = _sidecar_text(sidecar)
    with release_publication_lock(root):
        atomic_text(page, document)
        atomic_text(side, encoded)
    return sidecar


_STALE_BANNER = re.compile(r"<p id='release-refresh-failure'[^>]*>.*?</p>", re.S)


def unavailable_page(plan_uid, failure, repair) -> str:
    """The withheld page: no prior content, the failure and the repair command."""
    body = ("<p class='rb-eyebrow'>Release plan · unavailable</p>"
            f"<h1>Release page unavailable: <code>{_v(plan_uid)}</code></h1>"
            "<p class='rb-state rb-note' role='alert'>The last refresh failed and the previous content is "
            "withheld: its publication identity, its audience's authority, the visibility of a source or its "
            f"bytes could not be verified.</p><p class='rb-note'>Failure: {_v(failure)}</p>"
            f"<p class='rb-note'>Repair: <code>{_v(repair)}</code></p>")
    return _rb_frame("Release page unavailable", _rb_bar(shown=False), body,
                     "<footer class='rb-foot'><p class='rb-closing'>TROPO / RELEASE PAGE</p></footer>",
                     script=False)


def retain_or_withhold(root, plan_uid, *, identity, still_visible, failure, repair,
                       fingerprint=None, unverified=()) -> str:
    """AC5: the ONE failure rule, for a render failure and an index failure alike.

    Retain the old page, with one stale banner, only when ALL hold: `identity` (the
    CURRENT plan, audience, schema and definition, recomputed by the caller; None when the
    audience's authority does not resolve) equals the saved one; no saved contributor is in
    `unverified` (a touched uid whose index row could not be refreshed); every saved
    contributor is still visible (`still_visible(uids) is True`); and the old page's sha256
    equals the saved digest. Otherwise withhold: an unavailable page and state
    `unavailable`. Either way the sidecar carries the failure and the repair command.
    Returns the state written."""
    page, side = release_paths(root, plan_uid)
    _releases_dir(root)
    with release_publication_lock(root):
        saved = read_json(side)
        try:
            old = page.read_text(encoding="utf-8") if page.is_file() else ""
        except (OSError, UnicodeError):
            old = ""
        contributors = saved.get("contributors")
        saved_identity = {key: saved.get(key) for key in ("plan_uid", "audience", "schema", "definition")}
        verified = False
        if (identity is not None and saved_identity == dict(identity) and isinstance(contributors, list)
                and all(isinstance(uid, str) for uid in contributors) and old
                and saved.get("page_sha256") == hashlib.sha256(old.encode("utf-8")).hexdigest()
                and saved.get("state") in ("current", "stale", "unconfigured")
                and not (set(contributors) & {str(uid) for uid in unverified})):
            try:
                verified = still_visible(list(contributors)) is True
            except Exception:  # noqa: BLE001 - an authority that cannot answer has not verified
                verified = False
        record = {**{key: value for key, value in saved.items() if key != "page_sha256"},
                  "plan_uid": plan_uid, "failure": failure, "repair": repair,
                  "fingerprint": fingerprint}
        if verified:
            body = _STALE_BANNER.sub("", old)
            banner = ("<p id='release-refresh-failure' class='warn' role='alert'>Stale: the last refresh "
                      f"failed ({_v(failure)}). This is the last verified page. Repair: "
                      f"<code>{_v(repair)}</code></p>")
            document = re.sub(r"(<body[^>]*>)", lambda match: match.group(1) + banner, body, count=1)
            record["state"] = "stale"
        else:
            document = unavailable_page(plan_uid, failure, repair)
            record.update({"state": "unavailable", "contributors": [], "withheld": [],
                           "audience": (dict(identity).get("audience") if identity else "unavailable"),
                           "schema": RELEASE_PAGE_SCHEMA})
            if identity:
                record["definition"] = dict(identity).get("definition")
        record["page_sha256"] = hashlib.sha256(document.encode("utf-8")).hexdigest()
        atomic_text(page, document)
        atomic_text(side, _sidecar_text(record))
        return record["state"]
