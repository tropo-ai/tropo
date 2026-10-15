#!/usr/bin/env python3
"""
---
uid: f015a7c41d38
title: roadmap — Tool
name: roadmap
type: tool
status: active
owner: talos
domain: "Place, move and remove work on the Studio's living release horizon. One gesture, no ceremony: no bus event, receipt, activation, pipeline run, lock, approval, status change or placement history."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-roadmap.py {add|move|set|remove|horizon|show|board} [--as ACTOR] [--no-render]"
script_path: vault/tools/tropo-roadmap.py
belt: true
belt_moment: close and release
belt_hint: "Shipping procedure: RELEASING.md at the Studio root."
input:
  type: object
  required:
    - verb
  properties:
    verb:
      type: string
      enum:
        - add
        - move
        - set
        - remove
        - horizon
        - show
        - board
    what:
      type: string
      description: "A record UID, or new free text (add only). Required by add, move, set and remove."
    release:
      type: string
      description: "Target release label (--release, alias --to). add, move and set."
    tier:
      type: string
      enum:
        - core
        - extended
    size:
      type: string
      description: "Declared size on the row. add, move and set."
    builder:
      type: string
      description: "Declared builder on the row. add, move and set."
    note:
      type: string
      description: "Free-text note on the row. add, move and set."
    add:
      type: string
      description: "Release to append to the horizon (horizon only)."
    drop:
      type: string
      description: "Release to drop from the horizon (horizon only)."
    theme:
      type: string
      description: "Theme text for a release (horizon only)."
    actor:
      type: string
      description: "Acting agent (--as). Writing verbs only."
    home:
      type: string
      description: "Explicit local project/pipeline home (--home; add/set only)."
    depends_on:
      type: array
      items: {type: string}
      description: "Explicit dependency UIDs (repeat --depends-on; add/set only)."
    no_render:
      type: boolean
      description: "Skip the board render after committing (--no-render). Writing verbs only."
    studio_root:
      type: string
      description: "Studio root override (--studio-root); defaults to the resolved root."
created: 2026-09-10
created_by: talos-t67
trigger_description: "Reach for this whenever work needs to be placed, moved, resized or taken off a release. It is the only writer of the roadmap record, and it re-renders boards/roadmap.html after every write verb — so a hand edit to the roadmap leaves the board stale until `board` runs. Use `show` to read the horizon with live record state, `board` to re-render after someone edited the record directly. Placement is one gesture with no ceremony: no event, receipt, activation, run, lock or approval."
governance_category: update
writes_scope:
- vault/files/<roadmap>.md
- vault/files/<placed record>.md (target_release and explicit home/dependencies, editable records)
- boards/roadmap.html
- boards/releases/ (the release plans' pages a gesture affects, through lib/release_board_refresh)
governed_by: 8dd772a0
schema_version: 2
refs:
- f015bc9a82a5
- f0152eaf5662
---

The roadmap groomer.

Implements R1 development contract `f015bc9a82a5` §4 against roadmap capsule
`f0152eaf5662`. Populations, normalization, active selection and the
closed/protected predicates all come from `lib/roadmap.py`; this tool holds no
private copy of any of them, which is the contract's binding rule for the
shared reader.

Two rules shape almost every decision below:

**Placement is reversible judgment.** A judgment failure -- an ambiguous
title, a record that does not resolve, a missing first-use prerequisite --
explains itself and exits 0 having written nothing. Only genuine I/O or
transaction failure returns non-zero. A planning tool that refuses loudly at
exit 1 teaches people to stop planning.

**One gesture, one transaction.** Creating a task, appending its row and
writing its label happen inside a single `freshen_many` call, so a failure
half way through restores every surface together rather than leaving an
orphan record with no row.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import contextlib
import re
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import roadmap as R  # noqa: E402
from lib.governed_path import (  # noqa: E402
    AmbiguousGovernedPath, UnsafeGovernedPath, resolve_governed_path,
)


def _safe_resolve(token: str, studio_root: Path):
    """Resolve a UID, or answer None for anything that is not one.

    `add` legitimately receives free text -- that is how new work is captured
    -- and free text is not a traversal attempt. The resolver's refusal is
    correct for a path, and the wrong answer to "is this a UID?", so it is
    translated here rather than allowed to abort a placement.
    """
    try:
        return resolve_governed_path(token, studio_root)
    except (UnsafeGovernedPath, AmbiguousGovernedPath, ValueError):
        return None

STUDIO_INBOX_UID = "2d5f9b04"


# ---------------------------------------------------------------------------
# Module loading for the hyphenated sibling tools
# ---------------------------------------------------------------------------

def _load_tool(filename: str, alias: str):
    spec = importlib.util.spec_from_file_location(alias, _TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Actor resolution -- contract §3
# ---------------------------------------------------------------------------

class JudgmentFailure(Exception):
    """Explained to the person, exits 0, writes nothing.

    Distinct from an I/O or transaction failure, which returns non-zero. The
    difference is whether the Studio is broken or the request simply needs a
    decision the tool must not make on someone's behalf.
    """


def _principals(studio_root: Path) -> list[dict]:
    out = []
    files = studio_root / "vault" / "files"
    if not files.is_dir():
        return out
    for path in sorted(files.glob("*.md")):
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:2048]
        except OSError:
            continue
        if "type: principal" not in head:
            continue
        try:
            fm = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except R.UnreadableRoadmap:
            continue
        if str(fm.get("type", "")).strip() != "principal":
            continue
        fm["__path"] = path
        out.append(fm)
    return out


def resolve_actor(studio_root: Path, requested: str | None) -> tuple[str, str]:
    """Return ``(uid, slug)`` for the acting principal.

    With ``--as``: an exact governed UID, or a unique match on a principal's
    ``name`` or ``slug_aliases``. Without it: the SOLE active human principal.

    Zero or several eligible humans is a judgment failure, not an error, and
    emphatically not a reason to create a record -- "No record is created to
    make an actor resolve" (contract §3).
    """

    people = _principals(studio_root)

    if requested:
        wanted = requested.strip()
        for fm in people:
            if str(fm.get("uid", "")).strip() == wanted:
                return wanted, str(fm.get("name") or wanted)
        matches = [
            fm for fm in people
            if str(fm.get("name", "")).strip() == wanted
            or wanted in [str(a).strip() for a in (fm.get("slug_aliases") or [])]
        ]
        if len(matches) == 1:
            return str(matches[0]["uid"]).strip(), str(matches[0].get("name") or wanted)
        if len(matches) > 1:
            names = ", ".join(sorted(str(m.get("uid")) for m in matches))
            raise JudgmentFailure(
                f"--as {wanted!r} matches several principals ({names}). "
                f"Name one by its UID."
            )
        # A governed UID that is not a principal record is still not invented.
        if _safe_resolve(wanted, studio_root) is not None:
            return wanted, wanted
        raise JudgmentFailure(
            f"--as {wanted!r} does not resolve to a principal or a governed "
            f"record. No record was created to make it resolve."
        )

    humans = [
        fm for fm in people
        if str(fm.get("principal_class", "")).strip() == "human"
        and str(fm.get("status", "")).strip() == "active"
        and not str(fm.get("superseded_by", "") or "").strip()
        and str(fm.get("state", "active")).strip() in ("", "active")
    ]
    if len(humans) == 1:
        return str(humans[0]["uid"]).strip(), str(humans[0].get("name") or "founder")
    if not humans:
        raise JudgmentFailure(
            "This Studio has no active human principal yet, so there is nobody "
            "to attribute a placement to.\n"
            "  Create one with the founder setup command, or name an actor "
            "explicitly: --as <uid-or-slug>"
        )
    choices = ", ".join(sorted(f"{h.get('name') or h['uid']}" for h in humans))
    raise JudgmentFailure(
        f"Several active human principals ({choices}). "
        f"Name the one you mean: --as <uid-or-slug>"
    )


# ---------------------------------------------------------------------------
# Surgical frontmatter editing
# ---------------------------------------------------------------------------

_BLOCK_START = re.compile(r"^(releases|rows):[ \t]*$", re.M)


def _yaml_str(value: str) -> str:
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def render_releases(releases: list[R.Release]) -> str:
    lines = ["releases:"]
    for entry in releases:
        lines.append(f"  - version: {_yaml_str(entry.version)}")
        if entry.theme:
            lines.append(f"    theme: {_yaml_str(entry.theme)}")
        if entry.auto_added:
            lines.append("    auto_added: true")
    return "\n".join(lines)


def render_rows(rows: list[R.Row]) -> str:
    lines = ["rows:"]
    for row in rows:
        lines.append(f"  - record: {row.record}")
        lines.append(f"    release: {_yaml_str(row.release or row.normalized_release)}")
        lines.append(f"    tier: {row.tier}")
        if row.builder:
            lines.append(f"    builder: {_yaml_str(row.builder)}")
        if row.size:
            lines.append(f"    size: {row.size}")
        if row.note:
            lines.append(f"    note: {_yaml_str(row.note)}")
    return "\n".join(lines)


def _block_span(text: str, key: str) -> tuple[int, int] | None:
    """Byte span of one top-level frontmatter block sequence, or None."""
    match = re.search(rf"^{key}:[ \t]*$", text, re.M)
    if not match:
        return None
    start = match.start()
    cursor = match.end()
    end = len(text)
    for line_match in re.finditer(r"^.*$", text[cursor:], re.M):
        line = line_match.group(0)
        if line.strip() == "":
            continue
        if not line.startswith((" ", "\t", "-")):
            end = cursor + line_match.start()
            break
    return start, end


def splice_roadmap(source_text: str, releases, rows) -> str:
    """Replace ONLY the releases/rows blocks; every other byte survives.

    Re-dumping the whole document through a YAML writer would reformat
    unrelated keys, drop comments and rewrite the body -- and "surgical edits
    preserve unrelated raw text, comments and body bytes" (contract §3). So
    each block is located and replaced in place.
    """

    text = source_text
    for key, rendered in (("releases", render_releases(releases)),
                          ("rows", render_rows(rows))):
        span = _block_span(text, key)
        if span is None:
            raise JudgmentFailure(
                f"this roadmap has no `{key}:` block to edit; it may not be a "
                f"roadmap minted from the current companion template"
            )
        start, end = span
        tail = text[end:]
        text = text[:start] + rendered + ("\n" if not tail.startswith("\n") else "") + tail
    return text


def set_label(record_text: str, release: str | None) -> str:
    """Write, replace or clear `target_release:` without touching anything else."""
    existing = re.search(r"^target_release:.*$", record_text, re.M)
    if release is None:
        if not existing:
            return record_text
        start, end = existing.span()
        trailing = 1 if record_text[end:end + 1] == "\n" else 0
        return record_text[:start] + record_text[end + trailing:]
    line = f"target_release: {_yaml_str(release)}"
    if existing:
        return record_text[:existing.start()] + line + record_text[existing.end():]
    # Insert as the last frontmatter line, so the diff is one added line.
    closing = re.search(r"^---[ \t]*$", record_text[3:], re.M)
    if not closing:
        raise JudgmentFailure("record has no closed frontmatter to label")
    at = 3 + closing.start()
    return record_text[:at] + line + "\n" + record_text[at:]



# ---------------------------------------------------------------------------
# Opt-in graph context: current source, one existing transaction
# ---------------------------------------------------------------------------

ROADMAP_PRODUCER_UID = "f015a7c41d38"  # this existing registered tool


def _context_patch_text(text: str, before: dict, after: dict) -> str:
    """Compatibility wrapper for the shared surgical source patcher."""
    from lib.work_graph import patch_context_text, WorkContextError
    try:
        return patch_context_text(text, before, after)
    except WorkContextError as exc:
        raise JudgmentFailure(str(exc)) from exc


def _prepare_context(studio_root: Path, record_text: str, record_path: Path, args):
    from lib.pruning_contract import parse_markdown_bytes
    from lib.work_graph import plan_work_context, WorkContextError
    from lib.work_item_types import WORK_ITEM_TYPES
    from lib.segment import derive_segment
    from lib.cross_vault_member_of import classify_additional_edge, default_two_segment_lattice
    from lib import audience_gate
    from lib.group_contract import GroupContractError

    captured = {}
    cache = {}
    paths = {}

    def resolve(uid):
        if uid in cache:
            return cache[uid]
        try:
            path = resolve_governed_path(uid, studio_root)
            if path is None or not path.resolve().is_relative_to((studio_root / 'vault' / 'files').resolve()):
                raise ValueError('not a local governed source')
            if path.is_symlink() or not path.stat().st_mode & 0o444:
                raise ValueError('source unreadable')
            raw = path.read_bytes()
            fm = parse_markdown_bytes(raw, path).frontmatter
            if fm.get('uid') != uid or fm.get('mount_uid') or fm.get('source_mount_uid') or fm.get('type') == 'external-artifact':
                raise ValueError('mounted or mismatched source')
            captured[path] = raw
            cache[uid] = fm
            paths[uid] = path
            return fm
        except Exception as exc:
            raise WorkContextError(f'relationship scope unavailable for {uid}: {exc}') from exc

    source = parse_markdown_bytes(record_text.encode('utf-8'), record_path).frontmatter
    uid = str(source['uid'])
    cache[uid] = source
    if source.get('type') not in WORK_ITEM_TYPES or source.get('state') == 'archived' or source.get('status') == 'locked' or source.get('mount_uid'):
        raise JudgmentFailure('Context request not applied: work must be an editable local active source.')
    home = getattr(args, 'home', None)
    dependencies = getattr(args, 'depends_on', None) or []
    inboxes = set()
    try:
        if home:
            target = resolve(home)
            if home == uid or target.get('type') not in {'project', 'pipeline'} or R.is_closed(target):
                raise WorkContextError('--home must name a distinct live local project or pipeline')
            # Derive current segment authority through the same boundary reader
            # and lattice classifier used by existing D7/index consumers.
            segments = {uid: derive_segment({**source, 'path': str(record_path.relative_to(studio_root))}, studio_root),
                        home: derive_segment({**target, 'path': str(paths[home].relative_to(studio_root))}, studio_root)}
            lattice = default_two_segment_lattice()
            if audience_gate.cutover_active(studio_root):
                lattice = audience_gate.B4aLattice(audience_gate.load_policy(studio_root))
            if not classify_additional_edge(uid, home, segments, lattice).legal:
                raise WorkContextError('--home crosses an inadmissible audience boundary')
            parents = source.get('member_of') or []
            if isinstance(parents, str):
                parents = [parents]
            for parent in parents:
                parent_record = resolve(parent)
                owner = parent_record.get('owner')
                if isinstance(owner, str):
                    try:
                        entity = resolve(owner)
                    except WorkContextError:
                        continue  # unknown owner is never assumed to mean inbox
                    if entity.get('type') == 'entity' and entity.get('subtype') == 'vault-entity' and entity.get('inbox_project') == parent:
                        inboxes.add(parent)
        for dependency in dependencies:
            target = resolve(dependency)
            if target.get('type') not in WORK_ITEM_TYPES:
                raise WorkContextError(f'dependency {dependency} is not a work record')
        proposed = plan_work_context(source, home_uid=home, inbox_uids=inboxes,
                                    dependencies=dependencies, resolve=resolve,
                                    producer_uid=ROADMAP_PRODUCER_UID)
        patched = _context_patch_text(record_text, source, proposed)
    except (ValueError, GroupContractError) as exc:
        raise JudgmentFailure(f'Context request not applied: {exc}. Nothing was changed.') from exc

    def verify_sources():
        for path, raw in captured.items():
            if path.read_bytes() != raw:
                raise RuntimeError(f'context source changed during gesture: {path}; retry from source')
    return patched, verify_sources


# ---------------------------------------------------------------------------
# Row / horizon operations
# ---------------------------------------------------------------------------

def upsert_row(rows: list[R.Row], record: str, release_raw: str, *,
               tier: str | None = None, builder: str | None = None,
               size: str | None = None, note: str | None = None) -> tuple[list[R.Row], bool]:
    """Append a new row, or update an existing one IN PLACE.

    "A new row appends; move/set update in place" (capsule rule 3). Re-adding
    an existing record updates rather than duplicating -- a second row for one
    record would make the board lie about how much work a release holds.
    """

    normalized, is_numeric = R.normalize_release(release_raw)
    normalized_size, _ = R.normalize_size(size)
    out = list(rows)
    for i, row in enumerate(out):
        if row.record == record:
            out[i] = R.Row(
                record=record,
                release=release_raw if release_raw else row.release,
                normalized_release=normalized or row.normalized_release,
                release_is_numeric=is_numeric if release_raw else row.release_is_numeric,
                tier=(tier or row.tier),
                builder=builder if builder is not None else row.builder,
                size=normalized_size if size is not None else row.size,
                note=note if note is not None else row.note,
                source_index=row.source_index,
            )
            return out, False
    out.append(R.Row(
        record=record, release=release_raw, normalized_release=normalized,
        release_is_numeric=is_numeric, tier=(tier or "core"), builder=builder,
        size=normalized_size, note=note, source_index=len(out),
    ))
    return out, True


def ensure_release(releases: list[R.Release], release_raw: str) -> tuple[list[R.Release], bool]:
    """Append an auto-added horizon entry when a gesture names a new release."""
    normalized, is_numeric = R.normalize_release(release_raw)
    for entry in releases:
        if entry.normalized == normalized:
            return releases, False
    out = list(releases)
    out.append(R.Release(
        version=release_raw.strip(), normalized=normalized, is_numeric=is_numeric,
        declared_index=len(out), theme=None, auto_added=True,
    ))
    return out, True


def prune_empty_auto_release(releases: list[R.Release],
                             rows: list[R.Row]) -> list[R.Release]:
    """Drop only UNTHEMED auto-added entries whose last row has left."""
    occupied = {row.normalized_release for row in rows}
    return [
        entry for entry in releases
        if entry.normalized in occupied or not entry.prunable_when_empty
    ]


# ---------------------------------------------------------------------------
# The one transaction
# ---------------------------------------------------------------------------

def commit_gesture(studio_root: Path, *, uids, source_replacements,
                   require_absent=(), verify_sources=None) -> None:
    """Stage every changed source and UID projection in ONE freshen_many call.

    All of it lands or none of it does. A task created without its row, or a
    row pointing at a record that was rolled back, is the half-state this
    single call exists to make unrepresentable. Reuses the existing
    transaction lock and rollback -- the contract forbids a new journal.
    """

    freshener = _load_tool("tropo-rebuild-index.py", "_roadmap_rebuild_index")
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = freshener.freshen_many(
            tuple(uids),
            studio_root,
            source_replacements=source_replacements,
            require_absent_sources=tuple(require_absent) or None,
            reconcile_unrelated_mounts=True,
            post_write_verify=verify_sources,
        )
    if code != 0:
        diagnostic = (stderr.getvalue() or stdout.getvalue()).strip()
        raise RuntimeError(
            "roadmap transaction refused; every source and derived surface is "
            "unchanged" + (f": {diagnostic}" if diagnostic else "")
        )


def render_board(studio_root: Path, *, quiet: bool) -> None:
    """Render after commit. A render failure never undoes a placement."""
    if quiet:
        return
    renderer = _TOOLS / "tropo-render-roadmap.py"
    if not renderer.is_file():
        print("  (board renderer not built yet; placement is committed)")
        return
    try:
        module = _load_tool("tropo-render-roadmap.py", "_roadmap_renderer")
        module.render(studio_root)
        print(f"  board: {studio_root / 'boards' / 'roadmap.html'}")
    except Exception as exc:  # noqa: BLE001 - render is never the gate
        print(f"  ⚠ board render failed ({exc}); the placement IS committed. "
              f"Re-run: python3 vault/tools/tropo-roadmap.py board")


def release_pages_after(studio_root: Path, *, touched, former_releases) -> None:
    """The release plans' pages after a committed gesture (dev-spec f015075f4be2, B1).

    In its OWN try, never inside render_board's: a failed or absent whole-roadmap render
    never skips it. `former_releases` are the rows' releases captured BEFORE the commit
    (a move or a removal loses the release it left) with the new one; `touched` names the
    placed record and the roadmap itself. Advisory: it never raises into the gesture and
    prints nothing on stdout (the adapter's one line goes to stderr)."""
    try:
        from lib import release_board_refresh
        release_board_refresh.refresh_after_write(studio_root, [uid for uid in touched if uid],
                                                   gesture="roadmap",
                                                   former_releases=[r for r in former_releases if r])
    except Exception as exc:  # noqa: BLE001 - a release page is never the gate
        print(f"  ⚠ release pages not refreshed ({type(exc).__name__}); the placement IS committed. "
              f"Repair: python3 vault/tools/tropo-render-roadmap.py --refresh-releases", file=sys.stderr)


def after_commit(studio_root: Path, *, quiet: bool, touched, carried) -> None:
    """After a committed gesture: the whole-roadmap board, then the release pages, each on
    its own; `--no-render` (quiet) skips both, as it skipped the board before."""
    render_board(studio_root, quiet=quiet)
    if quiet:
        return
    release_pages_after(studio_root, touched=touched, former_releases=carried)


def _require_roadmap(selection: R.Selection) -> R.Roadmap:
    for warning in selection.warnings:
        print(f"  ⚠ {warning}")
    if selection.unreadable and not selection.has_roadmap:
        raise RuntimeError("the roadmap source could not be read; refusing to "
                           "treat a broken map as an empty one")
    if not selection.has_roadmap:
        raise JudgmentFailure(
            "This Studio has no roadmap yet. Create the first placement with:\n"
            "  python3 vault/tools/tropo-roadmap.py add \"<what>\" "
            "--release <version>"
        )
    return selection.roadmap


def _resolve_record_argument(studio_root: Path, token: str,
                             roadmap: R.Roadmap | None) -> str | None:
    """A UID, or a unique title match among placed rows. Never a new task."""
    token = token.strip()
    if _safe_resolve(token, studio_root) is not None:
        return token
    if roadmap is None:
        return None
    hits = []
    for row in roadmap.rows:
        path = R.resolve_record(row.record, studio_root)
        if path is None:
            continue
        try:
            fm = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except (R.UnreadableRoadmap, OSError):
            continue
        if token.casefold() in str(fm.get("title", "")).casefold():
            hits.append((row.record, str(fm.get("title", ""))))
    if len(hits) == 1:
        return hits[0][0]
    if len(hits) > 1:
        listing = "\n".join(f"    {uid}  {title[:64]}" for uid, title in hits)
        raise JudgmentFailure(
            f"{token!r} matches several placed records:\n{listing}\n"
            f"  Name one by its UID."
        )
    return None


# ---------------------------------------------------------------------------
# Verbs
# ---------------------------------------------------------------------------

def cmd_show(studio_root: Path, args) -> int:
    selection = R.select_active_roadmap(studio_root)
    for warning in selection.warnings:
        print(f"  ⚠ {warning}")
    if not selection.has_roadmap:
        print("No roadmap yet. That is a valid state.")
        print('  Place the first thing: tropo-roadmap.py add "<what>" --release 1.0.0')
        return 0
    roadmap = selection.roadmap
    print(f"{roadmap.title}   [{roadmap.uid}]")
    for entry in R.sorted_horizon(roadmap.releases):
        rows = roadmap.rows_for(entry.normalized)
        theme = f" — {entry.theme}" if entry.theme else ""
        print(f"\n  {entry.normalized}{theme}   ({len(rows)} placed)")
        for row in rows:
            path = R.resolve_record(row.record, studio_root)
            live = "?"
            if path is not None:
                try:
                    fm = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
                    live = str(fm.get("title") or row.record)[:58]
                    if R.is_closed(fm):
                        live += f"  [{fm.get('status') or fm.get('state')}]"
                except (R.UnreadableRoadmap, OSError):
                    live = f"{row.record} (unreadable source)"
            else:
                live = f"{row.record} — MISSING record"
            size = f" {row.size}" if row.size else ""
            print(f"    - [{row.tier}{size}] {live}")
    return 0


def cmd_horizon(studio_root: Path, args) -> int:
    selection = R.select_active_roadmap(studio_root)
    roadmap = _require_roadmap(selection)
    if not args.add and not args.drop:
        for entry in R.sorted_horizon(roadmap.releases):
            marker = " (auto)" if entry.auto_added else ""
            count = len(roadmap.rows_for(entry.normalized))
            print(f"  {entry.normalized}{marker}   {count} placed")
        return 0

    releases = list(roadmap.releases)
    if args.add:
        releases, added = ensure_release(releases, args.add)
        normalized, _ = R.normalize_release(args.add)
        if not added:
            print(f"{normalized} is already on the horizon; nothing changed.")
            return 0
        releases[-1] = R.Release(
            version=releases[-1].version, normalized=releases[-1].normalized,
            is_numeric=releases[-1].is_numeric, declared_index=releases[-1].declared_index,
            theme=args.theme, auto_added=False,
        )
        print(f"Added {normalized} to the horizon.")
    if args.drop:
        normalized, _ = R.normalize_release(args.drop)
        occupied = roadmap.rows_for(normalized)
        if occupied:
            print(f"{normalized} still holds {len(occupied)} row(s):")
            for row in occupied:
                print(f"    {row.record}  [{row.tier}]")
            print("  Move them first; nothing was changed.")
            return 0
        before = len(releases)
        releases = [e for e in releases if e.normalized != normalized]
        if len(releases) == before:
            print(f"{normalized} is not on the horizon; nothing changed.")
            return 0
        print(f"Dropped the empty release {normalized}.")

    new_text = splice_roadmap(
        roadmap.path.read_text(encoding="utf-8"), releases, roadmap.rows)
    commit_gesture(studio_root, uids=[roadmap.uid],
                   source_replacements={roadmap.path: new_text.encode("utf-8")})
    # No release is carried: a page binds the roadmap by its own version's rows
    # (work_view's roadmap slice), never by the horizon, and a horizon change moves no row.
    after_commit(studio_root, quiet=args.no_render, touched=[roadmap.uid], carried=[])
    return 0


FIRST_ROADMAP_BODY = (
    "This Studio's first release horizon. Edit this paragraph to say where the "
    "Studio is and what its next releases are for."
)


def _birth_first_roadmap(studio_root: Path, minter, actor_uid: str, release: str):
    """Prepare the Studio's FIRST roadmap alongside the work being placed.

    Requiring a roadmap before the first placement would make the opening
    gesture circular: `add` refuses because no roadmap exists, and the only
    way to make one is `add`. AC2 is explicit that ONE gesture creates a valid
    task and roadmap together -- which is exactly the two-simultaneous-titled-
    births case the freshen_many bijection was built for.

    The horizon it opens with is the release the person just named, so the
    first board is true rather than empty.
    """

    prepared = minter.prepare_birth(
        "roadmap", author=actor_uid,
        title=f"{studio_root.name} roadmap",
        studio_root=studio_root,
    )
    normalized, _ = R.normalize_release(release)
    text = prepared.text
    if "releases:" not in text:
        raise JudgmentFailure(
            "the roadmap companion template declares no `releases:` block; "
            "this Studio's mint binding cannot open a horizon"
        )
    text = re.sub(r"^releases:.*$", f'releases:\n  - version: "{normalized}"',
                  text, count=1, flags=re.M)
    text = re.sub(r"^rows:.*$", "rows:", text, count=1, flags=re.M)
    if "## The road" not in text:
        text = text.rstrip() + f"\n\n## The road\n\n{FIRST_ROADMAP_BODY}\n"
    return prepared, text


def _place(studio_root: Path, args, actor_uid: str) -> int:
    selection = R.select_active_roadmap(studio_root)
    for warning in selection.warnings:
        print(f"  ⚠ {warning}")
    if selection.unreadable and not selection.has_roadmap:
        raise RuntimeError("the roadmap source could not be read; refusing to "
                           "treat a broken map as an empty one")

    staged: dict[Path, bytes] = {}
    require_absent: list[Path] = []
    created = None
    context_requested = bool(getattr(args, "home", None) or getattr(args, "depends_on", None))
    verify_sources = None
    new_roadmap = None
    minter = _load_tool("tropo-mint-id.py", "_roadmap_minter")

    if not selection.has_roadmap:
        if args.verb != "add":
            raise JudgmentFailure(
                "This Studio has no roadmap yet, so there is nothing to "
                f"{args.verb}. Place something first with `add`."
            )
        if not args.release:
            raise JudgmentFailure(
                "The first placement opens the horizon, so it needs a release: "
                "--release <version>. Nothing was created."
            )
        new_roadmap, roadmap_text = _birth_first_roadmap(
            studio_root, minter, actor_uid, args.release)
        staged[new_roadmap.path] = roadmap_text.encode("utf-8")
        require_absent.append(new_roadmap.path)
        roadmap = R.Roadmap(
            uid=new_roadmap.uid, path=new_roadmap.path,
            title=f"{studio_root.name} roadmap", owner=actor_uid,
            status="active", state="active",
            releases=[], rows=[],
        )
        releases_seed, _ = ensure_release([], args.release)
        roadmap.releases = [R.Release(
            version=releases_seed[0].version, normalized=releases_seed[0].normalized,
            is_numeric=releases_seed[0].is_numeric, declared_index=0,
            theme=None, auto_added=False)]
    else:
        roadmap = selection.roadmap

    record = _resolve_record_argument(studio_root, args.what, roadmap)
    uids = [roadmap.uid]

    if record is None:
        if args.verb != "add":
            # "Only add with genuinely new free text creates a task" (§4). A
            # mistyped uid on move/set must never become a new record.
            raise JudgmentFailure(
                f"{args.what!r} does not resolve to a placed record, and "
                f"{args.verb} never creates one. Nothing was changed."
            )
        if not args.release:
            raise JudgmentFailure(
                "New work needs a release: --release <version>. Nothing created."
            )
        prepared = minter.prepare_birth(
            "task", author=actor_uid, title=args.what, studio_root=studio_root)
        record = prepared.uid
        created = prepared
        text = set_label(prepared.text, R.normalize_release(args.release)[0])
        if context_requested:
            text, verify_sources = _prepare_context(studio_root, text, prepared.path, args)
        staged[prepared.path] = text.encode("utf-8")
        require_absent.append(prepared.path)
        uids.append(prepared.uid)
    else:
        release = args.release or next(
            (r.release for r in roadmap.rows if r.record == record), None)
        if not release:
            raise JudgmentFailure(
                f"{record} is not placed yet, so --release is required.")
        path = R.resolve_record(record, studio_root)
        if path is None:
            raise JudgmentFailure(f"{record} does not resolve to a live record.")
        plan_uids = R.release_plan_protected_uids(studio_root)
        if R.is_protected(record, studio_root, plan_uids=plan_uids):
            if context_requested:
                raise JudgmentFailure("Context request not applied: protected source bytes are unchanged. "
                                      "Repeat without --home/--depends-on for row-only planning.")
            print(f"  ℹ {record} is protected (locked/done dev-spec or release-plan "
                  f"fan-in). Its row moves; its bytes and label are untouched — "
                  f"intentional divergence, not a failed write.")
        else:
            # Context edits preserve body bytes; text mode would translate CRLF.
            original = (path.read_bytes().decode("utf-8") if context_requested
                        else path.read_text(encoding="utf-8"))
            labelled = set_label(original, R.normalize_release(release)[0])
            if context_requested:
                labelled, verify_sources = _prepare_context(studio_root, labelled, path, args)
            if labelled != original:
                staged[path] = labelled.encode("utf-8")
                uids.append(record)

    release_raw = args.release or next(
        (r.release for r in roadmap.rows if r.record == record), "")
    releases, _ = ensure_release(list(roadmap.releases), release_raw)
    rows, is_new = upsert_row(
        list(roadmap.rows), record, release_raw, tier=args.tier,
        builder=args.builder, size=args.size, note=args.note)

    base_text = (staged[roadmap.path].decode("utf-8") if roadmap.path in staged
                 else roadmap.path.read_text(encoding="utf-8"))
    staged[roadmap.path] = splice_roadmap(base_text, releases, rows).encode("utf-8")

    if context_requested and all(path.is_file() and path.read_bytes() == raw for path, raw in staged.items()):
        print("Explicit work context already present; no source or index write needed.")
        return 0
    # f015075f4be2 B1: the row's release BEFORE the commit (a move loses it) and the new one.
    placed_before = [r.release for r in roadmap.rows if r.record == record] + [release_raw]
    commit_gesture(studio_root, uids=uids, source_replacements=staged,
                   require_absent=require_absent, verify_sources=verify_sources)

    if context_requested:
        print("Explicit work context applied (home/dependencies); lifecycle unchanged.")
    normalized, _ = R.normalize_release(release_raw)
    if created is not None:
        print(f"Created {created.uid} and placed it on {normalized}.")
        print(f"  {created.path}")
    elif is_new:
        print(f"Placed {record} on {normalized}.")
    else:
        print(f"Updated {record} in place on {normalized}.")
    after_commit(studio_root, quiet=args.no_render, touched=[record, roadmap.uid], carried=placed_before)
    return 0


def cmd_remove(studio_root: Path, args) -> int:
    selection = R.select_active_roadmap(studio_root)
    roadmap = _require_roadmap(selection)
    record = _resolve_record_argument(studio_root, args.what, roadmap)
    if record is None:
        raise JudgmentFailure(f"{args.what!r} does not resolve to a placed record.")

    rows = [r for r in roadmap.rows if r.record != record]
    row_removed = len(rows) != len(roadmap.rows)
    old_row = next((r for r in roadmap.rows if r.record == record), None)

    staged: dict[Path, bytes] = {}
    uids = [roadmap.uid]
    label_cleared = False

    plan_uids = R.release_plan_protected_uids(studio_root)
    protected = R.is_protected(record, studio_root, plan_uids=plan_uids)
    path = R.resolve_record(record, studio_root)
    if protected:
        print(f"  ℹ {record} is protected; its label is left exactly as it is.")
    elif path is not None:
        original = path.read_text(encoding="utf-8")
        cleared = set_label(original, None)
        if cleared != original:
            staged[path] = cleared.encode("utf-8")
            uids.append(record)
            label_cleared = True

    if not row_removed and not label_cleared:
        print(f"{record} had no row and no editable label; nothing changed.")
        return 0

    releases = prune_empty_auto_release(list(roadmap.releases), rows)
    staged[roadmap.path] = splice_roadmap(
        roadmap.path.read_text(encoding="utf-8"), releases, rows).encode("utf-8")
    # f015075f4be2 B1: the release the row leaves, captured BEFORE the commit removes it.
    removed_from = [old_row.release] if old_row is not None else []
    commit_gesture(studio_root, uids=uids, source_replacements=staged)

    print(f"Removed {record}: row {'yes' if row_removed else 'no'}, "
          f"label {'cleared' if label_cleared else 'untouched'}.")
    if old_row is not None:
        undo = (f'  Undo: python3 vault/tools/tropo-roadmap.py add {record} '
                f'--release {old_row.normalized_release} --tier {old_row.tier}')
        if old_row.size:
            undo += f" --size {old_row.size}"
        print(undo)
    after_commit(studio_root, quiet=args.no_render, touched=[record, roadmap.uid], carried=removed_from)
    return 0


def cmd_board(studio_root: Path, args) -> int:
    render_board(studio_root, quiet=False)
    return 0


# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tropo-roadmap.py",
        description="Place work on the Studio's living release horizon.")
    parser.add_argument("--studio-root", default=None)
    sub = parser.add_subparsers(dest="verb", required=True)

    def writing(p):
        p.add_argument("--as", dest="actor", default=None,
                       help="acting principal (UID or slug)")
        p.add_argument("--no-render", action="store_true",
                       help="skip the board render after committing")
        return p

    for name, help_text in (("add", "place work (creates a task from new free text)"),
                            ("move", "move a placed record to another release"),
                            ("set", "edit a placed row in place")):
        p = writing(sub.add_parser(name, help=help_text))
        p.add_argument("what", help="a record UID, or new free text (add only)")
        p.add_argument("--release", "--to", dest="release", default=None)
        p.add_argument("--tier", choices=list(R.TIERS), default=None)
        p.add_argument("--size", default=None)
        p.add_argument("--builder", default=None)
        p.add_argument("--note", default=None)
        if name in ("add", "set"):
            p.add_argument("--home", default=None, help="explicit live local project/pipeline home")
            p.add_argument("--depends-on", action="append", default=[], help="explicit work prerequisite UID (repeatable)")

    p = writing(sub.add_parser("remove", help="take a record off the roadmap"))
    p.add_argument("what")

    p = writing(sub.add_parser("horizon", help="show or edit the release horizon"))
    p.add_argument("--add", default=None)
    p.add_argument("--drop", default=None)
    p.add_argument("--theme", default=None)

    sub.add_parser("show", help="the roadmap, with live record state")
    sub.add_parser("board", help="render boards/roadmap.html")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    studio_root = Path(args.studio_root).resolve() if args.studio_root \
        else Path(__file__).resolve().parents[2]
    try:
        if args.verb in ("add", "move", "set"):
            actor_uid, _ = resolve_actor(studio_root, args.actor)
            return _place(studio_root, args, actor_uid)
        if args.verb == "remove":
            resolve_actor(studio_root, args.actor)
            return cmd_remove(studio_root, args)
        if args.verb == "horizon":
            resolve_actor(studio_root, args.actor)
            return cmd_horizon(studio_root, args)
        if args.verb == "show":
            return cmd_show(studio_root, args)
        if args.verb == "board":
            return cmd_board(studio_root, args)
    except JudgmentFailure as exc:
        # Exit 0: a judgment the tool must not make, not a broken Studio.
        print(str(exc))
        return 0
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
