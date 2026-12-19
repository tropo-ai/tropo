#!/usr/bin/env python3
"""
---
uid: 81e168d6
name: render-boards
type: tool
status: active
owner: vela
domain: "render-boards.py — render board.md files from board-definition + substrate."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/81e168d6.py"
script_path: vault/tools/81e168d6.py
spawnable_by:
  - all-executives
input:
  type: object
  description: "See tool usage for argument details"
created: 2026-05-27
created_by: talos-t10
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
---
"""

"""render-boards.py — render board.md files from board-definition + substrate.

Authored 2026-05-16 by Argus A67 per v1.35.0 design spec d2f8c194 Q26α.

Composes with rebuild-vault.py (invoked as a new step in the rebuild pipeline).
Reads `type: board-definition` entries + `type: project` entries with
`status_board:` bindings (or kernel default project-board for projects without
explicit binding); evaluates each board's sections against the substrate;
renders board.md to disk at `00-tropo-nav/00-tropo-active/<project-slug>/board.md`.

v1.35.0 minimal implementation:
    - Supports Hello Tropo's bound project-board (kernel default at UID c72f1a85)
    - Renders 4 sections: Open Tasks; Sub-Projects/Workstreams; Documents/Decisions; Task Status Summary
    - Walks `member_of:` transitively (subtree recursion semantics per board-definition.capsule)
    - Writes to canonical 00-tropo-nav/00-tropo-active/<slug>/board.md

v1.35.5 enrichment defers: full prose-query parser; full render-enum coverage
(tree; list-with-links; grouped tables); multi-project board rollups;
board-snapshot.capsule frozen-in-time views.

Usage:
    python3 .tropo/scripts/render-boards.py [--apply]
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from urllib.parse import quote
from pathlib import Path

import yaml

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
# f0154d5d9753 (argus-a187, 2026-09-19): "is this task open?" is answered by the one
# shared reader. This file hand-wrote it twice: it required `state == "active"`, so the
# 875 records with no state dropped off the board, and it left `retired`,
# `superseded`, `complete` and `recycled` open.
from lib.open_work import is_closed, is_open  # noqa: E402

VAULT_ROOT = Path(__file__).resolve().parents[2]
VAULT_FILES = VAULT_ROOT / "vault" / "files"
INDEX_PATH = VAULT_ROOT / "vault" / "00-index.jsonl"
NAV_ACTIVE = VAULT_ROOT / "00-tropo-nav" / "00-tropo-active"
KERNEL_PROJECT_BOARD_UID = "c72f1a85"

PRESERVED = "<!-- tropo:board:preserved -->"


def source_index(root):
    """Read current source, including uncommitted and slug-named records."""
    from lib.governed_path import (resolve_governed_path, parse_anchored_uid, GovernedListing,
                                  AmbiguousGovernedPath, UnsafeGovernedPath, FrontmatterTooLong)
    found = {}
    listing = GovernedListing(root)
    for path in sorted((root / "vault/files").glob("*.md")):
        parsed = parse_anchored_uid(path.name)
        if not parsed:
            continue
        uid = parsed[1]
        try:
            resolved = resolve_governed_path(uid, root, listing=listing)
        except (AmbiguousGovernedPath, UnsafeGovernedPath, FrontmatterTooLong, OSError) as exc:
            print("[WARN] project board: skipping ambiguous or invalid source", file=sys.stderr)
            continue
        if resolved:
            data = parse_frontmatter(resolved)
            if str(data.get("uid")) == uid:
                found[uid] = data
    return found


def local_home(root, project):
    """Only a bound, local projects/ folder owns the new surface."""
    path = Path(project.get("original_path") or "")
    if path.parent != Path("projects") or path.name in {"", ".", ".."}:
        return None
    home = root / path
    marker = home / ".tropo-studio/.tropo-folder.md"
    if home.resolve() != home or marker.is_symlink() or marker.parent.is_symlink():
        raise ValueError("linked project home or folder marker")
    metadata = parse_frontmatter(marker)
    if metadata.get("uid") != project["uid"] or metadata.get("type") != "project":
        raise ValueError("project home has no matching governed folder marker")
    return home


def _principals(index, projection):
    """Every reader the board considers: resident principal records, installed group members, and the anonymous
    public reader."""
    principals = {uid for uid, row in index.items() if row.get("type") == "principal"}
    resolver = projection._resolver
    if resolver is not None:
        for group in resolver.active_uids:
            result = resolver.resolve_members(group)
            if not result.ok:
                raise ValueError(str(result.error))
            principals.update(result.value)
    principals.add("project-board-public-reader")
    return sorted(principals)


def _project_readers(projection, project_uid, index):
    """The principals of `_principals` who may see the project: the board's audience."""
    from lib.viewer_projection import Viewer
    readers = []
    for principal in _principals(index, projection):
        result = projection.filter_visible_uids([project_uid], Viewer(principal))
        if not result.ok:
            raise ValueError(str(result.error))
        if project_uid in result.value:
            readers.append(principal)
    return readers


