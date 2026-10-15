#!/usr/bin/env python3
"""
---
uid: f015c2b90e47
title: render-roadmap — Tool
name: render-roadmap
type: tool
status: active
owner: talos
domain: "Render boards/roadmap.html from the active roadmap: the declared horizon including empty releases, each release's rows in source order with live record state, ungroomed work, and what carries a label but no row. Also each release plan's page under boards/releases/, and their states."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-render-roadmap.py [--studio-root PATH] [--definition release-board|work-view|release-page] [--as AGENT] [--release-plan UID] [--days N] [--out PATH] | --refresh-releases [--plan UID ... | --touched UID ...] | --releases-status"
script_path: vault/tools/tropo-render-roadmap.py
input:
  type: object
  properties:
    studio_root:
      type: string
      description: "Studio root override (--studio-root); defaults to the resolved root."
    out:
      type: string
      description: "Output HTML path (--out); defaults to boards/roadmap.html under the studio root."
    refresh_releases:
      type: boolean
      description: "Re-render the release pages (--refresh-releases): every plan, the --plan ones, or the pages the --touched records affect."
    plan:
      type: array
      description: "With --refresh-releases: a release plan uid to re-render (--plan, repeatable); the repair command a non-current page names."
    touched:
      type: array
      description: "With --refresh-releases: records just written (--touched UID ...); only the pages they affect."
    releases_status:
      type: boolean
      description: "Read-only (--releases-status): each release page's path, state, failed fingerprint and repair command."
created: 2026-09-10
created_by: talos-t67
trigger_description: "Reach for this to render our work view (--definition work-view --as <viewer>, written to boards/local/work.html): what is next on each active agent's working list, and with --release-plan <uid> that release's direction and recent work; and to re-render boards/roadmap.html when the roadmap record was edited directly rather than through the groomer, which re-renders on its own. Reads the governed release-board definition if one exists and falls back to the shipped default otherwise. Every placed record's title, type, status and owner is read LIVE from source at render time, so a row never copies them and a board can only go stale by the age of the render itself. For the release pages under boards/releases/: --releases-status lists each page's state, and --refresh-releases --plan <uid> is the repair command a stale, unavailable or unconfigured page names."
governance_category: read
writes_scope:
- boards/roadmap.html
- boards/local/work.html
- boards/local/.gitignore
- boards/releases/
governed_by: 8dd772a0
schema_version: 2
refs:
- f015bc9a82a5
- f0152eaf5662
---

The release board.

R1 development contract `f015bc9a82a5` §5. The generated board is the current
planning record of truth: the roadmap supplies the horizon and the rows, and
every placed record's title, type, status and owner is read LIVE from source
at render time. A row never copies them, so a board can go stale by a minute
but never by a lie.

Three rules the contract states and this file obeys literally:

**Roles are the exact (query, render, columns) tuple.** Not a title, not an
invented `role:` field. Titles, section order and null_result stay editable in
the definition without changing what a section means -- rename "Horizon" to
"Where we are going" and it is still the horizon.

**Unknown or duplicated tuples warn visibly and fall back to a documented
presentation.** They never hide work. A board that silently drops a section it
does not recognise is worse than one that renders it plainly with a warning.

**No git dependency, source hash or machine-local fingerprint.** The only
dynamic content is the UTC render-time footer, so two renders of one tree are
byte-identical once that single line is excluded.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html
import os
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import roadmap as R  # noqa: E402
from lib import work_view  # noqa: E402  (v1.102 C5 f01537d0e510: direction/coverage/history joins)

STYLESHEET_HREF = "_shared/board.css"
FOOTER_MARKER = "data-render-clock"

#: The shipped default. Contract §6: shipped source supplies the default
#: definition, not Argo's live roadmap -- so a fresh customer box renders an
#: honest board with an empty ROADMAP and nothing to configure.
#: Modelled on board-definition `5753054f`.
#:
#: The claim above read "an honest empty board with no Argo content" until
#: 2026-09-11, and the whole-board half of it was false. Horizon and Placed are
#: genuinely empty in a fresh box: they read ROADMAP_QUERY, and no roadmap record
#: ships. But Ungroomed and Not-on-the-roadmap read WORK_QUERY, which queries
#: shipped WORK records and never touches the roadmap -- so whatever open work a
#: box ships with, this board lists. Nobody noticed because until §6 wired a
#: build-time render, nothing had ever rendered the board inside a box.
#: Two Argo tasks were re-scoped out of the box the same day. One legitimately
#: shipped design-brief (`3a8d92c1`) still lists, correctly: it IS open unplaced
#: work in that studio. An empty ROADMAP is the guarantee; an empty BOARD is not,
#: and must not be claimed again.
WORK_QUERY = ("all where type is one of task, design-brief, dev-spec, "
              "design-spec, test-spec")
ROADMAP_QUERY = "all where type is roadmap and state is active"

DEFAULT_DEFINITION = {
    "name": "release-board",
    "title": "The release board",
    "intent": "custom",
    "scope": "query",
    "sections": [
        {
            "title": "Horizon",
            "query": ROADMAP_QUERY,
            "render": "table",
            "columns": ["releases"],
            "null_result": "— No roadmap yet. That is a valid state. —",
        },
        {
            "title": "Placed",
            "query": ROADMAP_QUERY,
            "render": "table",
            "columns": ["rows"],
            "null_result": "— Nothing placed yet. —",
        },
        {
            "title": "Ungroomed",
            "query": WORK_QUERY,
            "render": "list-with-links",
            "columns": [],
            "null_result": "— No open unplaced work. —",
        },
        {
            "title": "Not on the roadmap",
            "query": WORK_QUERY,
            "render": "list",
            "columns": [],
            "null_result": "— Every label matches a row. —",
        },
    ],
}

#: v1.102 slice f015ead18727, contract item 10: the work view. Rendered ON READ into
#: an untracked page, from records, lists and events every clone shares after a fetch,
#: so no gesture rewrites a tracked file and every clone renders what it has fetched.
#:
#: v1.102 C5 f01537d0e510 (first delivery): two more sections beside What's next —
#: the selected release's authored DIRECTION (Thesis, Streams, members with live
#: status) and RECENT WORK (work-linked activity on the committed bus). Both say
#: an explicit "no release selected" when no --release-plan resolves; neither ever
#: guesses a version or takes the last index row. The joins live in lib/work_view.
WORKING_QUERY = "working lists of active agents"
DIRECTION_QUERY = "authored direction of the selected release plan"
RECENT_WORK_QUERY = "work-linked activity about the selected release members"
WORK_VIEW_DEFINITION = {
    "name": "work-view",
    "title": "What's next",
    "intent": "custom",
    "scope": "query",
    "sections": [
        {
            "title": "Where we're headed",
            "query": DIRECTION_QUERY,
            "render": "sections",
            "columns": ["thesis", "streams"],
            "null_result": "— No release selected. —",
        },
        {
            "title": "What's next",
            "query": WORKING_QUERY,
            "render": "table",
            "columns": ["next", "basis", "provenance"],
            "null_result": "— No active agent has a working list. —",
        },
        {
            "title": "What happened",
            "query": RECENT_WORK_QUERY,
            "render": "timeline",
            "columns": ["author", "time", "work"],
            "null_result": "— No release selected. —",
        },
    ],
}

#: Dev-spec f015075f4be2: the release page. One page per release plan, keyed by the plan's
#: uid (boards/releases/<plan-uid>.html and its .json sidecar), rendered by the after-write
#: adapter lib/release_board_refresh -- never by _render_document, which draws one board to one
#: path. The import is guarded: the whole-roadmap and work-view modes never depend on it, and
#: an adapter that cannot load is reported by the release-page modes alone.
RELEASE_PAGE = "release-page"
try:
    from lib import release_board_refresh as _release_pages  # noqa: E402
    _RELEASE_PAGES_ERROR = None
except Exception as _error:  # noqa: BLE001 - reported by --refresh-releases / --releases-status
    _release_pages, _RELEASE_PAGES_ERROR = None, f"{type(_error).__name__}: {_error}"

#: name -> (shipped default definition, default output under the Studio root).
DEFINITIONS = {
    "release-board": (DEFAULT_DEFINITION, Path("boards") / "roadmap.html"),
    "work-view": (WORK_VIEW_DEFINITION, Path("boards") / "local" / "work.html"),
}
if _release_pages is not None:
    #: The output is a folder: the plan's uid names each page in it.
    DEFINITIONS[RELEASE_PAGE] = (_release_pages.SHIPPED_DEFINITION, work_view.RELEASES_RELATIVE)
#: boards/local holds the user's reading surface: the work view and the pages beside it commit and sync like
#: every other board (Mike, 2026-10-01, task f01523e2dd0a; it was "git ignores everything in it" under slice
#: f015ead18727 AC8). Only this machine's own working state stays out of git: the saved request, the fetch note, the
#: refresh status, the log and both locks (named, so a page that happens to start with `work-` is never swallowed),
#: the atomic writer's temp files, and the C5 verification-walk pages, which are evidence and move out of boards/ in
#: part 3 of the same task. The committed boards/local/.gitignore is this text, held equal by a test.
LOCAL_GITIGNORE = (
    "# boards/local is the user's reading surface: it commits and syncs like every other board.\n"
    "# Only this machine's own working state stays out of git (task f01523e2dd0a).\n"
    "work-request.json\n"
    "work-fetch.json\n"
    "work-refresh-status.json\n"
    "work-refresh.log\n"
    "work-publish.lock\n"
    "work-refresh.lock\n"
    ".work-*\n"
    "# C5 verification-walk pages are evidence, not a reading surface; part 3 moves them out of boards/.\n"
    "c5-*.html\n"
)

ROLE_HORIZON = "horizon"
ROLE_PLACED = "placed"
ROLE_UNGROOMED = "ungroomed"
ROLE_OFFROAD = "offroad"
ROLE_WHATS_NEXT = "whats-next"
ROLE_DIRECTION = "direction"
ROLE_RECENT_WORK = "recent-work"
ROLE_UNKNOWN = "unknown"


def _normalize(text: str) -> str:
    return " ".join(str(text or "").split()).casefold().rstrip(".")


#: (query, render, columns) -> role. The tuple IS the identity.
ROLE_TUPLES = {
    (_normalize(ROADMAP_QUERY), "table", ("releases",)): ROLE_HORIZON,
    (_normalize(ROADMAP_QUERY), "table", ("rows",)): ROLE_PLACED,
    (_normalize(WORK_QUERY), "list-with-links", ()): ROLE_UNGROOMED,
    (_normalize(WORK_QUERY), "list", ()): ROLE_OFFROAD,
    (_normalize(WORKING_QUERY), "table", ("next", "basis", "provenance")): ROLE_WHATS_NEXT,
    (_normalize(DIRECTION_QUERY), "sections", ("thesis", "streams")): ROLE_DIRECTION,
    (_normalize(RECENT_WORK_QUERY), "timeline", ("author", "time", "work")): ROLE_RECENT_WORK,
}


def role_of(section: dict) -> str:
    key = (
        _normalize(section.get("query")),
        _normalize(section.get("render")).replace(" ", ""),
        tuple(_normalize(c) for c in (section.get("columns") or [])),
    )
    return ROLE_TUPLES.get(key, ROLE_UNKNOWN)


# ---------------------------------------------------------------------------
# Live joins
# ---------------------------------------------------------------------------

class LiveRecord:
    __slots__ = ("uid", "title", "type", "status", "state", "owner", "path", "missing")

    def __init__(self, uid, title=None, type=None, status=None, state=None,
                 owner=None, path=None, missing=False):
        self.uid, self.title, self.type = uid, title, type
        self.status, self.state, self.owner = status, state, owner
        self.path, self.missing = path, missing

    @property
    def terminal(self) -> str | None:
        """The truthful disposition of closed work.

        Cancelled is reported as cancelled, never folded into done: "cancelled
        work is not built work" (capsule rule 7). A board that shows both as
        'done' overstates what a release delivered.
        """
        status = (self.status or "").casefold()
        if status in ("cancelled", "canceled"):
            return "cancelled — not built"
        if status in ("done", "complete", "completed"):
            return "done"
        if status == "closed":
            return "closed"
        if (self.state or "").casefold() == "archived":
            return "archived"
        return None


def live_record(uid: str, studio_root: Path) -> LiveRecord:
    path = R.resolve_record(uid, studio_root)
    if path is None:
        return LiveRecord(uid, missing=True)
    try:
        fm = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except (R.UnreadableRoadmap, OSError):
        return LiveRecord(uid, missing=True, path=path)
    return LiveRecord(
        uid, title=str(fm.get("title") or uid), type=str(fm.get("type") or "?"),
        status=str(fm.get("status") or ""), state=str(fm.get("state") or ""),
        owner=str(fm.get("owner") or fm.get("assigned_to") or ""), path=path,
    )


#: The shared population. Contract: no consumer keeps a private copy.
work_population = R.open_work


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

def _rel(path: Path | None, out_dir: Path) -> str | None:
    if path is None:
        return None
    try:
        return os.path.relpath(str(path), str(out_dir))
    except ValueError:
        return None


def _link(record: LiveRecord, out_dir: Path) -> str:
    label = html.escape(record.title or record.uid)
    href = _rel(record.path, out_dir)
    if href is None:
        return label
    return f"<a href='{html.escape(href, quote=True)}'>{label}</a>"


def _section(title: str, body: str, *, note: str = "") -> str:
    parts = [f"<section><h2>{html.escape(title)}</h2>"]
    if note:
        parts.append(f"<p class='note'>{note}</p>")
    parts.append(body)
    parts.append("</section>")
    return "".join(parts)


def render_horizon(roadmap, section, out_dir) -> str:
    if roadmap is None or not roadmap.releases:
        return f"<p class='dim'>{html.escape(section.get('null_result', '—'))}</p>"
    rows = ["<table><tr><th>Release</th><th>Theme</th><th>Placed</th></tr>"]
    for entry in R.sorted_horizon(roadmap.releases):
        count = len(roadmap.rows_for(entry.normalized))
        # An empty declared release is SHOWN, not hidden: "empty horizons tell
        # the truth" (capsule rule 5).
        rows.append(
            f"<tr><td><code>{html.escape(entry.normalized)}</code></td>"
            f"<td>{html.escape(entry.theme or '')}</td>"
            f"<td class='dim'>{count}</td></tr>")
    rows.append("</table>")
    return "".join(rows)


def render_placed(roadmap, section, studio_root, out_dir) -> str:
    if roadmap is None or not roadmap.rows:
        return f"<p class='dim'>{html.escape(section.get('null_result', '—'))}</p>"
    parts = []
    for entry in R.sorted_horizon(roadmap.releases):
        rows = roadmap.rows_for(entry.normalized)
        parts.append(
            f"<h3 class='grouph'>{html.escape(entry.normalized)} "
            f"<span class='dim'>({len(rows)})</span></h3>")
        if not rows:
            parts.append("<p class='dim'>— declared, nothing placed yet —</p>")
            continue
        parts.append("<table><tr><th>Work</th><th>Type</th><th>Tier</th>"
                     "<th>Size</th><th>Live state</th><th>Builder</th></tr>")
        for row in rows:   # SOURCE order, never re-sorted
            record = live_record(row.record, studio_root)
            if record.missing:
                state = "<span class='warn'>record does not resolve</span>"
                work = f"<code>{html.escape(row.record)}</code>"
                rtype = "?"
            else:
                terminal = record.terminal
                state = (f"<span class='closed'>{html.escape(terminal)}</span>"
                         if terminal else html.escape(record.status or "open"))
                work = _link(record, out_dir)
                rtype = html.escape(record.type or "?")
            builder = row.builder or (record.owner if not record.missing else "")
            parts.append(
                f"<tr><td>{work}</td><td class='dim'>{rtype}</td>"
                f"<td>{html.escape(row.tier)}</td>"
                f"<td class='dim'>{html.escape(row.size or '')}</td>"
                f"<td>{state}</td>"
                f"<td class='dim'>{html.escape(str(builder)[:60])}</td></tr>")
        parts.append("</table>")
    return "".join(parts)


def render_ungroomed(roadmap, section, studio_root, out_dir) -> str:
    """Open work with no label and no row. No silent cap (contract §5)."""
    placed = {r.record for r in (roadmap.rows if roadmap else [])}
    items = []
    for uid, fm, path in work_population(studio_root):
        if uid in placed or str(fm.get("target_release", "")).strip():
            continue
        record = live_record(uid, studio_root)
        items.append(f"<li>{_link(record, out_dir)} "
                     f"<span class='dim'>{html.escape(record.type or '')}</span></li>")
    if not items:
        return f"<p class='dim'>{html.escape(section.get('null_result', '—'))}</p>"
    return (f"<p class='dim'>{len(items)} open, unplaced and unlabelled. "
            f"Every one is listed; nothing is capped.</p>"
            f"<ul>{''.join(items)}</ul>")


def render_offroad(roadmap, section, studio_root, out_dir) -> str:
    """Labelled open work with no row, each with the command that fixes it."""
    placed = {r.record for r in (roadmap.rows if roadmap else [])}
    horizon = roadmap.horizon_versions() if roadmap else set()
    items = []
    for uid, fm, _ in work_population(studio_root):
        label = str(fm.get("target_release", "")).strip()
        if not label or uid in placed:
            continue
        normalized, _numeric = R.normalize_release(label)
        why = ("labelled for a release that is not on the horizon"
               if normalized not in horizon else "labelled but never placed")
        items.append(
            f"<li><code>{html.escape(uid)}</code> — {html.escape(why)} "
            f"(<code>{html.escape(normalized)}</code>)<br>"
            f"<span class='dim'>Place it: <code>python3 vault/tools/tropo-roadmap.py "
            f"add {html.escape(uid)} --release {html.escape(normalized)}</code></span></li>")
    if not items:
        return f"<p class='dim'>{html.escape(section.get('null_result', '—'))}</p>"
    return f"<ul>{''.join(items)}</ul>"


class ViewerUnresolved(LookupError):
    """No reader resolves the viewer's label: the agent-to-party reader refused it, and so did the one
    principal resolver (task f015d76b76e2, ruling 1). Its text names both."""


class ViewerContext:
    """Who the page is rendered FOR, and which of the uids it names they may see.

    The page reads records through the viewer projection as the principal who asked
    (Metis 789): a record the viewer may not see never reaches the page. It FAILS
    CLOSED: with no caller named, or visibility unresolvable, record facts are
    withheld and the page says why — never shown on the chance they were allowed.
    """

    def __init__(self, studio_root: Path, as_agent: str | None):
        self.as_agent = as_agent
        self.why_unresolved = None
        self._projection = self._viewer = None
        self.contributors = set()
        self.failed_sources = False
        #: f015d76b76e2: the viewer projection's own refusals, each its `Result.error` verbatim, in the order
        #: met and each once. The page's banner and the command's output are built from these and from nothing
        #: else (refusal_lines); empty means the projection refused nothing, and then there is no banner.
        self.refusals = []
        if not as_agent:
            self.why_unresolved = "no viewer named (pass --as, or set TROPO_AGENT)"
            return
        #: The labels the viewer's own working list may be owned under (render_whats_next asks open_position
        #: under each): an agent's own label, or a principal's slug and uid (Argus A215's ruling 2 and addendum).
        self.own_labels = []
        try:
            from lib import orient_boot_current, viewer_projection as vp
            principal, self.own_labels = self._principal(orient_boot_current, studio_root, as_agent)
            self._projection = vp.ViewerProjection.from_repo_root(studio_root)
            self._viewer = vp.Viewer(principal_uid=principal)
        except ViewerUnresolved as refused:  # both readers refused: said whole, never cut
            self.why_unresolved = f"visibility unresolved for {as_agent}: {refused}"
        except Exception as error:  # noqa: BLE001 — fail closed, and say why
            self.why_unresolved = f"visibility unresolved for {as_agent}: {type(error).__name__}: {error}"[:240]

    @staticmethod
    def _principal(orient_boot_current, studio_root, label: str) -> str:
        """The principal the page is rendered for (task f015d76b76e2, Argus A215's ruling 1).

        The agent-to-party reader answers first, exactly as before, so every label that resolved keeps its
        answer byte for byte; only a label it refuses goes on to the one principal resolver,
        `_resolve_principal_uid`. The renderer looks nothing up of its own. When both refuse, the refusal
        names both readers in their own terms (the resolver's is to return None). Returns the principal and
        the labels the viewer's own working list may be owned under."""
        try:
            return orient_boot_current.principal_for(studio_root, label), [label]
        except ValueError as agent_refusal:
            # principal_for's refusal is a plain ValueError ("agent principal unavailable; repair the existing
            # agent identity"), and only that goes on to the resolver (Argus 3061, Metis 1835). Anything else,
            # a ValueError subclass such as a decode error included, is the agent reader failing: it propagates
            # and __init__ fails closed, saying why.
            if type(agent_refusal) is not ValueError:
                raise
            first = f"{type(agent_refusal).__name__}: {agent_refusal}"
        refused = f"neither reader resolves {label!r}: orient_boot_current.principal_for refused it ({first}), "
        try:
            resolver = ViewerContext._principal_resolver()
        except Exception as error:  # noqa: BLE001 - a resolver that cannot load resolves nothing
            raise ViewerUnresolved(refused + "and the principal resolver _resolve_principal_uid could not be "
                                   f"loaded ({type(error).__name__}: {error})") from None
        resolved = resolver._resolve_principal_uid(label, Path(studio_root))
        if resolved is None:
            raise ViewerUnresolved(refused + "and _resolve_principal_uid returned None (unresolvable, superseded "
                                   "or not registered)")
        # Ruling 2's addendum: her list may be owned under either label her own record carries. The resolver
        # returns the uid alone, so the record it found is read back by that uid through the module's own
        # record reader (`_principal_fm`, as `_resolve_principal_uid` and `_get_principal_class` read it);
        # nothing is resolved a second time.
        record = resolver._principal_fm(resolved, Path(studio_root)) or {}
        return str(resolved), ([str(record["slug"])] if record.get("slug") else []) + [str(resolved)]

    @staticmethod
    def _principal_resolver():
        """`.tropo/scripts/lib/_identity.py`, loaded BY FILE PATH from the Studio this tool lives in, once per
        process, as lib/people_index and lib/interaction_checks load it. Never `import lib._identity`: this file
        is itself loaded by path (tropo-roadmap.py's board render), where `lib` is vault/tools/lib alone. Loaded
        only for a label principal_for refused, so an agent's render never depends on it."""
        import hashlib
        import importlib.util
        path = _TOOLS.parents[1] / ".tropo" / "scripts" / "lib" / "_identity.py"
        name = "_render_roadmap_identity_" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]
        held = sys.modules.get(name)
        if held is not None:
            return held
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None or not path.is_file():
            raise ImportError(f"the principal resolver is not at {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
        return module

    def visible(self, uids) -> set | None:
        """The subset of `uids` this viewer may see, or None when that cannot be known."""
        if self._projection is None:
            return None
        result = self._projection.filter_visible_uids(sorted(set(uids)), self._viewer)
        if not result.ok:
            self.why_unresolved = f"visibility unresolved: {result.error}"[:240]
            if str(result.error) not in self.refusals:
                self.refusals.append(str(result.error))
            return None
        self.contributors.update(result.value)
        return set(result.value)


def refusal_entries(viewer) -> list:
    """Why this page shows the viewer less, as (source, line), in the refusers' own words (task f015d76b76e2).

    First, when no viewer was resolved, `why_unresolved` whole: the class docstring's "the page says why"
    (Argus A215's ruling 1; when both readers refused, it names both). Then one line per refusal the viewer
    projection returned while the page was built, carrying its `Result.error` text whole: what this Studio
    needs for the viewer to see more (Argus A214's ruling: built from the projection's own refusal, never from
    a guess at the cause). [] when nothing was refused."""
    entries = []
    why = getattr(viewer, "why_unresolved", None)
    if why and getattr(viewer, "_viewer", None) is None:
        entries.append(("viewer", f"the viewer was not resolved: {why}"))
    entries += [("projection", f"the viewer projection refused visibility for {viewer.as_agent}; what this Studio "
                 f"needs for this viewer to see more, in the projection's own words: {refusal}")
                for refusal in getattr(viewer, "refusals", None) or []]
    return entries


def refusal_lines(viewer) -> list:
    """The command's output: the same lines as the page's banner."""
    return [line for _source, line in refusal_entries(viewer)]


def refusal_banner(viewer) -> str:
    """The page's banner: those lines as escaped text, with no link and no markup of their own; '' when none."""
    return "".join(f"<p class='warn' data-viewer-refusal='{source}' role='status'>{html.escape(line)}</p>"
                   for source, line in refusal_entries(viewer))


def active_agents(studio_root: Path) -> list[str]:
    """Agents whose lineage's live generation is born and not retired, by the one
    lineage rule (`tropo-lineage.py current()`), never a second copy of it."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_page_lineage", _TOOLS / "tropo-lineage.py")
    lineage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lineage)
    agents = []
    for path in sorted((studio_root / "agents").glob("*/lineage.jsonl")):
        live = lineage.current(lineage.read_lines(path))
        if live and not live.get("retired"):
            agents.append(path.parent.name)
    return agents


_BASIS_CLASS = {"current": "closed", "stale": "warn", "unconfirmed": "dim", "none": "dim"}


def _provenance_text(prov: dict) -> str:
    state = prov.get("state")
    if state == "recorded":
        text = (f"{html.escape(str(prov.get('author')))} at {html.escape(str(prov.get('time')))}<br>"
                f"<code class='dim'>{html.escape(str(prov.get('event')))}</code>")
        # A row decision riding its change (f0151830c105 item 8a; C5 AC2): the
        # call, reason and maker are shown under the SAME visibility boundary as
        # the provenance that carries them — a decision must not disappear while
        # its author and time remain visible.
        decision = prov.get("decision")
        if isinstance(decision, dict):
            text += ("<br><span class='closed'>decision</span> "
                     f"{html.escape(str(decision.get('call') or ''))}"
                     + (f" — {html.escape(str(decision.get('reason') or ''))}"
                        if str(decision.get('reason') or '').strip() else "")
                     + (f" <span class='dim'>(by {html.escape(str(decision.get('made_by') or ''))})</span>"
                        if str(decision.get('made_by') or '').strip() else ""))
        return text
    if state == "unrecorded change":
        return (f"<span class='warn'>unrecorded change</span> "
                f"<code class='dim'>{html.escape(str(prov.get('change_id')))}</code>")
    if state == "unavailable":
        return f"<span class='warn'>unavailable</span> {html.escape(str(prov.get('why') or ''))}"
    return "<span class='dim'>none recorded</span>"


def render_whats_next(section, studio_root, out_dir, viewer: ViewerContext,
                      selection: dict | None = None) -> str:
    """Each active agent's unfinished working-list rows, from the ONE position reader.

    Every row is listed (no silent cap). An unreadable list is UNAVAILABLE and a missing
    one is ABSENT — two different sentences, because an empty section is what both
    "nothing open" and "could not be read" would otherwise print.

    With a selected release (C5 f01537d0e510), the section also carries the release
    COVERAGE rows: every visible member, and an explicit no-working-position row for
    each one no visible unfinished position points at — computed by lib/work_view
    over these same open_position results, never a second position reader."""
    from lib import list_rows
    parts = []
    source_note = ("<p class='meta'>Sources: rows from each agent's list file under "
                   "<code>vault/lists/</code>; records from their source front matter, through the "
                   f"viewer projection as <code>{html.escape(viewer.as_agent or 'nobody')}</code>; "
                   "judgments and provenance from the committed stream files under "
                   "<code>vault/events/streams/</code>.</p>")
    agents = active_agents(studio_root)
    positions = {agent: list_rows.open_position(studio_root, agent) for agent in agents}
    # f015d76b76e2, Argus A215's ruling 2: a resolved viewer's own position joins the active agents', through
    # the same one position reader, asked under each label her list may be owned under (ViewerContext.own_labels;
    # open_position keys a working list by its wrapper's owner text). Each list found is shown once. Only where
    # no position stands at all does one absent position say she has none, so the section still goes on to the
    # backlog; beside the agents' positions nothing is added for a list not found (an inactive agent viewer's
    # page stays as it was). Whether its words may be shown is still the one visible() call.
    own_labels = ([label for label in getattr(viewer, "own_labels", None) or [] if label not in positions]
                  if getattr(viewer, "_viewer", None) is not None else [])
    if own_labels:
        asked = [(label, list_rows.open_position(studio_root, label)) for label in own_labels]
        found = {}
        for label, position in asked:
            if position["outcome"] != "absent" and position.get("uid") not in [p.get("uid") for p in found.values()]:
                found[label] = position
        positions.update(found or ({} if positions else dict(asked[:1])))
    loaded_events = getattr(viewer, 'events', None)
    recorded_events = (loaded_events if loaded_events is not None else work_view.load_events(studio_root)).get('events', [])
    names = set()
    basis_sources = {}
    records = list_rows._Records(studio_root)
    inbox = list_rows.inbox_project_uid(studio_root)
    for position in positions.values():
        if position.get("uid"):
            names.add(position["uid"])
        for row in position["rows"]:
            record_uid = row.get("item_record")
            sources = ({record_uid, *list_rows.judgment_scope(
                studio_root, record_uid, row.get("item_depends_on"), records=records, exclude=inbox)}
                if record_uid else set())
            if record_uid:
                # A dependency's facts still contribute even when its UID is
                # excluded from judgment scope (for example the inbox project).
                sources.update(list_rows.dependency_uids(row.get("item_depends_on"))[0])
            basis_sources[id(row)] = sources
            names.update(sources)
    visible = viewer.visible(names)
    if visible is None:
        # Lists are governed records too. Without a resolved caller there is
        # no permission to show their words, counts or read-failure metadata.
        return ("<p class='warn'>Working-list contents and record facts withheld: "
                "viewer visibility is unavailable. Render with an authorized viewer.</p>" + source_note)
    for agent, position in positions.items():
        outcome = position["outcome"]
        head = f"<h3 class='grouph'>{html.escape(agent)}"
        if outcome == "absent":
            parts.append(head + " <span class='dim'>— no working list</span></h3>")
            continue
        if not position.get("uid") or position["uid"] not in visible:
            parts.append(head + " <span class='dim'>— working list not visible to this viewer</span></h3>")
            continue
        if outcome == "unreadable":
            viewer.failed_sources = True
            parts.append(head + f" <span class='warn'>— working list {html.escape(str(position.get('uid')))} "
                                f"UNAVAILABLE: it exists and could not be read "
                                f"({html.escape(str(position.get('reason') or ''))})</span></h3>")
            continue
        parts.append(head + f" <span class='dim'>({position['open_count']} open · list "
                            f"<code>{html.escape(str(position['uid']))}</code>)</span></h3>")
        if not position["rows"]:
            parts.append("<p class='dim'>— nothing open on this list; its finished rows are its history —</p>")
            continue
        parts.append("<table><tr><th>Row</th><th>Next</th><th>Why</th><th>Record (live)</th>"
                     "<th>Basis</th><th>Provenance</th></tr>")
        for row in position["rows"]:
            record_uid = row.get("item_record")
            if not record_uid:
                record_cell = "<span class='dim'>no record</span>"
            elif visible is None or record_uid not in visible:
                record_cell = (f"<span class='dim'>"
                               f"{'facts withheld' if visible is None else 'not visible to this viewer'}</span>")
            else:
                if records.front(record_uid).get('_read') == 'unreadable':
                    viewer.failed_sources = True
                live = live_record(record_uid, studio_root)
                closed = " <span class='closed'>record closed; row still open</span>" if row.get("record_closed") else ""
                record_cell = (f"{_link(live, out_dir)} <span class='dim'>{html.escape(live.status or '')}</span>"
                               + closed)
            if basis_sources[id(row)].issubset(visible):
                state = row.get("basis_state") or "none"
                basis = f"<span class='{_BASIS_CLASS.get(state, 'dim')}'>{html.escape(state)}</span>"
                if state in ("stale", "unconfirmed") and row.get("basis_changes"):
                    basis += "<br><span class='dim'>" + "<br>".join(
                        html.escape(str(c)) for c in row["basis_changes"]) + "</span>"
            else:
                basis = "<span class='dim'>basis withheld: contributing records are not visible</span>"
            provenance = (_provenance_text(row.get("provenance") or {})
                          if not record_uid or record_uid in visible else
                          "<span class='dim'>provenance withheld: record is not visible</span>")
            if not record_uid or record_uid in visible:
                event_uid = (row.get('provenance') or {}).get('event')
                provenance += work_view.event_source_link(studio_root, event_uid, out_dir, recorded_events)
            parts.append(
                f"<tr {work_view.row_attributes(agent, row.get('item_status'), record_uid if record_uid in visible and record_uid in (selection or {}).get('members', []) else '')}><td><code>{html.escape(str(row.get('item_id')))}</code></td>"
                f"<td>{html.escape(str(row.get('item_text') or ''))}</td>"
                f"<td class='dim'>{html.escape(str(row.get('item_why') or ''))}</td>"
                f"<td>{record_cell}</td><td>{basis}</td>"
                f"<td><details><summary>Evidence</summary>{provenance}</details></td></tr>")
        parts.append("</table>")
    if selection is not None and selection.get("state") == "selected":
        # C5 first delivery: release coverage joins THESE positions (open_position
        # per active agent, already computed above) to the selected population.
        parts.append(work_view.coverage_block(studio_root, positions, selection,
                                              viewer, out_dir))
    if not positions:
        return f"<p class='dim'>{html.escape(section.get('null_result', '—'))}</p>" + source_note
    parts.append(source_note)
    backlog = list(work_population(studio_root))
    allowed_backlog = viewer.visible([uid for uid, _fm, _path in backlog])
    if allowed_backlog is not None:
        links = [f"<li>{_link(LiveRecord(uid, title=str(fm.get('title') or uid), path=path), out_dir)}</li>"
                 for uid, fm, path in backlog if uid in allowed_backlog]
        parts.append("<details><summary>Whole-Studio backlog — drill-down</summary>"
                     "<p class='dim'>Open source records; the working positions above remain the next-action view.</p><ul>"
                     + ''.join(links) + '</ul></details>')
    return "".join(parts)


def render_unknown(section, out_dir) -> str:
    """A tuple this renderer does not know. Warn, and show it plainly.

    The documented safe default: name the tuple so it can be corrected, and
    render nothing rather than guess a join -- but never silently omit the
    section, which would hide that the definition and the renderer disagree.
    """
    return (
        "<p class='warn'><b>Unrecognised section.</b> Its "
        "(query, render, columns) tuple matches no known role, so this "
        "renderer cannot say what to join. The section is shown so the "
        "disagreement is visible rather than hidden.<br>"
        f"query: <code>{html.escape(str(section.get('query', '')))}</code><br>"
        f"render: <code>{html.escape(str(section.get('render', '')))}</code><br>"
        f"columns: <code>{html.escape(str(section.get('columns', [])))}</code></p>")


def load_definition(studio_root: Path, name: str = "release-board", viewer=None) -> tuple[dict, str]:
    """The governed board definition called `name`, else its shipped default."""
    if name not in DEFINITIONS:
        raise SystemExit(f"ERROR: no board definition {name!r}; known: {', '.join(sorted(DEFINITIONS))}")
    files = studio_root / "vault" / "files"
    if files.is_dir():
        for path in sorted(files.glob("*.md")):
            try:
                head = path.read_text(encoding="utf-8", errors="replace")[:2048]
            except OSError:
                continue
            if "type: board-definition" not in head or name not in head:
                continue
            try:
                fm = R._split_frontmatter(
                    path.read_text(encoding="utf-8", errors="replace"))
            except R.UnreadableRoadmap:
                continue
            if str(fm.get("name", "")).strip() == name and fm.get("sections"):
                if viewer is not None:
                    uid = fm.get('uid')
                    allowed = viewer.visible([uid]) if uid else None
                    if allowed is None or uid not in allowed:
                        continue
                #: Studio-relative, never absolute. This string is rendered into the
                #: board's provenance footer, and the board is rendered INSIDE the box
                #: at build time — an absolute path here stamps the build machine's
                #: filesystem into what ships. Caught 2026-09-11 (talos-t68) when the
                #: first governed definition made the footer read
                #: the authoring studio's own absolute path followed by
                #: "/vault/files/...". That literal path is deliberately NOT written
                #: out here: this file is in the box walk's REQUIRED_IN_BOX, whose
                #: leak check greps for machine-root prefixes and cannot tell a
                #: comment from a leak -- nor should it have to. Falls back to the absolute
                #: form only if the path somehow lies outside the studio root.
                try:
                    return fm, str(path.relative_to(studio_root))
                except ValueError:
                    return fm, str(path)
    return DEFINITIONS[name][0], f"shipped default (no governed {name} found)"


def _ensure_local_folder(out_dir: Path) -> None:
    """`boards/local/` holds the user's reading surface, which commits and syncs like every other board;
    its own .gitignore (tracked) keeps only this machine's working state out of git (LOCAL_GITIGNORE)."""
    gitignore = out_dir / ".gitignore"
    if not gitignore.is_file() or gitignore.read_text(encoding="utf-8") != LOCAL_GITIGNORE:
        work_view.atomic_text(gitignore, LOCAL_GITIGNORE)


def _render_document(studio_root: Path | str = None, out_path: Path | str = None, *,
           definition_name: str = "release-board", as_agent: str | None = None,
           release_plan: str | None = None, days: int = work_view.DEFAULT_DAYS,
           work_viewer=None, prepared_definition=None, spelled_root: Path | str | None = None):
    studio_root = Path(studio_root) if studio_root else Path(__file__).resolve().parents[2]
    out_path = Path(out_path) if out_path else studio_root / DEFINITIONS.get(
        definition_name, DEFINITIONS["release-board"])[1]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_dir = out_path.parent
    if definition_name == "work-view" and work_view.managed_path(studio_root, out_path):
        _ensure_local_folder(studio_root / 'boards/local')

    definition, definition_origin = (prepared_definition or
                                    load_definition(studio_root, definition_name, work_viewer))
    roles = [role_of(section) for section in definition.get("sections") or []]
    needs_roadmap = any(role in (ROLE_HORIZON, ROLE_PLACED, ROLE_UNGROOMED, ROLE_OFFROAD, ROLE_UNKNOWN)
                        for role in roles)
    # The work view names no roadmap section, so it never selects (or warns about) one.
    selection = R.select_active_roadmap(studio_root) if needs_roadmap else None
    roadmap = selection.roadmap if selection else None
    work_roles = (ROLE_WHATS_NEXT, ROLE_DIRECTION, ROLE_RECENT_WORK)
    viewer = (work_viewer or ViewerContext(studio_root, as_agent or os.environ.get("TROPO_AGENT"))
              if any(role in work_roles for role in roles) else None)
    # C5 f01537d0e510: the selected release backs direction, coverage and history.
    # It is resolved ONCE (live front matter, the viewer projection) and a missing,
    # unreadable or invisible plan becomes an explicit no-release-selected state —
    # never an empty successful release, and never a guessed version.
    release_selection = (work_view.selected_release(studio_root, release_plan,
                                                    viewer.visible if viewer else None)
                         if viewer is not None else None)

    page = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>{html.escape(str(definition.get('title') or 'The release board'))}</title>",
        work_view.WORK_STYLE if definition_name == 'work-view' else f"<link rel='stylesheet' href='{STYLESHEET_HREF}'>",
        "</head><body>",
        f"<h1>{html.escape(str(definition.get('title') or 'The release board'))}</h1>",
    ]
    if definition_name == 'work-view':
        page.append(work_view.filter_controls())
    # The viewer projection is asked while the sections render, so its refusal banner goes in here afterwards.
    banner_at = len(page)
    if roadmap is not None:
        page.append(f"<p class='meta'>{html.escape(roadmap.title)} · "
                    f"<code>{html.escape(roadmap.uid)}</code></p>")
    for warning in (selection.warnings if selection else []):
        page.append(f"<p class='warn'>⚠ {html.escape(warning)}</p>")

    seen_roles: dict[str, int] = {}
    for section in definition.get("sections") or []:
        role = role_of(section)
        title = str(section.get("title") or role)
        seen_roles[role] = seen_roles.get(role, 0) + 1
        note = ""
        if role != ROLE_UNKNOWN and seen_roles[role] > 1:
            note = ("<span class='warn'>⚠ duplicate role: a second section "
                    "carries this exact (query, render, columns) tuple.</span>")
        if role == ROLE_HORIZON:
            body = render_horizon(roadmap, section, out_dir)
        elif role == ROLE_PLACED:
            body = render_placed(roadmap, section, studio_root, out_dir)
        elif role == ROLE_UNGROOMED:
            body = render_ungroomed(roadmap, section, studio_root, out_dir)
        elif role == ROLE_OFFROAD:
            body = render_offroad(roadmap, section, studio_root, out_dir)
        elif role == ROLE_WHATS_NEXT:
            body = render_whats_next(section, studio_root, out_dir, viewer, release_selection)
        elif role == ROLE_DIRECTION:
            body = work_view.render_direction(section, studio_root, out_dir,
                                              release_selection or {"state": "none"}, viewer)
        elif role == ROLE_RECENT_WORK:
            body = work_view.render_recent_work(section, studio_root, out_dir,
                                                release_selection or {"state": "none"},
                                                viewer, days)
        else:
            body = render_unknown(section, out_dir)
        page.append(_section(title, body, note=note))
    banner = refusal_banner(viewer) if viewer is not None else ""
    if banner:
        page.insert(banner_at, banner)

    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    if definition_name == 'work-view':
        page.append(work_view.freshness(studio_root, stamp))
        page.append('<script>' + work_view.FILTER_SCRIPT + '</script>')
    page.append(
        f"<p class='meta' {FOOTER_MARKER}='utc'>Rendered {stamp} by "
        f"<code>tropo-render-roadmap.py</code> from "
        f"{html.escape(definition_origin)}. This board is RENDERED — rerun to "
        f"refresh.</p></body></html>")

    # Task f01523e2dd0a part 2: the page names no machine (a home directory is ~, the Studio's root is .).
    document = work_view.portable_paths("\n".join(page), studio_root, spelled_root)
    if definition_name == 'work-view':
        return document
    out_path.write_text(document, encoding="utf-8")
    return out_path


def render(studio_root=None, out_path=None, *, definition_name='release-board',
           as_agent=None, release_plan=None, days=work_view.DEFAULT_DAYS, not_integrated=False,
           request_context=None, spelled_root=None):
    if definition_name == RELEASE_PAGE:
        # One board to one path is not what a release page is: each plan has its own page.
        raise ValueError('release pages are plan-keyed under boards/releases; render them with '
                         '--refresh-releases [--plan UID] (refresh_release_pages)')
    root = (Path(studio_root) if studio_root else Path(__file__).resolve().parents[2]).resolve()
    # The root is resolved for every containment check below, which throws away the spelling the caller used. The page
    # pass needs that spelling (a row may name the Studio the way its author reached it), so it travels separately
    # (Metis review 312).
    spelled = spelled_root or (Path(os.path.abspath(studio_root)) if studio_root else None)
    if definition_name != 'work-view':
        return _render_document(root, out_path, definition_name=definition_name,
                                as_agent=as_agent, release_plan=release_plan, days=days, spelled_root=spelled)
    # The default is DEFINITIONS' own (it was a second literal, so the declared one was read by nothing here and a
    # mutation of it could not fail: f015dacf0b1b's "render-into-roadmap" miss).
    out = (Path(out_path) if out_path else root / DEFINITIONS['work-view'][1]).absolute()
    lexical = root / 'boards/local'
    if out.is_relative_to(lexical) and not work_view.managed_path(root, out):
        raise ValueError('managed output symlink escapes boards/local')
    out = out.resolve()
    viewer = ViewerContext(root, as_agent or os.environ.get('TROPO_AGENT'))
    saved = request_context if request_context is not None else work_view.read_json(root / 'boards/local/work-request.json')
    identity = dict(principal=getattr(viewer._viewer, 'principal_uid', None),
                    release=release_plan, days=days, output=str(out),
                    definition='work-view', schema=work_view.SCHEMA,
                    definition_source='shipped:work-view')
    prior = saved.get('identity')
    if isinstance(prior, dict) and all(prior.get(k) == v for k, v in identity.items() if k != 'definition_source'):
        identity['definition_source'] = prior.get('definition_source')
    def build():
        # Recheck a selected source on refresh; a broken source is not a new
        # successful page. Initial unavailable selections remain readable.
        prepared = load_definition(root, 'work-view', viewer)
        identity['definition_source'] = prepared[0].get('uid') or 'shipped:work-view'
        same_request = saved.get('identity') == identity
        if not_integrated:
            raise work_view.RefreshNotIntegrated('fetch succeeded; local checkout not integrated')
        selection = work_view.selected_release(root, release_plan, viewer.visible)
        if same_request and release_plan in saved.get('sources', []) and selection['state'] != 'selected':
            raise ValueError('selected release unavailable for current viewer')
        viewer.events = work_view.load_events(root)
        if same_request and viewer.events['status'] != 'ok':
            raise ValueError('event recording unavailable')
        document = _render_document(root, out, definition_name=definition_name,
                                    as_agent=as_agent, release_plan=release_plan, days=days,
                                    work_viewer=viewer, prepared_definition=prepared, spelled_root=spelled)
        if same_request and viewer.failed_sources:
            raise ValueError('a contributing source could not be read')
        return document
    published = work_view.publish(root, out, identity, viewer, build, expected=saved)
    for line in refusal_lines(viewer):          # the banner, in the command's output as on the page
        print(f"work-view: {line}")
    return published


def refresh_work_view(root, fetched=False, not_integrated=False):
    spelled = Path(os.path.abspath(root))        # as the caller reached the Studio; `root` below is resolved
    root = Path(root).resolve()
    # Validate the boundary before every branch, including corrupt/missing
    # context without a fetch. Failure handling must not follow an escaped link.
    if (root / 'boards/local').resolve() != root / 'boards/local':
        raise ValueError('managed context symlink escape')
    path = root / 'boards/local/work-request.json'
    saved = work_view.read_json(path)
    if saved == {'unconfigured': True}:
        print('work-view: no view configured')
        return None
    if not saved:
        if path.exists() or (root / 'boards/local/work.html').exists():
            # Never leave an unbound body displayed as current after corruption.
            with work_view.publication_guard(root, saved):
                work_view.atomic_text(root / 'boards/local/work.html', '<h1>Work view unavailable</h1><p>Saved request is corrupt; prior content withheld.</p>')
            raise ValueError('saved work-view request unavailable')
        print('work-view: no view configured')
        return None
    identity = saved.get('identity')
    identity = identity if isinstance(identity, dict) else {}
    output = identity.get('output')
    out = Path(output) if isinstance(output, str) and output else root / 'boards/local/work.html'
    digest = saved.get('digest')
    sources = saved.get('sources')
    valid = (identity.get('schema') == work_view.SCHEMA
             and identity.get('definition') == 'work-view'
             and isinstance(identity.get('principal'), str) and bool(identity['principal'])
             and isinstance(identity.get('definition_source'), str) and bool(identity['definition_source'])
             and 'release' in identity and (identity['release'] is None or
                 isinstance(identity['release'], str) and bool(identity['release']))
             and type(identity.get('days')) is int and identity['days'] > 0
             and isinstance(saved.get('as_agent'), str) and bool(saved['as_agent'])
             and isinstance(output, str) and out.is_absolute() and out == out.resolve()
             and work_view.managed_path(root, out)
             and isinstance(sources, list) and all(isinstance(uid, str) and uid for uid in sources)
             and isinstance(digest, str) and len(digest) == 64
             and all(character in '0123456789abcdef' for character in digest))
    if not valid:
        with work_view.publication_guard(root, saved):
            for candidate in {out, root / 'boards/local/work.html'}:
                if work_view.managed_path(root, candidate):
                    work_view.atomic_text(candidate, '<h1>Work view unavailable</h1><p>Saved request is invalid; prior content withheld.</p>')
        raise ValueError('saved work-view request invalid')
    if fetched:
        work_view.atomic_text(root / 'boards/local/work-fetch.json', __import__('json').dumps({
            'at': _dt.datetime.now(_dt.timezone.utc).isoformat(),
            'tip': work_view.git_fact(root, 'rev-parse', 'refs/remotes/origin/main')}))
    return render(root, out, definition_name='work-view', as_agent=saved.get('as_agent'),
                  release_plan=identity.get('release'), days=identity['days'], not_integrated=not_integrated,
                  request_context=saved, spelled_root=spelled)


def detach_refresh(root, fetched=False, not_integrated=False):
    import subprocess
    spelled = Path(os.path.abspath(root))        # the worker is told the Studio as the caller reached it
    root = Path(root).resolve()
    local = root / 'boards/local'
    if local.resolve() != local:
        raise ValueError('managed context symlink escape')
    saved = work_view.read_json(local / 'work-request.json')
    if not (local / 'work-request.json').exists() or saved == {'unconfigured': True}:
        print('work-view: no view configured')
        return None
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--studio-root', str(spelled),
               '--refresh-work-view', '--background-worker']
    if fetched:
        command.append('--fetch-succeeded')
    if not_integrated:
        command.append('--not-integrated')
    log_path = local / 'work-refresh.log'
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'a') as log:
        child = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=log, start_new_session=True, close_fds=True)
    print(f'work-view: refresh scheduled (pid {child.pid}); outcome in boards/local/work-refresh-status.json and page')
    return None


