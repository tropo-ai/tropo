"""lib/release_board_refresh.py — the after-write adapter for release pages.

Dev-spec f015075f4be2 (locked v0.4), Metis G151's bounded design on f015b6e7b70e.
Talos T110 builder A: the adapter core and the audience. Builder B wires the real
callers (Handoff step 4); until then nothing in the Studio calls this module but its
test, and that is said here plainly rather than implied by its existence.

ONE ENTRY FOR A GESTURE
-----------------------
`refresh_after_write(studio_root, touched, *, gesture, former_releases=(), index_ok=True)`
runs after a caller's source transaction committed, after its final evidence write and
after its index refresh, outside every lock the caller held. It returns a
`RefreshResult` and never raises; it prints at most one line (to stderr, so a caller
whose stdout is parsed is unchanged); it never writes a governed record and never
starts a full rebuild. In order:

  1. a process guard refuses a re-entrant call (in-process and, through an environment
     marker, in any child process the call starts), and a nesting guard refuses a call
     made while this process holds the workspace lock or the index write lock;
  2. `index_ok=False`: the potentially affected pages are found WITHOUT the failed index
     (the plans' own sources, the sidecars' contributor lists, the caller's touched uids
     and former releases); when that set cannot be established every existing page is
     selected, and a touched definition reaches every page. Each selected page takes the
     ONE failure rule (`work_view.retain_or_withhold`) with the touched uids counted as
     unverified; nothing is rendered;
  3. first, the cheap path (AC10): when THE relation rule, evaluated on cheap inputs, selects no
     plan, the call returns there (see below); otherwise a touched uid whose index row is absent
     or no longer what the indexer derives from its source (decided PER ROW by the indexer's own
     reader, never from the database's mtime) has that single row refreshed by
     `tropo-rebuild-index.freshen_one`, called as a function; a failed refresh turns the call
     into step 2 for the uids it failed on;
  4. the affected plans: what THE relation rule (`relation_rule`) selects from the full
     computation's own reads (a plan; a plan whose ordered members or declared list name it; a
     placement whose release, normalized on both sides, is a plan's version, for the new and every
     former release; a plan sharing a touched plan's version; every plan with a version when the
     active roadmap is touched; a record whose `refs` names a plan, a member or a placement; a page
     whose sidecar lists it, so a record that LEFT a plan still refreshes the page it left), and
     every plan when a touched uid is the definition record or a sidecar's authority revision differs;
  5. per plan: the model, then the fingerprint (schema, definition, audience, authority
     revision, contributors with source digests, receipt ids, shown event ids, anchor);
  6. an equal fingerprint on a current page stops there: nothing is opened for writing;
  7. render, publish (page then sidecar, atomically, under boards/releases/.publish.lock);
  8. any failure takes the failure rule.

AC10: ONE RELATION RULE, CHEAP INPUTS (round 9; Argus A212's ruling, as amended)
-------------------------------------------------------------------------------
"No page is affected" means the relation rule selects no plan. `relation_rule` is that rule, a pure
function of plain data, and BOTH paths call it: the cheap path (`_quick_unaffected`) and the full
computation (`_relationships`). They differ only in how the inputs are found:

  * the full computation finds plans and the roadmap by its complete source scans
    (`work_view.release_plan_records`, `lib/roadmap.select_active_roadmap`);
  * the cheap path FINDS them in the index (`_IndexView`), from the SQLite image's board columns
    (`lib/index_board_columns`: written by every writer in the transaction that writes the JSON lines)
    when the image can be trusted, and otherwise (absent columns, an image older than the JSON lines, an
    unreadable image) from the JSON-lines files by a byte filter, which is the same view, slower, and the
    call's status line says so (A213 2774, 2795): the rows
    typed as the word, and the rows whose bytes MENTION it unless the row SETTLES the question (below);
    plus every plan-home file the index does not know (the listing compared with the indexed paths), plus
    the touched records' own files; and ASSERTS each from SOURCE with the same per-file rule and parser
    (`_plan_record`, `_roadmap_sources`, `R._split_frontmatter`, `R.load_roadmap`). An index row is never
    the assertion: a plan whose row says one thing and whose file another is decided by the file.

A row SETTLES the question only by the strict reader's own verdict, recorded by the indexer on the rows
that mention a trigger word (task f01565bfd042, `lib/frontmatter_verdict`): `_fm_parse` is `ok`, `_fm_sha256`
equals the hash of the CURRENT file's front matter (`front_sha256`: an edited file is read from source),
and `_fm_type`, the type the strict parser reads, is not the word. That is exactly the rejection
`_plan_record` and the roadmap rule would make, taken from a parse the indexer already ran, so a file
whose YAML does not parse (the unreadable plan `release_plan_records` reports), a row without a verdict
(an old or mixed index, or a tool-family row, which the indexer does not stamp), a row whose file
changed and a row whose strict type is the word all stay candidates and are read from source as before.
"Mentions" is ONE predicate, `frontmatter_verdict.mentions`, which the indexer stamps by and this reader
finds by; the key names are the indexer's constants. What this buys is the AC10 bar for a caller that
pays the call cold (a fresh process): the front matters of the notes that merely mention a plan are no
longer parsed on every call.

Both paths read a touched record through ONE reader (`_record_facts`), always from source: a touched
record retyped into a release plan by a raw edit is a plan for that call whatever the index says.

Doubt (the full computation runs): no index to find plans in; two or more roadmaps that parse (ranking
them is the full computation's); a touched release-page definition (its identity is the full scan's).

RESIDUAL, disclosed and not waived: a record that a call does NOT touch, already indexed as another
type and raw-edited into a release plan with no index refresh, is not found by the cheap path until the
next index refresh. It fails toward a missing or stale page, never a wrong write, and
`--refresh-releases` (the repair, which scans source) or `tropo-rebuild-index.py --only <uid>` recovers
it. The same holds for a plan-home file the index knows under another uid and raw-edited to declare a
touched one (`_plan_home_carriers`), and for a file the index knows as another type whose front matter
mentions `release-plan` only in a field the index does not copy and does not parse as YAML (the full
computation reads such a file as an UNREADABLE plan, which only a touched record's `refs` can reach and
whose page can only say "unavailable"): the cheap path finds plan candidates by the rows that mention
the word (`_IndexView.mentioning`), which covers every field the index copies, and leaves out of them
only a row that settles the question (above), so settling adds nothing to this residual. A mention that
only a directory of a row's path or a later transform adds is not stamped by the indexer, so that row is
a candidate: the safe direction.

`refresh_plans(studio_root, plan_uids=None)` is the explicit form the renderer's
`--refresh-releases [--plan UID]` repair command calls (builder B wires the CLI): it
re-renders the named plans (every plan when none is named) whatever their fingerprint.
`release_states(studio_root)` is the read-only status `--releases-status` and the Studio
status line read.

THE AUDIENCE (AC6)
------------------
No group authority installed and no authority footprint (ADR-065): the audience is the
Studio itself (`studio`), decided by the existing standalone eligibility check,
`ViewerProjection.from_repo_root`, exactly; a contributor is admitted under the same
resident-source restriction that projection applies. A footprint without a loadable
authority is `unavailable`, never standalone. With an installed authority the audience is
ONE group uid declared as `publication_audience` on the Studio's release-page definition
record: shape-checked by `validate_manifest_audience_shape`, resolved through
`audience_gate.load_resolver`; a contributor's own audience is derived by the contextual
policy (`audience_gate.load_policy`, `AudiencePolicy.resolve_audience`, else
`resolve_vault_audience`) from its derived segment and admitted only by
`can_reference(publication_group, contributor_audience)`. Never the acting agent, never a
`Viewer`, never `is_equal_or_wider` alone. Nothing declared, or a refused shape:
`unconfigured`. A group that does not resolve, or an authority that does not verify:
`unavailable`. A typed failure in a contributor's derivation withholds that contributor
and is counted.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import sys
import threading
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import frontmatter_verdict  # noqa: E402  (light: it imports no YAML loader until it cuts or parses)
from lib import index_board_columns  # noqa: E402  (light: it imports only frontmatter_verdict)


class _Lazy:
    """A page module imported on its first use (round 5, AC10): the cheap path, which decides
    "no page is affected" on source bytes, never pays for importing the page modules."""

    def __init__(self, name):
        self._lazy_name = name
        self._lazy_module = None

    def __getattr__(self, attr):
        if self._lazy_module is None:
            self._lazy_module = importlib.import_module(self._lazy_name)
        return getattr(self._lazy_module, attr)


work_view = _Lazy("lib.work_view")
R = _Lazy("lib.roadmap")
list_rows = _Lazy("lib.list_rows")

#: A contributor the audience may show: the same word as `work_view.ADMITTED`, spelled here so the
#: cheap path imports no page module (a test holds the two equal).
ADMITTED = "admitted"
#: boards/releases, as `work_view.RELEASES_RELATIVE` spells it (a test holds the two equal).
_RELEASES = Path("boards") / "releases"

__all__ = [
    "ADAPTER_ENV", "DEFINITION_NAME", "SHIPPED_DEFINITION",
    "Audience", "PlanOutcome", "RefreshResult",
    "refresh_after_write", "refresh_plans", "release_states",
    "load_release_definition", "publication_audience", "fingerprint",
]

#: Set for the duration of a call, inherited by any process the call starts: a child
#: that reaches the adapter again refuses instead of looping (AC5).
ADAPTER_ENV = "TROPO_RELEASE_BOARD_REFRESH"
DEFINITION_NAME = "release-page"

#: The shipped default when no governed release-page definition exists. Builder B ships
#: the governed record; it carries no Argo generation, release number, root or stream
#: count, and no `publication_audience` (a Studio declares its own).
SHIPPED_DEFINITION = {
    "name": DEFINITION_NAME,
    "title": "Release page",
    "intent": "custom",
    "scope": "query",
    "sections": [
        {"title": "Checkpoint and unfinished work"},
        {"title": "Planned work"},
        {"title": "Frozen membership"},
        {"title": "Next actions and dependencies"},
        {"title": "Decisions awaiting the principal"},
        {"title": "Evidence and its limits"},
        {"title": "History"},
        {"title": "Sources and freshness"},
    ],
}

#: The three exact things the unconfigured page prints (Argus A211 ruling 4b): the file, the line, the command.
DECLARE_LINE = "publication_audience: <group uid>"
REFRESH_COMMAND = "python3 vault/tools/tropo-render-roadmap.py --refresh-releases"


def _declare(definition) -> str:
    """The unconfigured page's instruction: the exact file to edit (the definition's source as the model
    carries it, Studio-relative), the exact line to add and the exact refresh command."""
    source = str(definition.get("source") or "")
    if definition.get("uid"):
        where = f"edit {source}: add the line `{DECLARE_LINE}` to its front matter"
    else:
        where = ("no release-page board definition record exists: create one under vault/files/ "
                 f"(type: board-definition, name: release-page) with the line `{DECLARE_LINE}`")
    return f"{where}, then run `{REFRESH_COMMAND}`"

_GUARD = threading.local()


# --------------------------------------------------------------------------- #
# Results                                                                      #
# --------------------------------------------------------------------------- #
@dataclass
class PlanOutcome:
    plan_uid: str
    state: str                    # current | stale | unavailable | unconfigured
    wrote: bool
    fingerprint: str | None = None
    reason: str | None = None
    model: dict | None = field(default=None, repr=False)


@dataclass
class RefreshResult:
    gesture: str
    refused: str | None = None
    error: str | None = None
    plans: dict = field(default_factory=dict)
    line: str | None = None

    @property
    def written(self) -> list:
        return sorted(uid for uid, outcome in self.plans.items() if outcome.wrote)


# --------------------------------------------------------------------------- #
# Definition                                                                   #
# --------------------------------------------------------------------------- #
_ABSENT = object()


def load_release_definition(studio_root) -> dict:
    """The release-page board definition, or the shipped default.

    The governed lookup reads `type: board-definition`, `name: release-page` records from
    source (as `tropo-render-roadmap.load_definition` does for its names). The Studio's
    own record (not `extraction_scope: ship`) is preferred over the shipped one, because
    the declaration belongs to the Studio's principal; two or more of the Studio's own
    records make the declaration ambiguous, which never resolves to an audience.
    """
    root = Path(studio_root)
    files = root / "vault" / "files"
    found = []
    for path in sorted(files.glob("*.md")) if files.is_dir() else []:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "board-definition" not in text[:4096] or DEFINITION_NAME not in text[:4096]:
            continue
        try:
            front = R._split_frontmatter(text)
        except R.UnreadableRoadmap:
            continue
        if (str(front.get("type") or "").strip() != "board-definition"
                or str(front.get("name") or "").strip() != DEFINITION_NAME):
            continue
        found.append((path, front, hashlib.sha256(text.encode("utf-8")).hexdigest()))
    own = [entry for entry in found if str(entry[1].get("extraction_scope") or "").strip() != "ship"]
    shipped = [entry for entry in found if entry not in own]
    chosen = own[0] if own else (shipped[0] if shipped else None)
    if chosen is None:
        digest = hashlib.sha256(json.dumps(SHIPPED_DEFINITION, sort_keys=True).encode()).hexdigest()
        return {**SHIPPED_DEFINITION, "uid": None, "uids": [], "source": "shipped default",
                "identity": f"shipped:{DEFINITION_NAME}@{digest[:16]}", "declared": _ABSENT,
                "ambiguous": False}
    path, front, digest = chosen
    uid = str(front.get("uid") or "").strip().strip("'\"")
    return {**front, "uid": uid, "uids": sorted({str(e[1].get("uid") or "").strip().strip("'\"") for e in found}),
            "source": str(path.relative_to(root)) if path.is_relative_to(root) else path.name,
            "identity": f"{uid}@{digest[:16]}",
            "declared": front.get("publication_audience", _ABSENT),
            "ambiguous": len(own) > 1}


# --------------------------------------------------------------------------- #
# Audience                                                                     #
# --------------------------------------------------------------------------- #
@dataclass
class Audience:
    """Who a page is published FOR. Never an acting agent, never a Viewer."""

    mode: str                     # studio | group | unconfigured | unavailable
    label: str                    # 'studio' | the group uid | 'unconfigured' | 'unavailable'
    revision: str | None          # the authority revision the fingerprint binds
    reason: str | None
    root: Path
    _projection: object = field(default=None, repr=False)
    _graph: object = field(default=None, repr=False)
    _policy: object = field(default=None, repr=False)

    def admit(self, uids) -> dict:
        """{uid: ADMITTED | 'withheld:<reason>'} for each uid. Never raises."""
        uids = sorted({str(uid) for uid in uids if uid})
        if self.mode == "studio":
            return self._admit_resident(uids)
        if self.mode == "group":
            return self._admit_by_policy(uids)
        return {uid: f"withheld:{self.mode}" for uid in uids}

    def visible(self, uids) -> set:
        return {uid for uid, verdict in self.admit(uids).items() if verdict == ADMITTED}

    def all_admitted(self, uids) -> bool:
        verdicts = self.admit(uids)
        return all(verdict == ADMITTED for verdict in verdicts.values())

    def _indexed(self, uid):
        from lib.viewer_projection import GraphError
        try:
            if not self._graph.has_node(uid):
                return None
            return self._graph.record(uid)
        except (GraphError, sqlite3.Error, OSError):
            return None

    def _admit_resident(self, uids) -> dict:
        """ADR-065: exactly the standalone projection's filter (`filter_visible_uids`'s
        loop) minus the Viewer: an indexed record whose segment, under the resident-source
        restriction, is one of the standalone segments (os, private)."""
        from lib.viewer_projection import OS_SEGMENT, GraphError
        out = {}
        for uid in uids:
            try:
                if self._indexed(uid) is None:
                    out[uid] = "withheld:unindexed"
                elif self._projection._segment_of(uid) in (OS_SEGMENT, "private"):
                    out[uid] = ADMITTED
                else:
                    out[uid] = "withheld:not-resident"
            except (GraphError, sqlite3.Error, OSError) as error:
                out[uid] = f"withheld:{type(error).__name__}"
        return out

    def _admit_by_policy(self, uids) -> dict:
        """The contextual policy: derived segment -> resolve_audience (signed aliases, the
        reserved os) else resolve_vault_audience (a mounted vault's pin) -> can_reference."""
        from lib.audience_context import OS_AUDIENCE
        from lib.group_contract import GroupContractError
        from lib.segment import derive_segment
        out = {}
        for uid in uids:
            try:
                record = self._indexed(uid)
                if record is None:
                    out[uid] = "withheld:unindexed"
                    continue
                segment = derive_segment(record, self._graph.vault_root(uid))
                resolved = self._policy.resolve_audience(segment)
                if not resolved.ok:
                    resolved = self._policy.resolve_vault_audience(segment)
                if not resolved.ok:
                    out[uid] = f"withheld:{_code(resolved.error)}"
                    continue
                target = OS_AUDIENCE if resolved.value.kind == "os" else resolved.value.group_uid
                verdict = self._policy.can_reference(self.label, target)
                if not verdict.ok:
                    out[uid] = f"withheld:{_code(verdict.error)}"
                elif verdict.value is True:
                    out[uid] = ADMITTED
                else:
                    out[uid] = "withheld:narrower"
            except (GroupContractError, sqlite3.Error, OSError, ValueError) as error:
                out[uid] = f"withheld:{_code(error)}"
        return out


def _code(error) -> str:
    code = getattr(error, "code", None)
    return str(getattr(code, "value", code) or type(error).__name__)


def publication_audience(studio_root, definition, *, mount_bindings=()) -> Audience:
    """The page's publication audience (AC6). `mount_bindings` are handed to
    `load_policy` as every production caller hands them: this Studio has no production
    source of mount bindings today, so the adapter passes none."""
    from lib import audience_gate
    from lib import viewer_projection as vp
    from lib.audience_context import validate_manifest_audience_shape
    from lib.group_contract import GroupContractError
    root = Path(studio_root)
    marker = _authority_marker(root)

    def refused(mode, reason):
        return Audience(mode, mode, marker, reason, root)

    # The audience asks the record FILES whether a record exists and what its scope is wherever the Studio can find
    # one without the index (f01540e9c045, R1(a)): a record the index had not caught up with read "unindexed" and
    # was withheld, so two clones at one commit rendered different bytes for one board. The per-machine index still
    # answers for the homes only a full rebuild reaches (tools, capsules, docs; see SourceGraphSource, THE LIMIT).
    graph = vp.SourceGraphSource(root, fallback=vp.SqliteGraphSource(root / "vault" / "00-index.sqlite", root))
    projection = vp.ViewerProjection.from_repo_root(root, graph=graph)
    if projection._standalone_root is not None:
        return Audience("studio", "studio", marker, None, root,
                        _projection=projection, _graph=projection._graph)
    if not audience_gate.cutover_active(root) or projection._resolver is None:
        error = projection._resolver_error
        return refused("unavailable", f"the group authority does not verify ({_code(error) if error else 'unavailable'})")
    declared = definition.get("declared", _ABSENT)
    if declared is _ABSENT or declared is None or declared == "":
        return refused("unconfigured", "publication audience not declared")
    if definition.get("ambiguous"):
        return refused("unconfigured", "two or more of the Studio's release-page definitions: no single declaration")
    try:
        group = validate_manifest_audience_shape(declared)
    except GroupContractError as error:
        return refused("unconfigured", f"publication_audience refused by the shape check ({_code(error)})")
    try:
        resolver = audience_gate.load_resolver(root)
        resolved = resolver.resolve_group(group)
        if not resolved.ok:
            return refused("unavailable", f"the declared group does not resolve ({_code(resolved.error)})")
        if (resolved.value or {}).get("status") != "active":
            return refused("unavailable", "the declared group is not active")
        policy = audience_gate.load_policy(root, mount_bindings=mount_bindings)
    except GroupContractError as error:
        return refused("unavailable", f"the group authority does not verify ({_code(error)})")
    context = policy.context
    if (policy.resolver.revision != resolver.revision or marker !=
            f"{context.authority_uid}/{context.authority_generation}/{context.corpus_revision}"):
        return refused("unavailable", "the installed pin, the registry and the verified authority disagree")
    return Audience("group", group, marker, None, root, _graph=projection._graph, _policy=policy)


# --------------------------------------------------------------------------- #
# Guards                                                                       #
# --------------------------------------------------------------------------- #
@contextlib.contextmanager
def _process_guard():
    """Admit one call per process at a time, and none in a child the call started."""
    if getattr(_GUARD, "depth", 0) or os.environ.get(ADAPTER_ENV):
        yield False
        return
    _GUARD.depth = 1
    previous = os.environ.get(ADAPTER_ENV)
    os.environ[ADAPTER_ENV] = str(os.getpid())
    try:
        yield True
    finally:
        _GUARD.depth = 0
        if previous is None:
            os.environ.pop(ADAPTER_ENV, None)
        else:
            os.environ[ADAPTER_ENV] = previous


def _held_source_lock() -> str | None:
    """The source lock this process holds, if any: the adapter never renders inside one."""
    lock_transaction = sys.modules.get("lib.lock_transaction")
    if lock_transaction is not None and lock_transaction._holding_workspace_lock():
        return "the workspace lock"
    surfaces = sys.modules.get("lib.index_surfaces")
    depths = getattr(getattr(surfaces, "_LOCK_LOCAL", None), "depths", None) or {}
    if any(depth > 0 for depth in depths.values()):
        return "the index write lock"
    return None


# --------------------------------------------------------------------------- #
# Index rows                                                                   #
# --------------------------------------------------------------------------- #
_REBUILD = {}


def _rebuild_module():
    module = _REBUILD.get("module")
    if module is None:
        path = _TOOLS / "tropo-rebuild-index.py"
        spec = importlib.util.spec_from_file_location("_tropo_rebuild_for_release_boards", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _REBUILD["module"] = module
    return module


#: Keys the index writes AFTER its own front-matter reader (`process_file`): the real location
#: (`freshen_one` sets `path`) and the Gardener pass (`lib/gardener.apply_gardener_pass`: the scope
#: backfill, the segment, the supersession projection, wall-clock age, decay, inbound edges). A
#: stored key outside this set that the reader no longer derives was REMOVED from the source.
_INDEX_DERIVED_KEYS = frozenset({"path", "extraction_scope", "segment", "superseded_os",
                                 "superseded_by_projection", "wall_clock_age_days", "decay",
                                 "inbound_live_edges"})


def _row_is_current(module, root, uid, path, stored_json) -> bool:
    """Per ROW: does the stored row equal what the indexer derives from the source now?

    The index has no per-row timestamp or digest, and one database mtime moves with every
    single-row refresh, so a row's freshness is decided by re-deriving its front-matter keys
    with the indexer's own reader (`process_file`, the reader the row came from) and comparing
    both ways: a changed or added key, a removed key, the backfilled scope recomputed by the
    Gardener's own `resolve_effective_scope`, and a moved file. Any doubt answers 'stale' (a
    false 'stale' only costs one refresh; a false 'fresh' would render from an unverified row).
    A body-only edit is not seen: no row fact the adapter reads comes from the body."""
    if path.suffix.lower() != ".md":
        return False
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            derived = module.process_file(path)
        stored = json.loads(stored_json or "{}")
        relative = path.resolve().relative_to(Path(root).resolve()).as_posix()
    except Exception:  # noqa: BLE001 - a row that cannot be compared is not proven current
        return False
    if not isinstance(derived, dict) or not isinstance(stored, dict) or str(derived.get("uid")) != uid:
        return False
    if stored.get("path") != relative:
        return False                                            # moved
    fresh = json.loads(json.dumps(derived, default=str))
    if any(key != "path" and stored.get(key) != value for key, value in fresh.items()):
        return False                                            # a changed or added key
    if any(key not in fresh and key not in _INDEX_DERIVED_KEYS for key in stored):
        return False                                            # a removed key
    if "extraction_scope" not in fresh:                         # the row holds the Gardener's backfill
        from lib import gardener
        scope, _backfilled = gardener.resolve_effective_scope(
            {**fresh, "path": relative}, gardener.load_principal_registry(Path(root)))
        if (stored.get("extraction_scope") or "") != (scope or ""):
            return False
    return True


def _stale_rows(root, uids) -> list:
    """Touched uids whose index row is absent or no longer what the indexer derives from the
    source (decided per row, never from the database's mtime)."""
    database = Path(root) / "vault" / "00-index.sqlite"
    resolvable = [uid for uid in uids if R.resolve_record(uid, root) is not None]
    stale = []
    try:
        module = _rebuild_module()
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    except Exception:  # noqa: BLE001 - no index or no indexer: every touched row is unproven
        return resolvable
    try:
        for uid in uids:
            path = R.resolve_record(uid, root)
            if path is None:
                continue
            row = connection.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
            if row is None or not _row_is_current(module, root, uid, path, row[0]):
                stale.append(uid)
    except (OSError, sqlite3.Error):
        return resolvable
    finally:
        connection.close()
    return stale


def _freshen(root, uid) -> bool:
    """The single-record refresh, called as a function (never a full rebuild)."""
    sink = io.StringIO()
    try:
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            return int(_rebuild_module().freshen_one(uid, Path(root))) == 0
    except Exception:  # noqa: BLE001 - a failed refresh is reported as one, never raised
        return False


# --------------------------------------------------------------------------- #
# The affected plans                                                           #
# --------------------------------------------------------------------------- #
def _hash_uid(plan_uid, uid) -> str:
    return hashlib.sha256(f"{plan_uid}:{uid}".encode()).hexdigest()


def _lists(plan_uid, saved, touched) -> bool:
    """Did this page's sidecar list a touched uid (shown, or withheld by its hash)?"""
    contributors = set(saved.get("contributors") or [])
    withheld = set(saved.get("withheld") or [])
    return bool(contributors & set(touched) or withheld & {_hash_uid(plan_uid, uid) for uid in touched})


def _sidecars(root) -> dict:
    """Every release page's sidecar, read as `work_view.read_json` reads one (unreadable is empty)."""
    folder = Path(root) / _RELEASES
    out = {}
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        uid = str(saved.get("plan_uid") or "") if isinstance(saved, dict) else ""
        if uid and path.stem == uid:
            out[uid] = saved
    return out


def _expand(root, touched) -> list:
    """Touched uids, with a list uid expanded to the records its rows name."""
    out = list(dict.fromkeys(str(uid).strip() for uid in touched if str(uid or "").strip()))
    for uid in list(out):
        path = R.resolve_record(uid, root)
        if path is None:
            continue
        try:
            front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except (R.UnreadableRoadmap, OSError):
            continue
        if str(front.get("type") or "") != "list":
            continue
        data = Path(root) / str(front.get("data_path") or f"vault/lists/{uid}.jsonl")
        try:
            rows = list_rows.read_rows(data)
        except list_rows.ListRowError:
            continue
        for row in rows:
            record = str(row.get("item_record") or "").strip()
            if record and record not in out:
                out.append(record)
    return out


def _authority_marker(root) -> str:
    """The installed authority's revision as its pin states it, or `none`.

    A change detector, read for every call because it costs one small file: when it
    differs from the revision a sidecar recorded, that page is affected (AC2, AC6). It is
    never verification; the audience itself is loaded through `load_policy`."""
    try:
        pin = json.loads((Path(root) / ".tropo-studio/authorities/group-authority/installed.json")
                         .read_text(encoding="utf-8"))
        return f"{pin['authority_uid']}/{pin['authority_generation']}/{pin['corpus_revision']}"
    except (OSError, ValueError, KeyError, TypeError):
        return "none"


def _quick_unaffected(root, touched, former_releases, sidecars) -> bool:
    """True only when the relation rule selects no plan; any doubt answers False (the cheap path).

    AC10's population (Argus A212's ruling: "no page is affected" means the relation rule selects no
    plan). Round 9: the cheap decision IS the relation rule (`relation_rule`, the one function the full
    computation calls too), evaluated on cheap inputs: plans and the roadmap FOUND from the index files
    and from the plan-home listing compared with them, and ASSERTED from source with the full
    computation's own reader; the touched records read from source by the one record reader. Two page-level
    guards stay outside the rule, as in the full computation: a sidecar recording another authority (AC6),
    and no index (its database, or the current index file to find plans in). Doubt, where the cheap inputs
    cannot settle the rule (`_cheap_inputs`), runs the full computation."""
    marker = _authority_marker(root)
    for plan_uid, saved in sidecars.items():
        if saved.get("authority") != marker:
            return False
    database = Path(root) / "vault" / "00-index.sqlite"
    if not database.is_file():
        return False
    inputs = _cheap_inputs(root, touched)
    if inputs is None:
        return False
    expanded, plans, roadmap, records = inputs
    affected, uncertain = relation_rule(expanded, former_releases, plans, roadmap, records, sidecars)
    return not affected and not uncertain


# --------------------------------------------------------------------------- #
# The cheap inputs (round 9; Argus A212's AC10 ruling). Until round 8 this was  #
# the round-5 byte prefilter, a second and wider copy of the relation rule.    #
# --------------------------------------------------------------------------- #
#: A uid as any record writes one: 8 hex (legacy) or 12 hex (composite), never inside a longer hex run.
_UID_TOKEN = re.compile(rb"(?<![0-9a-f])[0-9a-f]{8}(?:[0-9a-f]{4})?(?![0-9a-f])")
#: A top-level key's line, its raw value (a top-level key starts at column 0 in block style).
_TYPE_LINE = re.compile(rb"(?m)^type[ \t]*:([^\r\n]*)")
_UID_LINE = re.compile(rb"(?m)^uid[ \t]*:([^\r\n]*)")
_DATA_PATH_LINE = re.compile(rb"(?m)^data_path[ \t]*:([^\r\n]*)")
_JSON_UID = re.compile(rb'"uid"[ \t]*:[ \t]*"([0-9a-f]{8}(?:[0-9a-f]{4})?)"')
_HEAD_BYTES = 4096
_BOM = b"\xef\xbb\xbf"
#: Where the full computation finds release plans and roadmaps (`lib/roadmap._governed_homes`).
_PLAN_HOMES = ("vault/files", "vault/archive")
#: Types whose carrier, when it cannot be read, may reach every page: a plan names itself, the roadmap
#: places work, the definition reaches every page.
_SELF_TIED_TYPES = frozenset({b"release-plan", b"roadmap", b"board-definition"})


def _read_head(path) -> bytes:
    fd = os.open(path, os.O_RDONLY)
    try:
        head = os.read(fd, _HEAD_BYTES)
    finally:
        os.close(fd)
    return head[3:] if head.startswith(_BOM) else head


def _read_all(path) -> bytes:
    with open(path, "rb") as stream:
        data = stream.read()
    return data[3:] if data.startswith(_BOM) else data


def _front(data: bytes):
    """The front matter exactly as the readers cut it (`roadmap._split_frontmatter`: from byte 3 to the
    first `\\n---`); None when the bytes open without one or never close it."""
    if not data.startswith(b"---"):
        return None
    end = data.find(b"\n---", 3)
    return data[3:end] if end != -1 else None


def _scalar(raw: bytes):
    """A YAML scalar's value as a reader sees it, or None when only a parser could say (an anchor, an
    alias, a tag, a flow or block value, an escape)."""
    value = raw.strip()
    if b" #" in value:
        value = value.split(b" #", 1)[0].rstrip()
    if not value:
        return b""
    if value[:1] in b"&*!{[|>%@`" or b"\\" in value:
        return None
    if value[:1] in b"'\"":
        if len(value) < 2 or value[-1:] != value[:1]:
            return None
        return value[1:-1]
    return value


def _types(front: bytes):
    """Every top-level `type:` value in a front matter, or None when one needs a parser."""
    values = [_scalar(match.group(1)) for match in _TYPE_LINE.finditer(front)]
    return None if any(value is None for value in values) else values


def _uid_declared(head: bytes, uid: bytes) -> bool:
    if any(_scalar(match.group(1)) == uid for match in _UID_LINE.finditer(head)):
        return True
    return any(match.group(1) == uid for match in _JSON_UID.finditer(head))


#: The index's JSON-lines files, the current one and the archive's: where the cheap path FINDS plans and the
#: roadmap (round 9, Argus A212's ruling). The current one must exist; the archive's may be absent.
_INDEX_FILES = ("vault/00-index.jsonl", "vault/00-archive-index.jsonl")
_PATH_KEY, _UID_KEY = b',"path":"', b'"uid":"'
#: A row the indexer stamped with a strict-parse verdict (`lib/frontmatter_verdict`) carries this key, under the indexer's own
#: constant; `_IndexView._verdict` reads it. Which rows mention a trigger word is `frontmatter_verdict.mentions`, the indexer's one
#: predicate, called on each line below.
_VERDICT_KEY = ('"' + frontmatter_verdict.KEY_PARSE + '":').encode()
#: The union SQLite image the index view is read from when it can be trusted (A213 2774, 2795), and the notes a call leaves when it could not be: `_call` prints the first.
_SQLITE_IMAGE = "vault/00-index.sqlite"
_NOTES: list = []


def _sqlite_unusable(root):
    """None when the SQLite image can answer for the JSON lines, else the reason it cannot (the view then scans the JSON lines, correct but slower, and the call says so).
    Usable means: the image exists; the CURRENT JSON-lines index exists too (a Studio whose current index file is gone has no index to find plans in: the scan then answers
    doubt, as it always did, whatever the image holds); the image is not OLDER than either JSON-lines file (the writers put both in one locked transaction, the image
    last, so an older image is one something else wrote past); it has the board columns (an image built before them is read by the scan until its next full rebuild);
    no row lacks them (a row written by a tool that did not know them); and the columns are CERTIFIED for the sealed generation the image is at (A213 2814, Metis 1586):
    the sealed writer's `route_record` moves a row, and the generation, without knowing the columns, behind a fresh image mtime, so the mtime alone cannot vouch for them.
    `lib/index_board_columns` states the rules (R1 to R6); here is R2, the only place the cheap path trusts the columns."""
    database = os.path.join(str(root), _SQLITE_IMAGE)
    try:
        image_time = os.stat(database).st_mtime_ns
    except OSError:
        return "there is no SQLite image"
    for number, name in enumerate(_INDEX_FILES):
        try:
            if os.stat(os.path.join(str(root), name)).st_mtime_ns > image_time:
                return f"the SQLite image is older than {name}"
        except OSError:
            if number == 0:
                return f"there is no {name}"
            continue
    try:
        connection = sqlite3.connect("file:" + urllib.parse.quote(database) + "?mode=ro", uri=True)
        try:
            have = {row[1] for row in connection.execute("PRAGMA table_info(entries)")}
            if not set(index_board_columns.NAMES) <= have:
                return "the SQLite image predates the board columns"
            if connection.execute("SELECT 1 FROM entries WHERE board_mentions IS NULL LIMIT 1").fetchone() is not None:
                return "some rows of the SQLite image lack the board columns"
            certified, sealed = index_board_columns.certified_generation(connection), index_board_columns.sealed_generation(connection)
            if certified is None or sealed is None or certified != sealed:
                return (f"the board columns are not certified for the index's sealed generation (certified {certified}, sealed {sealed}): "
                        "a writer that does not keep them has written since")
        finally:
            connection.close()
    except (sqlite3.Error, OSError) as error:
        return f"the SQLite image could not be read ({type(error).__name__})"
    return None


class _UidPaths:
    """`uid_paths` for the SQLite view: the paths of a uid, asked for on demand (only a touched record that cannot be read asks)."""

    def __init__(self, database):
        self.database = database

    def get(self, uid, default=()):
        connection = sqlite3.connect("file:" + urllib.parse.quote(self.database) + "?mode=ro", uri=True)
        try:
            found = [row[0] for row in connection.execute("SELECT board_path FROM entries WHERE uid = ? AND board_path IS NOT NULL", (str(uid),))]
        finally:
            connection.close()
        return found or default


class _IndexView:
    """One read of the index files for one call, by a byte filter (no JSON parse of the rows it does not
    need): the paths the index knows (`paths`), the paths of each uid (`uid_paths`), the paths of its
    release-plan and roadmap rows (`by_type`, the only rows parsed), and the paths of every row whose bytes
    mention `release-plan` or `roadmap` anywhere (`mentioning`: the finders' candidates, a superset of the
    typed rows, because the full computation's per-file rules test the file's text for those words, not its
    type: a note whose YAML does not parse and whose title says "release-plan" is an unreadable plan to
    `release_plan_records`). A row the indexer stamped with a verdict also yields `verdicts[path]`, the
    pair `(_fm_sha256, _fm_type)` when the verdict is `ok` and None when it is not (only stamped rows are
    parsed for it), which `settled` uses to leave out of the candidates exactly the rows the assertion
    would reject. `ok` is False when the current index file cannot be read: nothing can be found, and the
    call is doubt. The index FINDS; it never asserts."""

    def __init__(self, root):
        self.ok, self.paths, self.uid_paths, self.by_type, self.mentioning = True, set(), {}, {}, {}
        self.verdicts = {}
        self.source, self.fallback = "sqlite", None
        reason = _sqlite_unusable(root)
        if reason is None:
            try:
                self._from_sqlite(root)
                return
            except (sqlite3.Error, OSError) as error:
                reason = f"the SQLite image could not be read ({type(error).__name__})"
                self.paths, self.uid_paths, self.by_type, self.mentioning, self.verdicts = set(), {}, {}, {}, {}
        self.source, self.fallback = "jsonl", reason
        _NOTES.append(f"index read from the JSON lines, not the SQLite image ({reason}); "
                      "a full rebuild restores the fast read: python3 vault/tools/tropo-rebuild-index.py --apply")
        self._scan(root)

    def _from_sqlite(self, root):
        """The same fields from the SQLite image's board columns (`lib/index_board_columns`), written in the same transaction as the JSON lines: the plan homes' known
        paths by a path range, every typed or word-mentioning row by the mention bits, a uid's paths on demand. Equal to the scan field for field (a test holds it)."""
        database = os.path.join(str(root), _SQLITE_IMAGE)
        connection = sqlite3.connect("file:" + urllib.parse.quote(database) + "?mode=ro", uri=True)
        try:
            for home in _PLAN_HOMES:
                self.paths.update(row[0] for row in connection.execute(
                    "SELECT board_path FROM entries WHERE board_path >= ? AND board_path < ?", (home + "/", home + "0")))
            for path, bits, kind, parse, digest, fm_kind, stamped in connection.execute(
                    "SELECT board_path, board_mentions, board_type, board_fm_parse, board_fm_sha256, board_fm_type, board_has_stamp "
                    "FROM entries WHERE board_mentions > 0"):
                if not path:
                    continue            # the scan skips a row with no path
                for word, bit in index_board_columns.WORD_BIT.items():
                    if bits & bit:
                        self.mentioning.setdefault(word, []).append(path)
                if kind:
                    self.by_type.setdefault(kind, []).append(path)
                if stamped:
                    stamp = (digest, fm_kind) if parse == frontmatter_verdict.OK and isinstance(digest, str) and isinstance(fm_kind, str) else None
                    if path in self.verdicts and self.verdicts[path] != stamp:
                        stamp = None
                    self.verdicts[path] = stamp
        finally:
            connection.close()
        self.uid_paths = _UidPaths(database)

    def _scan(self, root):
        for number, name in enumerate(_INDEX_FILES):
            try:
                data = _read_all(os.path.join(str(root), name))
            except OSError:
                if number == 0:
                    self.ok = False
                continue
            for line in data.split(b"\n"):
                at = line.find(_PATH_KEY)
                if at < 0:
                    continue
                end = line.find(b'"', at + len(_PATH_KEY))
                path = line[at + len(_PATH_KEY):end].decode("utf-8", "replace")
                self.paths.add(path)
                start = line.find(_UID_KEY)
                if start >= 0:
                    uid = line[start + len(_UID_KEY):line.find(b'"', start + len(_UID_KEY))].decode("utf-8", "replace")
                    self.uid_paths.setdefault(uid, []).append(path)
                found = frontmatter_verdict.mentions(line)
                for word in found:
                    self.mentioning.setdefault(word, []).append(path)
                if found and _VERDICT_KEY in line:      # the indexer stamps the rows `mentions` selects: no other row has a verdict
                    self._verdict(line, path)
                if b'"type":"release-plan"' in line or b'"type":"roadmap"' in line:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if row.get("type") in ("release-plan", "roadmap") and row.get("path"):
                        self.by_type.setdefault(row["type"], []).append(row["path"])

    def _verdict(self, line, path) -> None:
        """Keep one OK-stamped row's (hash, strict type). A row whose verdict is not `ok`, a stamp that does not
        read as both a hash and a type, and two rows for one path that disagree, leave the path with NO verdict:
        never a reason to skip a file."""
        try:
            row = json.loads(line)
        except ValueError:
            row = {}
        digest, kind = row.get(frontmatter_verdict.KEY_SHA256), row.get(frontmatter_verdict.KEY_TYPE)
        stamp = (digest, kind) if row.get(frontmatter_verdict.KEY_PARSE) == frontmatter_verdict.OK and isinstance(digest, str) \
            and isinstance(kind, str) else None
        if path in self.verdicts and self.verdicts[path] != stamp:
            stamp = None
        self.verdicts[path] = stamp

    def settled(self, root, rel, word) -> bool:
        """True when the index row for `rel` settles that its file is not a `word` (release-plan or roadmap)
        record, so the finders may leave it out of the candidates: the indexer's strict-parse verdict is OK,
        its hash is the hash of the CURRENT file's front matter, and the type the strict parser read is not
        `word`. This is exactly the rejection `_plan_record` and the roadmap rule make for such a file. A row
        with no verdict (an old or mixed index, an unreadable front matter), a file that changed since, a file
        that cannot be read, or a strict type that IS the word is never settled: it is read from source."""
        stamp = self.verdicts.get(rel)
        if not stamp or stamp[1] == word:
            return False
        try:
            with open(os.path.join(str(root), rel), "rb") as handle:
                data = handle.read()
            # The text the indexer hashed is `Path.read_text(encoding="utf-8", errors="replace")`: universal newlines, so a file with a
            # carriage return is read that way; without one the same text is the bytes decoded, which is cheaper.
            text = (Path(str(root), rel).read_text(encoding="utf-8", errors="replace") if b"\r" in data
                    else data.decode("utf-8", "replace"))
        except OSError:
            return False
        return frontmatter_verdict.front_sha256(text) == stamp[0]

    def unknown(self, root) -> list:
        """The `.md` files in the plan homes the index does not know: read from source, never skipped."""
        out = []
        for home in _PLAN_HOMES:
            folder = os.path.join(str(root), home)
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            out += [os.path.join(folder, name) for name in names
                    if name.endswith(".md") and f"{home}/{name}" not in self.paths]
        return out


def _plan_record(path):
    """`work_view.release_plan_records`' rule for ONE file, word for word: the plan record it would read
    from this file, or None. The cheap path asserts every plan it finds with it (a test holds the plans it
    finds equal to `release_plan_records` on every plan shape)."""
    from lib.governed_path import frontmatter_text
    path = Path(path)
    try:
        head = frontmatter_text(path)
    except Exception:  # noqa: BLE001 - an over-long block is unreadable, named (as release_plan_records)
        head = ""
    if head is None or "release-plan" not in head:
        return None
    try:
        front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except (R.UnreadableRoadmap, OSError):
        return {"uid": path.stem.rsplit("-", 1)[-1], "path": path, "front": {}, "read": "unreadable"}
    if str(front.get("type") or "").strip() != "release-plan":
        return None
    uid = str(front.get("uid") or "").strip().strip("'\"")
    return {"uid": uid, "path": path, "front": front, "read": "ok"} if uid else None


def _candidates(root, index, touched_paths, word) -> list:
    """The files the finders read from source for `word` (`release-plan` or `roadmap`), in the order they are
    asserted: the index's rows typed as the word; the rows whose bytes mention it, UNLESS the row settles that
    its file is not a `word` record (`_IndexView.settled`); the plan-home files the index does not know; the
    touched records' own files. ONE rule for both finders, so the plans and the roadmap are found the same way."""
    typed = set(index.by_type.get(word, ()))
    candidates = [os.path.join(str(root), rel) for rel in index.by_type.get(word, ())]
    candidates += [os.path.join(str(root), rel) for rel in index.mentioning.get(word, ())
                   if rel not in typed and not index.settled(root, rel, word)]
    candidates += index.unknown(root)
    candidates += [str(path) for path in touched_paths if _in_plan_home(root, path)]   # the touched, from source
    return candidates


def _found_plans(root, index, touched_paths) -> list:
    """The plans, FOUND by the index's release-plan rows, by the rows that mention the word unless the row
    settles that its file is not a plan (`_IndexView.settled`: the indexer's own strict-parse verdict, its
    hash current, a strict type that is not the word), by the plan-home files the index does not know, and
    by the touched records' own files (a touched record is always read from source, so one retyped into a
    plan is a plan for this call whatever the index says); each ASSERTED by `_plan_record`. Sorted as
    `release_plan_records` sorts. Residual (disclosed, never waived): an UNTOUCHED record the index knows as
    another type and raw-edited into a plan is not found until the index is refreshed."""
    found, seen = [], set()
    for candidate in _candidates(root, index, touched_paths, "release-plan"):
        key = os.path.realpath(candidate)
        if key in seen:
            continue
        seen.add(key)
        record = _plan_record(candidate)
        if record is not None:
            found.append(record)
    return sorted(found, key=lambda plan: (plan["uid"], str(plan["path"])))


def _roadmap_sources(root, index, touched_paths) -> list:
    """The active roadmap sources, FOUND as `_found_plans` finds plans, each ASSERTED by
    `lib/roadmap.find_roadmap_sources`' rule for one file, word for word (a test holds them equal). The rows
    that mention the word are candidates unless the row settles that the file is not a roadmap, as for plans."""
    found, seen = [], set()
    for candidate in _candidates(root, index, touched_paths, "roadmap"):
        key = os.path.realpath(candidate)
        if key in seen:
            continue
        seen.add(key)
        path = Path(candidate)
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:4096]
        except OSError:
            continue
        if "type: roadmap" not in head:
            continue
        try:
            fm = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        except R.UnreadableRoadmap:
            found.append(path)          # surfaced by the selection, as find_roadmap_sources does
            continue
        if str(fm.get("type", "")).strip() != "roadmap":
            continue
        if str(fm.get("state", "active")).strip() != "active":
            continue
        found.append(path)
    return sorted(found)


def _found_roadmap(root, index, touched_paths):
    """The roadmap selection `select_active_roadmap` would make from the sources found, or None (doubt) when
    two or more parse: ranking them is the full computation's (its rule is not copied here)."""
    parsed, unreadable = [], []
    for path in _roadmap_sources(root, index, touched_paths):
        try:
            parsed.append(R.load_roadmap(path))
        except R.UnreadableRoadmap as exc:
            unreadable.append((path, str(exc)))
    if len(parsed) > 1:
        return None
    return R.Selection(roadmap=parsed[0] if parsed else None, unreadable=unreadable)


def _record_facts(root, touched) -> dict:
    """THE record reader, for both paths: each touched uid's file through the governed resolver, its `refs`
    from its front matter, or, when no file is found or its front matter does not parse, the uid tokens of
    the plan-home files that carry it (`_unread_relations`). `type` is its source type (a touched record is
    always read from source)."""
    facts = {}
    for uid in touched:
        path = R.resolve_record(uid, root)
        front = None
        if path is not None:
            try:
                front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            except (R.UnreadableRoadmap, OSError):
                front = None
        if front is None:
            # Round 6: relations that cannot be read are not "every page" (`_unread_relations`).
            tokens, every = _unread_relations(root, uid, path)
            facts[uid] = {"path": path, "type": None, "refs": None, "tokens": tokens, "every": every}
            continue
        refs = front.get("refs") or []
        refs = {str(ref).strip().strip("'\"") for ref in ([refs] if isinstance(refs, str) else refs)}
        facts[uid] = {"path": path, "type": str(front.get("type") or "").strip(), "refs": refs,
                      "tokens": set(), "every": False}
    return facts


def _cheap_inputs(root, touched):
    """The relation rule's inputs, read cheaply, or None (doubt: the full computation runs) when they cannot
    settle it. Doubt: no current index file to find plans in; two or more roadmaps that parse (ranking them
    is the full computation's); a touched release-page definition (its identity is read by the full scan
    in `load_release_definition`, and a touched definition reaches every page)."""
    index = _IndexView(root)
    if not index.ok:
        return None
    expanded = _expand(root, touched)
    records = _record_facts(root, expanded)
    if any(fact["type"] == "board-definition" for fact in records.values()):
        return None
    touched_paths = [fact["path"] for fact in records.values() if fact["path"] is not None]
    selection = _found_roadmap(root, index, touched_paths)
    if selection is None:
        return None
    return expanded, _found_plans(root, index, touched_paths), selection, records


def _in_plan_home(root, path) -> bool:
    relative = os.path.relpath(os.path.realpath(str(path)), os.path.realpath(str(root))).split(os.sep)
    return "/".join(relative[:2]) in _PLAN_HOMES


def _plan_home_carriers(root, uid: str, index=None) -> list:
    """Every plan-home file a reader that enumerates the plan homes could take for `uid`'s: one NAMED by
    it (`<uid>.md`, `<slug>-<uid>.md`, `<uid>.py`, `<uid>.json`; declared or not, since a reader may take a
    uid from a name) and one whose front matter declares it under another name.

    Round 9 (Argus A212: derived reads find, source asserts). A file named by the uid is found by the
    listing. One that declares it under another name is FOUND through the index rows that carry the uid,
    and among the files the index does not know, and every one is ASSERTED from its own front matter.
    Residual, as for plans: a file the index knows under another uid and raw-edited to declare this one is
    not found until the index is refreshed."""
    want, out = uid.encode(), []
    index = index if index is not None else _IndexView(root)
    for home in _PLAN_HOMES:
        folder = os.path.join(str(root), home)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name in (f"{uid}.md", f"{uid}.py", f"{uid}.json") or (
                    name.endswith(f"-{uid}.md") and len(name) > len(uid) + 4):
                out.append(os.path.join(folder, name))
    named = set(out)
    candidates = [os.path.join(str(root), rel) for rel in index.uid_paths.get(uid, ())
                  if "/".join(rel.split("/")[:2]) in _PLAN_HOMES]
    candidates += index.unknown(root)
    for path in dict.fromkeys(candidates):
        if path in named or not path.endswith(".md"):
            continue
        try:
            head = _read_head(path)
            front = _front(head)
            if front is None and head.startswith(b"---"):
                front = _front(_read_all(path))
        except OSError:
            continue
        if front is not None and want in front and _uid_declared(front, want):
            out.append(path)
    return out


def _unread_relations(root, uid: str, path) -> tuple:
    """Round 6 (round 5's finding 4): (uid tokens that may tie the record to a page, may it reach every
    page?) for a touched uid whose relations the readers cannot read: no file the governed resolver finds,
    or front matter that does not parse.

    The readers that follow a record by enumeration (`decision_facts`, the working lists) read only the
    plan homes. So a file anywhere else (a tool, a skill, a capsule, a memory entry; any `.py` or `.json`),
    or no file at all, reaches a page only as something a plan names (direction 1, which the caller has
    already matched) or something a page lists (the caller's sidecars): its tokens are empty. A plan-home
    file is bounded by its own bytes, since a `refs` entry or a list row is a uid literal in them. Only a
    carrier that is, or may be, a plan, a roadmap or a definition (or whose type only a parser can read)
    may reach every page."""
    if path is not None:
        carriers = [str(path)] if _in_plan_home(root, path) else []
    else:
        carriers = _plan_home_carriers(root, uid)
    tokens = set()
    for carrier in carriers:
        try:
            data = _read_all(carrier)
        except OSError:
            return set(), True
        front = _front(data)
        if front is None:
            if any(kind in data for kind in _SELF_TIED_TYPES):
                return set(), True
            types = []
        else:
            types = _types(front)
            if types is None or _SELF_TIED_TYPES & set(types):
                return set(), True
        if b"list" in types:
            match = _DATA_PATH_LINE.search(front or b"")
            relative = (_scalar(match.group(1)) if match else None) or f"vault/lists/{uid}.jsonl".encode()
            try:
                data += b"\n" + _read_all(os.path.join(str(root), relative.decode("utf-8", "replace")))
            except OSError:
                pass                            # an absent row file is a list with no rows
        tokens |= {token.decode() for token in _UID_TOKEN.findall(data)}
    return tokens, False


def _plan_members(front) -> frozenset:
    """A plan's members as the relation rule reads them: `work_view.frozen_population`'s `members` together
    with its `declared` (one of the two is the plan's quote-stripped `dev_spec_uids`, by lock state; both are
    empty when that field does not read as a list). Read without `frozen_population` itself, whose bound
    manifest check opens a file and cannot change the set; a test holds the two equal on every plan shape."""
    from lib.release_gate_inputs import GateInputError, fan_in_members
    try:
        return frozenset(fan_in_members(front))
    except GateInputError:
        return frozenset()


def _plan_version(front) -> str:
    """A plan's version as `work_view.plan_version` reads it (a test holds the two equal)."""
    return R.normalize_release(front.get("release_version"))[0]


def relation_rule(touched, former_releases, plans, roadmap, records, sidecars) -> tuple:
    """THE relation rule: (plan uids the touched records reach, may they reach every page?).

    Round 9 (Argus A212's AC10 ruling: "selection is decided once"). The ONE function both paths call: the
    cheap path (`_quick_unaffected`) and the full computation (`_relationships`, then `_run` and
    `_index_failure`). A pure function of plain data, so a test calls it with fixtures and a control can swap
    it: `touched`, the uids (a list already expanded to its rows' records); `former_releases`, the releases a
    record left; `plans`, plan records as `work_view.release_plan_records` returns them; `roadmap`, a
    selection as `lib/roadmap.select_active_roadmap` returns one (None when there is none to read);
    `records`, each touched uid's facts as `_record_facts` reads them; `sidecars`, the pages' sidecars.

    A record reaches a plan when: it is the plan; it is the active roadmap (every plan with a version); it is
    in the plan's frozen or declared members; a roadmap row places it on the plan's version, or it left that
    version (`former_releases`); it is a plan, and the plan shares its version (every plan declaring it); its
    `refs` name the plan's uid, a member or a row placed on its version; a page lists it (shown, or withheld
    by its hash). When its front matter cannot be read, the uid tokens of the plan-home files that carry it
    stand for its refs (`_unread_relations`, the only place a uid-anywhere reading survives), and a carrier
    that may be a plan, a roadmap or a definition makes the answer uncertain: every page.

    Round 6 (round 5's findings 3 and 4; Talos's ruling 1b). The second value is True only when a
    touched record may reach every page and its own sources cannot say which: a plan, roadmap or
    definition the readers cannot read (`_unread_relations`), or no roadmap selection at all. It is no
    longer True for an unreadable plan or roadmap elsewhere in the Studio, nor for a touched record whose
    relations cannot be read: an unreadable plan's page shows none of its members (`release_page_model`
    returns before reading one), an unreadable roadmap places nothing on any page, and a record whose
    relations cannot be read reaches the plans that name it, the pages that list it, and (in a plan home)
    the plans its own bytes name.

    Round 7 (task f0154fd941e2), two pages the full computation itself missed:
    (a) a touched release plan reaches every plan that declares its version, since a version two live
        plans declare is `shared` on each page (`work_view.planned_population`): a second plan on a
        version turns the first plan's page shared, and a plan leaving it (closed, archived) turns it back;
    (b) a touch of the active roadmap reaches every plan with a version, since the roadmap is a contributor
        of each such page: a roadmap that is born or becomes readable ends "no roadmap" on pages rendered
        before it, which no sidecar could list. For a roadmap already bound it is the set the sidecars
        name, so a placement costs no more than before."""
    affected, uncertain = set(), False
    plan_uids = {plan["uid"] for plan in plans}
    members = {}
    for plan in plans:
        if plan.get("read") != "ok":
            continue                    # its page shows no member; a touch of the plan itself is matched below
        members[plan["uid"]] = set(_plan_members(plan["front"]))
    releases = {R.normalize_release(value)[0] for value in former_releases}
    if roadmap is None:
        uncertain = True
    rows = roadmap.roadmap.rows if roadmap is not None and roadmap.roadmap is not None else []
    placed_by_plan = {plan["uid"]: {row.record for row in rows
                                    if row.normalized_release == _plan_version(plan["front"])}
                      for plan in plans if plan.get("read") == "ok"}
    version_of = {plan["uid"]: _plan_version(plan["front"]) for plan in plans if plan.get("read") == "ok"}
    active_roadmap = roadmap.roadmap.uid if roadmap is not None and roadmap.roadmap is not None else None
    for uid in touched:
        if uid in plan_uids:
            affected.add(uid)
            releases.add(version_of.get(uid, ""))          # round 7 (a): every plan declaring its version
        if active_roadmap is not None and uid == active_roadmap:
            affected |= {plan_uid for plan_uid, version in version_of.items() if version}   # round 7 (b)
        for plan_uid, named in members.items():
            if uid in named:
                affected.add(plan_uid)
        releases |= {row.normalized_release for row in rows if row.record == uid}
        fact = records.get(uid) or {"refs": None, "tokens": set(), "every": True}
        if fact["refs"] is None and fact["every"]:
            uncertain = True            # it may reach every page: a plan, roadmap or definition no reader reads
            continue
        hits = set(fact["refs"]) if fact["refs"] is not None else set(fact["tokens"])
        for plan_uid in plan_uids:
            if hits & ({plan_uid} | members.get(plan_uid, set()) | placed_by_plan.get(plan_uid, set())):
                affected.add(plan_uid)
    releases.discard("")
    for plan in plans:
        if plan.get("read") == "ok" and _plan_version(plan["front"]) in releases:
            affected.add(plan["uid"])
    affected |= {plan_uid for plan_uid, saved in (sidecars or {}).items() if _lists(plan_uid, saved, touched)}
    return affected, uncertain


def _relationships(root, touched, former_releases, plans, roadmap) -> tuple:
    """The full computation's call of THE relation rule: its plans and roadmap as the full computation read
    them (`work_view.release_plan_records`, `select_active_roadmap`: the complete source scans), the touched
    records read by the one record reader, and the pages' sidecars."""
    return relation_rule(touched, former_releases, plans, roadmap, _record_facts(root, touched), _sidecars(root))


# --------------------------------------------------------------------------- #
# Fingerprint                                                                  #
# --------------------------------------------------------------------------- #
def fingerprint(*, definition, audience, binding=None, plan_uid=None) -> str:
    """sha256 over everything the page bytes are a function of (AC4)."""
    payload = {"schema": work_view.RELEASE_PAGE_SCHEMA, "definition": definition["identity"],
               "audience": audience.label, "authority": audience.revision, "plan": plan_uid}
    if binding is not None:
        payload.update({
            "contributors": sorted(binding["contributors"].items()),
            "withheld": sorted(_hash_uid(plan_uid, uid) for uid in binding["withheld"]),
            "receipts": binding["receipts"], "events": binding["events"],
            "anchor": binding["anchor"]})
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- #
# The run                                                                      #
# --------------------------------------------------------------------------- #
class _Context:
    def __init__(self, root, spelled, *, plans=None, roadmap=None):
        self.root = root
        self.spelled = spelled
        self.definition = load_release_definition(root)
        self.audience = publication_audience(root, self.definition)
        self.plans = work_view.release_plan_records(root) if plans is None else plans
        self.roadmap = R.select_active_roadmap(root) if roadmap is None else roadmap
        self._events = None

    @property
    def events(self):
        if self._events is None:
            self._events = work_view.load_events(self.root)
        return self._events

    def identity(self, plan_uid) -> dict | None:
        """The CURRENT publication identity, or None when the audience does not resolve."""
        if self.audience.mode not in ("studio", "group"):
            return None
        return {"plan_uid": plan_uid, "audience": self.audience.label,
                "schema": work_view.RELEASE_PAGE_SCHEMA, "definition": self.definition["identity"]}

    def sidecar(self, plan_uid, fp, binding, state) -> dict:
        return {"schema": work_view.RELEASE_PAGE_SCHEMA, "plan_uid": plan_uid,
                "audience": self.audience.label, "authority": self.audience.revision,
                "definition": self.definition["identity"], "fingerprint": fp,
                "anchor": (binding or {}).get("anchor"),
                "contributors": sorted((binding or {}).get("contributors", {})),
                "withheld": sorted(_hash_uid(plan_uid, uid) for uid in (binding or {}).get("withheld", [])),
                "state": state, "failure": None, "repair": None}


def _page_digest(root, plan_uid) -> str | None:
    page, _side = work_view.release_paths(root, plan_uid)
    try:
        return hashlib.sha256(page.read_bytes()).hexdigest()
    except OSError:
        return None


def _fail(ctx, plan_uid, failure, fp=None, unverified=()) -> PlanOutcome:
    repair = work_view.release_repair(plan_uid)
    state = work_view.retain_or_withhold(
        ctx.root, plan_uid, identity=ctx.identity(plan_uid), still_visible=ctx.audience.all_admitted,
        failure=failure, repair=repair, fingerprint=fp, unverified=unverified)
    return PlanOutcome(plan_uid, state, True, fp, failure)


def _refresh_plan(ctx, plan_uid, *, force=False) -> PlanOutcome:
    saved = work_view.read_release_sidecar(ctx.root, plan_uid)
    audience = ctx.audience
    if audience.mode == "unavailable":
        failure = f"the publication audience is unavailable: {audience.reason}"
        if not force and saved.get("state") == "unavailable" and saved.get("failure") == failure \
                and _page_digest(ctx.root, plan_uid) == saved.get("page_sha256"):
            return PlanOutcome(plan_uid, "unavailable", False, None, failure)
        return _fail(ctx, plan_uid, failure)
    if audience.mode == "unconfigured":
        fp = fingerprint(definition=ctx.definition, audience=audience, plan_uid=plan_uid)
        if not force and saved.get("state") == "unconfigured" and saved.get("fingerprint") == fp:
            return PlanOutcome(plan_uid, "unconfigured", False, fp)
        try:
            model = work_view.unconfigured_model(plan_uid, definition=ctx.definition,
                                                 declare=_declare(ctx.definition))
            document = work_view.portable_paths(work_view.render_page(model), ctx.root, ctx.spelled)
            sidecar = ctx.sidecar(plan_uid, fp, None, "unconfigured")
            sidecar.update(failure=f"{audience.reason}; {_declare(ctx.definition)}",
                           repair=work_view.release_repair(plan_uid))
            work_view.publish_release_page(ctx.root, plan_uid, document, sidecar)
        except Exception as error:  # noqa: BLE001 - the failure rule, never a raise
            return _fail(ctx, plan_uid, f"the unconfigured page could not be published ({type(error).__name__})", fp)
        return PlanOutcome(plan_uid, "unconfigured", True, fp, audience.reason, model)
    try:
        model, binding = work_view.release_page_model(
            ctx.root, plan_uid, audience=audience, definition=ctx.definition,
            plans=ctx.plans, roadmap=ctx.roadmap, events=ctx.events)
        fp = fingerprint(definition=ctx.definition, audience=audience, binding=binding, plan_uid=plan_uid)
    except Exception as error:  # noqa: BLE001 - the failure rule, never a raise
        return _fail(ctx, plan_uid, f"the page model could not be built ({type(error).__name__})")
    if not force and saved.get("state") == "current" and saved.get("fingerprint") == fp:
        return PlanOutcome(plan_uid, "current", False, fp, None, model)
    try:
        document = work_view.portable_paths(work_view.render_page(model), ctx.root, ctx.spelled)
        work_view.publish_release_page(ctx.root, plan_uid, document,
                                       ctx.sidecar(plan_uid, fp, binding, "current"))
    except Exception as error:  # noqa: BLE001 - the failure rule, never a raise
        return _fail(ctx, plan_uid, f"the page could not be rendered or published ({type(error).__name__})", fp)
    return PlanOutcome(plan_uid, "current", True, fp, None, model)


def _index_failure(ctx, touched, former_releases, unverified) -> dict:
    """Step 2: no page is rendered over a failed index; each selected page takes the rule."""
    sidecars = _sidecars(ctx.root)
    # Three inputs, none of them the failed index: the touched records' relationships as
    # their own sources state them now, the pages that listed a touched uid, and, when the
    # set cannot be established or the definition itself was touched, every existing page.
    # Round 6 (Talos's ruling 1b): "cannot be established" now means only that a touched
    # record may reach every page (`_relationships`), so a failed `--only` of a uid that
    # affects nothing (a typo) marks nothing.
    related, uncertain = _relationships(ctx.root, touched, former_releases, ctx.plans, ctx.roadmap)
    listed = {plan_uid for plan_uid, saved in sidecars.items() if _lists(plan_uid, saved, touched)}
    definition_touched = bool(set(touched) & set(ctx.definition.get("uids") or []))
    selected = related | listed | (set(sidecars) if (uncertain or definition_touched) else set())
    outcomes = {}
    for plan_uid in sorted(selected):
        if plan_uid not in sidecars and plan_uid not in {plan["uid"] for plan in ctx.plans}:
            continue
        outcomes[plan_uid] = _fail(ctx, plan_uid, "the caller's index refresh failed; this page could not be "
                                   "refreshed over an unverified index", unverified=unverified)
    return outcomes


def _run(root, spelled, touched, former_releases, index_ok, *, plans=None, force=False) -> dict:
    if plans is not None:
        ctx = _Context(root, spelled)
        known = {plan["uid"] for plan in ctx.plans} | set(_sidecars(root))
        chosen = sorted(known if not plans else {str(uid) for uid in plans})
        return {uid: (_refresh_plan(ctx, uid, force=force) if uid in known else
                      PlanOutcome(uid, "unknown", False, None, "no release plan or page carries this uid"))
                for uid in chosen}
    sidecars = _sidecars(root)
    # Round 5 (AC10): "no page is affected" is decided first, on source bytes. Only a call that may
    # affect a page pays for the page modules, step 3's index-row refresh and the source walks;
    # a page that renders still renders from rows step 3 has proven current.
    if index_ok and _quick_unaffected(root, touched, former_releases, sidecars):
        return {}
    touched = _expand(root, touched)
    if not index_ok:
        return _index_failure(_Context(root, spelled), touched, former_releases, touched)
    failed = [uid for uid in _stale_rows(root, touched) if not _freshen(root, uid)]
    if failed:
        return _index_failure(_Context(root, spelled), touched, former_releases, failed)
    plan_records, roadmap = work_view.release_plan_records(root), R.select_active_roadmap(root)
    ctx = _Context(root, spelled, plans=plan_records, roadmap=roadmap)
    affected, uncertain = _relationships(root, touched, former_releases, ctx.plans, ctx.roadmap)
    for plan_uid, saved in sidecars.items():
        if _lists(plan_uid, saved, touched) or saved.get("authority") != ctx.audience.revision:
            affected.add(plan_uid)
    if uncertain or set(touched) & set(ctx.definition.get("uids") or []):
        affected |= {plan["uid"] for plan in ctx.plans} | set(sidecars)
    return {uid: _refresh_plan(ctx, uid) for uid in sorted(affected)}


def _summary(result) -> str | None:
    if result.refused:
        return f"release pages: not refreshed ({result.refused})"
    if result.error:
        return f"release pages: refresh failed ({result.error}); repair: " + \
               "python3 vault/tools/tropo-render-roadmap.py --refresh-releases"
    written = [o for o in result.plans.values() if o.wrote]
    if not written:
        return None
    states = {}
    for outcome in written:
        states.setdefault(outcome.state, []).append(outcome.plan_uid)
    return "release pages: " + "; ".join(f"{state} {', '.join(sorted(uids))}"
                                         for state, uids in sorted(states.items()))


def _call(studio_root, gesture, body) -> RefreshResult:
    result = RefreshResult(gesture=str(gesture))
    del _NOTES[:]
    try:
        with _process_guard() as admitted:
            if not admitted:
                result.refused = "re-entrant call refused by the process guard"
            else:
                held = _held_source_lock()
                if held:
                    result.refused = f"called while this process holds {held}"
                else:
                    spelled = Path(os.path.abspath(studio_root))
                    root = Path(studio_root).resolve()
                    result.plans = body(root, spelled)
    except (Exception, SystemExit) as error:  # noqa: BLE001 - never raises into a caller
        result.error = type(error).__name__
    result.line = _summary(result)
    if _NOTES:      # the cheap path read the JSON lines because the SQLite image could not answer: a slower, correct call that says so (A213 2795 (3))
        result.line = "release pages: " + _NOTES[0] if not result.line else result.line + " | " + _NOTES[0]
    if result.line:
        try:
            print(result.line, file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
    return result


def refresh_after_write(studio_root, touched, *, gesture, former_releases=(), index_ok=True) -> RefreshResult:
    """Refresh every release page the gesture affected. Never raises (see the module doc)."""
    touched = [str(uid) for uid in (touched or ()) if uid]
    former = [str(value) for value in (former_releases or ()) if value]
    return _call(studio_root, gesture,
                 lambda root, spelled: _run(root, spelled, touched, former, bool(index_ok)))


def refresh_plans(studio_root, plan_uids=None, *, gesture="repair", force=True) -> RefreshResult:
    """Render the named plans (every plan when none) — the repair command's entry."""
    chosen = [str(uid) for uid in (plan_uids or ()) if uid]
    return _call(studio_root, gesture,
                 lambda root, spelled: _run(root, spelled, (), (), True, plans=chosen, force=force))


def release_states(studio_root) -> list:
    """Read-only: every sidecar's plan, page path, state, fingerprint and repair."""
    root = Path(studio_root)
    out = []
    for plan_uid, saved in sorted(_sidecars(root).items()):
        page, _side = work_view.release_paths(root, plan_uid)
        out.append({"plan_uid": plan_uid, "page": str(page.relative_to(root)),
                    "state": saved.get("state"), "fingerprint": saved.get("fingerprint"),
                    "failure": saved.get("failure"), "repair": saved.get("repair")})
    return out
