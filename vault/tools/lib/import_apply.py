"""Apply a validated import manifest: one lock, each entry through the one writer, the targeted refresh, the receipt.

Importer v2, dev-spec f0150d693472, handoff step 3 of 7: AC5 (a failed run leaves no half pair and resumes), AC4 (the
index rows go through the sealed writer and the Studio stays retrievable), AC3's confirm, the first two sentences of
AC6 (an exact repeat writes nothing; an edited description refreshes that entry only), and AC7's baseline.json,
attempts.jsonl and amendments.jsonl, with entries.jsonl (option C, Metis G151's disposition, Talos T110's note).
Handoff step 4 of 7 (phase 4) adds `refresh` (RefreshRun, at the end of this file): AC6's third sentence and AC7's
rebaselines.jsonl.

ORDER. The executive is required (Talos T110's ruling 3: `modified_by` is the executive that ran it, never the tool,
so apply without --executive refuses `executive-unresolved`). The whole manifest is then validated, exactly as plan
validates it, and each entry's action resolved (lib/import_manifest.py), WITHOUT the lock and without writing: a
refusal, a public scope without --confirm-public, or an apply with nothing to do ends there and writes no byte (not
even the lock file). Only an apply that will write takes the walker's reconciler lock for the whole run (stale after
the walker's own LOCK_STALE_SECONDS; a second apply that finds it held refuses `lock-held`, naming it), validates again
under it, and writes folders then files, in manifest order.

ONE ENTRY. A folder entry is written by lib/import_pair.write_folder (the marker, its mirror, as a pair); a file entry
by lib/import_pair.write_pair (the sidecar, its entry, as a pair), into its folder: a folder entry's, a governed
folder's, the Tropo Work hub at the Studio root, or a folder the manifest names no entry for, which apply creates the
walker's way except that its owner, creator and editor are the executive (Talos T110's ruling 2). Then the targeted
refresh, `tropo-rebuild-index.py --only <uid>`, which upserts the row, its edges and its full-text row through the
sealed writer (AC4; nothing here opens an index file); the folder's member line when it changed, and the folder's own
refresh; one journal row (the walker's journal); and the entry's receipt line. An own record that already carries the
metadata (its sidecar or marker renders byte-equal) is not written again.

STOP AT THE FIRST FAILURE. The failing entry, the entries done and the entries not started are reported, the attempt is
recorded in attempts.jsonl (each entry with its uid, and whether its pair was committed), no source is touched, and the
exit is non-zero. The next apply of the same manifest recognises what this run made from that receipt and finishes it.
A SIGKILL writes no attempt. Before each record is committed (a pair, a folder entry's marker and mirror, a folder the
manifest names no entry for), its write-ahead intent line is appended and flushed (intents.jsonl: the run, the path,
the uid, the holder; phase 7, Talos T110's ruling 2 on 6b), so a run killed after the commit, before the record's
targeted refresh or its receipt line, recognises the record as its own from that line and its holder's uid: it
finishes it (the index row, one entries.jsonl line, one create journal row), never classifies it foreign and replaces
it.

A LEGACY IDENTITY (phase 6, AC14; lib/import_manifest.py classifies it). `preserve` keeps the holder and its uid:
its legacy.jsonl line first, then the pair re-rendered from the holder's own values with only the manifest's explicit
fields overlaid (written, and journalled naming the changed fields, only when it renders differently). `replace`: the
legacy.jsonl line, appended and flushed BEFORE the retained copy is made; the holder's bytes copied unchanged to
<folder>/<lib/legacy_home's one name>/<its path under the folder>, create-only, and verified (its sha256 equal to the
line's) BEFORE anything is written over it (`retain_copy`, the seam); then a fresh uid, never the legacy one. Replace
on a current identity needs --confirm-replace-current (else refused, naming the inbound references), and its old entry
is archived with superseded_by the new uid (lib/import_pair.supersede_entry, then its targeted refresh), never
deleted. A resumed run finds its legacy line (the uid it gave the path) and adds no second one.

THE RECEIPT, `.tropo-studio/import-runs/<run>/` (Studio state; lib/package_state_exclusions keeps it out of every box):
  entries.jsonl     append-only, one line per entry the run finishes, written as it finishes: its path, uid, plain
                    sha256 and size, expected sha256, normalized metadata by value and its digest, the attempt, and
                    its legacy record when it had one (AC14). Generated run state inside the named receipt directory
                    (Metis G151).
  baseline.json     written once, when every entry of the run is finished, from entries.jsonl; never rewritten.
  attempts.jsonl    append-only, one line per apply that changed something or failed.
  amendments.jsonl  append-only, one line per apply that accepted edits of finished entries under the same run id.
  legacy.jsonl      append-only, one line per legacy identity the run preserves or replaces (Talos T110's ruling 1).
  intents.jsonl     append-only, one write-ahead line per record the run is about to commit (phase 7).
An exact repeat writes none of them, and nothing else.

THE SCOPE is not a sidecar field (the spec adds none): the resolved scope lives in the entry, its index row, and the
receipt's normalized metadata (entries.jsonl, baseline.json, amendments.jsonl); a later refresh from the sidecar takes
the scope from the receipt's approved metadata (Talos T110's ruling 4).

Python 3.9 floor.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from lib import held_paths
from lib import import_manifest
from lib import import_owner
from lib import import_pair
from lib import index_surfaces
from lib import private_scope

#: This tool's version, recorded in the receipt (importer v2, handoff step 3 of 7).
TOOL_NAME = import_manifest.BATCH_TOOL_NAME
TOOL_VERSION = "0.3"

EXIT_OK, EXIT_REFUSED = 0, 1
PRIVATE_SCOPES = private_scope.PRIVATE_EXTRACTION_SCOPES
Refusal = import_manifest.Refusal

#: Journal actions apply writes (the walker's journal, one row per record written).
JOURNAL_CREATE = "import_batch_create"
JOURNAL_REFRESH = "import_batch_refresh"
JOURNAL_FOLDER = "import_batch_folder_create"


class IndexRefused(RuntimeError):
    """The targeted refresh refused a uid: named in the summary, and the run fails."""


# --------------------------------------------------------------------------- #
# The seams: each one place, so a failure can be injected where it happens      #
# --------------------------------------------------------------------------- #

def reconciler_lock(walker, studio_root):
    """The walker's reconciler lock, `.tropo-studio/reconciler/.lock`: entering it raises SystemExit when another
    holds it; a lock older than the walker's LOCK_STALE_SECONDS is stale and overridden (the walker's own rule)."""
    return walker.ReconcilerLock(studio_root)


def refresh_index(studio_root, uid: str, indexer) -> bool:
    """AC4: the targeted refresh, `tropo-rebuild-index.py --only <uid>`, which re-derives the entry from its file and
    upserts its row, its edges and its full-text row through the sealed writer. False when the Studio has no index
    yet (its first full rebuild derives the row); IndexRefused, naming the uid, when the indexer refuses."""
    if not (Path(studio_root) / "vault" / index_surfaces.CURRENT_INDEX_NAME).is_file():
        return False
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-B", str(indexer), "--only", uid, "--vault-path", str(studio_root)],
                          capture_output=True, text=True, env=env, check=False)
    if proc.returncode != 0:
        said = " ".join(((proc.stdout or "") + (proc.stderr or "")).split())[-600:]
        raise IndexRefused(f"tropo-rebuild-index.py --only {uid} refused (exit {proc.returncode}): {said}")
    return True


def journal(walker, studio_root, event: dict) -> None:
    """One row in the walker's journal (`.tropo-studio/reconciler/journal.jsonl`), through the walker's writer."""
    walker.append_journal(studio_root, event)


def append_line(path: Path, record: dict) -> None:
    """One JSON line appended to an append-only receipt file and flushed to disk. Only receipt files are written here
    (entries.jsonl, attempts.jsonl, amendments.jsonl); an index file is never opened for append, here or anywhere in
    the batch tool."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)
    try:
        written = 0
        while written < len(data):
            written += os.write(descriptor, data[written:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_once(path: Path, record: dict) -> bool:
    """`record` as JSON at `path` only when nothing is there: staged beside it and linked into place, so a file that
    exists is never rewritten (baseline.json) and a crash leaves either nothing or the whole file. False when one is
    already there."""
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = import_pair._stage(path, (json.dumps(record, sort_keys=True, ensure_ascii=False, indent=2) + "\n")
                                .encode("utf-8"))
    try:
        os.link(str(staged), str(path))
    except FileExistsError:
        return False
    finally:
        import_pair._discard([staged])
    return True


class RetainedCopyError(RuntimeError):
    """A legacy holder could not be retained byte for byte: nothing is written over it, and the run fails."""


def retain_copy(holder: Path, retained: Path, expected: str) -> bool:
    """AC14's retained copy: the legacy holder's bytes, unchanged, at `retained`, create-only (staged beside it and
    linked into place, so an existing file is never overwritten), then read back and verified: its plain sha256 must be
    `expected`, the sha256 the run's legacy.jsonl line records, BEFORE the caller writes anything over the holder.
    False when an earlier attempt already left the same bytes there (a resume); RetainedCopyError when the holder
    changed since its line, when another file holds the path, or when the copy does not verify."""
    data = holder.read_bytes()
    found = hashlib.sha256(data).hexdigest()
    if found != expected:
        raise RetainedCopyError(f"{holder} is sha256 {found}, not the {expected} its legacy.jsonl line records; it "
                                "changed since the line was written, so nothing was written over it")
    if retained.exists():
        held = hashlib.sha256(retained.read_bytes()).hexdigest()
        if held != expected:
            raise RetainedCopyError(f"retained-copy-exists: {retained} holds sha256 {held}, not {expected}; a retained "
                                    "copy is never overwritten")
        return False
    retained.parent.mkdir(parents=True, exist_ok=True)
    staged = import_pair._stage(retained, data)
    try:
        os.link(str(staged), str(retained))
    finally:
        import_pair._discard([staged])
    copied = hashlib.sha256(retained.read_bytes()).hexdigest()
    if copied != expected:
        raise RetainedCopyError(f"the retained copy {retained} is sha256 {copied}, not the legacy bytes' {expected}; "
                                "nothing was written over the legacy sidecar, and the copy is kept for a hand check")
    return True


# --------------------------------------------------------------------------- #
# Validation, the same as plan's                                                 #
# --------------------------------------------------------------------------- #

def validated(studio_root, manifest_path, *, walker, folder, allowed_scopes, executive):
    """(context, refusals): the whole manifest validated before anything is written, every refusal at once (the
    validation plan runs, lib/import_manifest.validate's, with apply's own loop over the entries)."""
    context, refusals = import_manifest.prepare(studio_root, manifest_path, walker=walker, folder=folder,
                                                allowed_scopes=allowed_scopes, executive=executive)
    if context is not None:
        for entry in context.entries:
            refusals.extend(import_manifest.check_entry(context, entry))
    return context, refusals


def executive_refusals(walker, executive) -> list:
    """Talos T110's ruling 3, with L4: apply stamps created_by and modified_by with the executive that runs it (the one it NAMES, else the Studio's sole
    active human principal: `ApplyRun._resolve_actor`), so it needs one; never a tool, and of the owner's shape (lib/import_owner's rules)."""
    if executive is None:
        return [Refusal("command", "--executive", "executive-unresolved",
                        "apply stamps created_by and modified_by with the executive that runs it (AC6: never the "
                        "tool), and none was named, and the Studio has no single active human principal to "
                        "attribute the run to. Cure: pass --executive <slug>")]
    if import_owner.is_tool(executive):
        return [Refusal("command", "--executive", "executive-is-the-tool",
                        f"{executive!r} names a tool, not the executive running the import")]
    if not import_owner.shape_ok(executive):
        return [Refusal("command", "--executive", "malformed",
                        f"{executive!r} is not a slug (lowercase letters, digits, dashes, at most 30) or a uid")]
    return []


def confirm_refusals(context, confirm_public: bool) -> list:
    """AC3: an entry apply would write with a scope outside the private names needs --confirm-public; without it each
    one is refused, by name, and nothing is written."""
    if confirm_public:
        return []
    return [Refusal(entry.label, "scope", "confirm-public-required",
                    f"scope {entry.scope!r} is outside the private names ({', '.join(sorted(PRIVATE_SCOPES))}); "
                    "apply writes it only with --confirm-public (AC3), and wrote nothing")
            for entry in context.entries
            if entry.scope not in PRIVATE_SCOPES and (entry.action != "unchanged" or entry.unrecorded)]


def replace_current_refusals(context, confirm_replace_current: bool) -> list:
    """AC14: `replace` on this Studio's current identity orphans the references to its uid; without
    --confirm-replace-current each one is refused, naming the uid and the inbound references, and nothing is written."""
    if confirm_replace_current:
        return []
    return [Refusal(entry.label, "legacy", "confirm-replace-current-required",
                    f"{entry.legacy.holder_rel} holds this Studio's current record uid {entry.legacy.uid}; replacing it "
                    f"orphans {entry.legacy.inbound} inbound reference(s) to that uid (its entry is archived with "
                    "superseded_by the new uid); apply replaces it only with --confirm-replace-current, and wrote "
                    "nothing")
            for entry in context.entries if entry.replacing and entry.legacy.cls == import_manifest.CURRENT]


def milestone_refusals(context) -> list:
    """f015d8ac0dc6 Contract 4: an entry apply would write that keeps a milestone's identity while its bytes changed
    since it was marked would refresh its fingerprint; each one is refused, by name, and nothing is written."""
    return [Refusal(entry.label, "source", "milestone-changed", f"{frozen_message(entry.legacy.front)}; nothing was written")
            for entry in context.entries
            if entry.kind == "file" and entry.legacy is not None and not entry.replacing
            and (entry.action != "unchanged" or entry.unrecorded)
            and milestone_changed(entry.legacy.front, import_manifest.plain_sha256(context, entry))]


def held_refusals(context) -> list:
    """f015d8ac0dc6 AC10 as amended: a file whose path an open operation holds (lib/held_paths: an interrupted milestone
    mark waiting for its retry) is never filed; each entry naming one is refused, by name, and nothing is written."""
    holds, refusals = held_paths.Holds(context.studio_root, context.executive), []
    for entry in context.entries:
        if entry.kind != "file":
            continue
        try:
            relative, reason = holds.of(entry.path)
        except held_paths.Unreadable as exc:
            refusals.append(Refusal(entry.label, "source", "held-unreadable", str(exc)))
            continue
        if reason:
            refusals.append(Refusal(entry.label, "source", "held", f"held {relative}: {reason}; nothing was written"))
    return refusals


def nothing_to_do(context) -> bool:
    """Every entry finished and unchanged, and the baseline written: an exact repeat, which writes no byte."""
    return (context.receipt is not None and context.receipt.baseline_exists
            and all(entry.action == "unchanged" and not entry.unrecorded for entry in context.entries))


# --------------------------------------------------------------------------- #
# The run                                                                         #
# --------------------------------------------------------------------------- #

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ApplyRun:
    """One `tropo-import-batch.py apply`."""

    def __init__(self, studio_root, manifest_path, *, walker, folder, allowed_scopes, executive, confirm_public,
                 indexer, refusal_line, out=None, confirm_replace_current=False) -> None:
        self.studio_root = Path(studio_root).resolve()
        self.manifest_path = Path(manifest_path)
        self.walker = walker
        self.folder = folder
        self.allowed_scopes = allowed_scopes
        self.executive = executive      # what the command NAMED: validation reads it (the owner is the manifest's, else this, else the principal)
        self.actor = executive          # who the run is attributed to: the executive named, else the principal (set by `_resolve_actor` at the start of a run)
        self.confirm_public = confirm_public
        self.confirm_replace_current = confirm_replace_current
        #: uids a mint must never return: every uid the index holds and every legacy uid this run meets (AC14)
        self.never = set()
        self.indexer = Path(indexer)
        self.refusal_line = refusal_line
        self.out = out or sys.stdout
        self.helpers = walker._pair_render_helpers()
        self.uids = {}
        self.folders_created = []
        self.changed = False
        self.attempt = None
        self.receipt_dir = None

    # -- output ------------------------------------------------------------- #

    def say(self, line: str) -> None:
        print(line, file=self.out)

    def refused(self, refusals) -> int:
        for refusal in refusals:
            self.say(self.refusal_line(refusal))
        self.say(f"apply: refused: {len(refusals)} refusal(s); nothing was written")
        return EXIT_REFUSED

    def _validated(self):
        return validated(self.studio_root, self.manifest_path, walker=self.walker, folder=self.folder,
                         allowed_scopes=self.allowed_scopes, executive=self.executive)

    # -- the whole run ------------------------------------------------------- #

    def _resolve_actor(self) -> None:
        """The executive named, else the Studio's sole active human principal (lib/import_owner, L4: the one resolver), else None, which `executive_refusals` refuses."""
        self.actor = self.executive
        if self.actor is None:
            try:
                self.actor = import_owner.resolve_owner(self.studio_root)[0]
            except import_owner.OwnerUnresolved:
                self.actor = None

    def run(self) -> int:
        self._resolve_actor()
        refusals = executive_refusals(self.walker, self.actor)
        if refusals:
            return self.refused(refusals)
        context, refusals = self._validated()
        if refusals:
            return self.refused(refusals)
        import_manifest.resolve_actions(context)
        refusals = (confirm_refusals(context, self.confirm_public)
                    + replace_current_refusals(context, self.confirm_replace_current) + milestone_refusals(context)
                    + held_refusals(context))
        if refusals:
            return self.refused(refusals)
        if nothing_to_do(context):
            self.say(f"apply: manifest {self.manifest_path} (sha256 {context.manifest_sha256}), run {context.run}: "
                     f"every entry is unchanged and the run is complete; nothing was written, no receipt line either")
            for entry in context.entries:
                self.say(f"  unchanged   {entry.kind:<6} {entry.rel}  uid={entry.disk_uid}")
            return EXIT_OK
        lock = reconciler_lock(self.walker, self.studio_root)
        try:
            lock.__enter__()
        except SystemExit as held:
            return self.refused([Refusal("run", "lock", "lock-held",
                                         f"{held}; another apply or reconciler holds the walker's reconciler lock, so "
                                         "this apply wrote nothing; re-run when it finishes")])
        try:
            return self._under_the_lock()
        finally:
            lock.__exit__(None, None, None)

    def _under_the_lock(self) -> int:
        context, refusals = self._validated()
        if refusals:
            return self.refused(refusals)
        receipt = context.receipt
        self.receipt_dir = receipt.directory
        self.attempt = receipt.next_attempt()
        for entry in context.entries:
            import_manifest.settle(context, entry)
        legacies = [entry.legacy for entry in context.entries] + list(context.folder_legacy.values())
        self.never = set(context.index_uids) | {legacy.uid for legacy in legacies if legacy is not None and legacy.uid}
        for entry in context.entries:
            held = import_manifest.identity_on_disk(context, entry)
            if entry.replacing:
                self.uids[entry.rel] = self._fresh_uid(receipt, entry.rel, entry.legacy)
            else:
                self.uids[entry.rel] = held or receipt.recorded_uid(entry.rel) or self._mint()
        for rel in import_manifest.intermediate_folders(context):
            legacy = context.folder_legacy.get(rel)
            self.uids[rel] = self._fresh_uid(receipt, rel, legacy) if legacy is not None else self._mint()
        import_manifest.resolve_actions(context, uid_of=self.uids.__getitem__)
        refusals = (confirm_refusals(context, self.confirm_public)
                    + replace_current_refusals(context, self.confirm_replace_current) + milestone_refusals(context)
                    + held_refusals(context))
        if refusals:
            return self.refused(refusals)
        started = _now_iso()
        order = ([entry for entry in context.entries if entry.kind == "folder"]
                 + [entry for entry in context.entries if entry.kind == "file"])
        results, failure = [], None
        for position, entry in enumerate(order):
            try:
                results.append(self._entry(context, entry))
            except (Exception, KeyboardInterrupt, SystemExit) as exc:  # noqa: BLE001 -- recorded, reported, exit 1
                failure = (entry, exc)
                results.append(self._failed(context, entry, exc))
                results.extend(self._not_started(entry) for entry in order[position + 1:])
                break
        amended = [result for result in results if result.get("amended")]
        if amended:
            append_line(self.receipt_dir / import_manifest.AMENDMENTS_NAME, {
                "attempt": self.attempt, "run": context.run, "executive": self.actor, "at": _now_iso(),
                "manifest_sha256": context.manifest_sha256,
                "entries": [self._receipt_record(context, result["_entry"], result["uid"]) for result in amended]})
            self.changed = True
        baseline = self._baseline_once(context)
        if self.changed or failure is not None:
            append_line(self.receipt_dir / import_manifest.ATTEMPTS_NAME, {
                "attempt": self.attempt, "run": context.run, "executive": self.actor, "tool": TOOL_NAME,
                "tool_version": TOOL_VERSION, "started": started, "ended": _now_iso(),
                "confirm_public": self.confirm_public,
                "manifest_sha256": context.manifest_sha256, "outcome": "failed" if failure else "completed",
                "cause": None if failure is None else f"{failure[0].label}: {_cause(failure[1])}",
                "entries": [{key: value for key, value in result.items() if not key.startswith("_")}
                            for result in results],
                "folders_created": self.folders_created, "baseline_written": bool(baseline)})
        return self._summary(context, results, failure, baseline)

    def _mint(self) -> str:
        taken = set(self.uids.values()) | self.never
        for _ in range(100):
            uid = str(self.walker.generate_uid())
            if uid not in taken:
                return uid
        raise RuntimeError("the minter returned uids this run already holds, 100 times")

    def _fresh_uid(self, receipt, rel: str, legacy) -> str:
        """AC14: the uid a replaced legacy identity's path gets, never the legacy one: the uid this run's legacy.jsonl
        line already gave it (a resumed run), else a fresh mint."""
        line = receipt.legacy_lines.get(rel)
        if line and line.get("legacy_uid") == legacy.uid and line.get("new_uid"):
            return str(line["new_uid"])
        return self._mint()

    # -- one entry ----------------------------------------------------------- #

    def _entry(self, context, entry) -> dict:
        uid = self.uids[entry.rel]
        if entry.action == "unchanged" and not entry.unrecorded:
            return self._result(entry, "unchanged", uid)
        if entry.kind == "folder":
            written = self._folder_entry(context, entry, uid)
        else:
            written = self._file_entry(context, entry, uid)
        recorded = context.receipt.finished.get(entry.rel) is not None
        if not recorded:
            append_line(self.receipt_dir / import_manifest.ENTRIES_NAME,
                        dict(self._receipt_record(context, entry, uid), attempt=self.attempt,
                             manifest_sha256=context.manifest_sha256, finished=_now_iso()))
            self.changed = True
        if entry.action == "create":
            outcome = "created"
        elif written:
            outcome = "refreshed"
        else:
            outcome = "recorded" if entry.unrecorded else "amended"
        result = self._result(entry, outcome, uid, committed=True)
        if entry.amendment and recorded:
            result["amended"] = True
        return result

    def _stamps_of(self, holder: Path):
        """created, created_by, modified and modified_by as a sidecar or marker holds them, or None."""
        if not holder.is_file():
            return None
        front = self.walker.parse_frontmatter(holder)
        return {key: str(front.get(key)) for key in ("created", "created_by", "modified", "modified_by")}

    def _new_stamps(self, on_disk) -> dict:
        today = self.walker.now_date()
        return {"created": on_disk["created"] if on_disk else today,
                "created_by": on_disk["created_by"] if on_disk else self.actor,
                "modified": today, "modified_by": self.actor}

    def _pair_meta(self, context, entry, uid, stamps) -> dict:
        source = entry.path
        source_hash, hash_function = self.walker.compute_hash(source)
        stat = source.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        styles, _skipped = self.walker._extract_import_styles(source)
        metadata = entry.metadata
        sidecar = import_manifest.holder_of(entry)
        return import_pair.pair_metadata(
            uid=uid, title=source.name, owner=metadata["owner"], description=metadata["description"],
            tags=metadata["tags"], relations=metadata["relations"], scope=metadata["scope"],
            source_hash=source_hash, hash_function=hash_function, parent=metadata["parent"],
            content_sha256=self.walker._plain_sha256(source),
            source_filename=source.name, source_size_bytes=stat.st_size, source_mtime=mtime,
            sidecar_source_path=f"../{source.name}", source_path=entry.rel,
            original_path=metadata["original_path"], sidecar_ref=sidecar.relative_to(self.studio_root).as_posix(),
            entry_relpath=import_pair.entry_path(self.studio_root, uid).relative_to(self.studio_root).as_posix(),
            governance="tier-1-sidecar", original_styles=styles, status="active", schema_version=2, **stamps)

    def _file_entry(self, context, entry, uid) -> bool:
        """One file: its folder, its pair (unless it already carries the metadata), the refresh, the member line, the
        journal row. True when the pair was written."""
        self._legacy_first(context, entry, uid)
        folder_uid = self._own_folder(context, entry.path.parent)
        sidecar = import_manifest.holder_of(entry)
        # The stamps of the record this run writes: a legacy holder it replaces is another record's (AC14).
        on_disk = self._stamps_of(sidecar) if self._held(sidecar) == uid else None
        build = self._preserved_meta if entry.preserve else self._pair_meta
        write = True
        if on_disk is not None:
            current = build(context, entry, uid, on_disk)
            entry_file = import_pair.entry_path(self.studio_root, uid)
            write = not (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers).encode("utf-8")
                         and entry_file.is_file()
                         and entry_file.read_bytes() == import_pair.render_entry(current, self.helpers).encode("utf-8"))
        if write:
            meta = build(context, entry, uid, self._new_stamps(on_disk))
            self._intend(context, entry.rel, entry.kind, uid, sidecar, entry.action)
            import_pair.write_pair(self.studio_root, sidecar, meta, self.helpers)
            self.changed = True
        self._refresh(uid)
        record = import_manifest.legacy_record_of(context, entry) or {}
        if record.get("class") == import_manifest.CURRENT and record.get("disposition") == "replace":
            self._archive(record["legacy_uid"], uid)
        if folder_uid != self.walker.TROPO_WORK_L0_UID:
            if import_pair.rebuild_members(
                    self.studio_root, folder_uid, self.walker._build_mirror_members_section(self.studio_root, folder_uid),
                    modified=self.walker.now_date(), modified_by=self.actor, helpers=self.helpers):
                self.changed = True
                self._refresh(folder_uid)
        self._journal_once(context, self._journal_action(context, entry, JOURNAL_CREATE), uid, entry, written=write)
        return write

    @staticmethod
    def _journal_action(context, entry, create: str) -> str:
        """A create's row for a record this run creates, or finishes after the attempt that created it stopped; a
        refresh's row for an edit."""
        attempted = context.receipt.attempted.get(entry.rel) or {}
        if entry.action == "create" or (entry.unrecorded and attempted.get("action") == "create"):
            return create
        if entry.unrecorded and (import_manifest.legacy_record_of(context, entry) or {}).get("disposition") == "replace":
            return create  # the fresh record of a replaced legacy identity, finished after its run stopped (AC14)
        if entry.unrecorded and (context.receipt.intended.get(entry.rel) or {}).get("action") == "create":
            return create  # a record this run created and was stopped before recording (its intent line, phase 7)
        return JOURNAL_REFRESH

    def _intend(self, context, rel, kind, uid, holder, action) -> None:
        """Phase 7's write-ahead intent line (Talos T110's ruling 2 on 6b): the run, the path, the uid and the holder,
        appended and flushed to disk BEFORE the record is committed, so a run stopped after the commit and before the
        record's index row (or its receipt line) recognises it as its own. A line the run already holds for this path
        and uid (a resumed run) is not written twice; the pair writer's own atomicity is unchanged."""
        receipt = context.receipt
        line = receipt.intended.get(rel)
        if line is not None and line.get("uid") == uid:
            return
        record = {"run": context.run, "attempt": self.attempt, "kind": kind, "path": rel, "uid": uid,
                  "holder": holder.relative_to(self.studio_root).as_posix(), "action": action,
                  "executive": self.actor, "at": _now_iso()}
        append_line(self.receipt_dir / import_manifest.INTENTS_NAME, record)
        receipt.intended[rel] = record
        self.changed = True

    # -- a legacy identity (AC14) ---------------------------------------------- #

    def _legacy_first(self, context, entry, uid) -> None:
        """AC14's order, before anything of the entry is written: a preserved holder's legacy.jsonl line; a replaced
        holder's line, then its retained copy, verified (Talos T110's ruling 1: the order is the contract)."""
        if entry.adopting:
            self._legacy_line(context, entry, uid)
        if entry.replacing:
            self._legacy_line(context, entry, uid)
            self._retain(entry.legacy)

    def _legacy_line(self, context, entry, uid) -> None:
        self._legacy_record(context, entry.rel, entry.label, entry.kind, entry.legacy, uid, entry.replacing)

    def _legacy_record(self, context, rel, label, kind, legacy, uid, replacing) -> None:
        """AC14's receipt line for a legacy identity this run preserves or replaces (Talos T110's ruling 1), appended
        and flushed to disk BEFORE anything is retained or written over; a resumed run finds its line (the same legacy
        uid, the same new uid) and adds no second one."""
        receipt = context.receipt
        line = receipt.legacy_lines.get(rel)
        if line is not None and line.get("legacy_uid") == legacy.uid and line.get("new_uid") == uid:
            return
        record = {"run": context.run, "entry": label, "path": rel, "kind": kind, "class": legacy.cls,
                  "disposition": legacy.disposition, "legacy_uid": legacy.uid, "new_uid": uid,
                  "holder": legacy.holder_rel, "retained_path": legacy.retained_rel if replacing else None,
                  "plain_sha256": legacy.sha256, "attempt": self.attempt, "executive": self.actor,
                  "at": _now_iso()}
        if replacing and legacy.cls == import_manifest.CURRENT:
            record.update(old_uid=legacy.uid, inbound_references=legacy.inbound)
        append_line(self.receipt_dir / import_manifest.LEGACY_NAME, record)
        receipt.legacy_lines[rel] = record
        self.changed = True

    def _retain(self, legacy) -> None:
        """The legacy holder's bytes retained and verified before anything is written over it (retain_copy, the
        seam); a copy this run's earlier attempt left there with the same bytes is accepted."""
        if retain_copy(legacy.holder, legacy.retained, legacy.sha256):
            self.changed = True

    def _archive(self, old: str, new: str) -> None:
        """AC14's replace on a current identity: the old record's entry archived with superseded_by the new uid, never
        deleted, and its row moved to the archive surface by its targeted refresh (a resumed run finds it done)."""
        if import_pair.supersede_entry(self.studio_root, old, new, modified=self.walker.now_date(),
                                       modified_by=self.actor, helpers=self.helpers):
            self.changed = True
        self._refresh(old)

    def _preserved_meta(self, context, entry, uid, stamps) -> dict:
        """A preserved sidecar's pair (AC14): the sidecar's own values (its title, file name, source handle, original
        styles, governance, status, schema) with the metadata the overlay settled, the source's facts recomputed."""
        source = entry.path
        front = entry.legacy.front
        source_hash, hash_function = self.walker.compute_hash(source)
        stat = source.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        metadata = entry.metadata
        sidecar = import_manifest.holder_of(entry)
        checks = check_fields(front)  # as the preserved holder keeps them, unless its content changed
        if _check_version(front) not in (None, self.walker._plain_sha256(source)):
            # A preserved holder can be a source filed into a project (a manifest naming it: its default for a current
            # identity is preserve). Changed content: the check of the earlier version does not carry over
            # (f01588146fda; A225 ruling 3; second independent read F4), as in the two refresh paths.
            from lib.project_check import fields_for_new_content
            checks.update(fields_for_new_content(self.studio_root, uid, source, front))
        return import_pair.pair_metadata(
            uid=uid, title=_text(front.get("title")) or source.name, owner=metadata["owner"],
            description=metadata["description"], tags=metadata["tags"], relations=metadata["relations"],
            scope=metadata["scope"], source_hash=source_hash, hash_function=hash_function, parent=metadata["parent"],
            content_sha256=self.walker._plain_sha256(source) if front.get("content_sha256") else None,
            source_filename=_text(front.get("source_filename")) or source.name, source_size_bytes=stat.st_size,
            source_mtime=mtime, sidecar_source_path=_text(front.get("source_path")) or f"../{source.name}",
            source_path=entry.rel, original_path=metadata["original_path"],
            sidecar_ref=sidecar.relative_to(self.studio_root).as_posix(),
            entry_relpath=import_pair.entry_path(self.studio_root, uid).relative_to(self.studio_root).as_posix(),
            governance=_text(front.get("governance")) or "tier-1-sidecar", original_styles=front.get("original_styles"),
            status=_text(front.get("status")) or "active", schema_version=front.get("schema_version") or 2, **stamps,
            **milestone_fields(front), **checks)

    def _preserved_folder_meta(self, entry, uid, stamps) -> dict:
        """A preserved marker's folder record (AC14): the marker's own title, folder name, original path, governance,
        status and schema, with the metadata the overlay settled."""
        front = entry.legacy.front
        metadata = entry.metadata
        return import_pair.folder_metadata(
            uid=uid, title=_text(front.get("title")) or entry.path.name, owner=metadata["owner"],
            description=metadata["description"], folder_class=metadata["class"], tags=metadata["tags"],
            relations=metadata["relations"], scope=metadata["scope"], parent=metadata["parent"],
            source_folder_name=_text(front.get("source_folder_name")) or entry.path.name,
            original_path=_text(front.get("original_path")) or entry.rel,
            marker_ref=f"{entry.rel}/.tropo-studio/{import_pair.MARKER_NAME}",
            governance=_text(front.get("governance")) or "tier-1-sidecar", status=_text(front.get("status")) or "active",
            schema_version=front.get("schema_version") or 2, fields=metadata.get("fields"), **stamps)

    def _folder_meta(self, entry, uid, stamps) -> dict:
        metadata = entry.metadata
        return import_pair.folder_metadata(
            uid=uid, title=entry.path.name, owner=metadata["owner"], description=metadata["description"],
            folder_class=metadata["class"], tags=metadata["tags"], relations=metadata["relations"],
            scope=metadata["scope"], parent=metadata["parent"], source_folder_name=entry.path.name,
            original_path=entry.rel, marker_ref=f"{entry.rel}/.tropo-studio/{import_pair.MARKER_NAME}",
            fields=metadata.get("fields"), **stamps)

    def _folder_entry(self, context, entry, uid) -> bool:
        """One folder entry: its marker and mirror (unless the marker already carries the metadata), the refresh,
        the journal row. True when the record was written."""
        self._legacy_first(context, entry, uid)
        marker = import_manifest.holder_of(entry)
        on_disk = self._stamps_of(marker) if self._held(marker) == uid else None
        folder_meta = self._preserved_folder_meta if entry.preserve else self._folder_meta
        write = not (on_disk is not None and marker.read_bytes()
                     == import_pair.render_marker(folder_meta(entry, uid, on_disk), self.helpers).encode("utf-8"))
        if write:
            self._intend(context, entry.rel, entry.kind, uid, marker, entry.action)
            import_pair.write_folder(
                self.studio_root, entry.path, folder_meta(entry, uid, self._new_stamps(on_disk)), self.helpers,
                members_section=self.walker._build_mirror_members_section(self.studio_root, uid))
            self.changed = True
        self._refresh(uid)
        self._journal_once(context, self._journal_action(context, entry, JOURNAL_FOLDER), uid, entry, written=write)
        return write

    def _own_folder(self, context, folder: Path) -> str:
        """The uid of a file's own folder: the hub at the Studio root, a governed folder's marker uid (a folder entry
        was written before any file), else a folder the manifest names no entry for, created now the walker's way
        (its folder text, its private default, its nearest governed ancestor as parent) with the executive as owner,
        creator and editor (Talos T110's ruling 2)."""
        if folder == self.studio_root:
            return self.walker.TROPO_WORK_L0_UID
        marker = folder / ".tropo-studio" / import_pair.MARKER_NAME
        rel = folder.relative_to(self.studio_root).as_posix()
        legacy = context.folder_legacy.get(rel)
        replacing = legacy is not None and legacy.disposition == "replace"
        if marker.is_file():
            held = self.walker.parse_frontmatter(marker).get("uid")
            if held and (not replacing or str(held) == self.uids.get(rel)):
                self._finish_own_folder(context, rel, str(held))
                return str(held)
        uid = self.uids.get(rel) or self._mint()
        self.uids[rel] = uid
        if replacing:  # AC14: a foreign marker of a folder no entry names is retained under the home like a file sidecar
            self._legacy_record(context, rel, f"folder {rel}", "folder", legacy, uid, True)
            self._retain(legacy)
        today = self.walker.now_date()
        meta = import_pair.folder_metadata(
            uid=uid, title=folder.name, owner=self.actor,
            description=import_manifest.FOLDER_DEFAULT_DESCRIPTION, folder_class=None, tags=[], relations=[],
            scope=self.walker.DEFAULT_IMPORT_SCOPE,
            parent=self.walker.resolve_mirror_parent_member(folder, self.studio_root, None),
            source_folder_name=folder.name, original_path=rel,
            marker_ref=f"{rel}/.tropo-studio/{import_pair.MARKER_NAME}",
            created=today, created_by=self.actor, modified=today, modified_by=self.actor)
        self._intend(context, rel, "folder", uid, marker, "create")
        import_pair.write_folder(self.studio_root, folder, meta, self.helpers,
                                 members_section=self.walker._build_mirror_members_section(self.studio_root, uid))
        self.changed = True
        self.folders_created.append({"path": rel, "uid": uid})
        self._refresh(uid)
        journal(self.walker, self.studio_root, self.walker.make_event(
            action=JOURNAL_FOLDER, target_uid=uid, after={"path": rel, "implicit": True},
            evidence=f"{TOOL_NAME} apply, run {context.run}, attempt {self.attempt}: a folder the manifest names no "
                     "entry for", run_uid=context.run, executive=self.actor))
        return uid

    def _finish_own_folder(self, context, rel: str, uid: str) -> None:
        """Phase 7: a folder no entry names that this run created (its intent line names the uid its marker holds)
        and was stopped before indexing: its targeted refresh and its one journal row, as the creating run would have
        written them. A folder already indexed, or not this run's, is left as it is."""
        intent = context.receipt.intended.get(rel) or {}
        if intent.get("uid") != uid or import_pair._uid_indexed(self.studio_root, uid) is not False:
            return
        self._refresh(uid)
        if not self._journalled_target(JOURNAL_FOLDER, uid, context.run):
            journal(self.walker, self.studio_root, self.walker.make_event(
                action=JOURNAL_FOLDER, target_uid=uid, after={"path": rel, "implicit": True},
                evidence=f"{TOOL_NAME} apply, run {context.run}, attempt {self.attempt}: a folder the manifest names no "
                         "entry for, finished after its run stopped", run_uid=context.run, executive=self.actor))
            self.changed = True

    def _journalled_target(self, action: str, uid: str, run: str) -> bool:
        """True when the walker's journal already holds a row of `action` for `uid` from run `run`."""
        path = self.studio_root / self.walker.JOURNAL_RELPATH
        if not path.is_file():
            return False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and (row.get("action"), row.get("target_uid"), row.get("run_uid")) == (action, uid,
                                                                                                         run):
                return True
        return False

    def _refresh(self, uid: str) -> None:
        if refresh_index(self.studio_root, uid, self.indexer):
            self.changed = True

    def _journalled(self, action: str, uid: str, digest: str, run: str) -> bool:
        path = self.studio_root / self.walker.JOURNAL_RELPATH
        if not path.is_file():
            return False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            after = row.get("after") if isinstance(row, dict) else None
            if (isinstance(after, dict) and row.get("action") == action and row.get("target_uid") == uid
                    and row.get("run_uid") == run and after.get("metadata_digest") == digest):
                return True
        return False

    def _journal_once(self, context, action, uid, entry, *, written: bool) -> None:
        """One journal row for the record this entry wrote, or for the one it finishes whose row is missing (a run
        stopped between the pair and its row); never a second row for one write."""
        if not written and self._journalled(action, uid, entry.digest, context.run):
            return
        if not written and not entry.unrecorded and not entry.amendment:
            return
        if not written and entry.adopting:
            return  # AC14: a current record preserved as it is; nothing was written, so nothing is journalled
        after = {"path": entry.rel, "metadata_digest": entry.digest, "manifest_sha256": context.manifest_sha256}
        if entry.preserve:
            after["changed"] = list(entry.changed)  # AC14: a preserve's refresh names the fields it changed
        journal(self.walker, self.studio_root, self.walker.make_event(
            action=action, target_uid=uid, after=after,
            evidence=f"{TOOL_NAME} apply, run {context.run}, attempt {self.attempt}: {entry.label}",
            run_uid=context.run, executive=self.actor))
        self.changed = True

    # -- results and the receipt --------------------------------------------- #

    def _receipt_record(self, context, entry, uid) -> dict:
        record = {"kind": entry.kind, "entry": entry.label, "path": entry.rel, "uid": uid,
                  "metadata": entry.metadata, "metadata_digest": entry.digest,
                  "expected_sha256": entry.metadata.get("sha256"), "plain_sha256": None, "size": None}
        if entry.kind == "file":
            record["plain_sha256"] = import_manifest.plain_sha256(context, entry)
            record["size"] = entry.path.stat().st_size
        legacy = import_manifest.legacy_record_of(context, entry)
        if legacy is not None:
            record["legacy"] = legacy  # AC7's "any legacy uid, retained path and sha256" (AC14)
        if entry.kind == "folder":
            record["parent_from"] = import_manifest.parent_from(entry)  # AC9: verify holds `ancestor` to L2's rule
        return record

    @staticmethod
    def _result(entry, outcome: str, uid, *, committed: bool = False) -> dict:
        return {"entry": entry.label, "kind": entry.kind, "path": entry.rel, "action": entry.action,
                "outcome": outcome, "uid": uid, "committed": committed, "metadata_digest": entry.digest,
                "_entry": entry}

    def _failed(self, context, entry, exc) -> dict:
        """The failing entry, with whether its record is on disk under the uid this run gave it (its pair committed,
        or half of it), which is how the next apply recognises it."""
        uid = self.uids.get(entry.rel)
        holder = import_manifest.holder_of(entry)
        held = self._held(holder)
        result = self._result(entry, "failed", uid, committed=held == uid)
        result["cause"] = _cause(exc)
        if held == uid:
            result["metadata"] = entry.metadata
        return result

    def _held(self, holder: Path):
        if not holder.is_file():
            return None
        uid = self.walker.parse_frontmatter(holder).get("uid")
        return str(uid) if uid else None

    def _not_started(self, entry) -> dict:
        return self._result(entry, "not-started", self.uids.get(entry.rel))

    def _baseline_once(self, context):
        """baseline.json, written once when every entry of the run is finished, from entries.jsonl (AC7)."""
        path = self.receipt_dir / import_manifest.BASELINE_NAME
        if path.exists():
            return None
        lines = import_manifest.Receipt(self.studio_root, context.run).entries
        finished = {line.get("path") for line in lines}
        if any(entry.rel not in finished for entry in context.entries):
            return None
        record = {"run": context.run, "tool": TOOL_NAME, "tool_version": TOOL_VERSION,
                  "manifest_sha256": context.manifest_sha256, "completed": _now_iso(), "attempt": self.attempt,
                  "executive": self.actor, "entries": lines}
        if write_once(path, record):
            self.changed = True
            return path
        return None

    def _summary(self, context, results, failure, baseline) -> int:
        self.say(f"apply: manifest {self.manifest_path} (sha256 {context.manifest_sha256}), run {context.run}, "
                 f"attempt {self.attempt}, executive {self.actor}")
        for result in results:
            line = f"  {result['outcome']:<11} {result['kind']:<6} {result['path']}  uid={result['uid']}"
            if result["outcome"] == "failed":
                line += f": {result['cause']}"
            self.say(line)
        for folder in self.folders_created:
            self.say(f"  created     folder {folder['path']}  uid={folder['uid']} (no entry in the manifest; owner, "
                     f"creator and editor {self.actor})")
        counts = {}
        for result in results:
            counts[result["outcome"]] = counts.get(result["outcome"], 0) + 1
        tally = ", ".join(f"{name} {counts[name]}" for name in sorted(counts))
        receipt = self.receipt_dir.relative_to(self.studio_root).as_posix()
        if failure is not None:
            self.say(f"apply: failed at {failure[0].label}: {_cause(failure[1])}; {tally}; every source is where it "
                     f"was; the attempt is recorded in {receipt}/{import_manifest.ATTEMPTS_NAME}; re-run the same "
                     "manifest once the cause is fixed and the finished entries report unchanged")
            return EXIT_REFUSED
        done = "; the run is complete (baseline.json written)" if baseline else ""
        self.say(f"apply: completed: {tally}; receipt {receipt}{done}")
        return EXIT_OK


def _cause(exc: BaseException) -> str:
    text = " ".join(str(exc).split()) or type(exc).__name__
    return f"{type(exc).__name__}: {text}"[:800]


# --------------------------------------------------------------------------- #
# refresh, and the re-baseline (AC6's third sentence; AC7's rebaselines.jsonl)  #
# --------------------------------------------------------------------------- #

#: The index row a refresh holds against its entry: the row agrees when each of these is the entry's value.
ROW_FIELDS = ("title", "description", "owner", "source_hash", "hash_function", "content_sha256", "source_size_bytes",
              "extraction_scope", "modified", "modified_by")


def _frontmatter(path: Path) -> dict:
    """A governed file's frontmatter read with a real YAML parser (the spec's parser rule: the fields the batch tool
    writes, tags and relations, are never read back with the walker's reduced reader)."""
    import yaml
    text = path.read_bytes().decode("utf-8")
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    data = yaml.safe_load(text[4:end + 1])
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    return "" if value is None else str(value)


class RefreshTarget:
    """One record a refresh is for: its run's receipt and entries.jsonl line, and, under --rebaseline with an amended
    manifest, the expected sha256 the manifest now declares."""

    def __init__(self, receipt, line, label, new_expectation=None, new_metadata=None, manifest_sha256=None,
                 scope=None) -> None:
        self.receipt = receipt
        self.line = line
        self.path = line["path"]
        self.uid = str(line["uid"])
        self.label = label
        self.new_expectation = new_expectation
        self.new_metadata = new_metadata
        self.manifest_sha256 = manifest_sha256
        #: For a record no run holds (receipt None): the scope its existing entry, else its index row, carries.
        self.scope = scope

    @property
    def run(self) -> str:
        return self.receipt.run if self.receipt is not None else UNHELD_RUN


#: What the journal names as the run of a refresh of a record no import run holds.
UNHELD_RUN = "no-import-run"


SOURCE_FACTS = ("source_hash", "hash_function", "content_sha256", "source_size_bytes", "source_mtime")

#: A milestone (f015d8ac0dc6): an exact copy a person marked, whose bytes no writer refreshes.
MILESTONE = "milestone"
MILESTONE_CHANGED = ("the milestone changed since it was marked: it is not refreshed and keeps its marked fingerprint; "
                     "tropo-project.py verify names both digests")
VERSION_CHANGED = "the earlier version changed: it is not refreshed and keeps its preserved fingerprint"


def frozen_message(front):
    return VERSION_CHANGED if front.get('version_role') == 'version' else MILESTONE_CHANGED


def milestone_changed(front, digest) -> bool:
    """Contract 4 of f015d8ac0dc6: the pair is a milestone and `digest`, its bytes now, is not its marked
    content_sha256. Every writer that would refresh it declines and reports it instead."""
    return front.get("version_role") in (MILESTONE, "version") and digest != front.get("content_sha256")


def milestone_fields(front) -> dict:
    """What a full re-render keeps of a milestone (f015d8ac0dc6 Contract 3): its version fields and its direct
    work-project membership beside its folder. Nothing for any other pair, whose re-render is as it was."""
    if front.get("version_role") not in (MILESTONE, "version") and not front.get("revision_state"):
        return {}
    member_of = front.get("member_of") or []
    return dict(derived_from=_text(front.get("derived_from")) or None, version_role=front.get("version_role"),
                revision_state=front.get("revision_state"),
                milestone_label=_text(front.get("milestone_label")) or None,
                work_project=_text(member_of[1]) if len(member_of) > 1 else None)


def _check_version(front):
    """The content version a pair's check state was set for: its recorded plain sha256 (or a sha256 identity)."""
    if not (front.get("decision_check") or front.get("source_date_basis")):
        return None
    return front.get("content_sha256") or (front.get("source_hash") if front.get("hash_function") == "sha256" else None)


def check_fields(front) -> dict:
    """What a full re-render keeps of the check at filing (f01588146fda): the decision-check state and the source's
    own date and basis, exactly as the sidecar holds them. Nothing for a pair that carries none, whose re-render is as
    it was. Without this a re-render drops the state, and every source would read as needing no check."""
    kept = {}
    if front.get("decision_check"):
        kept["decision_check"] = _text(front["decision_check"])
    if front.get("decision_check_exempt"):
        kept["decision_check_exempt"] = _text(front["decision_check_exempt"])
    if front.get("source_date_basis"):
        kept["source_date_basis"] = _text(front["source_date_basis"])
        kept["source_date"] = _text(front.get("source_date")) or None
    for key in ("decision_check_version", "decision_check_receipt"):  # the closed version and its scoped receipt
        if front.get(key):
            kept[key] = _text(front[key])
    return kept


def source_refresh_view(studio, *, uids=None):
    """One persisted index view for a locked intake, never a per-file scan."""
    surface = Path(studio) / "vault/00-index.jsonl"
    if not surface.is_file():
        return None
    rows = {}
    selected = set(uids) if uids is not None else None
    for row in index_surfaces.read_jsonl_strict(surface):
        if selected is None or row.get("uid") in selected:
            rows.setdefault(row.get("uid"), []).append(row)
    sql = {}
    db_path = Path(studio) / "vault/00-index.sqlite"
    if db_path.is_file():
        with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
            if selected is None:
                queried = db.execute("SELECT uid, fm_json FROM entries")
                for uid, raw in queried:
                    sql.setdefault(uid, []).append(json.loads(raw))
            else:
                ids = sorted(selected)
                for start in range(0, len(ids), 900):
                    chunk = ids[start:start + 900]
                    for uid, raw in db.execute("SELECT uid, fm_json FROM entries WHERE uid IN ("
                                               + ",".join("?" for _ in chunk) + ")", chunk):
                        sql.setdefault(uid, []).append(json.loads(raw))
    return rows, sql


def source_refresh_needed(studio, source, walker, *, view=None):
    """Read-only comparison; mtime is metadata, never proof of equal bytes."""
    source = Path(source)
    sidecar = source.parent / ".tropo-studio" / (source.name + ".tropo.md")
    front = _frontmatter(sidecar)
    digest = walker._plain_sha256(source)
    recorded = front.get("content_sha256")
    if not recorded and front.get("hash_function") == "sha256":
        recorded = front.get("source_hash")
    if digest != recorded:
        return True
    uid = str(front["uid"])
    entry = import_pair.entry_path(studio, uid)
    if not entry.is_file():
        return True
    surfaces = [_frontmatter(entry)]
    view = source_refresh_view(studio) if view is None else view
    if isinstance(view, Exception):
        raise view
    if view is not None:
        for rows in view:
            if len(rows.get(uid, [])) != 1:
                return True
            surfaces += rows[uid]
    # Normalize the date/int representations used by the frontmatter readers.
    def value(item, key):
        return str(item.get(key, "")).replace("+00:00", "Z").replace(" ", "T")
    return any(value(surface, key) != value(front, key)
               for surface in surfaces for key in SOURCE_FACTS)


def refresh_source(studio, source, walker, freshen, *, actor, view=None, mount_root=None):
    """Refresh one authorized local pair under the caller's intake/reconcile lock."""
    studio, source = Path(studio), Path(source)
    sidecar = source.parent / ".tropo-studio" / (source.name + ".tropo.md")
    front = _frontmatter(sidecar)
    uid = str(front["uid"])
    record = import_pair.entry_path(studio, uid)
    source_home = Path(mount_root).resolve() if mount_root is not None else studio.resolve()
    for path, home in ((source, source_home), (sidecar, source_home), (record, studio.resolve())):
        if path != path.resolve() or not path.is_relative_to(home):
            raise ValueError("source refresh requires an unlinked local pair")
    relative = str(source) if mount_root is not None else source.relative_to(studio).as_posix()
    if (front.get("original_path") != relative or not record.is_file()
            or _frontmatter(record).get("original_path") != relative):
        raise ValueError("source refresh requires matching pair origins")
    if not source_refresh_needed(studio, source, walker, view=view):
        return False
    updates = source_facts(source, walker)
    if front.get('version_role') == 'version' and milestone_changed(front, updates["content_sha256"]):
        raise MilestoneChanged(VERSION_CHANGED)
    if milestone_changed(front, updates["content_sha256"]):
        raise MilestoneChanged(MILESTONE_CHANGED)  # before any write: the caller's receipt names the file
    if front.get("content_sha256") == updates["content_sha256"]:
        # Repair derivatives from their unchanged authority. In particular a
        # corrupt mounted projection must never cause its sidecar to churn.
        updates = {key: front[key] for key in (*SOURCE_FACTS, "modified", "modified_by") if key in front}
    else:
        updates.update(modified=walker.now_date(), modified_by=actor)
        if mount_root is None and _check_version(front) not in (None, updates["content_sha256"]):
            # A check belongs to a content version (f01588146fda; Argus A225 ruling 3): the new content is unchecked,
            # its date read again, through the one atomic pair write, BEFORE the facts below (a crash between the
            # two leaves it unchecked, the visible direction). A touch or an identical refile never reaches here.
            from lib.project_check import reset_for_new_content
            reset_for_new_content(studio, uid, sidecar, record, source)

    def indexer(target):
        if mount_root is not None:
            # tropo-folder stages the authoritative projection with its mount
            # registry and index rows in one native sealed transaction.
            return
        if not (studio / "vault/00-index.jsonl").is_file():
            return  # first full rebuild derives a Studio with no index yet
        with contextlib.redirect_stdout(io.StringIO()):
            status = freshen({target}, studio)
        if status:
            raise IndexRefused(f"source refresh index pending for {target}")

    RefreshRun.write_pair_and_index(studio, sidecar, uid, indexer, updates=updates,
                                   mounted=mount_root is not None)
    return True


class SourceChanged(ValueError):
    """A source save interrupted observation; defer just this file."""


class MilestoneChanged(SourceChanged):
    """A milestone's bytes changed since it was marked (f015d8ac0dc6 Contract 4): it is not refreshed, and the warning
    reaches the activation receipt as this file's deferral line, and a reconcile report as its event's reason."""


def source_facts(source, walker):
    """Observe one stable source version; a concurrent save defers the refresh."""
    def signature(stat):
        return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size

    before = source.stat()
    digest = walker._plain_sha256(source)
    if source.suffix.lower() not in walker.OFFICE_EXTENSIONS | walker.PDF_EXTENSIONS:
        identity, function = digest, "sha256"
    else:
        identity, function = walker.compute_hash(source)
    after = source.stat()
    if signature(before) != signature(after) or source != source.resolve():
        raise SourceChanged("source changed during refresh; deferred until the next activation")
    return dict(source_hash=identity, hash_function=function, content_sha256=digest,
                source_size_bytes=after.st_size,
                source_mtime=datetime.fromtimestamp(after.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


class RefreshRun(ApplyRun):
    """One `tropo-import-batch.py refresh` (AC6's third sentence, AC7's re-baseline).

    It re-renders a record's sidecar and entry FROM THE SIDECAR, the authority (its title, owner, description, tags,
    relations, parent, original path, style record and creator), with the source's hash, size and mtime recomputed
    into both together, and the one value a sidecar does not hold, the scope, from the run's approved record (its
    latest amendment, else its entries.jsonl line). The entry is derived-only: a hand edit of it is replaced. Then the
    targeted index refresh. A record whose pair, index row and receipt already agree is not touched: no byte, no
    receipt line, no journal row. `--rebaseline --reason` appends one rebaselines.jsonl line per source whose plain
    sha256 is no longer the accepted value (and reconciles a declared expected sha256 through an amendment line);
    baseline.json is never rewritten. One lock for the whole command, apply's failure behaviour, apply's stamps (the
    creator kept, the editor the executive).

    A RECORD NO IMPORT RUN HOLDS (a pre-v2 or walker record; Talos T110's phase-5 ruling, within the spec's Migration
    paragraph) is refreshed too: its scope is the one its existing entry carries (read before the entry is replaced,
    so a hand-edited entry's scope is the scope taken: for these records the entry is its only holder), else its index
    row's, else refused scope-unknown. No receipt is written for it; the journal holds its one row; a re-baseline of it
    is refused no-receipt (there is no accepted value to replace)."""

    def __init__(self, studio_root, *, uid, manifest_path, walker, folder, allowed_scopes, executive, rebaseline,
                 reason, indexer, refusal_line, out=None) -> None:
        super().__init__(studio_root, manifest_path or Path("-"), walker=walker, folder=folder,
                         allowed_scopes=allowed_scopes, executive=executive, confirm_public=False, indexer=indexer,
                         refusal_line=refusal_line, out=out)
        self.uid = uid
        self.by_manifest = manifest_path is not None
        self.rebaseline = rebaseline
        self.reason = reason

    @staticmethod
    def write_pair_and_index(studio, sidecar, uid, indexer, *, meta=None, helpers=None, updates=None, mounted=False):
        """The refresh commit boundary: companion, record, targeted index.

        CLI refresh keeps its full sidecar-authoritative rendering. Source-only
        refresh patches just machine facts, retaining authored fields on each
        surface. A retry derives pending work from all four persisted surfaces.
        """
        if updates is not None:
            import_pair.patch_location(sidecar, updates)
            if not mounted:
                import_pair.patch_location(import_pair.entry_path(studio, uid), updates)
        elif meta is not None:
            import_pair.write_pair(studio, sidecar, meta, helpers)
        indexer(uid)

    # -- what is to be done, read only ---------------------------------------- #

    def _targets(self):
        """(targets, refusals, skipped): the record --uid names, or each finished file entry of --manifest."""
        if not self.by_manifest:
            found = import_manifest.records_holding(self.studio_root, self.uid)
            if not found:
                return self._unheld_target()
            if len(found) > 1:
                return [], [Refusal("command", "--uid", "ambiguous-record",
                                    f"the receipts of runs {', '.join(run for run, _ in found)} each record uid "
                                    f"{self.uid}; refresh one with --manifest of its run")], []
            run, line = found[0]
            if line.get("kind") != "file":
                return [], [Refusal("command", "--uid", "not-a-file",
                                    f"uid {self.uid} is the folder {line.get('path')}: refresh re-renders a source's "
                                    "sidecar and entry (AC6); a folder record's refresh is not built in this phase")], []
            receipt = import_manifest.Receipt(self.studio_root, run)
            if receipt.problems:
                return [], [Refusal("receipt", f"{import_manifest.RECEIPTS_RELPATH}/{run}", "receipt-unreadable",
                                    problem) for problem in receipt.problems], []
            return [RefreshTarget(receipt, line, line.get("entry") or line["path"])], [], []
        context, refusals = self._validated()
        if refusals:
            return [], refusals, []
        import_manifest.resolve_actions(context)
        receipt = context.receipt
        targets, refusals, skipped = [], [], []
        for entry in context.entries:
            if entry.kind != "file":
                skipped.append(entry)
                continue
            line = receipt.finished.get(entry.rel)
            if line is None:
                refusals.append(Refusal(entry.label, "source", "refresh-unfinished",
                                        f"run {context.run} has not finished this entry (no entries.jsonl line); "
                                        "apply creates or finishes it, refresh only re-renders a finished record"))
                continue
            expectation = metadata = None
            if entry.amendment:
                approved = (receipt.approved(entry.rel) or {}).get("metadata") or {}
                differ = sorted(key for key in set(approved) | set(entry.metadata)
                                if approved.get(key) != entry.metadata.get(key))
                if not (self.rebaseline and differ == ["sha256"]):
                    refusals.append(Refusal(entry.label, ",".join(differ), "amendment-pending",
                                            f"the manifest changes {', '.join(differ)} of this finished entry; refresh "
                                            "re-renders from the sidecar and applies no manifest edit (apply does, as "
                                            "an amendment); only an expected sha256 is reconciled here, under "
                                            "--rebaseline"))
                    continue
                expectation, metadata = entry.metadata.get("sha256"), entry.metadata
            targets.append(RefreshTarget(receipt, line, entry.label, expectation, metadata, context.manifest_sha256))
        return targets, refusals, skipped

    def _unheld_target(self):
        """A record no import run's receipt holds (a pre-v2 or walker record). Talos T110's ruling (phase 5), within the
        spec's Migration paragraph (refresh accepts a pre-v2 entry and writes the pair writer's bytes): the one value
        its sidecar lacks, the scope, is the scope its existing entry already carries, read before the entry is
        replaced, else its index row's; never a silent change, never the private default; if neither says, refused
        scope-unknown. Nothing is written to a receipt (there is no run); a re-baseline is refused no-receipt."""
        if self.rebaseline:
            return [], [Refusal("command", "--uid", "no-receipt",
                                f"no import run's receipt records uid {self.uid}, so there is no accepted value for "
                                "its bytes to replace: a re-baseline accepts drifted bytes against a run's receipt. "
                                "Refresh it without --rebaseline (the pair is re-rendered, nothing is accepted)")], []
        entry_file = import_pair.entry_path(self.studio_root, self.uid)
        entry_front = {}
        if entry_file.is_file():
            try:
                entry_front = _frontmatter(entry_file)
            except Exception:  # noqa: BLE001 -- an unreadable entry: the index row is the next place to look
                entry_front = {}
        row = self._index_row(self.uid) or {}
        record = entry_front or row
        if record.get("type") == "project":
            return [], [Refusal("command", "--uid", "not-a-file",
                                f"uid {self.uid} is a folder record: refresh re-renders a source's sidecar and "
                                "entry (AC6); a folder record's refresh is not built")], []
        scope = _text(entry_front.get("extraction_scope")) or _text(row.get("extraction_scope"))
        if not scope:
            where = entry_file.relative_to(self.studio_root).as_posix()
            return [], [Refusal("command", "--uid", "scope-unknown",
                                f"uid {self.uid} is held by no import run's receipt, and neither its entry ({where}: "
                                f"{'absent or unreadable' if not entry_front else 'no extraction_scope'}) nor its "
                                f"index row (vault/{index_surfaces.CURRENT_INDEX_NAME}: "
                                f"{'absent' if not row else 'no extraction_scope'}) says its scope, which its sidecar "
                                "does not hold; refresh never chooses one, so it refuses and writes nothing")], []
        if record.get("type") != "external-artifact":
            return [], [Refusal("command", "--uid", "not-an-import-record",
                                f"uid {self.uid} is a {record.get('type')!r} record, not an imported file")], []
        if entry_front.get("mount_uid") or row.get("mount_uid"):
            return [], [Refusal("command", "--uid", "mounted-record",
                                f"uid {self.uid} is a mounted folder's record; tropo-folder.py reconcile refreshes "
                                "a mount's records")], []
        source = _text(entry_front.get("source_path")) or _text(row.get("source_path"))
        if not source or Path(source).is_absolute():
            return [], [Refusal("command", "--uid", "source-unknown",
                                f"neither the entry nor the index row of uid {self.uid} names its source in the "
                                "Studio")], []
        line = {"path": source, "uid": self.uid, "kind": "file", "entry": source}
        return [RefreshTarget(None, line, source, scope=scope)], [], []

    def _index_row(self, uid: str):
        """The current index's row for `uid` (the last one, as the index reads), or None."""
        index = self.studio_root / "vault" / index_surfaces.CURRENT_INDEX_NAME
        if not index.is_file():
            return None
        found = None
        for text in index.read_text(encoding="utf-8").splitlines():
            try:
                candidate = json.loads(text)
            except ValueError:
                continue
            if isinstance(candidate, dict) and candidate.get("uid") == uid:
                found = candidate
        return found

    def _sidecar_meta(self, target, front, scope, stamps) -> dict:
        """The pair's one dict FROM THE SIDECAR, the scope from the receipt, the source facts recomputed."""
        source = self.studio_root / target.path
        facts = source_facts(source, self.walker)
        sidecar = source.parent / ".tropo-studio" / f"{source.name}.tropo.md"
        member_of = front.get("member_of") or [None]
        checks = check_fields(front)
        if _check_version(front) not in (None, facts["content_sha256"]):
            # Changed content: the check of the earlier version does not carry over (f01588146fda; A225 ruling 3).
            from lib.project_check import fields_for_new_content
            checks.update(fields_for_new_content(self.studio_root, target.uid, source, front))
        return import_pair.pair_metadata(
            uid=target.uid, title=_text(front.get("title")), owner=_text(front.get("owner")),
            description=_text(front.get("description")), tags=front.get("tags") or [],
            relations=front.get("relations") or [], scope=scope, **facts,
            parent=_text(member_of[0]), source_filename=_text(front.get("source_filename")),
            sidecar_source_path=_text(front.get("source_path")),
            source_path=target.path, original_path=_text(front.get("original_path")),
            sidecar_ref=sidecar.relative_to(self.studio_root).as_posix(),
            entry_relpath=import_pair.entry_path(self.studio_root, target.uid).relative_to(self.studio_root).as_posix(),
            governance=_text(front.get("governance")), original_styles=front.get("original_styles"),
            status=_text(front.get("status")), schema_version=front.get("schema_version"), **stamps,
            **milestone_fields(front), **checks)

    def _row_agrees(self, uid: str, entry_file: Path) -> bool:
        index = self.studio_root / "vault" / index_surfaces.CURRENT_INDEX_NAME
        if not index.is_file():
            return True  # no index yet: its first full rebuild derives the row
        row = None
        for text in index.read_text(encoding="utf-8").splitlines():
            try:
                candidate = json.loads(text)
            except ValueError:
                continue
            if isinstance(candidate, dict) and candidate.get("uid") == uid:
                row = candidate
        if row is None:
            return False
        front = _frontmatter(entry_file)
        return all(_text(row.get(key)) == _text(front.get(key)) for key in ROW_FIELDS)

    def _assess(self, target) -> dict:
        """What refreshing one record would do, read only: whether its pair and row agree, whether its source drifted
        from the accepted plain sha256, and the re-baseline and amendment lines --rebaseline would append."""
        work = {"target": target, "refusals": [], "needed": False, "plain": None, "accepted": None,
                "rebaseline_line": None, "amendment": None}
        source = self.studio_root / target.path
        sidecar = source.parent / ".tropo-studio" / f"{source.name}.tropo.md"
        if not sidecar.is_file():
            work["refusals"].append(Refusal(target.label, "source", "sidecar-missing",
                                            f"{sidecar.relative_to(self.studio_root)} is gone; refresh re-renders "
                                            "from the sidecar, the authority, and does not invent one"))
            return work
        if not source.is_file():
            work["refusals"].append(Refusal(target.label, "source", "source-missing", f"{target.path} is gone"))
            return work
        front = _frontmatter(sidecar)
        if _text(front.get("uid")) != target.uid:
            work["refusals"].append(Refusal(target.label, "source", "not-the-runs-record",
                                            f"the sidecar holds uid {front.get('uid')}; "
                                            + (f"run {target.run}'s receipt records" if target.receipt is not None
                                               else "the entry and the index name")
                                            + f" {target.uid} for this source"))
            return work
        if milestone_changed(front, self.walker._plain_sha256(source)):
            work["refusals"].append(Refusal(target.label, "source", "milestone-changed",
                                            f"{frozen_message(front)}; nothing was written"))
            return work
        if target.receipt is None:
            metadata = {"scope": target.scope}  # a record no run holds: its entry's (else its row's) scope
        else:
            metadata = (target.receipt.approved(target.path) or {}).get("metadata") or {}
        on_disk = self._stamps_of(sidecar)
        current = self._sidecar_meta(target, front, metadata.get("scope"), on_disk)
        entry_file = import_pair.entry_path(self.studio_root, target.uid)
        pair_agrees = (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers).encode("utf-8")
                       and entry_file.is_file()
                       and entry_file.read_bytes() == import_pair.render_entry(current, self.helpers).encode("utf-8"))
        row_agrees = pair_agrees and self._row_agrees(target.uid, entry_file)
        plain = self.walker._plain_sha256(source)
        accepted = target.receipt.accepted_plain_sha256(target.path) if target.receipt is not None else None
        declared = metadata.get("sha256")
        work.update(sidecar=sidecar, front=front, metadata=metadata, on_disk=on_disk, pair_agrees=pair_agrees,
                    row_agrees=row_agrees, plain=plain, accepted=accepted)
        if self.rebaseline:
            expected = target.new_expectation if target.new_expectation is not None else declared
            if plain != accepted:
                if declared is not None and expected != plain:
                    work["refusals"].append(Refusal(
                        target.label, "sha256", "rebaseline-expectation-stale",
                        f"the manifest entry declares the expected sha256 {declared} and the source's plain sha256 is "
                        f"now {plain}; a re-baseline that kept the old expectation would leave verify failing against "
                        "its own manifest, so the same command must reconcile it: pass --manifest with this entry's "
                        f"sha256 amended to {plain}; nothing was written"))
                    return work
                work["rebaseline_line"] = {"entry": target.label, "path": target.path, "uid": target.uid,
                                           "old_plain_sha256": accepted, "new_plain_sha256": plain,
                                           "executive": self.actor, "reason": self.reason}
            if target.new_expectation is not None and target.new_expectation != declared:
                work["amendment"] = {"kind": "file", "entry": target.label, "path": target.path, "uid": target.uid,
                                     "metadata": target.new_metadata,
                                     "metadata_digest": import_manifest.metadata_digest(target.new_metadata),
                                     "expected_sha256": target.new_expectation, "previous_expected_sha256": declared}
        work["needed"] = (not row_agrees or work["rebaseline_line"] is not None or work["amendment"] is not None)
        return work

    # -- doing it ------------------------------------------------------------- #

    def run(self) -> int:
        self._resolve_actor()
        refusals = executive_refusals(self.walker, self.actor)
        if self.rebaseline and not (self.reason or "").strip():
            refusals.append(Refusal("command", "--reason", "rebaseline-reason-required",
                                    "a re-baseline is a deliberate, reasoned act (AC7): pass --reason with why the "
                                    "source's new bytes are accepted; nothing was written"))
        if refusals:
            return self.refused(refusals)
        targets, refusals, skipped = self._targets()
        if refusals:
            return self.refused(refusals)
        works = [self._assess(target) for target in targets]
        refusals = [refusal for work in works for refusal in work["refusals"]]
        if refusals:
            return self.refused(refusals)
        if not any(work["needed"] for work in works):
            self.say("refresh: nothing to do: every pair, index row and receipt already agree; nothing was written, "
                     "no receipt line either")
            for work in works:
                self.say(f"  unchanged   file   {work['target'].path}  uid={work['target'].uid}")
            for entry in skipped:
                self.say(f"  skipped     folder {entry.rel}  (a folder record; refresh re-renders a source's pair)")
            return EXIT_OK
        lock = reconciler_lock(self.walker, self.studio_root)
        try:
            lock.__enter__()
        except SystemExit as held:
            return self.refused([Refusal("run", "lock", "lock-held",
                                         f"{held}; refresh waits for the other apply, refresh or reconciler and "
                                         "wrote nothing")])
        try:
            return self._refresh_locked()
        finally:
            lock.__exit__(None, None, None)

    def _refresh_locked(self) -> int:
        targets, refusals, skipped = self._targets()
        works = [self._assess(target) for target in targets]
        refusals += [refusal for work in works for refusal in work["refusals"]]
        if refusals or not works:
            return self.refused(refusals) if refusals else EXIT_OK
        receipt = works[0]["target"].receipt
        if receipt is None:
            return self._refresh_unheld(works[0])
        self.receipt_dir = receipt.directory
        self.attempt = receipt.next_attempt()
        started = _now_iso()
        done, stopped = [], None
        for position, work in enumerate(works):
            try:
                done.append(self._refresh_one(work))
            except (Exception, KeyboardInterrupt, SystemExit) as exc:  # noqa: BLE001 -- recorded, reported, exit 1
                stopped = (work, exc)
                done.append(self._refresh_outcome(work, "failed", _cause(exc)))
                done += [self._refresh_outcome(rest, "not-started") for rest in works[position + 1:]]
                break
        reconciled = [outcome["_amendment"] for outcome in done if outcome.get("_amendment")]
        if reconciled:
            append_line(self.receipt_dir / import_manifest.AMENDMENTS_NAME, {
                "attempt": self.attempt, "run": receipt.run, "executive": self.actor, "at": _now_iso(),
                "command": "refresh --rebaseline", "manifest_sha256": works[0]["target"].manifest_sha256,
                "entries": reconciled})
            self.changed = True
        if self.changed or stopped:
            append_line(self.receipt_dir / import_manifest.ATTEMPTS_NAME, {
                "attempt": self.attempt, "command": "refresh", "run": receipt.run, "executive": self.actor,
                "tool": TOOL_NAME, "tool_version": TOOL_VERSION, "started": started, "ended": _now_iso(),
                "rebaseline": self.rebaseline, "reason": self.reason,
                "manifest_sha256": works[0]["target"].manifest_sha256,
                "outcome": "failed" if stopped else "completed",
                "cause": None if stopped is None else f"{stopped[0]['target'].label}: {_cause(stopped[1])}",
                "entries": [{key: value for key, value in outcome.items() if not key.startswith("_")}
                            for outcome in done]})
        return self._refresh_summary(receipt, done, skipped, stopped)

    def _refresh_unheld(self, work) -> int:
        """Refresh a record no run holds: the pair, the index and the one journal row; no receipt (there is no run)."""
        target = work["target"]
        try:
            outcome = self._refresh_one(work)
        except (Exception, KeyboardInterrupt, SystemExit) as exc:  # noqa: BLE001 -- reported, exit 1
            self.say(f"refresh: record {target.uid} (held by no import run): failed at {target.path}: {_cause(exc)}; "
                     "no receipt is kept for a record no run holds")
            return EXIT_REFUSED
        self.say(f"refresh: record {target.uid} (held by no import run; its scope {target.scope!r} taken from its "
                 f"existing entry, else its index row), executive {self.actor}")
        self.say(f"  {outcome['outcome']:<11} file   {target.path}  uid={target.uid}")
        self.say("refresh: completed; no receipt is written for a record no run holds; the journal holds the row")
        return EXIT_OK

    def _refresh_one(self, work) -> dict:
        target = work["target"]
        wrote = False
        if not work["pair_agrees"]:
            meta = self._sidecar_meta(target, work["front"], work["metadata"].get("scope"),
                                      self._new_stamps(work["on_disk"]))
            self.write_pair_and_index(self.studio_root, work["sidecar"], target.uid,
                                      self._refresh, meta=meta, helpers=self.helpers)
            self.changed = wrote = True
        if not work["row_agrees"]:
            if not wrote:
                self.write_pair_and_index(self.studio_root, work["sidecar"], target.uid, self._refresh)
            parent = _text((work["front"].get("member_of") or [None])[0])
            if parent and parent != self.walker.TROPO_WORK_L0_UID and import_pair.rebuild_members(
                    self.studio_root, parent, self.walker._build_mirror_members_section(self.studio_root, parent),
                    modified=self.walker.now_date(), modified_by=self.actor, helpers=self.helpers):
                self.changed = True
                self._refresh(parent)
        if wrote:
            journal(self.walker, self.studio_root, self.walker.make_event(
                action=JOURNAL_REFRESH, target_uid=target.uid,
                after={"path": target.path, "source_hash": meta["source_hash"], "plain_sha256": work["plain"],
                       "from": "sidecar"},
                evidence=(f"{TOOL_NAME} refresh, run {target.run}"
                          + (f", attempt {self.attempt}" if self.attempt is not None else "") + f": {target.label}"),
                run_uid=target.run, executive=self.actor))
        if work["rebaseline_line"] is not None:
            append_line(self.receipt_dir / import_manifest.REBASELINES_NAME,
                        dict(work["rebaseline_line"], attempt=self.attempt, at=_now_iso()))
            self.changed = True
        if work["rebaseline_line"] is not None:
            outcome = "rebaselined"
        elif wrote:
            outcome = "refreshed"
        elif not work["row_agrees"]:
            outcome = "reindexed"
        else:
            outcome = "amended" if work["amendment"] else "unchanged"
        return dict(self._refresh_outcome(work, outcome), _amendment=work["amendment"])

    @staticmethod
    def _refresh_outcome(work, outcome: str, cause=None) -> dict:
        target = work["target"]
        result = {"entry": target.label, "kind": "file", "path": target.path, "uid": target.uid,
                  "outcome": outcome, "plain_sha256": work.get("plain"),
                  "drifted": work.get("accepted") is not None and work.get("plain") != work.get("accepted")}
        if cause is not None:
            result["cause"] = cause
        return result

    def _refresh_summary(self, receipt, done, skipped, stopped) -> int:
        self.say(f"refresh: run {receipt.run}, attempt {self.attempt}, executive {self.actor}"
                 + (", --rebaseline" if self.rebaseline else ""))
        for outcome in done:
            line = f"  {outcome['outcome']:<11} file   {outcome['path']}  uid={outcome['uid']}"
            if outcome["outcome"] == "failed":
                line += f": {outcome['cause']}"
            elif outcome["drifted"] and outcome["outcome"] != "rebaselined":
                line += ("  (its bytes are not the accepted plain sha256: verify reports it until "
                         "refresh --rebaseline --reason accepts them)")
            self.say(line)
        for entry in skipped:
            self.say(f"  skipped     folder {entry.rel}  (a folder record; refresh re-renders a source's pair)")
        tally = ", ".join(f"{name} {count}" for name, count in sorted(
            {outcome["outcome"]: sum(1 for o in done if o["outcome"] == outcome["outcome"]) for outcome in done}.items()))
        where = self.receipt_dir.relative_to(self.studio_root).as_posix()
        if stopped is not None:
            self.say(f"refresh: failed at {stopped[0]['target'].label}: {_cause(stopped[1])}; {tally}; the attempt is "
                     f"recorded in {where}/{import_manifest.ATTEMPTS_NAME}")
            return EXIT_REFUSED
        self.say(f"refresh: completed: {tally}; receipt {where}; baseline.json untouched")
        return EXIT_OK