def strip_render_clock(document: str) -> str:
    """Remove ONLY the footer timestamp line, for determinism comparisons.

    The contract is precise about this: compare repeated output "after
    excluding exactly that footer timestamp, not the whole document's dynamic
    content". Excluding more would let real nondeterminism hide.
    """
    return "\n".join(line for line in document.splitlines()
                     if FOOTER_MARKER not in line)


def refresh_release_pages(root, *, plans=(), touched=()) -> int:
    """`--refresh-releases` (dev-spec f015075f4be2): the release pages, through the adapter.

    `--plan UID` (repeatable) is the repair command every non-current page names: it
    re-renders those plans whatever their fingerprint, every plan when none is named.
    `--touched UID ...` is an after-write refresh for the named records (the cockpit's
    call, B9): only the pages they affect, and nothing when their fingerprints are
    unchanged. One stdout line per page the call reached; the adapter's own line goes to
    stderr. Exit 0 when the call ran and no page it reached is left stale, unavailable or
    unknown (`unconfigured` is the honest page of an undeclared audience, not a failure);
    else 1."""
    if _release_pages is None:
        print(f"release pages: not refreshed: the adapter could not be loaded ({_RELEASE_PAGES_ERROR})",
              file=sys.stderr)
        return 1
    if touched:
        result = _release_pages.refresh_after_write(root, list(touched), gesture="cli")
    else:
        result = _release_pages.refresh_plans(root, list(plans) or None, gesture="repair")
    if result.refused or result.error:
        return 1
    for plan_uid, outcome in sorted(result.plans.items()):
        page = (work_view.RELEASES_RELATIVE / f"{plan_uid}.html").as_posix()
        note = "written" if outcome.wrote else "unchanged"
        if outcome.state == "unknown" and outcome.reason:
            note = outcome.reason
        print(f"release page: {page} {outcome.state} ({note})")
    if not result.plans:
        print("release pages: no page affected" if touched else "release pages: no release plan")
    failed = [o for o in result.plans.values() if o.state in ("stale", "unavailable", "unknown")]
    return 1 if failed else 0


