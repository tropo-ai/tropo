"""The people tool's index reader (ERM B3, dev-spec f01506d061f0, AC1).

    load_corpus(studio_root, include_archived=False) -> Corpus | Refusal

CANDIDATES COME FROM THE INDEX, EVERY ASSERTION FROM THE RECORD. The reader opens
`vault/00-index.sqlite` read-only and selects its candidates from the `entries` table by `type`
(person, company, interaction and task, and the principal registry's principal records) and
`state`: every current row of those types; the archived rows of the party types always, because
a merged party resolves through its `merged_into`; the archived interactions and tasks only when
`include_archived` asks for them. `fm_json` is used for candidate selection only: the path the
indexer read (a hint `governed_path` verifies) and the scalars the stale check compares. It is
never asserted from: the
indexer's projection drops nested maps (`identifiers`) and flattens lists of maps
(`participants`) to strings. Each candidate's file is then found through `lib/governed_path`
(a slug-prefixed name resolves; the frontmatter must declare the uid) and its frontmatter is
parsed by the Studio's YAML loader (`lib/fast_yaml`, the verified C build of `yaml.safe_load`)
before anything is said about it. The reader never lists `vault/files/` to find candidates: a
file the index does not hold is not a candidate.

A RECORD CHANGED SINCE IT WAS INDEXED is read as it is on disk and carries an `index_stale`
caveat naming it. Decided PER ROW, never from the database's one mtime, which moves with every
single-row refresh (phase 2, Part 0): for each record an answer asserts from, `stale_caveats`
re-derives the row with the indexer's own front-matter reader (`process_file` in
`tropo-rebuild-index.py`, loaded by path, read-only) and compares it with the stored row both
ways: a changed or added key, a removed key, a moved file, the backfilled scope; any doubt (the
indexer cannot be loaded, the row cannot be compared) answers stale. A file modified after the
index file is re-derived AT LOAD: its row equal, it is current (the real minter writes a file just
after its own index step: Orpheus O44's walk); the mtime is a reason only beside a doubt, when the
row could not be re-derived. One cheap reason is kept beside the derivation, computed at load for
every record: a field that steers selection (`type`, `status`, `state`, `merged_into`,
`superseded_by`, `principal_uid`, `principal_class`) disagrees with what the index holds. A body-only edit is not
seen (the row holds no body), which is safe because nothing an answer asserts comes from a body.
The file decides what the record is; a record whose file now declares a type the reader does not
load is left out, named.

ARCHIVED AND SUPERSEDED. A record is archived when its file says `state: archived`,
`status: archived` or `status: superseded`, or carries `superseded_by`. It is left out of the
visible sets by default; `include_archived` brings it in, labelled (`archived`,
`archived_reason`). Archived parties stay loaded either way, because a merged party is resolved
through its `merged_into`.

MERGED PARTIES (resolution only). `merge_target(uid)` follows ONE hop: an archived party with
`merged_into` names its survivor when the survivor is a current record of the same type. A
survivor that was itself merged is a `merge-chain` finding, one that leads back to where it
started a `merge-cycle`, and a survivor that is missing, archived or of another type a
`merge-target-invalid`: each named, never followed further, never a loop. Interactions are
loaded as recorded: no participant uid is ever re-pointed.

THE PRINCIPAL REGISTRY is the active principal records (`type: principal`), found through the
index like every other candidate and read from their files; a human principal is one with
`principal_class: human` that the Studio's own principal identity
(`.tropo/scripts/lib/_identity.py`) counts as active.

THE TASK LIFECYCLE is the task capsule's, never a list kept here: the capsule is found through
the index (its `capsule-definition` row whose file name `lib/lifecycle_machine` resolves to the
type `task`) and its declaration is parsed by `lib/lifecycle_machine`: the statuses with their
`terminal` flags, and the `state` enumeration.

AN UNUSABLE INDEX is a named refusal object, never a traceback and never a walk: `index-missing`,
`index-unreadable` (not a database, or a query on it fails), `index-incomplete` (no `entries`
table, a column the reader needs is missing, or no row at all), each with the command that
rebuilds it and the exit code the tool gives it (3). A problem in one record is a caveat naming
it, and the reader continues. Every refusal the people tool's libraries give is in REFUSALS.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

from lib import fast_yaml, governed_path, lifecycle_machine

INDEX_RELATIVE = Path("vault") / "00-index.sqlite"
REFRESH_COMMAND = "python3 vault/tools/tropo-rebuild-index.py --apply"
#: The kinds of record the people tool answers from (AC1).
PARTY_TYPES = ("person", "company")
RECORD_TYPES = ("person", "company", "interaction", "task")
#: The principal registry's record types, as the Studio's principal identity reads them.
REGISTRY_TYPES = ("principal", "human")
CAPSULE_TYPE = "capsule-definition"
TASK_TYPE = "task"
#: The columns the reader needs from `entries`.
REQUIRED_COLUMNS = ("uid", "type", "status", "state", "fm_json")
#: Selection fields compared between the index and the file: the typed columns, then the
#: scalars the indexer projects into fm_json.
COLUMN_FIELDS = ("type", "status", "state")
PROJECTED_FIELDS = ("merged_into", "superseded_by", "principal_uid", "principal_class")
#: Keys the index writes AFTER the indexer's front-matter reader (`process_file`): the location
#: (`path`) and the Gardener pass (the scope backfill, the segment, the supersession projection,
#: wall-clock age, decay, inbound edges). A stored key outside this set that the reader no longer
#: derives was removed from the source, OR is a nested map the reader drops (an empty `identifiers: {}`
#: is stored as the text '{}'; once it holds an identifier the reader derives no `identifiers` key at
#: all), so the caveat names no direction (f01574fd949d item 3). NO SHARED NAME EXISTS for this list (Talos T110's ruling 5,
#: searched): the writer assigns each key by hand (lib/gardener.apply_gardener_pass and the indexer's
#: `path` sites), and the release-board adapter keeps its own copy. A key the Gardener adds later
#: makes every checked row read stale: it fails safe, loudly.
INDEX_DERIVED_KEYS = frozenset({"path", "extraction_scope", "segment", "superseded_os",
                                "superseded_by_projection", "wall_clock_age_days", "decay",
                                "inbound_live_edges"})
#: THE EXIT TABLE (AC11), the one home of every exit the people tool gives:
EXIT_ANSWERED = 0      # an answer was produced (including "no introduction on record")
EXIT_UNANSWERED = 1    # the tool could not answer (AMBIGUOUS, MAYBE, NONE, a refusal of the question)
EXIT_USAGE = 2         # usage
EXIT_UNUSABLE = 3      # the data or the index is unusable
#: The audit (AC10) exits 1 on any violation.
EXIT_VIOLATIONS = EXIT_UNANSWERED
#: EVERY refusal the people tool's libraries and tool give, and its exit (accepted by Talos T110).
REFUSALS = {
    "index-missing": EXIT_UNUSABLE,
    "index-unreadable": EXIT_UNUSABLE,
    "index-incomplete": EXIT_UNUSABLE,
    "task-lifecycle-unavailable": EXIT_UNUSABLE,
    "query-has-no-letters": EXIT_UNANSWERED,
    "merge-chain": EXIT_UNANSWERED,
    "merge-cycle": EXIT_UNANSWERED,
    "merge-target-invalid": EXIT_UNANSWERED,
    "no-human-principal": EXIT_UNANSWERED,
    "principal-has-no-person-record": EXIT_UNANSWERED,
    "party-is-the-principal": EXIT_UNANSWERED,
    "usage": EXIT_USAGE,
    "not-built": EXIT_USAGE,
    # AC9, the briefing: a destination that does not resolve inside boards/ is the caller's usage; a
    # briefing whose text would hold an email or a phone could not be given (it is not written)
    "out-not-contained": EXIT_USAGE,
    "brief-holds-contact-detail": EXIT_UNANSWERED,
}
INDEX_EXIT = REFUSALS["index-missing"]
_NULLS = ("", "null", "~", "None")


@dataclass
class Refusal:
    """The index cannot be used: a named cause and the way forward, never a traceback."""

    code: str
    cause: str
    way_forward: str
    exit_code: int = INDEX_EXIT
    status: str = "REFUSED"

    def to_dict(self) -> dict:
        return {"status": self.status, "code": self.code, "cause": self.cause,
                "way_forward": self.way_forward, "exit_code": self.exit_code}


@dataclass
class Record:
    """One record as its file says it is, with what the index said beside it."""

    uid: str
    type: str
    fm: dict
    path: str
    body: str
    archived: bool = False
    archived_reason: Optional[str] = None
    stale: list = field(default_factory=list)

    @property
    def name(self) -> str:
        value = self.fm.get("name") or self.fm.get("title") or self.uid
        return str(value)

    def label(self) -> dict:
        return {"uid": self.uid, "name": self.name, "kind": self.type, "path": self.path,
                "archived": self.archived, "archived_reason": self.archived_reason}


@dataclass
class MergeStep:
    """Where a merged party resolves: a survivor uid, or a finding (never both)."""

    survivor: Optional[str] = None
    finding: Optional[dict] = None


@dataclass
class TaskLifecycle:
    """The task capsule's own declaration: statuses with their terminal flags, and the states."""

    capsule: str
    statuses: tuple
    terminal: frozenset
    open: frozenset
    states: tuple


