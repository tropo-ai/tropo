#!/usr/bin/env python3
"""
---
uid: f015c2b90e47
title: render-roadmap — Tool
name: render-roadmap
type: tool
status: active
owner: talos
domain: "Render boards/roadmap.html from the active roadmap: the declared horizon including empty releases, each release's rows in source order with live record state, ungroomed work, and what carries a label but no row."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-render-roadmap.py [--studio-root PATH]"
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
created: 2026-09-10
created_by: talos-t67
trigger_description: "Reach for this to re-render boards/roadmap.html when the roadmap record was edited directly rather than through the groomer, which re-renders on its own. Reads the governed release-board definition if one exists and falls back to the shipped default otherwise. Every placed record's title, type, status and owner is read LIVE from source at render time, so a row never copies them and a board can only go stale by the age of the render itself."
governance_category: read
writes_scope:
- boards/roadmap.html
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

ROLE_HORIZON = "horizon"
ROLE_PLACED = "placed"
ROLE_UNGROOMED = "ungroomed"
ROLE_OFFROAD = "offroad"
ROLE_UNKNOWN = "unknown"


def _normalize(text: str) -> str:
    return " ".join(str(text or "").split()).casefold().rstrip(".")


#: (query, render, columns) -> role. The tuple IS the identity.
ROLE_TUPLES = {
    (_normalize(ROADMAP_QUERY), "table", ("releases",)): ROLE_HORIZON,
    (_normalize(ROADMAP_QUERY), "table", ("rows",)): ROLE_PLACED,
    (_normalize(WORK_QUERY), "list-with-links", ()): ROLE_UNGROOMED,
    (_normalize(WORK_QUERY), "list", ()): ROLE_OFFROAD,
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


def load_definition(studio_root: Path) -> tuple[dict, str]:
    """The governed `release-board` definition, else the shipped default."""
    files = studio_root / "vault" / "files"
    if files.is_dir():
        for path in sorted(files.glob("*.md")):
            try:
                head = path.read_text(encoding="utf-8", errors="replace")[:2048]
            except OSError:
                continue
            if "type: board-definition" not in head or "release-board" not in head:
                continue
            try:
                fm = R._split_frontmatter(
                    path.read_text(encoding="utf-8", errors="replace"))
            except R.UnreadableRoadmap:
                continue
            if str(fm.get("name", "")).strip() == "release-board" and fm.get("sections"):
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
    return DEFAULT_DEFINITION, "shipped default (no governed release-board found)"


def render(studio_root: Path | str = None, out_path: Path | str = None) -> Path:
    studio_root = Path(studio_root) if studio_root else Path(__file__).resolve().parents[2]
    out_path = Path(out_path) if out_path else studio_root / "boards" / "roadmap.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_dir = out_path.parent

    definition, definition_origin = load_definition(studio_root)
    selection = R.select_active_roadmap(studio_root)
    roadmap = selection.roadmap

    page = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>{html.escape(str(definition.get('title') or 'The release board'))}</title>",
        f"<link rel='stylesheet' href='{STYLESHEET_HREF}'>",
        "</head><body>",
        f"<h1>{html.escape(str(definition.get('title') or 'The release board'))}</h1>",
    ]
    if roadmap is not None:
        page.append(f"<p class='meta'>{html.escape(roadmap.title)} · "
                    f"<code>{html.escape(roadmap.uid)}</code></p>")
    for warning in selection.warnings:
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
        else:
            body = render_unknown(section, out_dir)
        page.append(_section(title, body, note=note))

    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    page.append(
        f"<p class='meta' {FOOTER_MARKER}='utc'>Rendered {stamp} by "
        f"<code>tropo-render-roadmap.py</code> from "
        f"{html.escape(definition_origin)}. This board is RENDERED — rerun to "
        f"refresh.</p></body></html>")

    out_path.write_text("\n".join(page), encoding="utf-8")
    return out_path


def strip_render_clock(document: str) -> str:
    """Remove ONLY the footer timestamp line, for determinism comparisons.

    The contract is precise about this: compare repeated output "after
    excluding exactly that footer timestamp, not the whole document's dynamic
    content". Excluding more would let real nondeterminism hide.
    """
    return "\n".join(line for line in document.splitlines()
                     if FOOTER_MARKER not in line)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tropo-render-roadmap.py")
    parser.add_argument("--studio-root", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    path = render(args.studio_root, args.out)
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