def releases_status(root) -> int:
    """`--releases-status` (AC7): per plan, the page, its state, the failed fingerprint and
    the repair command. Read-only (it reads the sidecars), deterministic, exit 0."""
    if _release_pages is None:
        print(f"release pages: status unavailable: the adapter could not be loaded ({_RELEASE_PAGES_ERROR})")
        return 0
    try:
        states = _release_pages.release_states(root)
    except Exception as error:  # noqa: BLE001 - a status that cannot read says so, and is still exit 0
        print(f"release pages: status unavailable ({type(error).__name__}: {error})")
        return 0
    if not states:
        print("release pages: none")
        return 0
    counts: dict = {}
    for entry in states:
        counts[entry.get("state") or "unknown"] = counts.get(entry.get("state") or "unknown", 0) + 1
    print(f"release pages: {len(states)} ("
          + ", ".join(f"{n} {state}" for state, n in sorted(counts.items())) + ")")
    for entry in states:
        current = entry.get("state") == "current"
        failed = "-" if current else (entry.get("fingerprint") or "none")
        repair = "-" if current else (entry.get("repair") or work_view.release_repair(entry["plan_uid"]))
        print(f"{entry['plan_uid']}  {Path(entry['page']).as_posix()}  {entry.get('state') or 'unknown'}"
              f"  failed fingerprint: {failed}  repair: {repair}")
        if not current and entry.get("failure"):
            print(f"    failure: {entry['failure']}")
    return 0