def board_readers(root, project_uid, index):
    """The board's audience as principal uids: the same readers `project_visibility` intersects over."""
    from lib.viewer_projection import ViewerProjection, SourceGraphSource
    projection = ViewerProjection.from_repo_root(root, graph=SourceGraphSource(root))
    readers = _project_readers(projection, project_uid, index)
    if not readers:
        raise ValueError("project audience could not be resolved")
    return readers


def project_visibility(root, project_uid, index):
    """Intersect the REAL viewer projection for every reader of this project.

    Installed group members supplement resident principal records. An anonymous
    reader also participates for public projects; an agent's privileges never
    stand in for the audience of a file shared with other readers.
    """
    from lib.viewer_projection import Viewer, ViewerProjection, SourceGraphSource
    projection = ViewerProjection.from_repo_root(root, graph=SourceGraphSource(root))
    allowed = set(index)
    audience = []
    for principal in _project_readers(projection, project_uid, index):
        viewer = Viewer(principal)
        audience.append(viewer)
        visible = projection.filter_visible_uids(index, viewer)
        if not visible.ok:
            raise ValueError(str(visible.error))
        allowed.intersection_update(visible.value)
    if not audience:
        raise ValueError("project audience could not be resolved")
    from lib.work_graph import membership_segment_allows, work_segment_lattice
    lattice = work_segment_lattice(root)
    allowed = {uid for uid in allowed if membership_segment_allows(index[project_uid], index[uid], root, lattice=lattice)}
    return allowed, projection


def relative_link(folder, target):
    return quote(os.path.relpath(target, folder), safe="/-._~")


def _label(value):
    return str(value or "").replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ").replace("\r", " ")


def write_changed(path, content):
    """Atomic, symlink-safe, and leave mtime alone for an unchanged render."""
    path = Path(path)
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise ValueError(f"linked board destination: {path}")
    data = content.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".board-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(name, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return True


# ---------------------------------------------------------------------------------------------------------------- #
# The decisions section (dev-spec f0152774be54 AC12; "The board")                                                  #
# ---------------------------------------------------------------------------------------------------------------- #

_HASH = re.compile(r"[0-9a-f]{64}")
DECISIONS_HEADING = "## Decisions"


def _flat(value):
    """One line of board text from a row or record value: no line break of any kind (every boundary
    str.splitlines knows, not only \\n and \\r) and no link or tag syntax, so a row cannot forge a heading, a list
    item, a link or the preserved markers."""
    return " ".join(_label(value).splitlines()).strip()


def board_decision_rows(root, project_uid, list_uid, readers):
    """(rows, problem): the project's decision list as EVERY reader of the board may read it, or (None, why not).

    Each reader's rows come through `project_decisions.readable_rows`, the one gate; a row is shown as the
    narrowest of its views (withheld for one reader is withheld on the board). A reader who may not read the list
    at all, a list that cannot be read, or a list that changed between the readers' reads is a problem, said once,
    with no row shown. Read-only."""
    from lib import project_decisions
    from lib.project_check import read_list
    try:
        read_list(root, list_uid)  # a data file that is not there is no empty list (lib/project_check F6)
    except Exception as exc:  # noqa: BLE001 - said on the board, never a failed render
        return None, str(exc)
    merged = None
    for reader in readers:
        try:
            _header, rows = project_decisions.readable_rows(root, reader, list_uid, project_uid=project_uid)
        except project_decisions.DecisionListError:
            return None, "not every reader of this board may read it"
        if merged is None:
            merged = [dict(row) for row in rows]
            continue
        if [str(row.get("item_id")) for row in rows] != [str(row.get("item_id")) for row in merged]:
            return None, "it changed while the board was being read; render the board again"
        merged = [row if "withheld" in row else kept for kept, row in zip(merged, rows)]
    if merged is None:
        return None, "not every reader of this board may read it"
    return [project_decisions._proposal_facts(root, project_decisions._row_view(row) | {
        key: row.get(key) for key in ("item_added_by", "item_added_date", "item_changed_at")})
        for row in merged], None


