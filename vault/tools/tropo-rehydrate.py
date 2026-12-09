#!/usr/bin/env python3
"""
---
uid: a7c5e3f1
title: rehydrate — Tool
name: rehydrate
type: tool
status: active
owner: argus
domain: Rehydrate vault into navigable folder trees — hardlinks for governed entries under 00-tropo-nav/; source-file symlinks for available folder mounts (7b1e0ae5).
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-rehydrate.py [--output-dir-name DIR] [--vault-path PATH]
script_path: vault/tools/tropo-rehydrate.py
input:
  type: object
  properties:
    output-dir-name:
      type: string
      description: 'Default: 00-tropo-nav'
    vault-path:
      type: string
destructive: true
audit_required: false
writes_scope:
- 00-tropo-nav/**
governance_category: lifecycle
description: 'Reads the flat vault (vault/files/<uid>.md) and project tree, generates human-navigable folder hierarchy under <output-dir-name>/. Governed entries use hardlinks (v1.51). Available folder-mount leaves use symlinks to the real source file (7b1e0ae5 — cross-filesystem; opening reaches the native app). Three companion trees: 00-tropo-all/, 00-tropo-active/, 00-tropo-archived/. Project anchors live INSIDE their own folder.'
domain_tags:
- rehydrate
- navigation
- hardlinks
- source-symlinks
- project-tree
- three-views
- rendering
- mount-identity
trigger_description: Reach for this when the navigable folder tree at 00-tropo-nav/ is stale or missing — typically after running rebuild-vault.py to update the index + project-tree. The nav hierarchy is the human-navigable surface; rebuild-vault.py rebuilds the data; rehydrate.py rebuilds the navigation. Run rehydrate.py whenever you want the project hierarchy in your editor's file tree to reflect current vault state. The active/archived/all views let you collapse archived noise without losing it.
created: 2026-05-09
created_by: argus-a53
modified: 2026-05-09
modified_by: argus-a53
governed_by: d5e1b4a3
capsule_version: '2.5'
schema_version: 2
extraction_scope: ship
member_of:
- 8dd772a0
tags:
- tool
- cli
- rehydrate
- navigation
- hardlinks
- source-symlinks
- v1.15-stream-b
- mount-identity
subsystem_hub:
- dbc1cbbf
---
"""