@dataclass
class Corpus:
    root: Path
    include_archived: bool
    records: dict
    caveats: list
    task_lifecycle: Optional[TaskLifecycle]
    index_path: str
    #: uid -> the stored row (fm_json) of each loaded record, kept ONLY for the per-row stale check.
    _index_rows: dict = field(default_factory=dict, repr=False)
    _rows_checked: set = field(default_factory=set, repr=False)
    #: the records whose file was modified after the index file (re-derived at load; see _check_row).
    _touched: set = field(default_factory=set, repr=False)

    def get(self, uid) -> Optional[Record]:
        return self.records.get(str(uid)) if uid is not None else None

    def visible(self, kind: str) -> list:
        """The records of one kind a question may use: current ones, and archived ones labelled
        when include_archived was asked for. Ordered by uid."""
        return [r for _uid, r in sorted(self.records.items())
                if r.type == kind and (self.include_archived or not r.archived)]

    @property
    def persons(self) -> list:
        return self.visible("person")

    @property
    def companies(self) -> list:
        return self.visible("company")

    @property
    def interactions(self) -> list:
        return self.visible("interaction")

    @property
    def tasks(self) -> list:
        return self.visible("task")

    def party_records(self) -> list:
        """Every loaded person and company record, current and archived, ordered by uid."""
        return [r for _uid, r in sorted(self.records.items()) if r.type in PARTY_TYPES]

    def merge_target(self, uid) -> MergeStep:
        """AC1's merged-party rule: one hop to a current survivor of the same type, else a finding."""
        start = self.get(uid)
        if start is None or not start.archived or not start.fm.get("merged_into"):
            return MergeStep()
        target_uid = str(start.fm["merged_into"])
        target = self.get(target_uid)
        if target is not None and target.type == start.type and not target.archived:
            return MergeStep(survivor=target.uid)
        if target is not None and target.archived and target.fm.get("merged_into"):
            onward = str(target.fm["merged_into"])
            if onward == start.uid:
                return MergeStep(finding={
                    "kind": "merge-cycle", "uids": [start.uid, target.uid],
                    "message": (f"{start.name} ({start.uid}) was merged into {target.name} ({target.uid}), "
                                f"which names {start.name} back as its survivor: a cycle, not followed")})
            return MergeStep(finding={
                "kind": "merge-chain", "uids": [start.uid, target.uid, onward],
                "message": (f"{start.name} ({start.uid}) was merged into {target.name} ({target.uid}), "
                            f"which was itself merged into {onward}: a chain; one merge is followed, not two")})
        if target is None:
            why = "which is not a loaded record"
        elif target.type != start.type:
            why = f"which is a {target.type}, not a {start.type}"
        else:
            why = f"which is archived ({target.archived_reason}) and names no survivor"
        return MergeStep(finding={
            "kind": "merge-target-invalid", "uids": [start.uid, target_uid],
            "message": f"{start.name} ({start.uid}) was merged into {target_uid}, {why}"})

    def human_principals(self) -> list:
        """The principal registry's active human principals, ordered by uid."""
        identity = _identity_module()
        out = []
        for _uid, rec in sorted(self.records.items()):
            if rec.type not in REGISTRY_TYPES or rec.fm.get("principal_class") != "human":
                continue
            active = (identity._is_active_principal(rec.fm) if identity is not None
                      else not rec.archived and rec.fm.get("status") not in ("superseded", "tombstone", "retired"))
            if active:
                out.append(rec)
        return out

    def stale_caveats(self, uids) -> list:
        """The index_stale caveats for the records named, in the order named, once each. Each
        record named is first checked PER ROW (once per corpus): only the records an answer asserts
        from are ever re-derived, so the cost is a handful of derivations, not the corpus."""
        wanted = list(dict.fromkeys(str(u) for u in uids))
        for uid in wanted:
            self._check_row(uid)
        return [c for u in wanted for c in self.caveats if c.get("kind") == "index_stale" and c.get("uid") == u]

    def _check_row(self, uid: str) -> None:
        """Compare one loaded record's stored row with what the indexer derives from its file now;
        a difference (or any doubt) joins the record's index_stale reasons."""
        if uid in self._rows_checked:
            return
        self._rows_checked.add(uid)
        rec, stored = self.records.get(uid), self._index_rows.get(uid)
        if rec is None or stored is None:
            return
        module, error = _indexer_module()
        if module is None:
            reasons = [f"the row could not be re-derived: the indexer did not load ({error})"]
        else:
            reasons = _row_differences(module, Path(self.root), uid, Path(self.root) / rec.path, stored)
        doubt = any(r.startswith(DOUBT_REASONS) for r in reasons)
        # the file's time is a reason only beside a doubt: a row re-derived and found equal is current
        if doubt and uid in self._touched:
            reasons.append(TOUCHED_REASON)
        if not reasons:
            return
        rec.stale.extend(r for r in reasons if r not in rec.stale)
        for caveat in self.caveats:
            if caveat.get("kind") == "index_stale" and caveat.get("uid") == uid:
                caveat["reasons"].extend(r for r in reasons if r not in caveat["reasons"])
                return
        self.caveats.append({"kind": "index_stale", "uid": uid, "path": rec.path, "reasons": list(reasons)})