def _period(row):
    from lib.project_decisions import in_force
    period = in_force(row)
    return f"in force from {_flat(period['from'])} to {_flat(period['to'])}" if period else None


def _evidence(row, cite):
    """The pointer a proposal carries: source title and uid link, line range, the evidence hash and the source's own
    date. Never a word of the cited lines."""
    if row.get("item_evidence_malformed"):
        return "its evidence is malformed (not an evidence object)"
    if row.get("withheld"):
        return f"its evidence is withheld: {_flat(row['withheld'])}"
    evidence = row.get("item_evidence")
    if not isinstance(evidence, dict):
        return "its evidence is malformed (not an evidence object)"
    source, first, last, digest = (evidence.get("source"), evidence.get("first_line"), evidence.get("last_line"),
                                   evidence.get("lines_sha256"))
    from lib import governed_path
    if not (isinstance(source, str) and governed_path.is_governed_uid_shape(source)
            and isinstance(first, int) and isinstance(last, int) and isinstance(digest, str) and _HASH.fullmatch(digest)):
        return "its evidence is malformed (not an evidence object)"
    named = cite(source)
    if named is None:
        return "its source is not available to every reader of this board"
    title, link = named
    shown = f"[{_flat(title)}]({link})" if link else _flat(title)
    dated = f"source date {_flat(row.get('source_date') or 'unknown')} (basis {_flat(row.get('source_date_basis') or 'unknown')})"
    return f"source {shown} `{source}` — lines {first}-{last} — lines sha256 `{digest}` — {dated}"


def _proposal(row, cite, *, against=None, owner=None):
    head = f"proposal {_flat(row.get('item_id'))}"
    if against:
        head += f" against {_flat(against)}"
    if owner:
        head += f" — owner {owner}"
    by = _flat(row.get("item_added_by")) or "unknown"
    when = _flat(row.get("item_added_date"))
    return f"{head} — proposed by {by}" + (f" on {when}" if when else "") + f" — {_evidence(row, cite)}"


def _decision_text(row):
    if row.get("withheld"):
        return f"(withheld: {_flat(row['withheld'])})"
    return _flat(row.get("item_text")) or "(no text)"


def decisions_section(project_uid, list_uid, rows, *, cite, problem=None, list_shown=True):
    """PURE. The board's decisions section (f0152774be54, "The board"; AC12): each accepted decision with its owner
    and in-force period; under it each open proposal as a pointer (who proposed it, the source title and uid link,
    the line range, the evidence hash and the source's own date) and as waiting for the decision's owner; superseded
    and declined rows in a short history, newest first. A proposed new decision (one that replaces nothing, AC20) is
    listed in its own group above the decisions in force, with its owner. A proposal shows none of its own words or
    the cited lines: pointers, never quotes. An empty list prints one line. A project that names no list prints nothing here (the
    decision-check section says how the first record creates it).

    `rows`: as `board_decision_rows` returns them. `cite(uid)`: (title, link or None) for a source every reader of
    the board may see named, else None."""
    if not list_uid:
        return []
    the_list = f"the decision list `{list_uid}`" if list_shown else "the project's decision list"
    out = [DECISIONS_HEADING, ""]
    if problem is not None:
        why = _flat(problem) if list_shown else "it is not available to every reader of this board"
        return out + [f"{the_list[0].upper()}{the_list[1:]} cannot be shown here now ({why}), so no decision is "
                      "listed.", ""]
    if not rows:
        return out + [f"No decisions are recorded in {the_list}.", ""]
    accepted = [row for row in rows if row.get("item_status") == "accepted"]
    in_force = {str(row.get("item_id")) for row in accepted}
    proposals = [row for row in rows if row.get("item_status") == "proposed"]
    # Proposed new decisions (AC20): a proposal that replaces nothing, in its own group above the decisions in force.
    new = [row for row in proposals if not str(row.get("item_relates_to") or "").strip()]
    proposals = [row for row in proposals if row not in new]
    if new:
        out += ["Proposed new decisions, each waiting for its owner to accept or decline it:", ""]
        for row in new:
            owner = _flat(row.get("item_owner")) or "unknown"
            out.append(f"- {_proposal(row, cite, owner=owner)} — waiting for {owner}")
        out.append("")
    out += [f"Decisions in force in {the_list}, each with its owner. An open proposal sits under the decision it "
            "would replace and points at its evidence; its own words are read with "
            f"`python3 vault/tools/tropo-project.py decisions {project_uid} show --as <you>`.", ""]
    for row in accepted:
        line = f"- {_flat(row.get('item_id'))} — {_decision_text(row)} — owner {_flat(row.get('item_owner')) or 'unknown'}"
        out.append(line + (f" — {_period(row)}" if _period(row) else ""))
        owner = _flat(row.get("item_owner")) or "its owner"
        for proposal in proposals:
            if str(proposal.get("item_relates_to") or "") == str(row.get("item_id")):
                out.append(f"  - {_proposal(proposal, cite)} — waiting for {owner}")
    if not accepted:
        out.append("- (no decision is in force)")
    stray = [row for row in proposals if str(row.get("item_relates_to") or "") not in in_force]
    if stray:
        out += ["", "Open proposals under no decision in force:", ""]
        for row in stray:
            target = row.get("item_relates_to")
            owner = _flat(row.get("item_owner")) or "its owner"
            out.append(f"- {_proposal(row, cite, against=target)} — waiting for {owner}")
    history = [row for row in rows if row.get("item_status") in ("superseded", "declined")]
    if history:
        def ended(row):
            return str(row.get("item_superseded_at") or row.get("item_changed_at") or row.get("item_added_date") or "")
        out += ["", "History, newest first:", ""]
        for row in sorted(history, key=ended, reverse=True):
            if row.get("item_status") == "superseded":
                line = (f"- {_flat(row.get('item_id'))} — superseded — {_decision_text(row)} — owner "
                        f"{_flat(row.get('item_owner')) or 'unknown'}")
                out.append(line + (f" — {_period(row)}" if _period(row) else ""))
            else:
                out.append(f"- declined {_proposal(row, cite, against=row.get('item_relates_to'))}")
    out.append("")
    return out