def _positive_days(value: str) -> int:
    """--days N: a positive integer (AC1). Zero or negative is refused, not clamped."""
    try:
        days = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not an integer")
    if days < 1:
        raise argparse.ArgumentTypeError(f"{days} is not a positive number of days")
    return days


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tropo-render-roadmap.py")
    parser.add_argument("--studio-root", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument('--refresh-work-view', action='store_true')
    parser.add_argument('--fetch-succeeded', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--detach-refresh', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--background-worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--not-integrated', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument("--definition", default="release-board", choices=sorted(DEFINITIONS),
                        help="which board: release-board (boards/roadmap.html, the default), "
                             "work-view (boards/local/work.html, rendered on read; it commits and "
                             "syncs like every other board, and names no machine's paths), or "
                             "release-page (one page per release plan, boards/releases/<plan-uid>.html; "
                             "the same as --refresh-releases, with --release-plan as its --plan)")
    parser.add_argument("--refresh-releases", action="store_true",
                        help="re-render the release pages: every plan, the --plan ones (the repair "
                             "command each non-current page names), or those the --touched records affect")
    parser.add_argument("--plan", action="append", default=[], metavar="UID",
                        help="with --refresh-releases: one release plan to re-render (repeatable)")
    parser.add_argument("--touched", nargs="+", action="extend", default=[], metavar="UID",
                        help="with --refresh-releases: records just written; only the pages they affect")
    parser.add_argument("--releases-status", action="store_true",
                        help="read-only: each release page's path, state, failed fingerprint and repair command")
    parser.add_argument("--as", dest="as_agent", default=None,
                        help="the viewer the work view is rendered for; else TROPO_AGENT")
    parser.add_argument("--release-plan", default=None,
                        help="the release plan UID the work view's direction, coverage and "
                             "history sections are about; a missing, unreadable or invisible "
                             "plan renders an explicit no-release-selected state")
    parser.add_argument("--days", type=_positive_days, default=work_view.DEFAULT_DAYS,
                        help=f"the history window in days (positive integer, default "
                             f"{work_view.DEFAULT_DAYS})")
    args = parser.parse_args(argv)
    release_mode = args.refresh_releases or args.definition == RELEASE_PAGE
    if args.releases_status and (release_mode or args.plan or args.touched):
        parser.error("--releases-status reads; it takes no --refresh-releases, --plan or --touched")
    if (args.plan or args.touched) and not release_mode:
        parser.error("--plan and --touched go with --refresh-releases")
    if args.plan and args.touched:
        parser.error("--refresh-releases takes --plan (the repair) or --touched (after a write), not both")
    if (release_mode or args.releases_status) and (args.out or args.refresh_work_view):
        parser.error("release pages are plan-keyed under boards/releases; --out and --refresh-work-view do not apply")
    if args.releases_status:
        return releases_status(args.studio_root or Path(__file__).resolve().parents[2])
    if release_mode:
        plans = list(args.plan) + ([args.release_plan] if args.release_plan else [])
        return refresh_release_pages(args.studio_root or Path(__file__).resolve().parents[2],
                                     plans=plans, touched=args.touched)
    try:
        root = args.studio_root or Path(__file__).resolve().parents[2]
        if args.refresh_work_view:
            refresh = lambda: refresh_work_view(root, args.fetch_succeeded, args.not_integrated)
            path = (detach_refresh(root, args.fetch_succeeded, args.not_integrated) if args.detach_refresh else
                    work_view.background_refresh(root, refresh) if args.background_worker else refresh())
        else:
            path = render(root, args.out, definition_name=args.definition,
                          as_agent=args.as_agent, release_plan=args.release_plan, days=args.days)
    except Exception as error:
        label = 'work-view refresh' if args.refresh_work_view or args.definition == 'work-view' else 'release-board render'
        print(f'{label} failed: {type(error).__name__}: {error}', file=sys.stderr)
        return 1
    if path is not None:
        print(f"board: {path}")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
