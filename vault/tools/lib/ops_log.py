"""ops_log.py — the studio-ops log as per-writer shards with a union reader.

THE INCIDENT THIS CLOSES
------------------------
`vault/studio-ops/log.jsonl` was a single append-only file that every machine
wrote to. On 2026-09-19 five `run_complete` lines were silently dropped from
`origin/main` by rebase tail-conflict resolution, and talos-t86's boot read the
studio four days stale (task `f015935d0982`, RCA in
`01-studio-inbox/ops-log-loses-lines-to-rebase-shard-it-like-the-event-system-2026-09-19.md`).

Nothing was corrupt and nothing warned. Two machines appending to one file's tail
produce a conflict whose "resolution" is a human or a tool picking one side, and
the other side's rows are simply gone.

The event system solved this class already: one stream shard per writer instance,
and readers take the union. This is that, for the ops log.

WHY THE SHARD IS NAMED BY THE EVENT SYSTEM'S OWN CLONE IDENTITY
---------------------------------------------------------------
`event_identity.load_or_create_clone_instance_uid` already establishes a
machine-local, never-committed clone nonce, and the event streams are named from
it. Inventing a second machine-id scheme here would give this Studio two answers
to "which machine am I?", which is the defect family that produced the incident
in the first place. One identity, two users.

WHAT THE UNION DELIBERATELY DOES NOT DO
---------------------------------------
It does not sort. `tropo-studio-status.last_event_per_runner` already resolves by
`(timestamp, event-priority)` and explicitly "never file order" — so ordering is
already decided, by a reader that thought about ties. A union that re-sorted would
be a SECOND ordering authority, and the two would drift the first time either
changed. Concatenate, dedupe exact duplicates, hand them over.

Exact-line dedupe matters because the migration leaves history readable from one
shard while any straggler copy of `log.jsonl` may still exist on another machine
until it fetches; a row present in both must count once.
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = [
    "LOGS_REL", "LEGACY_LOG_REL", "HISTORY_SHARD_NAME",
    "shard_path", "iter_shard_paths", "read_lines", "read_rows", "append_row",
]

#: The shard directory. One file per writer instance; a writer appends ONLY to its own.
LOGS_REL = Path("vault") / "studio-ops" / "logs"

#: The pre-shard single file. Retained as a reader source forever: a clone that has
#: not yet fetched the migration still has rows here, and dropping it would repeat
#: the very loss this module exists to stop.
LEGACY_LOG_REL = Path("vault") / "studio-ops" / "log.jsonl"

#: Where the pre-migration history lands. Read-only by convention: nothing appends
#: to it after the migration, so it can never conflict.
HISTORY_SHARD_NAME = "0000-history.jsonl"


def _clone_instance(vault_root: Path) -> str:
    """This machine's shard name, from the event system's own clone identity."""
    import sys
    tools = str(Path(vault_root) / "vault" / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from lib import event_identity
    return event_identity.load_or_create_clone_instance_uid(Path(vault_root))


def shard_path(vault_root: Path, instance: str | None = None) -> Path:
    """The shard THIS writer appends to. Never another writer's."""
    name = instance or _clone_instance(Path(vault_root))
    return Path(vault_root) / LOGS_REL / f"{name}.jsonl"


def iter_shard_paths(vault_root: Path):
    """Every readable source, oldest-convention first. Missing paths are not errors:
    a fresh clone has no shards, and that is a legitimate empty studio-ops history,
    not a failure to report."""
    root = Path(vault_root)
    legacy = root / LEGACY_LOG_REL
    if legacy.is_file():
        yield legacy
    logs = root / LOGS_REL
    if logs.is_dir():
        for path in sorted(logs.glob("*.jsonl")):
            yield path


def read_lines(vault_root: Path) -> list[str]:
    """Union of every source's raw lines. Dedupe is ACROSS sources, never within one.

    WHY THE SCOPE MATTERS, caught by argus-a189 reviewing this within the hour:
    an earlier version deduped globally on exact line content. Two genuinely
    DISTINCT attention rows written in the same second — same runner, same
    refusal, second-precision stamp — serialise to identical JSON, and a global
    dedupe silently counted them as one.

    That is this module's own failure mode: a reader that loses rows. Written
    into the fix for losing rows.

    The rule that is actually right: **within one file every line is its own
    event** (append-only, so a repeated line is a repeated event — and this
    matches `read_jsonl` exactly, which is what parity is measured against).
    **Across files an identical line is one physical row seen twice**, which is
    the only case dedupe was ever for: during migration a straggler `log.jsonl`
    on an unfetched clone holds rows the history shard also holds.
    """
    root = Path(vault_root)
    legacy_lines: set[str] = set()
    legacy = root / LEGACY_LOG_REL
    if legacy.is_file():
        try:
            legacy_lines = {
                ln.strip() for ln in
                legacy.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip()
            }
        except OSError:
            legacy_lines = set()

    out: list[str] = []
    for path in iter_shard_paths(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # The ONLY overlap is legacy <-> history: literally one file, moved. Every
        # other shard belongs to a different writer, so identical JSON in two of
        # them is two machines' events, not one row seen twice.
        drop_overlap = path.name == HISTORY_SHARD_NAME and legacy_lines
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if drop_overlap and line in legacy_lines:
                continue
            out.append(line)
    return out


def read_rows(vault_root: Path) -> tuple[list[dict], int]:
    """(rows, bad_line_count) — EXACTLY `tropo-studio-status.read_jsonl`'s contract.

    A malformed line is COUNTED, never raised: a reader that cannot say how much
    it could not read is the shape that let the original loss go unnoticed.

    NOTE THE DELIBERATE NON-IMPROVEMENT. A JSON line that parses to a non-dict
    (`null`, a bare number) is kept in `rows`, exactly as `read_jsonl` keeps it,
    even though that makes a downstream `.get()` raise and take the whole report
    to "FATAL: studio-ops report failed". Filtering it here would be more robust
    AND would silently change a pinned failure mode
    (`test_studio_status_identity_before_floor`) while a MIGRATION was the stated
    change. Migrations that smuggle behaviour changes are how migrations get
    blamed for unrelated breakage. The robustness improvement is worth making —
    separately, deliberately, with that test updated on purpose.
    """
    rows: list[dict] = []
    bad = 0
    for line in read_lines(vault_root):
        try:
            rows.append(json.loads(line))
        except ValueError:
            bad += 1
    return rows, bad


def append_row(vault_root: Path, row: dict, instance: str | None = None) -> Path:
    """Append one row to THIS writer's shard. Returns the shard written.

    No lock is taken: a writer owns its own shard, so there is no cross-writer
    contention to serialise — which is the entire point of sharding. Concurrent
    appends from one machine are handled by O_APPEND on a single line write.
    """
    path = shard_path(Path(vault_root), instance)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    return path