def render_local_board(root, project_uid, *, apply=True):
    from lib.index_surfaces import index_write_lock
    with index_write_lock(Path(root).resolve()):
        return _render_local_board(root, project_uid, apply=apply)


def _render_local_board(root, project_uid, *, apply=True):
    from lib.governed_path import resolve_governed_path
    from lib.original_mark import original_mark
    root = Path(root).resolve()
    index = source_index(root)
    project = index.get(project_uid, {})
    if project.get("type") != "project":
        raise ValueError("board target is not a governed project")
    home = local_home(root, project)
    if home is None:
        raise ValueError("project has no projects/ home")
    target = home / (home.name + "-board.md")
    preserved = "\n\n## Where things stand\n\n\n"
    if target.exists():
        old = target.read_bytes().decode("utf-8")
        if old.count(PRESERVED) != 2:
            raise ValueError("preserved markers missing or malformed; existing board left untouched")
        preserved = old.split(PRESERVED)[1]
    allowed, _ = project_visibility(root, project_uid, index)
    project_path = resolve_governed_path(project_uid, root)
    out = [f"# {_label(project.get('title', project_uid))} — Project Board", "",
           f"[Project record]({relative_link(home, project_path)})", "",
           PRESERVED + preserved + PRESERVED, ""]
    groups = {}
    # Agent identity roots are lifecycle containers, not work subprojects.
    from lib.work_graph import agent_identity_roots
    identity_roots = agent_identity_roots(root)
    walk_index = {uid: row for uid, row in index.items() if uid in allowed and uid not in identity_roots}
    members = subtree_members(project_uid, walk_index)

    def link_to(uid):
        path = resolve_governed_path(uid, root)
        return relative_link(home, path) if path else None

    # The decisions (f0152774be54 AC12) and the decision checks (f01588146fda AC5, AC6, AC11), both for the board's
    # whole audience: `allowed` and the readers it was intersected over. Both sit above the member groups.
    from lib import project_decisions
    from lib.project_check import board_lines
    list_uid = project_decisions.named_list(root, project_uid)
    if list_uid:
        list_shown = list_uid in allowed
        rows, problem = (board_decision_rows(root, project_uid, list_uid, board_readers(root, project_uid, index))
                         if list_shown else (None, "not available"))

        def cite(uid):
            if uid not in allowed or uid not in index:
                return None
            return index[uid].get("title") or uid, link_to(uid)
        out += decisions_section(project_uid, list_uid, rows, cite=cite, problem=problem, list_shown=list_shown)
    # It may move a source whose text has become readable (AC11), through the one pair writer, which takes the index
    # write lock this render already holds: that lock is re-entrant for its owning thread. A pair written whose index
    # row could not follow is drawn as the pair says and reported below; the next render refreshes the row first.
    index_pending = {}
    out += board_lines(root, project_uid, members, visible=lambda uids: set(uids) & allowed, link=link_to, apply=apply,
                       pending=index_pending)
    for uid in members:
        item = index[uid]
        if item.get('revision_state') or item.get('version_role') == 'version':
            continue  # rendered under the working file, never among milestones
        kind = item.get("type", "record")
        group = "Web sources" if item.get("source_url") else {
            "task": "Tasks", "project": "Sub-projects", "project-plan": "Sub-projects",
            "external-artifact": "Imported files", "decision": "Documents and decisions",
            "document": "Documents and decisions", "note": "Documents and decisions",
            "design-brief": "Documents and decisions"}.get(kind, "Other records")
        if kind == "project":
            if item.get("mirror_of"):
                group = "Project folders"
            if Path(item.get("original_path") or "").name == "01-inbox":
                group = "Inbox folders"
        groups.setdefault(group, []).append(item)
    for group in sorted(groups):
        out += [f"## {group}", ""]
        for item in sorted(groups[group], key=lambda r: (str(r.get("title", "")), r["uid"])):
            path = resolve_governed_path(item["uid"], root)
            if not path:
                continue
            record_link = relative_link(home, path)
            title = _label(item.get('title', item['uid']))
            address = item.get("source_url")
            if address and str(address).lower().startswith(("http://", "https://")):
                source_link = quote(str(address), safe=":/?#[]@!$&'*+,;=%")
                line = f"- [{title}]({source_link}) — [record]({record_link})"
            else:
                line = f"- [{title}]({record_link})"
            if item.get("status"):
                line += f" — {_label(item['status'])}"
            if item.get("type") == "external-artifact":
                mark = original_mark(item, root)
                source = item.get("source_path") or item.get("original_path")
                if mark:
                    line += f" — {mark}"
                elif source:
                    original = Path(source)
                    original = original if original.is_absolute() else root / original
                    if original.is_file() and original.resolve().is_relative_to(root):
                        line += f" — [original]({relative_link(home, original)})"
                    elif original.is_file():
                        line += " — original is outside this Studio"
            if item.get("source_url"):
                line += f" — {_label(item['source_url'])} — not checked from here"
            reasons = [r['why'] for r in item.get('relationships') or [] if isinstance(r, dict)
                       and r.get('rel') == 'member_of' and r.get('to') == project_uid and r.get('why')]
            if reasons:
                line += f" — {_label(reasons[-1])}"
            if item.get("type") == "external-artifact" and item.get("version_role") == "milestone":
                # f015d8ac0dc6 Contract 6. The working file is named only through the same `allowed` set as every
                # line: no second audience rule. Its link opens the file itself, else (not on this machine) its record.
                line += f' — milestone "{_label(item.get("milestone_label"))}"'
                working = item.get("derived_from")
                if isinstance(working, str) and working in allowed:
                    found = index[working]
                    link = Path(found.get("source_path") or found.get("original_path") or "")
                    link = link if link.is_absolute() else root / link
                    if not (found.get("type") == "external-artifact" and link.is_file()
                            and link.resolve().is_relative_to(root)):
                        link = resolve_governed_path(working, root)
                    if link:
                        line += f" of [{_label(found.get('title', working))}]({relative_link(home, link)})"
            out.append(line)
            # Decisions are children of the stable working UID. The board's
            # existing whole-file audience projection gates every child/link.
            if item.get('type') == 'external-artifact' and not item.get('version_role') and not item.get('revision_state'):
                for child in sorted((r for r in index.values() if r.get('uid') in allowed),
                                    key=lambda r: (str(r.get('created', '')), r['uid'])):
                    waiting = child.get('revision_state') == 'candidate' and any(
                        r.get('rel') == 'revises' and r.get('to') == item['uid'] for r in child.get('relations', []))
                    earlier = child.get('version_role') == 'version' and child.get('derived_from') == item['uid']
                    if not (waiting or earlier):
                        continue
                    child_path = root / str(child.get('original_path') or '')
                    if not child_path.is_file() or not child_path.resolve().is_relative_to(root):
                        child_path = resolve_governed_path(child['uid'], root)
                    if child_path:
                        kind = 'Waiting candidate' if waiting else 'Earlier version'
                        out.append(f"  - {kind}: [{_label(child.get('title', child['uid']))}]({relative_link(home, child_path)})"
                                   f" — {_label(child.get('created_by') or child.get('owner'))} — {_label(child.get('created'))}")
        out.append("")
    # References belong to the project, not to the cited source's membership.
    # Apply the same whole-file disclosure rule on every fresh render.
    from lib.project_citations import citation_reasons
    citations = citation_reasons(project)
    cited_lines = []
    for uid, why in citations.items():
        if uid not in allowed or uid not in index:
            continue
        path = resolve_governed_path(uid, root)
        if path:
            cited_lines.append(f"- [{_label(index[uid].get('title', uid))}]({relative_link(home, path)}) — {_label(why)}")
    if cited_lines:
        out += ["## Cited context", "", *cited_lines, ""]
    content = "\n".join(out)
    changed = write_changed(target, content) if apply else False
    # Navigation is a pointer, never a duplicate member list.
    slug = slugify(str(project.get("title", project_uid)).split("—")[0].strip())
    nav = root / NAV_BOARD_PREFIX / nav_board_folder(root, slug, project_uid) / "board.md"
    uncommitted = [str(target.relative_to(root))] if changed else []
    if apply:
        if write_changed(nav, f"[Project board]({relative_link(nav.parent, target)})\n"):
            uncommitted.append(str(nav.relative_to(root)))
        raw = project_path.read_bytes().decode("utf-8")
        pointer = f"<!-- tropo:local-board -->\n[Project board]({relative_link(project_path.parent, target)})\n<!-- /tropo:local-board -->"
        pattern = r"<!-- tropo:local-board -->.*?<!-- /tropo:local-board -->"
        if "<!-- tropo:local-board -->" in raw:
            if len(re.findall(pattern, raw, re.S)) != 1:
                raise ValueError("malformed project board pointer")
            updated = re.sub(pattern, lambda _: pointer, raw, flags=re.S)
        else:
            updated = raw.rstrip("\n") + "\n\n" + pointer + "\n"
        if updated != raw:
            # The board is derived output; the project record is governed source.
            # Only the declared transactional writer may place it and its row.
            from lib.project_inbox import _tool
            _tool("tropo-project")._freshen(root, project_uid, {project_path: updated.encode("utf-8")})
            uncommitted.append(str(project_path.relative_to(root)))
    result = {"project_uid": project_uid, "target": str(target.relative_to(root)),
              "lines": len(content.splitlines()), "changed": changed, "uncommitted": uncommitted}
    if index_pending:
        from lib.project_check import IndexPending
        result["index_pending"] = dict(index_pending)
        print(f"[WARN] project board: {IndexPending(index_pending)}; this board shows what the pair says",
              file=sys.stderr)
    return result