"""Rehydrate vault into navigable folder trees.

Reads the flat vault (`vault/files/<uid>.md`) and the project tree index,
and generates a human-navigable folder hierarchy under <output-dir-name>/.

Linking policy (codified by 7b1e0ae5; both halves in writing):

- **Governed entries → hardlinks** (v1.51.0, vela-v51 2026-05-23 / Mike-V51):
  VS Code resolved symlinks to the canonical target, collapsing nav walkability
  onto ``vault/files/<uid>.md``. Hardlinks keep the path-the-user-opened-with.
- **Mounted source files → symlinks** (7b1e0ae5 / Mike 2026-08-11): hardlinks
  cannot cross filesystems and live mounts sit on other volumes. For a mounted
  source, resolving to the real file *is* the point (Finder/editor opens the
  native app). Only mounts whose registry ``availability`` is ``available``
  render source leaves; unavailable mounts keep record hardlinks only.
  The governed ``.md`` record does not render a duplicate leaf beside the source.

Variable name ``symlinks_created`` counts both hardlinks and source symlinks
(historical; retained for diff minimality). Every governed artifact appears
under every project it is ``member_of``.

Three companion trees are generated under a single navigation root:

    <output-dir-name>/
    ├── 00-tropo-all/         all entries (active + archived)
    ├── 00-tropo-active/      state: active only
    └── 00-tropo-archived/    state: archived only

Usage:
    python3 tropo-rehydrate.py <output-dir-name> [--vault-path <path>]

This script is part of the Tropo-OS kernel and ships with every release via
`build-release.py`. It is called by `vault/tools/tropo-rebuild-vault.py`.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from lib import index_surfaces
from lib import windows_paths

FOLDER_MOUNTS_REL = Path(".tropo-studio") / "folder-mounts.json"
AVAILABILITY_AVAILABLE = "available"


VAULT_ANCHORS = (
    Path(".tropo") / "boot-config.md",  # Tier 1 v1.1 (ADR-032) — current standard
    Path("settings") / "env.md",        # legacy — retained for older vaults
)
NAV_COMPONENT_MAX_BYTES = 240
NAV_COMPONENT_HASH_CHARS = 16
#: A name shortened for the whole-path budget carries a shorter digest, so a
#: deep folder keeps some of its title. Names only need to differ from their
#: siblings in one folder.
NAV_COMPONENT_SHORT_HASH_CHARS = 8

# Whole-path budget (task f015783af23a). A per-name cap alone let two nested
# projects and a note reach 284 units, past what Windows can extract or create
# under a Downloads folder. Every path this tool writes, counted in UTF-16 units
# from the Studio root, fits lib/windows_paths.studio_relative_budget(). Project
# folders keep their full names when the deepest chain below them fits, and
# otherwise share the room in proportion to their natural lengths; a record leaf
# takes whatever its folder leaves.
NAV_TREE_NAMES = ("00-tropo-all", "00-tropo-active", "00-tropo-archived")
#: Room kept below every project folder for the leaves inside it.
NAV_LEAF_RESERVE_UNITS = 32
#: The shortest shortened project folder: the short digest marker plus a few letters.
NAV_COMPONENT_MIN_UNITS = 16
#: The shortest leaf worth writing: the short digest marker, a suffix and a letter.
NAV_LEAF_MIN_UNITS = 16
TOO_DEEP = "too deep for the Windows path budget"


def _has_anchor(directory: Path) -> bool:
    return any((directory / anchor).exists() for anchor in VAULT_ANCHORS)


def resolve_vault_root(explicit_path):
    """Resolve vault root via explicit arg → walk-up-for-anchor → cwd fallback."""
    anchor_list = ", ".join(str(a) for a in VAULT_ANCHORS)

    if explicit_path:
        p = Path(explicit_path).resolve()
        if not _has_anchor(p):
            raise SystemExit(
                f"--vault-path {p} contains no Tropo Studio anchor "
                f"({anchor_list}). Not a Tropo Studio."
            )
        return p

    p = Path(__file__).resolve().parent
    while p != p.parent:
        if _has_anchor(p):
            return p
        p = p.parent

    cwd = Path.cwd()
    if _has_anchor(cwd):
        return cwd

    raise SystemExit(
        f"Could not resolve vault root. No anchor ({anchor_list}) found walking "
        f"up from script location ({Path(__file__).resolve().parent}) or in cwd "
        f"({cwd}). Pass --vault-path <absolute path> explicitly."
    )


def sanitize(name: str) -> str:
    name = name.replace("/", "-").replace(":", "-").replace("\\", "-")
    return re.sub(r'[<>"|?*]', "-", name).strip()


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8", errors="surrogatepass"))


units = windows_paths.utf16_units


def navigation_component(stem: str, *, identity: str, suffix: str = "",
                         max_units=None) -> str:
    """Fit one rendered navigation name within a deterministic budget.

    The byte budget is the per-name filesystem cap; ``max_units``, when given,
    is the room the whole-path budget leaves this name, in UTF-16 units.
    The canonical title remains untouched in source/index surfaces. Only the
    disposable navigation projection is shortened. A digest of the complete
    pre-shortening component prevents titles sharing a long prefix from
    colliding, while clipping at character boundaries keeps the readable
    title prefix.
    """
    candidate = f"{stem}{suffix}"
    if _utf8_len(candidate) <= NAV_COMPONENT_MAX_BYTES and (
            max_units is None or units(candidate) <= max_units):
        return candidate

    digest_source = f"{identity}\0{candidate}".encode("utf-8", errors="surrogatepass")
    over_units = max_units is not None and units(candidate) > max_units
    digest = hashlib.sha256(digest_source).hexdigest()[
        :NAV_COMPONENT_SHORT_HASH_CHARS if over_units else NAV_COMPONENT_HASH_CHARS]
    marker = f" …~{digest}"
    readable_bytes = NAV_COMPONENT_MAX_BYTES - _utf8_len(marker) - _utf8_len(suffix)
    readable_units = (None if max_units is None
                      else max_units - units(marker) - units(suffix))
    if readable_bytes < 0 or (readable_units is not None and readable_units < 0):
        raise ValueError("navigation component suffix exceeds the budget")

    kept = []
    used_bytes = used_units = 0
    for char in stem:
        used_bytes += _utf8_len(char)
        used_units += units(char)
        if used_bytes > readable_bytes or (
                readable_units is not None and used_units > readable_units):
            break
        kept.append(char)
    readable = "".join(kept).rstrip()
    return f"{readable}{marker}{suffix}"


def nav_base_units(vault_root, output_dir) -> int:
    """Units from the Studio root to the end of a view's folder name.

    Sized with the widest view name, so a project's folder has the same name
    in every view and a path that fits one view fits them all.
    """
    try:
        rel = Path(output_dir).resolve().relative_to(Path(vault_root).resolve())
    except ValueError:
        rel = Path(Path(output_dir).name)
    parent = rel.parent.as_posix()
    widest = max([units(rel.name)] + [units(name) for name in NAV_TREE_NAMES])
    return (units(parent) + 1 if parent not in ("", ".") else 0) + widest


def build_project_paths(project_tree_path, index, project_states, state_filter,
                        *, base_units=None, path_budget=None, skipped=None):
    """Build {uid: [relative_path, ...]} for projects matching the state filter.

    Multi-parent rendering (v1.9.x amendment by vela-v42, 2026-05-07): every project
    appears under EVERY navigable parent in its `member_of` array — same composable-graph
    behavior as governed file-symlinks. Mirrors V40 §3 Thread 4 (composable backlog graph)
    at the folder level so entity-inboxes render under their parent-entity's inbox AND
    under the universal vault-inbox simultaneously.

    Reads the navigable-project SET from project_tree_path (rebuild-vault.py already
    filters type:project + type:pipeline-roots cleanly via _is_navigable()). Reads
    multi-parent EDGES from the full index `member_of` arrays (not the singular `parent`
    in project_tree_path).

    Cycles are broken by a per-traversal visited set. Cascade-filter behavior preserved:
    if ALL navigable parents are state-mismatched, the project does NOT render at root
    (closes the archived-cascade leak per v1.6 architectural discipline).

    state_filter: None (all), "active", or "archived".
    project_states: {uid: state} mapping from the index.
    index: full {uid: {title, state, type, member_of}} from load_index() — used for
        member_of edges (project_tree.jsonl only carries singular `parent`).

    base_units / path_budget (task f015783af23a): when given, every folder is
    sized so that it, the deepest chain of project folders below it, and a
    leaf of NAV_LEAF_RESERVE_UNITS fit ``path_budget`` UTF-16 units counted
    from the Studio root (``base_units`` is the view's own prefix). A folder
    that cannot fit is not rendered under that parent and is named in
    ``skipped``.

    Returns: {uid: [Path, ...]} — list of relative paths per project (one per parent).
    """
    # Set of navigable UIDs (already correctly filtered by rebuild-vault.py)
    navigable_uids = set()
    with open(project_tree_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            navigable_uids.add(json.loads(line)["uid"])

    # NOTE v1.51 (Argus A80 2026-05-23): v1.13.1 hub-edge-as-metadata workaround REMOVED.
    # Post-v2.5 capsule amendment + migration (.tropo/scripts/migrate-v14-subsystem-hub-split.py
    # applied 2026-05-23 to 1059 entries): subsystem hub edges live in `subsystem_hub:` field;
    # `member_of:` contains only true parent project UIDs. Validation Check 11 at
    # project.capsule v2.5 enforces no-hub-UIDs-in-member_of post-migration.
    # Tree-building now reads BOTH member_of AND subsystem_hub as parent-edge sources;
    # no UIDs are skipped at render time.
    hub_uids = {uid for uid, e in index.items() if e.get("subsystem_name")}  # retained for informational use only

    def parents_of(entry):
        # Walk every navigable parent. v1.14 schema split (v1.51 Argus A80 2026-05-23):
        # parent edges come from BOTH `member_of:` (true parent projects) AND `subsystem_hub:`
        # (subsystem hub catalog membership). Both render as parent edges in the project tree.
        # Hub-skip workaround removed; Validation Check 11 at project.capsule v2.5 enforces
        # no-hub-UIDs-in-member_of post-migration. Dedupe via dict-ordering preservation.
        seen_parents: set[str] = set()
        parent_uids: list[str] = []
        for pid in list(entry.get("member_of", []) or []) + list(entry.get("subsystem_hub", []) or []):
            if pid in navigable_uids and pid not in seen_parents:
                parent_uids.append(pid)
                seen_parents.add(pid)
        return parent_uids

    def folder_name(entry, parent_uids):
        title = entry["title"]
        name = sanitize(title)
        # Entity-inbox disambiguation (v1.9.x amendment by mike-vela 2026-05-07):
        # Projects whose title starts with "01-inbox" (entity-scoped inboxes per the
        # numerical-prefix convention) collide visually when the composable graph
        # nests them (e.g., dev-pipeline's 01-inbox inside tropo-work's 01-inbox
        # inside 01-studio-inbox renders as `01-inbox/01-inbox/01-inbox/`).
        # The fix: prefix entity-inbox folder names with the primary navigable parent's
        # title — so dev-pipeline's "01-inbox" renders as "dev-pipeline-01-inbox" at
        # every path. The universal "01-studio-inbox" is excluded because it IS the
        # root (no parent to pull from). Constant disambiguated name across all
        # render paths preserves identity; minor redundancy in the entity's own
        # primary path (e.g., `tropo-work/dev-pipeline/dev-pipeline-01-inbox/`) is
        # the trade-off against universal scan-clarity.
        if title.startswith("01-inbox") and not title.startswith("01-studio-inbox"):
            for parent_uid in parent_uids:
                parent_entry = index.get(parent_uid)
                if parent_entry and parent_entry.get("title"):
                    parent_name = sanitize(parent_entry["title"])
                    name = f"{parent_name}-{name}"
                    break  # only first navigable parent contributes
        return name

    # Whole-path sizing inputs (f015783af23a): each project's natural folder name
    # and the longest chain of natural folder names below it ("/" + name per
    # level). Read from every edge, whatever the view's state filter, so a
    # folder is named the same in every view.
    natural = {}
    children = {}
    for uid in navigable_uids:
        entry = index.get(uid)
        if not entry:
            continue
        parent_uids = parents_of(entry)
        natural[uid] = navigation_component(folder_name(entry, parent_uids), identity=uid)
        for parent_uid in parent_uids:
            children.setdefault(parent_uid, []).append(uid)
    chain_memo = {}

    def chain_below(uid, visiting=frozenset()):
        if uid in chain_memo:
            return chain_memo[uid]
        if uid in visiting:
            return 0  # cycle break
        visiting = visiting | {uid}
        longest = 0
        for child in children.get(uid, ()):
            if child in natural:
                longest = max(longest, 1 + units(natural[child]) + chain_below(child, visiting))
        chain_memo[uid] = longest
        return longest

    def fitted(uid, raw_name, parent_path):
        """This project's folder name under ``parent_path``, or None when no
        folder fits there."""
        name = natural[uid]
        if path_budget is None:
            return name
        taken = base_units + (1 + units(parent_path.as_posix()) if parent_path else 0)
        room = path_budget - taken - 1 - (1 + NAV_LEAF_RESERVE_UNITS)
        need = units(name) + chain_below(uid)
        if need <= room:
            return name
        if room < NAV_COMPONENT_MIN_UNITS:
            if skipped is not None:
                skipped.append(f"{name} under {parent_path.as_posix() if parent_path else '/'} ({TOO_DEEP})")
            return None
        share = max(NAV_COMPONENT_MIN_UNITS, room * units(name) // max(need, 1))
        return navigation_component(raw_name, identity=uid, max_units=min(share, room))

    paths = {}  # uid -> list[Path]

    def get_paths(uid, visited):
        if uid in visited:
            return []  # cycle break
        if uid in paths:
            return paths[uid]
        if uid not in navigable_uids:
            return None
        if state_filter is not None and project_states.get(uid) != state_filter:
            return None  # this project is state-filtered

        entry = index.get(uid)
        if not entry:
            return None
        parent_uids = parents_of(entry)
        raw_name = folder_name(entry, parent_uids)
        new_visited = visited | {uid}

        results = []
        too_deep = False
        all_parents_state_filtered = bool(parent_uids)  # default true if there are parents; flipped when one resolves
        for parent_uid in parent_uids:
            # If parent is state-mismatched, that's a cascade-filter signal (preserve below)
            if state_filter is not None and project_states.get(parent_uid) != state_filter:
                continue
            parent_paths = get_paths(parent_uid, new_visited)
            if parent_paths is None:
                # parent filtered (not navigable or state-filtered upstream) — skip this edge
                continue
            if len(parent_paths) == 0:
                # cycle from this branch — skip
                continue
            all_parents_state_filtered = False
            for pp in parent_paths:
                name = fitted(uid, raw_name, pp)
                if name is None:
                    too_deep = True
                    continue
                results.append(pp / name)

        if not results:
            # No navigable parents OR all parents resolved to nothing.
            # Two cases preserved from v1.6 cascade-filter discipline:
            # (a) ALL parents state-mismatched → cascade-filter: do not surface at root
            # (b) No project-parents at all (orphan-by-typing) OR only cycles → root at top level
            # A project too deep for the path budget under every parent is not
            # moved to the top level: it is named in `skipped` instead.
            if all_parents_state_filtered and parent_uids:
                return None  # cascade-filter; do not cache (preserves original semantics)
            if not too_deep:
                name = fitted(uid, raw_name, None)
                if name is not None:
                    results.append(Path(name))

        paths[uid] = results
        return results

    for uid in sorted(navigable_uids):
        get_paths(uid, set())

    return {uid: found for uid, found in paths.items() if found}

def load_mount_availability(vault_root):
    """Return ``(availability_by_uid, root_path_by_uid)`` from folder-mounts.json.

    7b1e0ae5 §3.5 reads registry availability only — never invents it.
    """
    path = Path(vault_root) / FOLDER_MOUNTS_REL
    if not path.is_file():
        return {}, {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}, {}
    mounts = data.get("mounts") if isinstance(data, dict) else {}
    if not isinstance(mounts, dict):
        return {}, {}
    out = {}
    roots = {}
    for uid, raw in mounts.items():
        if not isinstance(raw, dict):
            continue
        out[str(uid)] = raw.get("availability")
        roots[str(uid)] = raw.get("path")
    return out, roots


def load_index(index_path, archive_index_path=None):
    """Load uid -> entry fields from the current + archive index union.

    Carries ``mount_uid`` / ``source_path`` / ``mount_relpath`` / ``availability``
    / ``source_filename`` for external-artifact rows (7b1e0ae5 §3.5).

    v1.14 schema split (Argus A80 2026-05-23): subsystem_hub: is the canonical home for
    subsystem hub catalog membership; member_of: holds true parent project UIDs only.
    Tree-building in build_project_paths reads BOTH fields as parent-edge sources.

    ADR-047 Layer 1: rehydrate is intentionally an archive-aware consumer
    because it renders BOTH ``00-tropo-active`` and ``00-tropo-archived``.
    """
    entries = {}
    paths = [Path(index_path)]
    if archive_index_path is not None:
        paths.append(Path(archive_index_path))
    for path in paths:
        if not path.is_file():
            continue
        for e in index_surfaces.iter_jsonl(path):
            entries[e["uid"]] = {
                "title": e.get("title", ""),
                "state": e.get("state", ""),
                "type": e.get("type", ""),
                "member_of": e.get("member_of", []),
                "subsystem_hub": e.get("subsystem_hub", []),
                "subsystem_name": e.get("subsystem_name", ""),
                "mount_uid": e.get("mount_uid"),
                "source_path": e.get("source_path") or e.get("original_path") or "",
                "mount_relpath": e.get("mount_relpath") or "",
                "availability": e.get("availability"),
                "source_filename": e.get("source_filename") or "",
            }
    return entries


def _safe_link(kind, target, link_path, *, skipped, leaf_name):
    """Create one hardlink or symlink; never abort the tree on a single failure.

    7b1e0ae5 §3.5 per-leaf guard: EXDEV / missing target / permission skips the
    leaf and reports it by name; the build continues.
    """
    try:
        if kind == "hardlink":
            os.link(target, link_path)
        elif kind == "symlink":
            os.symlink(target, link_path)
        else:
            raise ValueError(f"unknown link kind {kind!r}")
        return True
    except OSError as exc:
        skipped.append(f"{leaf_name} ({exc.strerror or exc.__class__.__name__})")
        return False


def _source_leaf_target(entry, mount_roots):
    """Resolve the real source path for a mounted leaf, or None.

    Authoritative: registry mount root + ``mount_relpath``. Never stats-deep
    (76126a26 §5b B1); placeholders get the symlink like any other file.
    """
    mount_uid = entry.get("mount_uid")
    if not mount_uid:
        return None
    root = mount_roots.get(mount_uid)
    if not root:
        return None
    rel = entry.get("mount_relpath") or ""
    if not rel:
        # Fall back to basename of advisory source_path only when relpath absent.
        source_path = entry.get("source_path") or ""
        if source_path:
            return Path(source_path)
        return None
    return Path(root) / rel


def _source_leaf_name(entry, uid, max_units=None):
    """Real filename for the source leaf (not the governed uid — title.md).

    A shortened name keeps its extension, so the leaf still opens in its app.
    """
    name = entry.get("source_filename") or ""
    if not name:
        rel = entry.get("mount_relpath") or ""
        name = Path(rel).name if rel else ""
    if not name:
        source_path = entry.get("source_path") or ""
        name = Path(source_path).name if source_path else ""
    if not name:
        name = f"{uid}.bin"
    name = sanitize(name)
    stem, extension = os.path.splitext(name)
    if not stem or len(extension) > 12:
        stem, extension = name, ""
    return navigation_component(stem, identity=uid, suffix=extension, max_units=max_units)


def build_one_tree(vault_root, output_dir, ledger_files, project_tree_path,
                   index, project_states, state_filter, label,
                   mount_availability=None, mount_roots=None, path_budget=None):
    """Build one filtered tree of project folders + leaves.

    Multi-parent rendering (v1.9.x): project_paths is now {uid: [Path, ...]} —
    each project may render under multiple parent paths (composable graph).
    Files (non-project entries) link under EVERY path of EVERY navigable
    member_of parent. Link creation is per-leaf guarded (7b1e0ae5).

    Every path written fits ``path_budget`` UTF-16 units from the Studio root
    (default: lib/windows_paths.studio_relative_budget, task f015783af23a); a
    leaf is shortened to the room its folder leaves, and one that cannot fit
    is named among the skipped leaves.
    """
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    mount_availability = mount_availability or {}
    mount_roots = mount_roots or {}

    skipped_leaves = []
    if path_budget is None:
        path_budget = windows_paths.studio_relative_budget(vault_root)
    base_units = nav_base_units(vault_root, output_dir)
    project_paths = build_project_paths(
        project_tree_path, index, project_states, state_filter,
        base_units=base_units, path_budget=path_budget, skipped=skipped_leaves)

    def leaf_room(project_path):
        return path_budget - base_units - 1 - units(project_path.as_posix()) - 1

    folder_count = 0
    for paths_list in project_paths.values():
        for rel_path in paths_list:
            (output_dir / rel_path).mkdir(parents=True, exist_ok=True)
            folder_count += 1

    symlinks_created = 0
    source_leaves = 0
    skipped_orphans = 0
    skipped_filter = 0

    for ledger_file in sorted(ledger_files.glob("*.md")):
        uid = ledger_file.stem
        entry = index.get(uid)
        if not entry or not entry["title"]:
            continue

        if state_filter is not None and entry["state"] != state_filter:
            skipped_filter += 1
            continue

        record_stem = f"{uid} — {sanitize(entry['title'])}"

        def record_link_name(project_path):
            room = leaf_room(project_path)
            if room < NAV_LEAF_MIN_UNITS:
                skipped_leaves.append(f"{record_stem} under {project_path.as_posix()} ({TOO_DEEP})")
                return None
            return navigation_component(record_stem, identity=uid, suffix=".md", max_units=room)

        # Project anchors: always the governed record (hardlink).
        if uid in project_paths:
            for project_path in project_paths[uid]:
                project_folder = output_dir / project_path
                leaf_name = record_link_name(project_path)
                if leaf_name is None:
                    continue
                link_path = project_folder / leaf_name
                if link_path.exists() or link_path.is_symlink():
                    continue
                if _safe_link(
                    "hardlink",
                    ledger_file,
                    link_path,
                    skipped=skipped_leaves,
                    leaf_name=leaf_name,
                ):
                    symlinks_created += 1
            continue

        member_of = entry["member_of"]
        if not member_of:
            skipped_orphans += 1
            continue

        mount_uid = entry.get("mount_uid")
        use_source_leaf = (
            bool(mount_uid)
            and mount_availability.get(mount_uid) == AVAILABILITY_AVAILABLE
        )
        source_target = _source_leaf_target(entry, mount_roots) if use_source_leaf else None
        if use_source_leaf and source_target is not None:
            placed = False
            for project_uid in member_of:
                if project_uid not in project_paths:
                    continue
                for project_path in project_paths[project_uid]:
                    project_folder = output_dir / project_path
                    room = leaf_room(project_path)
                    if room < NAV_LEAF_MIN_UNITS:
                        skipped_leaves.append(
                            f"{_source_leaf_name(entry, uid)} under {project_path.as_posix()} ({TOO_DEEP})")
                        continue
                    leaf_name = _source_leaf_name(entry, uid, max_units=room)
                    link_path = project_folder / leaf_name
                    if link_path.exists() or link_path.is_symlink():
                        placed = True
                        continue
                    if _safe_link(
                        "symlink",
                        source_target,
                        link_path,
                        skipped=skipped_leaves,
                        leaf_name=leaf_name,
                    ):
                        symlinks_created += 1
                        source_leaves += 1
                        placed = True
            if not placed:
                skipped_orphans += 1
            continue

        # Governed record hardlink (including mounted rows on unavailable mounts).
        placed = False
        for project_uid in member_of:
            if project_uid not in project_paths:
                continue
            for project_path in project_paths[project_uid]:
                project_folder = output_dir / project_path
                leaf_name = record_link_name(project_path)
                if leaf_name is None:
                    continue
                link_path = project_folder / leaf_name
                if link_path.exists() or link_path.is_symlink():
                    placed = True
                    continue
                if _safe_link(
                    "hardlink",
                    ledger_file,
                    link_path,
                    skipped=skipped_leaves,
                    leaf_name=leaf_name,
                ):
                    symlinks_created += 1
                    placed = True

        if not placed:
            skipped_orphans += 1

    print(
        f"  {label}: {len(project_paths)} unique projects "
        f"({folder_count} rendered folder paths), "
        f"{symlinks_created} links ({source_leaves} source leaves, "
        f"{skipped_orphans} orphans, {skipped_filter} state-filtered, "
        f"{len(skipped_leaves)} leaf-skips)"
    )
    return skipped_leaves


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Rehydrate vault into navigable folder trees "
            "(hardlinks for governed entries; source symlinks for available mounts)."
        )
    )
    parser.add_argument(
        "output_dir_name",
        help="Output navigation root (relative to vault root). Default convention: 00-tropo-nav",
    )
    parser.add_argument(
        "--vault-path",
        default=None,
        help="Vault root path. Defaults to auto-detection.",
    )
    args = parser.parse_args()

    vault_root = resolve_vault_root(args.vault_path)
    ledger_files = vault_root / "vault" / "files"
    project_tree_path = vault_root / "vault" / "00-project-tree.jsonl"
    index_path = vault_root / "vault" / "00-index.jsonl"
    archive_index_path = vault_root / "vault" / "00-archive-index.jsonl"
    nav_root = vault_root / args.output_dir_name

    print(f"Vault root: {vault_root}")
    print(f"Loading index union from {index_path.name} + {archive_index_path.name}...")
    index = load_index(index_path, archive_index_path)
    project_states = {uid: entry["state"] for uid, entry in index.items()}
    mount_availability, mount_roots = load_mount_availability(vault_root)
    print(f"  {len(index)} entries indexed")
    available_mounts = sum(
        1 for v in mount_availability.values() if v == AVAILABILITY_AVAILABLE
    )
    print(f"  {available_mounts} available folder mount(s) for source leaves")

    print(f"Generating navigation trees under {nav_root}/...")

    if nav_root.exists():
        shutil.rmtree(nav_root)
    nav_root.mkdir(parents=True)

    all_skipped = []
    for tree_name, state_filter, label in zip(
        NAV_TREE_NAMES, (None, "active", "archived"), ("all", "active", "archived"),
    ):
        skipped = build_one_tree(
            vault_root,
            nav_root / tree_name,
            ledger_files,
            project_tree_path,
            index,
            project_states,
            state_filter,
            label,
            mount_availability=mount_availability,
            mount_roots=mount_roots,
        )
        all_skipped.extend(skipped or [])

    legacy = vault_root / "00-tropo-all-folders"
    if legacy.exists() and legacy.is_dir():
        shutil.rmtree(legacy)
        print(f"Removed legacy directory: {legacy.name}/")

    if all_skipped:
        # Dedup while preserving order for the end-of-build report.
        seen = set()
        unique = []
        for name in all_skipped:
            if name in seen:
                continue
            seen.add(name)
            unique.append(name)
        print(f"Skipped {len(unique)} leaf link(s) by name:")
        for name in unique:
            print(f"  - {name}")

    print(f"Done. Output: {nav_root}")


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run_bare(main, __file__)
    else:
        main()
