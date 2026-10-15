"""Distributed Event Ledger identity + per-writer stream primitives.

Legacy numeric events remain immutable epoch-1 input.  New events (when the
cutover feature flag is enabled) use globally unique writer-instance identity,
writer-local sequence, and one canonical JSONL stream per writer.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator


LEGACY_EVENTS_REL = Path("vault") / "events" / "00-events.jsonl"
STREAMS_REL = Path("vault") / "events" / "streams"
SQLITE_PROJECTION_REL = Path("vault") / "events" / "00-events-index.sqlite"
AUTOHEAL_COOLDOWN_REL = Path("vault") / "events" / ".sqlite-autorebuild-cooldown.json"
AUTOHEAL_LOCK_REL = Path("vault") / "events" / ".sqlite-autorebuild-lock"
REBUILD_SCRIPT_REL = Path("vault") / "tools" / "tropo-rebuild-events-sqlite.py"
AUTOHEAL_COOLDOWN_SECONDS = 300
AUTOHEAL_TIMEOUT_SECONDS = 120
# A rebuild lock older than this is stale (the subprocess itself times out at
# AUTOHEAL_TIMEOUT_SECONDS) and may be broken by the next caller.
AUTOHEAL_LOCK_TTL_SECONDS = AUTOHEAL_TIMEOUT_SECONDS + 60
# Set in the rebuild subprocess's environment so a nested import can never
# re-enter the heal and fork a rebuild storm.
AUTOHEAL_ACTIVE_ENV = "TROPO_SQLITE_AUTOHEAL_ACTIVE"
# Operator escape hatch for a read with provably zero side effects.
AUTOHEAL_DISABLE_ENV = "TROPO_NO_SQLITE_AUTOHEAL"
# WRITER_INSTANCE_REL and load_or_create_clone_instance_uid live in
# lib/clone_instance.py (dev-spec f0159d2e3913) and are re-exported below by
# __getattr__, loaded by file for the same reason as _governed_path.
CUTOVER_MARKER_REL = Path(".tropo") / "event-streams-v2.enabled"
CUTOVER_SCHEMA_ID = "tropo.event-streams-v2-cutover/v1"
CUTOVER_MAIN_REFS = (
    "refs/remotes/origin/main",
    "refs/heads/main",
)
# HEX8_RE (^[0-9a-f]{8}$) stood here with no caller; removed 2026-09-05
# (argus-a171, S5 f0152efa4cd6 AC5). Shape checks route through lib/governed_path.
LOCAL_INSTANCE_RE = re.compile(r"^[0-9a-f]{16}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
PLAIN_STUDIO_BASELINE = "0" * 40
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

CUTOVER_MARKER_KEYS = frozenset(
    {
        "schema_id",
        "enabled",
        "enabled_at",
        "enabled_by",
        "dev_spec_uid",
        "dev_spec_sha256",
        "test_spec_uid",
        "test_spec_sha256",
        "audit_uid",
        "audit_sha256",
        "legacy_epoch_path",
        "legacy_epoch_sha256",
        "legacy_physical_rows",
        "legacy_unique_events",
        "baseline_main_commit",
    }
)
CUTOVER_EVIDENCE_FIELDS = (
    ("dev_spec_uid", "dev_spec_sha256"),
    ("test_spec_uid", "test_spec_sha256"),
    ("audit_uid", "audit_sha256"),
)
CUTOVER_EVIDENCE_HOME = "vault/files"

class PinnedEvidenceDrift(RuntimeError):
    """The pinned cutover evidence no longer matches the marker.

    A SEPARATE TYPE from every other failure in this module, and that is the
    whole point of it (task f015007cf0c6 item 2). Until this existed, "the
    marker is malformed" and "a pinned record's bytes changed" were both a bare
    RuntimeError, so no caller could treat them differently and every caller
    had to treat both as fatal. The bus went down Studio-wide twice on the
    second kind — July, and 2026-09-19 20:58-21:12Z — for fourteen minutes the
    second time, because one governed record was edited.

    The two are not the same thing. A malformed marker is structurally
    impossible to proceed from: nothing can be verified against it. Evidence
    drift is a DETECTION signal — the pinned bytes changed, which is worth
    shouting about, but emitting a new event does not make it worse and
    refusing to emit does not make it better. Under the Studio's warn-safe
    default (deb77758) and Mike's ruling that a machine refuses only the
    structurally impossible (f015cb737702), drift earns a loud warning and not
    a denial.
    """


#: Where drift is RECORDED, as opposed to merely printed. See _report_drift.
STUDIO_OPS_LOG_REL = Path("vault") / "studio-ops" / "log.jsonl"


def _report_drift(error: BaseException | None, vault_root: Path | None = None) -> None:
    """Shout on stderr AND record it durably. Both, because stderr is thrown away.

    THE STDERR HALF IS NOT ENOUGH, and this was measured rather than argued
    (metis-g141 as non-author, 2026-09-19). Real callers run the emitter with
    `capture_output=True` and print stderr ONLY when the return code is
    nonzero — `tropo-close-dev.py:289` and `tropo-archive.py:159` both do. This
    change makes the return code ZERO, so for those callers the banner below
    goes precisely nowhere: a close or an archive during drift would be
    completely silent.

    That is this Studio's own crew pin `f015a7546c60` landing inside the cure
    for it — one reader that cannot tell two states apart, where the two states
    are "clean emit" and "emit over drifted evidence". And it matters most
    here, because what actually caught the drift within fourteen minutes
    tonight WAS the refusal: nobody was watching for it, and the bus stopping
    is what made it undeniable. Replacing a refusal with a signal is only safe
    if the signal lands somewhere a human will pass.

    So drift also writes to the studio-ops log, which `tropo-studio-status.py`
    reads and every agent reads at boot. Warn-safe AND unmissable — a smoke
    alarm nobody can hear is not one (`f015eb797361`).

    Never raises. Recording a problem may not become a second problem.
    """
    try:
        print(
            "\n" + "!" * 72
            + f"\nPINNED EVIDENCE DRIFT — the event is still being written.\n{error}\n"
            + "!" * 72 + "\n",
            file=sys.stderr,
        )
    except Exception:  # noqa: BLE001 — reporting must never break an emit
        pass
    record_ops_attention(vault_root, runner="pinned-evidence", event="drift_detected",
                         result=str(error), tool="tropo-emit-event.py")


def record_ops_attention(vault_root: Path | None, *, runner: str, event: str,
                         result: str, tool: str) -> bool:
    """Append one attention row to the studio-ops log. THE ONE WRITER of that shape.

    Pinned-evidence drift and `auto_emit`'s refusals (f0152aba5a10 AC2) are the
    same problem — a non-blocking path whose stderr real callers throw away —
    so they share one recorder instead of each keeping a copy of the row shape.
    `tropo-studio-status.py` reads these rows at every boot.

    Returns whether a row was written, so a caller can say "and it was NOT
    recorded" instead of implying it was. Never raises: recording a problem
    may not become a second problem.
    """
    try:
        if vault_root is None:
            return False
        # f015935d0982: this writer appends to THIS CLONE'S shard, never the
        # shared file. Two machines appending to one tail is what silently lost
        # five run_complete rows to a rebase on 2026-09-19.
        if not (Path(vault_root) / STUDIO_OPS_LOG_REL).parent.is_dir():
            return False
        row = {
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "precision": "datetime",
            "runner": runner,
            "event": event,
            "result": str(result)[:400],
            "by": {"actor": "tool", "id": tool},
        }
        from lib import ops_log as _ops_log
        _ops_log.append_row(Path(vault_root), row)
        return True
    except Exception:  # noqa: BLE001 — see docstring
        return False


#: Appended to every evidence-drift message, so it says what happened and the cure,
#: not only where. The bus went down twice on one of these records (July, and
#: 2026-09-19 20:58-21:12Z) and both times the agent who hit it had to reconstruct why.
#: Task f015007cf0c6 (argus-a187) moves the wall to the edit; this is the cheap half.
PINNED_EVIDENCE_GUIDANCE = (
    " — this record's bytes are pinned by the event cutover marker "
    "(.tropo/event-streams-v2.enabled) and every emit verifies them. RESTORE THEM: "
    "`git log --format='%h %s' -- <path>`, then `git checkout <the commit before the "
    "edit> -- <path>` and commit it. Never edit a record the marker names; record facts "
    "about it somewhere else (task f015007cf0c6). The emit WARNS and keeps writing; the "
    "validator ERRORS, so this will fail your next validate run until it is restored."
)


def terminal_reply_has_renderable_content(
    vault_root: Path,
    data: object,
) -> bool:
    """Return whether a terminal reply has renderable inline or companion content."""
    payload = data if isinstance(data, dict) else {}
    body = payload.get("body")
    if isinstance(body, str) and bool(body.strip()):
        return True

    body_file = payload.get("body_file")
    if not isinstance(body_file, str) or not body_file.strip():
        return False

    companion_root = (vault_root / "vault" / "events" / "files").resolve()
    try:
        candidate = (vault_root / body_file).resolve(strict=True)
        candidate.relative_to(companion_root)
        return candidate.is_file() and candidate.stat().st_size > 0
    except (OSError, ValueError):
        return False


def _json_no_duplicates(raw: str, *, source: str) -> dict:
    def no_duplicates(pairs):
        value = {}
        for key, child in pairs:
            if key in value:
                raise RuntimeError(f"duplicate marker key {key!r} ({source})")
            value[key] = child
        return value

    try:
        value = json.loads(raw, object_pairs_hook=no_duplicates)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"invalid cutover marker JSON ({source}): {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"cutover marker root must be an object ({source})")
    return value


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_env() -> dict:
    git_env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    git_env["GIT_OPTIONAL_LOCKS"] = "0"
    return git_env


def studio_is_git_work_tree(vault_root: Path) -> bool:
    """Whether this Studio is a Git checkout, for cutover hashing and baseline.

    A plain-files Studio is a real shipped shape (tropo-smoke tells an operator
    to `git init` OR run inside the repo), and so is a machine with no Git
    executable at all: both are plain, and hash ordinary file bytes. A Studio
    that carries `.git` while the executable is missing or its metadata cannot
    be read cannot have its Git binding verified; that is named as unavailable,
    never guessed plain.
    """
    try:
        probe = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=vault_root,
            capture_output=True,
            text=True,
            env=_git_env(),
            timeout=10,
        )
    except (FileNotFoundError, PermissionError) as exc:
        if os.path.lexists(vault_root / ".git"):
            raise RuntimeError(
                "cutover Git verification unavailable: this Studio carries .git "
                f"but the git executable cannot run ({exc})"
            ) from exc
        return False
    verified = probe.returncode == 0 and probe.stdout.strip() == "true"
    if not verified and os.path.lexists(vault_root / ".git"):
        raise RuntimeError(
            "cutover Git verification unavailable: this Studio carries .git "
            "but Git could not verify a work tree "
            f"(exit {probe.returncode}); repair its Git metadata before cutover"
        )
    return verified


def _parse_cat_file_batch(payload: bytes, count: int) -> list[tuple[str, bytes] | None]:
    """Split ``git cat-file --batch`` output into (oid, contents) per request.

    Format per record: ``<oid> SP <type> SP <size> LF <contents> LF``; a request
    git cannot resolve answers ``<request> SP missing LF`` and is returned as
    None so the caller raises the same not-committed-at-HEAD error it always
    did. Parsed by declared size, never by scanning for newlines -- governed
    Markdown contains plenty of those.
    """
    out: list[tuple[str, bytes] | None] = []
    pos = 0
    for _ in range(count):
        nl = payload.find(b"\n", pos)
        if nl == -1:
            out.append(None)
            continue
        header = payload[pos:nl].decode("utf-8", "replace").split()
        if len(header) >= 2 and header[-1] == "missing":
            out.append(None)
            pos = nl + 1
            continue
        if len(header) != 3:
            out.append(None)
            pos = nl + 1
            continue
        oid, _type, size_s = header
        try:
            size = int(size_s)
        except ValueError:
            out.append(None)
            pos = nl + 1
            continue
        body = payload[nl + 1: nl + 1 + size]
        out.append((oid, body))
        pos = nl + 1 + size + 1  # trailing LF after contents
    return out


def git_bound_file_sha256_many(vault_root: Path, paths: list[Path]) -> dict[Path, str]:
    """Hash canonical committed bytes for several files in THREE git forks.

    Same proof as the per-file version it replaces, fewer processes
    (f01537039742 Amendment 1, Argus A184 ruling 2026-09-18). Was 4 forks per
    file -- ``rev-parse HEAD:<p>``, ``hash-object --path``, ``show HEAD:<p>``,
    plus ``studio_is_git_work_tree`` re-asked every time -- so the three cutover
    evidence records cost 12. Now:

      1. ``studio_is_git_work_tree`` once, hoisted out of the per-record loop
         (its answer cannot differ between records inside one call).
      2. ``git cat-file --batch`` once: returns the committed blob's OID *and*
         its bytes for every record, which is why ``rev-parse`` disappears --
         not because it was proven redundant with ``show``, but because
         ``cat-file`` supplies what both produced. Argus's item 3 is moot
         rather than answered; the redundancy question is not proven here.
      3. ``git hash-object --stdin-paths`` once: hashes every working file,
         applying each path's own clean filter exactly as ``--path=`` did.

    **Nothing verified is verified less.** Same two blob ids compared per
    record, same drift error, same not-committed error, same sha256 over the
    same committed bytes. A corrupt marker still blocks emission.
    """
    if not paths:
        return {}

    relatives: list[str] = []
    for path in paths:
        try:
            relatives.append(path.resolve().relative_to(vault_root.resolve()).as_posix())
        except ValueError as exc:
            raise RuntimeError(f"cutover evidence escapes the Studio root: {path}") from exc

    # Fork 1 of 3 -- hoisted, once for every record rather than once per record.
    if not studio_is_git_work_tree(vault_root):
        return {path: file_sha256(path) for path in paths}

    git_env = _git_env()

    # Fork 2 of 3 -- committed OID + committed bytes for every record at once.
    batch = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=vault_root,
        input="\n".join(f"HEAD:{rel}" for rel in relatives).encode("utf-8") + b"\n",
        capture_output=True,
        env=git_env,
        timeout=10,
    )
    if batch.returncode != 0:
        raise RuntimeError(
            "cutover evidence cannot be read from HEAD: "
            f"{batch.stderr.decode('utf-8', 'replace').strip()}"
        )
    committed = _parse_cat_file_batch(batch.stdout, len(relatives))

    # Fork 3 of 3 -- working-tree blob id for every record at once. --stdin-paths
    # selects each file's own gitattributes, so the clean filter still runs.
    working = subprocess.run(
        ["git", "hash-object", "--stdin-paths"],
        cwd=vault_root,
        input="\n".join(relatives).encode("utf-8") + b"\n",
        capture_output=True,
        text=False,
        env=git_env,
        timeout=10,
    )
    working_ids = working.stdout.decode("utf-8", "replace").split()

    # Batching pairs by POSITION, so a short or skipped result would silently
    # compare record N's committed blob against record M's working blob -- a
    # gate that still refuses, but for the wrong reason, and could equally pass
    # the wrong thing. Refuse an answer that is not one id per requested path
    # rather than trusting the ordering. (Proven by the alignment control:
    # corrupt each evidence hash in turn, the error must name THAT file.)
    if working.returncode != 0 or len(working_ids) != len(relatives):
        # A TRANSIENT "GIT ANSWERED NOTHING" IS NOT "THE EVIDENCE DOES NOT
        # MATCH", and saying so is f0155913b62c defect 3. argus-a189's
        # retirement broadcast was refused here with the bare count, and the
        # SAME EMIT SUCCEEDED BY HAND TWO MINUTES LATER: four agents were
        # committing into one shared tree and git returned a short answer. The
        # message read like an integrity failure, so it sent him looking at the
        # evidence — which was fine — instead of at contention.
        #
        # The integrity failure is the NEXT check (head_oid != working_ids[i]),
        # and it names the file. This one has not compared anything yet.
        stderr = working.stderr.decode("utf-8", "replace").strip() if working.stderr else ""
        detail = stderr.splitlines()[-1][:200] if stderr else ""
        transient = working.returncode != 0
        raise RuntimeError(
            "cutover evidence working-tree hashing returned "
            f"{len(working_ids)} id(s) for {len(relatives)} path(s); refusing to "
            "pair by position on an incomplete answer. "
            + (f"GIT ITSELF FAILED (exit {working.returncode}"
               + (f": {detail}" if detail else "")
               + "), so this is an operational answer, NOT an evidence mismatch "
                 "— nothing has been compared yet. In a shared checkout this is "
                 "usually contention; retry before investigating the evidence."
               if transient else
               "git exited 0 but returned the wrong NUMBER of ids, which is not "
               "contention and not an evidence mismatch either — the pairing "
               "input and output disagree, and that is worth investigating.")
        )

    results: dict[Path, str] = {}
    for index, (path, relative) in enumerate(zip(paths, relatives)):
        record = committed[index] if index < len(committed) else None
        if record is None:
            raise RuntimeError(f"cutover evidence is not committed at HEAD: {relative}")
        head_oid, blob = record
        if head_oid != working_ids[index]:
            raise PinnedEvidenceDrift(
                f"cutover evidence has canonical working-tree drift: {relative}"
                + PINNED_EVIDENCE_GUIDANCE
            )
        results[path] = hashlib.sha256(blob).hexdigest()
    return results


def git_bound_file_sha256(vault_root: Path, path: Path) -> str:
    """Hash canonical committed bytes when the Studio is a Git checkout.

    Governed Markdown can be hydrated in the working tree by a clean/smudge
    filter while the cutover marker intentionally binds the stripped Git blob.
    Comparing raw working bytes therefore produces a false mismatch.  Git's
    ``hash-object`` applies the configured clean filter; matching that blob to
    ``HEAD:<path>`` proves the working source is canonically unchanged.
    Plain-files Studios (no work tree, or no Git executable) keep the strict
    raw-file behavior.

    Delegates to the batched implementation so there is ONE implementation of
    this proof rather than two that can drift apart -- the defect family this
    whole task keeps running into.
    """
    return git_bound_file_sha256_many(vault_root, [path])[path]


def _main_ref_contains_cutover_marker(vault_root: Path) -> bool:
    """Detect a cutover that this stale worktree has not merged yet.

    Legacy mode remains valid for standalone/pre-cutover Studios. In a Git
    checkout, however, a marker on local or fetched main means the shared
    repository has already cut over. A stale branch must merge that marker
    before emitting; otherwise its valid local legacy append can later corrupt
    the hash-frozen epoch when merged into main.
    """

    marker_path = CUTOVER_MARKER_REL.as_posix()
    for ref in CUTOVER_MAIN_REFS:
        try:
            result = subprocess.run(
                ["git", "-C", str(vault_root), "cat-file", "-e", f"{ref}:{marker_path}"],
                check=False,
                capture_output=True,
                timeout=2,
            )
        except (FileNotFoundError, OSError, subprocess.SubprocessError):
            return False
        if result.returncode == 0:
            return True
    return False


def load_cutover_marker(vault_root: Path, *, on_drift: str = "raise") -> dict | None:
    """Load and verify the production cutover marker.

    Absence means legacy mode. Presence is an authenticated local contract:
    malformed, stale, or symlinked markers raise and therefore block emission
    instead of falling back to the legacy writer.

    `on_drift` governs ONLY `PinnedEvidenceDrift` — a pinned record's bytes
    having changed — and nothing else in this function:

      "raise" (default)  drift is fatal, as it has always been. Every existing
                         caller keeps its current behaviour by not passing the
                         argument, which is why this is a keyword with a
                         default rather than a change of contract.
      "warn"             drift is reported through `drift_reporter` and the
                         marker is returned, so the caller proceeds.

    THE DEFAULT IS DELIBERATELY STILL "raise" (task f015007cf0c6 item 2). The
    validator WANTS drift to be fatal — that is its job, and it is the surface
    where a fourteen-minute outage becomes a one-line finding instead. Only the
    emit path opts into warning, because taking the whole Studio's bus down is
    not a proportionate response to a detection signal (deb77758; Mike's
    ruling f015cb737702 that a machine refuses only the structurally
    impossible).

    A consequence worth naming rather than discovering: the validator and the
    emit are no longer the same gate. They were, verbatim, and two comments in
    tropo-validate.py said so. Those are corrected in the same change — a fact
    with two readers where only one was updated is the defect family this
    Studio pays for most.
    """

    path = vault_root / CUTOVER_MARKER_REL
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        streams_dir = vault_root / STREAMS_REL
        if streams_dir.exists():
            if streams_dir.is_symlink() or not streams_dir.is_dir():
                raise RuntimeError(
                    "stream history path exists but is not a regular directory; "
                    "legacy fallback is forbidden"
                )
            for stream in streams_dir.glob("*.jsonl"):
                if stream.is_symlink() or not stream.is_file():
                    raise RuntimeError(
                        f"stream history contains a nonregular entry: {stream}"
                    )
                if stream.read_bytes().strip():
                    raise RuntimeError(
                        "stream history exists but the cutover marker is absent; "
                        "cutover is forward-only and legacy fallback is forbidden"
                    )
        if _main_ref_contains_cutover_marker(vault_root):
            raise RuntimeError(
                "cutover marker exists on main but is absent from this worktree; "
                "merge current main before emitting; legacy fallback is forbidden"
            )
        return None
    if not stat.S_ISREG(mode) or stat.S_ISLNK(mode):
        raise RuntimeError(f"cutover marker must be a regular non-symlink file: {path}")

    marker = _json_no_duplicates(path.read_text(encoding="utf-8"), source=str(path))
    keys = frozenset(marker)
    if keys != CUTOVER_MARKER_KEYS:
        raise RuntimeError(
            "cutover marker keys mismatch: "
            f"missing={sorted(CUTOVER_MARKER_KEYS - keys)} "
            f"unknown={sorted(keys - CUTOVER_MARKER_KEYS)}"
        )
    if marker["schema_id"] != CUTOVER_SCHEMA_ID or marker["enabled"] is not True:
        raise RuntimeError("cutover marker schema/enabled fields are invalid")
    if not isinstance(marker["enabled_by"], str) or not marker["enabled_by"].strip():
        raise RuntimeError("cutover marker enabled_by must be non-empty")
    if not ISO_UTC_RE.fullmatch(str(marker["enabled_at"])):
        raise RuntimeError("cutover marker enabled_at must be UTC second precision")
    baseline = str(marker["baseline_main_commit"])
    if not COMMIT_RE.fullmatch(baseline):
        raise RuntimeError("cutover marker baseline_main_commit must be 40-hex")
    # A plain-files Studio has no commit to name, so it records forty zeros.
    # A Git Studio always has one; zeros there would unbind the marker from
    # the history it was minted against (f0150510495f step 2).
    if baseline == PLAIN_STUDIO_BASELINE and studio_is_git_work_tree(vault_root):
        raise RuntimeError(
            "cutover marker baseline_main_commit is all-zero but this Studio is a "
            "Git work tree; a Git Studio requires an actual commit baseline"
        )

    # The evidence is whatever THIS Studio's marker names (f0150510495f step 1),
    # no longer three Argo literals; each must still resolve to one regular
    # governed record in vault/files and hash to the pinned value.
    # Resolve every evidence record first, then hash them in ONE batched call
    # (f01537039742 Amendment 1). Shape validation stays per record and stays
    # ahead of any git work, so a malformed marker still raises before we fork.
    evidence_paths: list[tuple[Path, str]] = []
    for uid_key, hash_key in CUTOVER_EVIDENCE_FIELDS:
        uid = marker[uid_key]
        expected_hash = str(marker[hash_key])
        if not isinstance(uid, str) or not SHA256_RE.fullmatch(expected_hash):
            raise RuntimeError(f"cutover marker {uid_key}/{hash_key} is invalid")
        evidence_paths.append(
            (resolve_cutover_evidence(vault_root, uid, uid_key=uid_key), expected_hash)
        )

    # Both drift checks live inside this one guard: the working-tree-vs-HEAD
    # comparison raises from inside git_bound_file_sha256_many, and the
    # HEAD-vs-marker comparison raises from the loop below. Under on_drift
    # "warn" the marker is still returned and the caller proceeds; under the
    # default it is fatal exactly as before. Only PinnedEvidenceDrift is
    # caught — a malformed marker, a missing legacy epoch or an unverifiable
    # Git binding all still raise straight through, because none of those can
    # be proceeded from.
    try:
        actual = git_bound_file_sha256_many(vault_root, [p for p, _ in evidence_paths])
        for evidence_path, expected_hash in evidence_paths:
            if actual[evidence_path] != expected_hash:
                raise PinnedEvidenceDrift(f"cutover evidence hash mismatch: {evidence_path}"
                                          + PINNED_EVIDENCE_GUIDANCE)
    except PinnedEvidenceDrift:
        if on_drift != "warn":
            raise
        _report_drift(sys.exc_info()[1], vault_root)

    if marker["legacy_epoch_path"] != LEGACY_EVENTS_REL.as_posix():
        raise RuntimeError("cutover marker legacy_epoch_path is invalid")
    legacy_path = vault_root / LEGACY_EVENTS_REL
    expected_legacy_hash = str(marker["legacy_epoch_sha256"])
    if not SHA256_RE.fullmatch(expected_legacy_hash):
        raise RuntimeError("cutover marker legacy_epoch_sha256 is invalid")
    if not legacy_path.is_file() or legacy_path.is_symlink():
        raise RuntimeError(f"legacy epoch is missing/nonregular: {legacy_path}")
    if file_sha256(legacy_path) != expected_legacy_hash:
        raise RuntimeError("legacy epoch hash no longer matches the cutover marker")
    physical_rows = len(legacy_path.read_text(encoding="utf-8").splitlines())
    if (
        isinstance(marker["legacy_physical_rows"], bool)
        or not isinstance(marker["legacy_physical_rows"], int)
        or marker["legacy_physical_rows"] != physical_rows
    ):
        raise RuntimeError("legacy physical row count no longer matches the cutover marker")
    # Zero is a real epoch: a Studio cut over at genesis has no legacy events,
    # and inventing one to satisfy a positive-count guard would be fiction.
    if (
        isinstance(marker["legacy_unique_events"], bool)
        or not isinstance(marker["legacy_unique_events"], int)
        or marker["legacy_unique_events"] < 0
        or marker["legacy_unique_events"] > marker["legacy_physical_rows"]
    ):
        raise RuntimeError("cutover marker legacy_unique_events is invalid")
    return marker


def streams_enabled(vault_root: Path, *, on_drift: str = "raise") -> bool:
    """Whether v2 streams are on. `on_drift` passes straight through.

    The default stays "raise" so every existing caller is untouched; the emit
    path is the one that opts into "warn" (task f015007cf0c6 item 2).
    """
    return load_cutover_marker(vault_root, on_drift=on_drift) is not None


def _write_json_exclusive(path: Path, data: dict) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, separators=(",", ":"))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


_GOVERNED_PATH = None


def _governed_path():
    """The sibling shape/path authority, loaded by file.

    Loaded by path rather than `from lib import ...` because this module is
    itself exec-loaded by tests and scripts with differing sys.path, and the
    authority it consults must be the one shipped beside it.
    """
    global _GOVERNED_PATH
    if _GOVERNED_PATH is None:
        import importlib.util

        path = Path(__file__).resolve().parent / "governed_path.py"
        spec = importlib.util.spec_from_file_location(
            "tropo_event_identity_governed_path", path
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _GOVERNED_PATH = module
    return _GOVERNED_PATH


def resolve_cutover_evidence(vault_root: Path, uid: object, *, uid_key: str = "evidence") -> Path:
    """Resolve one named cutover evidence record to its regular governed file.

    Canonical UID/path handling: legacy 8-hex or composite 12-hex, bare
    `<uid>.md` or readable `<slug>-<uid>.md`, frontmatter-confirmed, contained
    in this Studio's own vault/files and unambiguous. Any candidate name that
    is a symlink refuses, even one pointing at a real record inside the home:
    the marker binds a file, not a pointer to one.
    """
    gp = _governed_path()
    if not isinstance(uid, str) or not gp.is_governed_uid_shape(uid):
        raise RuntimeError(f"cutover marker {uid_key} is invalid: {uid!r}")
    home = vault_root / CUTOVER_EVIDENCE_HOME
    for candidate in [home / f"{uid}.md", *home.glob(f"*-{uid}.md")]:
        if candidate.is_symlink():
            raise RuntimeError(f"cutover evidence is missing/nonregular: {candidate}")
    try:
        path = gp.resolve_governed_path(uid, vault_root, home=CUTOVER_EVIDENCE_HOME)
    except (gp.AmbiguousGovernedPath, gp.UnsafeGovernedPath) as exc:
        raise RuntimeError(f"cutover evidence cannot be resolved: {exc}") from exc
    if path is None or not stat.S_ISREG(path.lstat().st_mode):
        raise RuntimeError(
            f"cutover evidence is missing/nonregular: {home / (uid + '.md')} "
            f"(no regular record in {CUTOVER_EVIDENCE_HOME} declares uid {uid})"
        )
    return path


def _legacy_epoch_facts(raw: bytes) -> tuple[str, int, int]:
    """(sha256, physical rows, unique events) exactly as the loader counts them.

    Physical rows are the loader's ``splitlines`` count, so a blank-only log
    has rows and zero events. Unique events use the union loader's own parsing
    and identity dedup, so a malformed or conflicting epoch refuses here too.
    """
    text = raw.decode("utf-8")
    unique = len(_dedupe_event_lines(_legacy_raw_lines(text)))
    return hashlib.sha256(raw).hexdigest(), len(text.splitlines()), unique


def _studio_baseline_commit(vault_root: Path) -> str:
    if not studio_is_git_work_tree(vault_root):
        return PLAIN_STUDIO_BASELINE
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD^{commit}"],
        cwd=vault_root,
        capture_output=True,
        text=True,
        env=_git_env(),
        timeout=10,
    )
    commit = head.stdout.strip()
    if head.returncode != 0 or not COMMIT_RE.fullmatch(commit):
        raise RuntimeError(
            "this Studio is a Git work tree with no commit to bind; a Git Studio "
            "requires an actual commit baseline (the all-zero baseline is for "
            "plain-files Studios only). Commit the evidence, then cut over."
        )
    return commit


def mint_cutover_marker(
    vault_root: Path,
    *,
    evidence_uids,
    enabled_by: str,
) -> dict:
    """One-time, customer-owned v2 cutover from this Studio's own evidence.

    Task f0150510495f / dev-spec f0153aece0df. Validates the inputs and the
    named evidence first, then — holding the legacy log's own append flock, the
    lock every legacy emitter takes — freezes the epoch's actual bytes and
    counts and creates the marker exclusively. A marker that already exists is
    refused and left unchanged; racing mints cannot overwrite one another. The
    marker is re-verified through load_cutover_marker before the lock is
    released; a mint that would leave an immediately invalid marker removes the
    file it just created and refuses. This is not a cross-store transaction:
    evidence that changes after release is caught by every later load.
    """
    uids = list(evidence_uids) if not isinstance(evidence_uids, str) else [evidence_uids]
    if len(uids) != len(CUTOVER_EVIDENCE_FIELDS):
        raise ValueError(
            "cutover needs exactly three evidence records (dev-spec, test-spec, audit); "
            f"got {len(uids)}"
        )
    gp = _governed_path()
    for uid in uids:
        if not isinstance(uid, str) or not gp.is_governed_uid_shape(uid):
            raise ValueError(f"cutover evidence uid is not a governed UID: {uid!r}")
    if len(set(uids)) != len(uids):
        raise ValueError("cutover evidence records must be three distinct UIDs")
    if not isinstance(enabled_by, str) or not enabled_by.strip():
        raise ValueError("cutover enabled_by must be non-empty")

    marker_path = vault_root / CUTOVER_MARKER_REL
    if os.path.lexists(marker_path):
        raise RuntimeError(
            f"cutover marker already exists at {CUTOVER_MARKER_REL.as_posix()}; "
            "cutover is one-time and the existing marker is unchanged"
        )
    # Absent marker: the forward-only and stale-branch refusals still apply.
    load_cutover_marker(vault_root)

    baseline = _studio_baseline_commit(vault_root)
    evidence = {}
    for (uid_key, hash_key), uid in zip(CUTOVER_EVIDENCE_FIELDS, uids):
        path = resolve_cutover_evidence(vault_root, uid, uid_key=uid_key)
        evidence[uid_key] = uid
        evidence[hash_key] = git_bound_file_sha256(vault_root, path)

    legacy_path = vault_root / LEGACY_EVENTS_REL
    if os.path.lexists(legacy_path) and not stat.S_ISREG(legacy_path.lstat().st_mode):
        raise RuntimeError(f"legacy epoch is missing/nonregular: {legacy_path}")
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    # O_CREAT here creates only the genuine empty log, and only after every
    # input above validated; O_NOFOLLOW refuses a symlink swapped in since.
    fd = os.open(legacy_path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "rb+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            frozen = handle.read()
            epoch_sha, physical_rows, unique_events = _legacy_epoch_facts(frozen)
            marker = {
                "schema_id": CUTOVER_SCHEMA_ID,
                "enabled": True,
                "enabled_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "enabled_by": enabled_by.strip(),
                **evidence,
                "legacy_epoch_path": LEGACY_EVENTS_REL.as_posix(),
                "legacy_epoch_sha256": epoch_sha,
                "legacy_physical_rows": physical_rows,
                "legacy_unique_events": unique_events,
                "baseline_main_commit": baseline,
            }
            if frozenset(marker) != CUTOVER_MARKER_KEYS:
                raise RuntimeError("internal: minted marker keys drifted from CUTOVER_MARKER_KEYS")
            if not _write_json_exclusive(marker_path, marker):
                raise RuntimeError(
                    f"cutover marker already exists at {CUTOVER_MARKER_REL.as_posix()}; "
                    "another mint won the race and its marker is unchanged"
                )
            try:
                if file_sha256(legacy_path) != epoch_sha:
                    raise RuntimeError(
                        "legacy epoch changed during cutover (a writer bypassed the "
                        "append lock); refusing an unstable epoch"
                    )
                verified = load_cutover_marker(vault_root)
                if verified != marker:
                    raise RuntimeError("minted cutover marker did not read back identically")
            except Exception:
                marker_path.unlink()
                raise
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return marker


_CLONE_INSTANCE = None
_CLONE_INSTANCE_NAMES = ("WRITER_INSTANCE_REL", "load_or_create_clone_instance_uid")


def _clone_instance():
    """lib/clone_instance.py, the machine id's only home, loaded by file."""
    global _CLONE_INSTANCE
    if _CLONE_INSTANCE is None:
        import importlib.util

        path = Path(__file__).resolve().parent / "clone_instance.py"
        spec = importlib.util.spec_from_file_location(
            "tropo_event_identity_clone_instance", path
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _CLONE_INSTANCE = module
    return _CLONE_INSTANCE


def __getattr__(name: str):
    """Re-export WRITER_INSTANCE_REL and load_or_create_clone_instance_uid unchanged."""
    if name in _CLONE_INSTANCE_NAMES:
        return getattr(_clone_instance(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def current_activation_for_source(vault_root: Path, source_uid: str) -> str:
    """Resolve party UID to current activation; tools/runs may return empty."""
    agents_dir = vault_root / "vault" / "agents"
    if not agents_dir.is_dir():
        return ""
    for path in agents_dir.glob("*.md"):
        text = path.read_text(encoding="utf-8", errors="replace")
        party = re.search(r"^party_uid:\s*([0-9a-f]{8}(?:[0-9a-f]{4})?)", text, re.MULTILINE)  # accepts-both (3d430852)
        if not party or party.group(1) != source_uid:
            continue
        activation = re.search(
            r"^current_activation_uid:\s*['\"]?([0-9a-f]{8}(?:[0-9a-f]{4})?)",
            text,
            re.MULTILINE,
        )
        return activation.group(1) if activation else ""
    return ""


def derive_writer_instance_uid(
    vault_root: Path,
    source_uid: str,
    *,
    activation_uid: str = "",
) -> str:
    clone_uid = _clone_instance().load_or_create_clone_instance_uid(vault_root)
    activation_uid = activation_uid or current_activation_for_source(vault_root, source_uid)
    material = f"{clone_uid}:{source_uid}:{activation_uid or 'no-activation'}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def stream_path(vault_root: Path, writer_instance_uid: str) -> Path:
    if not LOCAL_INSTANCE_RE.fullmatch(writer_instance_uid):
        raise ValueError(f"writer_instance_uid must be 16-hex; got {writer_instance_uid!r}")
    return vault_root / STREAMS_REL / f"{writer_instance_uid}.jsonl"


def _max_local_seq(lines: list[str]) -> int:
    maximum = 0
    for line in lines:
        try:
            event = json.loads(line)
            maximum = max(maximum, int(event.get("local_seq", 0)))
        except Exception:
            continue
    return maximum


_ORIGIN_IDS = None


def _origin_ids():
    """lib/origin_ids.py, the one home of "never mint an id origin already holds" (f015be998a98).

    Imported as `lib.origin_ids` whenever this module is, so a caller that catches `RewoundFile` catches the class
    this module raises. Loaded by file only when this module was itself exec-loaded with no package (as the tests
    and some scripts do), for the same reason as `_clone_instance`.
    """
    global _ORIGIN_IDS
    if _ORIGIN_IDS is None:
        if __package__:
            from . import origin_ids as module
        else:
            import importlib.util

            path = Path(__file__).resolve().parent / "origin_ids.py"
            spec = importlib.util.spec_from_file_location("tropo_event_identity_origin_ids", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        _ORIGIN_IDS = module
    return _ORIGIN_IDS


def append_stream_event(
    vault_root: Path,
    writer_instance_uid: str,
    event: dict,
) -> dict:
    """Assign local sequence + immutable UID and append under stream flock.

    The sequence is one above every id in this file AND in origin/main's copy of it. A file origin has moved past
    (rewound or diverged) or one that repeats an id is refused with `origin_ids.RewoundFile` and left as it was
    (f015be998a98); git unable to answer only warns.
    """
    path = stream_path(vault_root, writer_instance_uid)
    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists()
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            lines = handle.readlines()
            try:
                local_seq = _origin_ids().stream_next_seq(vault_root, path, lines)
            except _origin_ids().RewoundFile:
                if not existed and not lines:
                    path.unlink(missing_ok=True)       # a refusal must not leave a file it created
                raise
            event_uid = f"evt_{writer_instance_uid}_{local_seq:08d}"
            event["id"] = event_uid
            event["event_uid"] = event_uid
            event["writer_instance_uid"] = writer_instance_uid
            event["stream_uid"] = writer_instance_uid
            event["local_seq"] = local_seq
            raw = json.dumps(event, ensure_ascii=False)
            handle.seek(0, os.SEEK_END)
            handle.write(raw + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return event


def legacy_event_uid(event: dict) -> str:
    return f"legacy_{str(event.get('id', '')).zfill(8)}"


def immutable_event_uid(event: dict) -> str:
    return str(event.get("event_uid") or legacy_event_uid(event))


def sqlite_projection_complete(
    sqlite_path: Path,
    canonical_events: list[dict],
    *,
    canonical_uids: set[str] | None = None,
) -> bool:
    """Return whether SQLite exactly covers the canonical immutable identities.

    The projection is derived and carries no trusted completeness marker.  A
    reader may use it only when every projected row has one unique immutable
    identity and that identity set exactly equals the legacy-plus-stream union.
    Missing, unreadable, partially initialized, and divergent databases all
    fail closed so callers can fall back to canonical JSONL.
    """
    # `canonical_uids` lets a caller that already has the identity set skip
    # rebuilding it from parsed events. This function only ever compared
    # identities, so the events were never the input it needed — only the input
    # it was handed (f01537039742 item 2). Positional callers are unaffected.
    if canonical_uids is None:
        canonical_uids = {
            immutable_event_uid(event)
            for event in canonical_events
        }
    try:
        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return False

    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
        if "event_uid" in columns:
            rows = [row[0] for row in conn.execute("SELECT event_uid FROM events")]
            if any(value is None for value in rows):
                return False
            projected_uids = [str(value) for value in rows]
        elif "id" in columns:
            rows = [row[0] for row in conn.execute("SELECT id FROM events")]
            if any(value is None for value in rows):
                return False
            projected_uids = [
                legacy_event_uid({"id": value})
                for value in rows
            ]
        else:
            return False
    except sqlite3.Error:
        return False
    finally:
        conn.close()

    projected_set = set(projected_uids)
    return (
        len(projected_uids) == len(projected_set)
        and projected_set == canonical_uids
    )


def autoheal_disabled() -> bool:
    """Whether projection self-heal is suppressed for this process.

    Two suppression sources: the operator escape hatch, and the guard the heal
    itself sets in the rebuild subprocess so a nested import cannot re-enter.
    """
    return bool(
        os.environ.get(AUTOHEAL_DISABLE_ENV)
        or os.environ.get(AUTOHEAL_ACTIVE_ENV)
    )


def _autoheal_cooldown_active(
    cooldown_path: Path,
    now: datetime,
    log: Callable[[str], None],
) -> bool:
    """True when the last attempt inside the window FAILED.

    A SUCCESS never arms the cooldown (v1.8, 2026-08-29, talos-t53): the
    completeness pre-check in ensure_sqlite_projection is the storm brake for
    the steady state — after a successful rebuild every later caller sees a
    complete projection and never reaches the heal. A success-armed cooldown
    instead blocked the NEXT divergence's repair for up to the whole window,
    which is how two agents booting inside 300s could both warn and neither
    rebuild (routed by Vela V76, found by Argus A163 at boot). Only a FAILED
    attempt arms the cooldown — a broken rebuild must not be hammered. Markers
    from the pre-v1.8 shape (last_attempt with no outcome) block, preserving
    the old conservative behavior; they age out inside one window.
    """
    if not cooldown_path.is_file():
        return False
    try:
        marker = json.loads(cooldown_path.read_text())
        last = datetime.fromisoformat(marker["last_attempt"])
        outcome = str(marker.get("last_outcome") or "failure")
    except (json.JSONDecodeError, KeyError, ValueError, OSError):
        return False  # an unreadable marker never blocks a repair attempt
    elapsed = (now - last).total_seconds()
    if elapsed >= AUTOHEAL_COOLDOWN_SECONDS:
        return False
    if outcome == "success":
        return False
    log(
        f"INFO: SQLite auto-rebuild skipped (cooldown active after a failed "
        f"attempt {elapsed:.0f}s ago; {AUTOHEAL_COOLDOWN_SECONDS}s window). "
        f"The canonical JSONL union remains delivery truth."
    )
    return True


def _autoheal_lock_acquire(lock_path: Path, now: datetime, log: Callable[[str], None]) -> bool:
    """Serialize genuinely simultaneous rebuilds; honest skip when held.

    mkdir is atomic, so exactly one concurrent caller wins. A lock older than
    AUTOHEAL_LOCK_TTL_SECONDS is stale (the subprocess it guarded has timed
    out) and is broken by this caller. The loser does not wait: the winner's
    rebuild completes momentarily, the next touch of the log sees a complete
    projection, and this read proceeds on the canonical union meanwhile.
    """
    try:
        lock_path.mkdir(parents=True, exist_ok=False)
        return True
    except FileExistsError:
        try:
            age = (now - datetime.fromtimestamp(lock_path.stat().st_mtime, tz=timezone.utc)).total_seconds()
        except OSError:
            return False
        if age > AUTOHEAL_LOCK_TTL_SECONDS:
            try:
                lock_path.rmdir()
            except OSError:
                pass
            log(
                f"INFO: broke a stale SQLite auto-rebuild lock ({age:.0f}s old, "
                f"beyond the {AUTOHEAL_LOCK_TTL_SECONDS}s TTL); proceeding."
            )
            try:
                lock_path.mkdir(parents=True, exist_ok=False)
                return True
            except FileExistsError:
                return False
        log(
            "INFO: another caller is rebuilding the SQLite projection right "
            "now; this read proceeds on the canonical JSONL union and the "
            "cache will be current on the next touch."
        )
        return False


def _autoheal_lock_release(lock_path: Path) -> None:
    try:
        lock_path.rmdir()
    except OSError:
        pass


def heal_sqlite_projection(
    vault_root: Path,
    *,
    log: Callable[[str], None] | None = None,
) -> bool:
    """Repair the derived SQLite projection via the sanctioned full rebuild.

    Only ever invokes ``tropo-rebuild-events-sqlite.py`` — never an incremental
    patch, matching the fail-closed posture of ``sqlite_projection_complete``.
    Rate-limited by a cooldown marker shared by every caller, so a persistent
    divergence cause cannot trigger a rebuild storm across concurrent agents.

    Returns True only when a rebuild was attempted AND exited 0.
    """
    emit = log or (lambda message: print(message, file=sys.stderr))
    if autoheal_disabled():
        return False

    cooldown_path = vault_root / AUTOHEAL_COOLDOWN_REL
    lock_path = vault_root / AUTOHEAL_LOCK_REL
    now = datetime.now(timezone.utc)
    if _autoheal_cooldown_active(cooldown_path, now, emit):
        return False
    if not _autoheal_lock_acquire(lock_path, now, emit):
        return False
    try:
        try:
            cooldown_path.parent.mkdir(parents=True, exist_ok=True)
            cooldown_path.write_text(
                json.dumps({
                    "last_attempt": now.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00"),
                    "last_outcome": "failure",  # flipped to success on exit 0
                })
            )
        except OSError as exc:
            emit(f"WARN: SQLite auto-rebuild could not record its cooldown marker: {exc}")

        env = dict(os.environ)
        env[AUTOHEAL_ACTIVE_ENV] = "1"
        try:
            result = subprocess.run(
                [sys.executable, str(vault_root / REBUILD_SCRIPT_REL)],
                capture_output=True,
                text=True,
                timeout=AUTOHEAL_TIMEOUT_SECONDS,
                env=env,
            )
        except Exception as exc:
            emit(f"WARN: SQLite auto-rebuild failed to launch: {exc}")
            return False

        if result.returncode == 0:
            try:
                cooldown_path.write_text(
                    json.dumps({
                        "last_attempt": now.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00"),
                        "last_outcome": "success",
                        "last_success": datetime.now(timezone.utc).strftime(
                            "%Y-%m-%dT%H:%M:%S.%f+00:00"),
                    })
                )
            except OSError:
                pass  # the marker is advisory; the rebuild itself succeeded
            emit(f"INFO: SQLite auto-rebuild succeeded ({result.stdout.strip()})")
            return True
        emit(
            f"WARN: SQLite auto-rebuild exited {result.returncode}: "
            f"{result.stderr.strip()}"
        )
        return False
    finally:
        _autoheal_lock_release(lock_path)


def ensure_sqlite_projection(
    vault_root: Path,
    canonical_events: list[dict],
    *,
    sqlite_path: Path | None = None,
    context: str = "",
    log: Callable[[str], None] | None = None,
    canonical_uids: set[str] | None = None,
) -> bool:
    """Detect projection divergence, repair it once, and report the outcome.

    This is the single entry point every caller — read path and write path
    alike — should use instead of pairing a bare ``sqlite_projection_complete``
    check with its own private repair. Healing is triggered by DETECTION, not
    by any one command, so a divergence introduced by ``git merge``, a fresh
    clone, or a manual file copy repairs itself at the next touch of the log.

    Returns the projection's completeness AFTER any repair. Callers must keep
    treating the canonical JSONL union as delivery truth: a healed projection
    is a faster cache, never a new source of authority.
    """
    emit = log or (lambda message: print(message, file=sys.stderr))
    path = sqlite_path if sqlite_path is not None else vault_root / SQLITE_PROJECTION_REL
    if not path.exists():
        return False
    if sqlite_projection_complete(path, canonical_events, canonical_uids=canonical_uids):
        return True

    where = f" ({context})" if context else ""
    if autoheal_disabled():
        emit(
            f"WARN: SQLite event projection is incomplete, divergent, or "
            f"unreadable{where}; self-heal suppressed by environment, falling "
            f"back to the canonical JSONL union"
        )
        return False

    emit(
        f"WARN: SQLite event projection is incomplete, divergent, or "
        f"unreadable{where}; attempting one rate-limited auto-rebuild "
        f"(tropo-rebuild-events-sqlite.py). The canonical JSONL union remains "
        f"delivery truth either way."
    )
    if not heal_sqlite_projection(vault_root, log=emit):
        return False
    return sqlite_projection_complete(
        path,
        load_event_union(vault_root),
    )


def strict_event_json(raw: str, *, source_path: str) -> dict:
    """Parse one raw event line while refusing duplicate keys at any depth."""
    def no_duplicates(pairs):
        value = {}
        for key, child in pairs:
            if key in value:
                raise ValueError(
                    f"event JSON contains duplicate key {key!r} ({source_path})"
                )
            value[key] = child
        return value

    event = json.loads(raw, object_pairs_hook=no_duplicates)
    if not isinstance(event, dict):
        raise ValueError(f"event JSON root is not an object ({source_path})")
    return event


def _legacy_raw_lines(text: str) -> Iterator[tuple[str, str]]:
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            yield LEGACY_EVENTS_REL.as_posix(), line


def iter_raw_event_lines(vault_root: Path) -> Iterator[tuple[str, str]]:
    """Yield (source-relative-path, raw-line) across legacy + writer streams."""
    legacy = vault_root / LEGACY_EVENTS_REL
    if legacy.is_file():
        yield from _legacy_raw_lines(legacy.read_text(encoding="utf-8"))
    streams_dir = vault_root / STREAMS_REL
    if streams_dir.is_dir():
        for path in sorted(streams_dir.glob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    yield path.relative_to(vault_root).as_posix(), line


def load_event_union_records(vault_root: Path) -> list[dict]:
    """Load lossless records, refusing identity/content conflicts.

    ``raw`` preserves the exact canonical line bytes (minus newline) for
    forensic SQLite projection. ``canonical`` is used only to decide whether
    a repeated event_uid is semantically identical or conflicting.
    """
    return _dedupe_event_lines(iter_raw_event_lines(vault_root))


def _dedupe_event_lines(lines) -> list[dict]:
    """Collapse (source_path, raw) pairs to one record per immutable identity."""
    by_uid: dict[str, dict] = {}
    for source_path, raw in lines:
        event = strict_event_json(raw, source_path=source_path)
        event_uid = immutable_event_uid(event)
        canonical = json.dumps(event, sort_keys=True, separators=(",", ":"))
        existing = by_uid.get(event_uid)
        if existing:
            if existing["canonical"] != canonical:
                raise ValueError(
                    f"event identity conflict {event_uid}: same identity, different content "
                    f"({source_path})"
                )
            data = event.get("data")
            if isinstance(data, dict) and "receipt_sha256" in data:
                raise ValueError(
                    f"duplicate release receipt pointer event {event_uid} "
                    f"({source_path})"
                )
            continue
        by_uid[event_uid] = {
            "event_uid": event_uid,
            "event": event,
            "raw": raw,
            "source_path": source_path,
            "canonical": canonical,
        }
    return list(by_uid.values())


def load_event_union(vault_root: Path) -> list[dict]:
    """Load legacy + streams as event objects for query/validation consumers."""
    return [record["event"] for record in load_event_union_records(vault_root)]


def canonical_identity_set(vault_root: Path) -> set[str]:
    """The union's immutable identities, with every refusal, without the cost.

    The projection-completeness check compares SETS OF IDENTITIES. It never
    touches an event body. It was being fed ``load_event_union(...)`` — a list
    of 15,556 parsed dicts built by canonicalising every event with
    ``json.dumps(sort_keys=True)`` purely so repeats could be compared. ~495 ms
    on every emit to produce something the caller immediately throws away
    (f01537039742 item 2).

    **Nothing is verified less, and this is the reason it can be cheaper.** Both
    of ``_dedupe_event_lines``' refusals — identity conflict, and duplicate
    release-receipt pointer — are reachable ONLY when a uid repeats. So repeats
    are what we pay for: a set catches them for free, and canonicalisation
    happens for the two events involved, at the moment one is found. A bus with
    no duplicate identities costs zero ``json.dumps``; a bus with one costs two.
    The raises, their messages and their trigger conditions are unchanged.
    """
    identities: set[str] = set()
    first_seen: dict[str, tuple[str, str]] = {}
    for source_path, raw in iter_raw_event_lines(vault_root):
        event = strict_event_json(raw, source_path=source_path)
        uid = immutable_event_uid(event)
        if uid not in identities:
            identities.add(uid)
            first_seen[uid] = (source_path, raw)
            continue
        # A repeat: now, and only now, do the exact work _dedupe_event_lines
        # does for every event, for these two alone.
        prior_path, prior_raw = first_seen[uid]
        prior = strict_event_json(prior_raw, source_path=prior_path)
        if json.dumps(prior, sort_keys=True, separators=(",", ":")) != json.dumps(
            event, sort_keys=True, separators=(",", ":")
        ):
            raise ValueError(
                f"event identity conflict {uid}: same identity, different content "
                f"({source_path})"
            )
        data = event.get("data")
        if isinstance(data, dict) and "receipt_sha256" in data:
            raise ValueError(
                f"duplicate release receipt pointer event {uid} ({source_path})"
            )
    return identities


def find_event_by_identity(vault_root: Path, wanted: str) -> dict | None:
    """Find ONE event by id / zero-padded id / immutable uid, and stop there.

    Bounded input for a bounded question (f01537039742 item 2). The terminality
    guard asks "is this one correlation target a reply_required request?" and
    was answering it by materialising and de-duplicating all 15,556 events
    first — ~495 ms, every reply, to read one record. Its `return` inside the
    loop saved nothing, because the whole union was built before the loop began.

    Same source as ``load_event_union`` (legacy epoch, then writer streams, in
    the same order) and the same identity rules, so it cannot answer differently
    about any event that exists.

    **One deliberate difference, named because it is a behaviour change.**
    ``load_event_union`` also *validates* the whole bus on its way past: a
    repeated identity with different content raises. Streaming to the first
    match cannot see a conflict elsewhere, so this call no longer discovers
    bus-wide corruption as a side effect of asking about one event. That
    coupling is not missed on purpose — it meant an identity conflict anywhere
    silently disabled the terminality guard, which is the guard's own
    fail-open-in-silence class one layer out. Whole-bus integrity belongs to
    the validator and to the projection check, both of which still do it.
    """
    zfilled = wanted.zfill(8)
    for source_path, raw in iter_raw_event_lines(vault_root):
        event = strict_event_json(raw, source_path=source_path)
        identities = {
            str(event.get("id", "")),
            str(event.get("id", "")).zfill(8),
            immutable_event_uid(event),
        }
        if wanted in identities or zfilled in identities:
            return event
    return None


def derive_display_order(events: list[dict]) -> list[tuple[int, dict]]:
    """Deterministic display projection; never mutates event identity/content."""
    ordered = sorted(
        events,
        key=lambda event: (
            str(event.get("time", "")),
            immutable_event_uid(event),
        ),
    )
    return list(enumerate(ordered, 1))


def derive_display_record_order(records: list[dict]) -> list[tuple[int, dict]]:
    ordered = sorted(
        records,
        key=lambda record: (
            str(record["event"].get("time", "")),
            record["event_uid"],
        ),
    )
    return list(enumerate(ordered, 1))