def load_index() -> dict:
    """Load 00-index.jsonl into a UID-keyed dict. Each entry has type/title/state/status/member_of/etc."""
    if not INDEX_PATH.exists():
        return {}
    index = {}
    for line in INDEX_PATH.read_text().splitlines():
        try:
            entry = json.loads(line)
            uid = entry.get("uid")
            if uid:
                index[uid] = entry
        except json.JSONDecodeError:
            continue
    return index


def parse_frontmatter(path: Path) -> dict:
    if not path.exists():
        return {}
    content = path.read_text()
    if not content.startswith("---\n"):
        return {}
    end = content.find("\n---\n", 4)
    if end < 0:
        return {}
    try:
        result = yaml.safe_load(content[4:end])
    except yaml.YAMLError:
        return {}
    if not isinstance(result, dict):
        return {}
    from lib.governed_path import identifiers_as_text
    return identifiers_as_text(result, content[4:end])


def slugify(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


#: Where a project's board pointer lives in the active navigation view.
NAV_BOARD_PREFIX = "00-tropo-nav/00-tropo-active/"


def nav_board_folder(root, slug, uid):
    """The folder name for a project's board pointer, inside the Windows path
    budget the navigation generator uses (lib/windows_paths, task f015783af23a).

    A rebuild writes this pointer after the navigation tree, so a long title
    would otherwise recreate a path Windows cannot open. A slug over the room
    keeps its readable start and ends in a digest of the project uid and the
    full slug, so the name is the same at every rebuild and unique per project.
    """
    from lib import windows_paths
    prefix = windows_paths.utf16_units(NAV_BOARD_PREFIX)
    room = min(windows_paths.studio_relative_budget(root) - prefix - len("/board.md"),
               windows_paths.studio_relative_budget(root, is_dir=True) - prefix)
    if windows_paths.utf16_units(slug) <= room:
        return slug
    digest = hashlib.sha256(f"{uid}\0{slug}".encode("utf-8")).hexdigest()[:8]
    return slug[:room - len(digest) - 1].rstrip("-") + "-" + digest


def subtree_members(root_uid: str, index: dict) -> list:
    """Walk member_of: subtree transitively. Returns all UIDs that have root_uid in their member_of (direct or transitive)."""
    found = set()
    frontier = {root_uid}
    while frontier:
        new_frontier = set()
        for uid, entry in index.items():
            if uid in found or uid in frontier:
                continue
            members = entry.get("member_of") or []
            if any(m in frontier for m in members):
                found.add(uid)
                new_frontier.add(uid)
        frontier = new_frontier
    return list(found)


def render_table(title: str, rows: list, columns: list, null_result: str) -> str:
    """Render a markdown table."""
    out = [f"## {title}", ""]
    if not rows:
        out.append(f"*{null_result}*")
        out.append("")
        return "\n".join(out)
    out.append("| " + " | ".join(columns) + " |")
    out.append("|" + "|".join("---" for _ in columns) + "|")
    for row in rows:
        cells = []
        for col in columns:
            val = row.get(col, "")
            if val is None:
                val = ""
            cells.append(str(val).replace("|", "\\|").replace("\n", " "))
        out.append("| " + " | ".join(cells) + " |")
    out.append("")
    return "\n".join(out)


def record_href(uid: str) -> str:
    """The board's link to a record in vault/files, under the name the file has today (v1.106 item 7, task f01566e2bc2a).
    The bare name when the resolver finds nothing or cannot choose, which is what every link said before."""
    name = f"{uid}.md"
    try:
        from lib.governed_path import resolve_governed_path
        found = resolve_governed_path(uid, VAULT_FILES.parent.parent, home="vault/files")
        if found is not None:
            name = found.name
    except Exception:  # noqa: BLE001 - a board never fails over one link
        pass
    return f"../../../vault/files/{name}"


def render_list_with_links(title: str, items: list, null_result: str) -> str:
    out = [f"## {title}", ""]
    if not items:
        out.append(f"*{null_result}*")
        out.append("")
        return "\n".join(out)
    for item in items:
        uid = item.get("uid", "")
        t = item.get("title", uid)
        out.append(f"- [{t}]({record_href(uid)})")
    out.append("")
    return "\n".join(out)


def render_hello_tropo_board(project_uid: str, project_fm: dict, index: dict) -> str:
    """Render the project board for a given project per kernel project-board definition.

    v1.35.0 minimal: 4 sections derived from board-definition c72f1a85 schema +
    walked against the project's member_of subtree.
    """
    title = project_fm.get("title", "Project")
    description = project_fm.get("description", "")
    members = subtree_members(project_uid, index)

    # Categorize members
    open_tasks = []
    sub_projects = []
    documents = []
    task_status_all = []

    for uid in members:
        entry = index.get(uid, {})
        etype = entry.get("type", "")
        state = entry.get("state", "")
        status = entry.get("status", "")
        title_str = entry.get("title") or entry.get("name") or uid
        if etype == "task":
            task_status_all.append({
                "title": title_str,
                "owner": entry.get("owner", ""),
                "status": status,
                "state": state,
                "uid": uid,
            })
            if is_open(entry):
                open_tasks.append({
                    "title": title_str,
                    "owner": entry.get("owner", ""),
                    "status": status,
                    "modified": entry.get("modified", ""),
                    "uid": uid,
                })
        elif etype in ("project", "project-plan"):
            sub_projects.append({"uid": uid, "title": title_str, "type": etype})
        elif etype in ("decision", "design-brief", "note", "document"):
            documents.append({
                "title": title_str,
                "owner": entry.get("owner", ""),
                "modified": entry.get("modified", ""),
                "uid": uid,
            })

    # Build summary stats
    total_tasks = len(task_status_all)
    done_count = sum(1 for t in task_status_all if is_closed(t))
    open_count = sum(1 for t in task_status_all if is_open(t))

    out = [
        f"# {title} — Project Board",
        "",
        f"*{description}*",
        "",
        f"**Project:** [{project_uid}]({record_href(project_uid)})",
        f"**Status board:** kernel default [`project-board`]({record_href(KERNEL_PROJECT_BOARD_UID)})",
        "",
        "## State at a glance",
        "",
        f"- **Total tasks:** {total_tasks}",
        f"- **Completed:** {done_count}",
        f"- **Open / in-flight:** {open_count}",
        f"- **Sub-projects + workstreams:** {len(sub_projects)}",
        f"- **Documents + decisions:** {len(documents)}",
        "",
        render_table("Open Tasks", open_tasks, ["title", "owner", "status", "modified"], "— No open tasks. All work at terminal state. —"),
        render_list_with_links("Sub-Projects + Workstreams", sub_projects, "— No sub-projects. —"),
        render_table("Documents + Decisions", documents, ["title", "owner", "modified"], "— No documents. —"),
        render_table("Task Status Summary", task_status_all, ["title", "owner", "status", "state"], "— No tasks. —"),
        "",
        "---",
        "",
        f"*Rendered by `.tropo/scripts/render-boards.py` (v1.35.0 minimal). Regenerates on every `npm run vault:rebuild` from substrate state.*",
    ]
    return "\n".join(out)


def render_all_boards(apply: bool) -> list:
    """Find every project that belongs on this board and render each.

    A project renders when it EITHER declares `status_board: c72f1a85` explicitly
    OR declares no `status_board:` at all. A project bound to some OTHER board is
    the only thing excluded — which is the filter's actual purpose.

    v1.93 CHANGE (argus-a161, metis-g114-ruled fold (b)). This previously required
    an EXACT match on the kernel board UID, so a project that declared nothing
    rendered nothing. The v1.93 cold-boot walk found the consequence: the operator
    persona created a project by the shipped playbook, opened the board his entire
    use case depends on, and got silence. The UID appeared in NEITHER the shipped
    start-a-project playbook NOR "How Tropo Work Works", so there was no documented
    way to discover it.

    The alternative cure was documenting the constant — telling a customer to paste
    `status_board: c72f1a85`, a vendor kernel UID, into their own project. That is
    the same leak class as stamping our own scope vocabulary onto customer records,
    and it makes an opaque magic value load-bearing for a first-run gesture. The
    behaviour should default to including the customer's work, and `status_board:`
    should be what you set to route a project SOMEWHERE ELSE.

    Absent-means-included is also the non-regressing direction: every project that
    rendered before still renders, because the explicit binding still matches.

    (The pre-v1.93 docstring also promised "projects under tropo-examples /
    well-known parents" would render. The code never implemented that. Removed
    rather than left standing as a false promise.)
    """
    index = load_index()
    rendered = []
    for uid, entry in index.items():
        if entry.get("type") != "project":
            continue
        board = entry.get("status_board")
        if board is not None and board != KERNEL_PROJECT_BOARD_UID:
            continue  # bound to a DIFFERENT board — the one case that excludes
        from lib.governed_path import resolve_governed_path
        try:
            resolved = resolve_governed_path(uid, VAULT_ROOT)
            project_fm = parse_frontmatter(resolved) if resolved else {}
            if project_fm and local_home(VAULT_ROOT, project_fm) is not None:
                rendered.append(render_local_board(VAULT_ROOT, uid, apply=apply))
                continue
        except Exception as exc:
            print(f"[WARN] project board: {uid}: {exc}", file=sys.stderr)
            continue
        # A project without a projects/ home gets a navigation board, read from the
        # file the resolver found above, whatever it is called (v1.106 item 7, task
        # f01566e2bc2a). The bare name is read only when the resolver found nothing,
        # which keeps a bare file whose frontmatter does not carry its uid working as
        # it did. Two files claiming the uid raised above and render no board.
        try:
            project_fm = parse_frontmatter(resolved or VAULT_FILES / f"{uid}.md")
            if not project_fm:
                continue
            title = project_fm.get("title", uid)
            slug = slugify(title.split("—")[0].strip() if "—" in title else title)
            target_dir = NAV_ACTIVE / nav_board_folder(VAULT_ROOT, slug, uid)
            target_path = target_dir / "board.md"
            board_content = render_hello_tropo_board(uid, project_fm, index)
            if apply:
                target_dir.mkdir(parents=True, exist_ok=True)
                target_path.write_text(board_content)
            rendered.append({"project_uid": uid, "target": str(target_path.relative_to(VAULT_ROOT)), "lines": len(board_content.splitlines())})
        except Exception as exc:
            print(f"[WARN] project board: {uid}: {exc}", file=sys.stderr)
    return rendered


def main():
    parser = argparse.ArgumentParser(description="Render project boards from board-definition + substrate.")
    parser.add_argument("--apply", action="store_true", help="Write rendered boards to disk (default: dry-run preview)")
    args = parser.parse_args()

    rendered = render_all_boards(args.apply)
    if args.apply:
        print(f"Rendered {len(rendered)} board(s):")
    else:
        print(f"DRY-RUN — would render {len(rendered)} board(s):")
    for r in rendered:
        print(f"  - {r['target']} ({r['lines']} lines) from project {r['project_uid']}")
    if not rendered:
        print("  (no projects with status_board: c72f1a85 binding found at v1.35.0 minimal scope)")
    sys.exit(0)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run_bare(main, __file__)
    else:
        main()