# ---- the per-row stale check ------------------------------------------------------------------
_INDEXER: dict = {}


def _indexer_module():
    """(the indexer module, None) or (None, why): `tropo-rebuild-index.py` of the Studio this library
    runs in, loaded by path once per process. Its module level only defines; nothing is written."""
    if "module" not in _INDEXER:
        path = Path(__file__).resolve().parents[1] / "tropo-rebuild-index.py"
        name = "_people_index_rebuild_index"
        module, error = None, None
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                raise ImportError(f"no loader for {path.name}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 -- an indexer that cannot load makes every checked row doubtful
            sys.modules.pop(name, None)
            module, error = None, f"{type(exc).__name__}: {str(exc)[:120]}"
        _INDEXER["module"], _INDEXER["error"] = module, error
    return _INDEXER["module"], _INDEXER["error"]


def _row_differences(module, root: Path, uid: str, path: Path, stored_json) -> list:
    """Why a stored row is not what the indexer's own reader (`process_file`, the reader the row
    came from) derives from the file now; [] when it is. Compared both ways: a changed or added key,
    a removed key (one the index did not add after the reader), a moved file, and the backfilled
    scope recomputed by the Gardener's own `resolve_effective_scope`. Any doubt answers stale."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            derived = module.process_file(path)
        stored = json.loads(stored_json or "{}")
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except Exception as exc:  # noqa: BLE001 -- a row that cannot be compared is not proven current
        return [f"the row could not be compared with what the indexer derives ({type(exc).__name__})"]
    if not isinstance(derived, dict):
        return ["the indexer derives no row from the file now"]
    if not isinstance(stored, dict):
        return ["the stored row is not a mapping"]
    if str(derived.get("uid")) != uid:
        return [f"the file now derives the uid {derived.get('uid')!r}"]
    reasons = []
    if stored.get("path") != relative:
        reasons.append(f"the file moved: the index holds {stored.get('path')}, the file is {relative}")
    fresh = json.loads(json.dumps(derived, default=str))
    for key, value in fresh.items():
        if key != "path" and stored.get(key) != value:
            reasons.append(f"{key} {'changed' if key in stored else 'was added'} since the row was indexed")
    for key in stored:
        if key not in fresh and key not in INDEX_DERIVED_KEYS:
            reasons.append(f"{key} is no longer in what the indexer derives from the file")
    if "extraction_scope" not in fresh:
        try:
            from lib import gardener  # noqa: PLC0415 -- the backfill's own resolver, only when needed
            scope, _backfilled = gardener.resolve_effective_scope(
                {**fresh, "path": relative}, gardener.load_principal_registry(root))
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"the backfilled extraction_scope could not be recomputed ({type(exc).__name__})")
        else:
            if (stored.get("extraction_scope") or "") != (scope or ""):
                reasons.append("extraction_scope (backfilled) changed since the row was indexed")
    return reasons


# ---- reading the index ------------------------------------------------------------------------
def _refusal(code: str, cause: str) -> Refusal:
    return Refusal(code=code, cause=cause, exit_code=REFUSALS[code],
                   way_forward=f"Rebuild the index from the Studio root: {REFRESH_COMMAND}")


def _open_index(db: Path):
    """A read-only connection, or a Refusal naming why the index cannot be used."""
    if not db.is_file():
        return _refusal("index-missing", f"The index {INDEX_RELATIVE} does not exist, so no record can be found.")
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    except sqlite3.Error as exc:
        return _refusal("index-unreadable", f"The index {INDEX_RELATIVE} cannot be read as a database ({exc}).")
    try:
        if "entries" not in tables:
            return _refusal("index-incomplete", f"The index {INDEX_RELATIVE} has no entries table.")
        columns = {row[1] for row in con.execute("PRAGMA table_info(entries)")}
        missing = [c for c in REQUIRED_COLUMNS if c not in columns]
        if missing:
            return _refusal("index-incomplete",
                            f"The index's entries table lacks the column(s) {', '.join(missing)}.")
        if con.execute("SELECT 1 FROM entries LIMIT 1").fetchone() is None:
            return _refusal("index-incomplete",
                            f"The index {INDEX_RELATIVE} holds no record at all; a built index holds at least "
                            f"the Studio's capsules.")
    except sqlite3.Error as exc:
        con.close()
        return _refusal("index-unreadable", f"The index {INDEX_RELATIVE} cannot be queried ({exc}).")
    except BaseException:
        con.close()
        raise
    return con


def _candidate_rows(con, include_archived: bool) -> list:
    """(uid, type, status, state, fm_json) rows, selected by type and state: every current row of
    the loaded kinds and the registry; the archived rows of the party kinds always (a merged party
    resolves through its merged_into); the archived interactions and tasks only when asked for."""
    current_types = RECORD_TYPES + REGISTRY_TYPES
    archived_types = current_types if include_archived else PARTY_TYPES
    current = con.execute(
        f"SELECT uid, type, status, state, fm_json FROM entries "
        f"WHERE type IN ({', '.join('?' for _ in current_types)}) AND (state IS NULL OR state != 'archived')",
        current_types).fetchall()
    archived = con.execute(
        f"SELECT uid, type, status, state, fm_json FROM entries "
        f"WHERE type IN ({', '.join('?' for _ in archived_types)}) AND state = 'archived'",
        archived_types).fetchall()
    return sorted(current + archived, key=lambda row: str(row[0]))


def _capsule_rows(con) -> list:
    return con.execute("SELECT uid, type, status, state, fm_json FROM entries WHERE type = ? ORDER BY uid",
                       (CAPSULE_TYPE,)).fetchall()


# ---- reading a record -------------------------------------------------------------------------
def _projection(fm_json) -> dict:
    try:
        value = json.loads(fm_json) if fm_json else {}
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _read_record_file(path: Path):
    """(frontmatter mapping, body) through governed_path's fence and the Studio's YAML loader."""
    text = path.read_text(encoding="utf-8")
    split = governed_path.split_frontmatter(text)
    if split is None:
        raise ValueError("no closed frontmatter")
    try:
        fm = fast_yaml.safe_load(split.body)
    except yaml.YAMLError as exc:
        raise ValueError(f"the frontmatter does not parse: {str(exc).splitlines()[0]}") from None
    if not isinstance(fm, dict):
        raise ValueError("the frontmatter is not a mapping")
    return fm, split.rest


def _raw_text(value) -> Optional[str]:
    """A raw index column as a plain value: the quoted part of a quoted scalar, a trailing
    comment dropped, and null spellings read as absent."""
    if value is None:
        return None
    text = str(value).strip()
    if text[:1] in ("'", '"'):
        end = text.find(text[0], 1)
        text = text[1:end] if end > 0 else text[1:]
    elif " #" in text or "\t#" in text:
        text = re.split(r"\s#", text, maxsplit=1)[0].rstrip()
    return None if text in _NULLS else text


def _file_text(value) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat") and not hasattr(value, "hour"):
        return value.isoformat()
    return str(value)


def _archived(fm: dict) -> Optional[str]:
    """Why a record is archived, or None when it is current."""
    if fm.get("superseded_by"):
        return f"superseded_by {fm['superseded_by']}"
    if fm.get("state") == "archived":
        return "state archived" + (f", merged_into {fm['merged_into']}" if fm.get("merged_into") else "")
    if fm.get("status") in ("archived", "superseded"):
        return f"status {fm['status']}"
    return None


TOUCHED_REASON = "the file was modified after the index was built"
#: The per-row reasons that are doubts, not differences: the row was not proven current.
DOUBT_REASONS = ("the row could not be re-derived", "the row could not be compared",
                 "the indexer derives no row", "the stored row is not a mapping",
                 "the backfilled extraction_scope could not be recomputed")


def _touched_after(path: Path, index_ns: int) -> bool:
    """The file was modified after the index file: a reason to re-derive its row at load, never by
    itself a reason to call it stale (Orpheus O44's walk: the minter writes just after indexing)."""
    try:
        return path.stat().st_mtime_ns > index_ns
    except OSError:
        return False


def _stale_reasons(row: tuple, fm: dict, path: Path, index_ns: int) -> list:
    """The selection fields that disagree with the index (cheap, at load, for every record)."""
    _uid, typ, status, state, fm_json = row
    reasons = []
    for name, raw in zip(COLUMN_FIELDS, (typ, status, state)):
        indexed, on_disk = _raw_text(raw), _file_text(fm.get(name))
        if indexed != on_disk:
            reasons.append(f"{name} is {on_disk!r} on disk and {indexed!r} in the index")
    projected = _projection(fm_json)
    for name in PROJECTED_FIELDS:
        indexed, on_disk = _raw_text(projected.get(name)), _file_text(fm.get(name))
        if indexed != on_disk:
            reasons.append(f"{name} is {on_disk!r} on disk and {indexed!r} in the index")
    return reasons


def _task_lifecycle(root: Path, capsule_rows: list, caveats: list) -> Optional[TaskLifecycle]:
    for uid, _typ, _status, _state, fm_json in capsule_rows:
        rel = _projection(fm_json).get("path")
        if not isinstance(rel, str) or not rel:
            continue
        candidate = Path(rel)
        try:
            if lifecycle_machine.capsule_type_from_filename(candidate) != TASK_TYPE:
                continue
        except lifecycle_machine.LifecycleMachineError:
            continue
        path = (root / candidate).resolve()
        capsules = (root / "vault" / "capsules").resolve()
        if capsules not in path.parents or not path.is_file():
            caveats.append({"kind": "task-lifecycle-unavailable", "uid": str(uid),
                            "detail": f"the task capsule's indexed path {rel} is not a capsule file"})
            return None
        try:
            machine = lifecycle_machine.parse_capsule_lifecycle_machine(path)
            states, _aliases = lifecycle_machine.canonical_enum_for_field(path, "state")
        except (lifecycle_machine.LifecycleMachineError, OSError, ValueError) as exc:
            caveats.append({"kind": "task-lifecycle-unavailable", "uid": str(uid), "detail": str(exc)})
            return None
        if machine is None:
            caveats.append({"kind": "task-lifecycle-unavailable", "uid": str(uid),
                            "detail": "the task capsule declares no lifecycle_machine"})
            return None
        statuses = tuple((s.value, s.terminal) for s in machine.states)
        return TaskLifecycle(capsule=rel, statuses=statuses,
                             terminal=frozenset(v for v, t in statuses if t),
                             open=frozenset(v for v, t in statuses if not t),
                             states=tuple(states))
    caveats.append({"kind": "task-lifecycle-unavailable", "uid": None,
                    "detail": "no task capsule was found through the index"})
    return None


_IDENTITY: dict = {}


def _identity_module():
    """The Studio's principal identity, `.tropo/scripts/lib/_identity.py`, loaded by path from the
    Studio this library runs in (as lib/interaction_checks loads it); None when it cannot be."""
    if "module" not in _IDENTITY:
        path = Path(__file__).resolve().parents[3] / ".tropo" / "scripts" / "lib" / "_identity.py"
        module = None
        try:
            spec = importlib.util.spec_from_file_location("_people_index_identity", path)
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
        except Exception:  # noqa: BLE001 -- a resolver that cannot load falls back to the record's own status
            module = None
        _IDENTITY["module"] = module
    return _IDENTITY["module"]


def load_corpus(studio_root, *, include_archived: bool = False):
    """Every person, company, interaction and task record, and the principal registry, found
    through the index and read from its file; or a Refusal when the index cannot be used."""
    root = Path(studio_root).resolve()
    db = root / INDEX_RELATIVE
    con = _open_index(db)
    if isinstance(con, Refusal):
        return con
    try:
        rows = _candidate_rows(con, include_archived)
        capsules = _capsule_rows(con)
    except sqlite3.Error as exc:
        return _refusal("index-unreadable", f"The index {INDEX_RELATIVE} cannot be queried ({exc}).")
    finally:
        con.close()
    index_ns = db.stat().st_mtime_ns
    listing = governed_path.GovernedListing(root)
    caveats: list = []
    records: dict = {}
    stored_rows: dict = {}
    touched: set = set()
    for row in rows:
        uid = str(row[0])
        projected = _projection(row[4])
        hint = projected.get("path") if isinstance(projected.get("path"), str) else None
        try:
            path = governed_path.resolve_governed_path(uid, root, literal=hint, listing=listing)
        except (governed_path.AmbiguousGovernedPath, governed_path.UnsafeGovernedPath,
                governed_path.FrontmatterTooLong) as exc:
            caveats.append({"kind": "record-unreadable", "uid": uid, "path": hint, "detail": str(exc)})
            continue
        if path is None:
            caveats.append({"kind": "record-missing", "uid": uid, "path": hint,
                            "detail": f"indexed as {row[1]}, but no file declares {uid}; refresh the index: "
                                      f"{REFRESH_COMMAND}"})
            continue
        rel = path.relative_to(root).as_posix() if root in path.parents else str(path)
        try:
            fm, body = _read_record_file(path)
        except (OSError, UnicodeError, ValueError, governed_path.FrontmatterTooLong) as exc:
            caveats.append({"kind": "record-unreadable", "uid": uid, "path": rel, "detail": str(exc)})
            continue
        reasons = _stale_reasons(row, fm, path, index_ns)
        if reasons:
            caveats.append({"kind": "index_stale", "uid": uid, "path": rel, "reasons": reasons})
        # The file decides what a record is. Its type now one the tool does not load (or not a type name
        # at all): left out, named. Its type now ANOTHER loaded kind (a person file that now says company):
        # kept under the kind the file declares, read as it is on disk, and the index_stale caveat above
        # names the type that changed (a selection field).
        kind = fm.get("type")
        if not isinstance(kind, str) or kind not in RECORD_TYPES + REGISTRY_TYPES:
            caveats.append({"kind": "record-type-changed", "uid": uid, "path": rel, "indexed_as": row[1],
                            "declares": json.loads(json.dumps(kind, default=str)),
                            "detail": f"indexed as {row[1]}, the file now declares {kind!r}; it is left out"})
            continue
        why = _archived(fm)
        records[uid] = Record(uid=uid, type=kind, fm=fm, path=rel, body=body,
                              archived=why is not None, archived_reason=why, stale=list(reasons))
        stored_rows[uid] = row[4]
        if _touched_after(path, index_ns):
            touched.add(uid)
    lifecycle = _task_lifecycle(root, capsules, caveats)
    corpus = Corpus(root=root, include_archived=include_archived, records=records, caveats=caveats,
                    task_lifecycle=lifecycle, index_path=INDEX_RELATIVE.as_posix(), _index_rows=stored_rows,
                    _touched=touched)
    for uid in sorted(touched):            # a file newer than the index is re-derived now, not assumed stale
        corpus._check_row(uid)
    return corpus
