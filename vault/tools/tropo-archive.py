#!/usr/bin/env python3
"""
---
uid: 6cc9dcdb
name: archive
type: tool
title: "archive() — flip entry state active↔archived with provenance + event"
description: "The Option-A decision's TOOLS locus (4bd03620): archive(uid, --reason, [--superseded-by], [--unarchive]) flips state active↔archived + writes archived_at/archived_by provenance + emits tropo.entry.archived or tropo.entry.unarchived. Honors per-type one-way archival rules. PAVED ROAD, not a gate — hand-edits remain legal and are caught by the ERROR-ratcheted validator. Idempotent."
status: active
state: active
owner: talos
domain: "Lifecycle — the canonical gesture for archiving governed vault entries (Option-A state discipline, 99e52c18)"
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-archive.py <uid> --reason <reason> [--superseded-by <uid>] [--unarchive] [--force-with-reason <reason>] [--actor <label>]"
script_path: vault/tools/tropo-archive.py
spawnable_by:
  - all-executives
input:
  type: object
  properties:
    uid: {type: string, description: "Governed UID of the entry to archive or unarchive"}
    reason: {type: string, description: "Why this entry is being archived (required unless unarchiving)"}
    superseded_by: {type: string, description: "UID of the entry that supersedes this one (optional)"}
    unarchive: {type: boolean, description: "Reverse a prior archive — flip state:archived → active"}
    force_with_reason: {type: string, description: "Force-unarchive a one-way-archival type with an explicit reason"}
    actor: {type: string, description: "Who is doing the archiving (default: talos-t14)"}
output:
  type: object
  description: "Exit 0 on success; non-zero on error. Prints action taken to stdout."
created: 2026-06-10
created_by: talos-t14
modified: 2026-06-10
modified_by: talos-t14
version: "1.0"
governed_by: "d5e1b4a3"
member_of:
  - "8e298cc2"   # v1.68 root
composes_with:
  - "4bd03620"   # Option-A Mike-decided brief
  - "f6c54d3f"   # events-vs-state rule
  - "99e52c18"   # state pin (archived_at/archived_by are the KEPT provenance fields)
refs:
  - "1b55f05e"   # v1.68 S1 dev-spec (this tool is its TOOLS locus)
schema_version: 2
extraction_scope: ship
trigger_description: "Flip entry state active↔archived with provenance and event."
tags: [tool, archive, lifecycle, option-a, state-active-archived, paved-road, idempotent, talos-t14]
belt: true
belt_moment: create and change records
belt_invocation: "python3 vault/tools/tropo-archive.py <uid> --reason <reason>"
belt_example: "python3 vault/tools/tropo-archive.py 8f6ea459 --reason \"superseded\""
---
"""

import argparse
import json
import re
import sys
from pathlib import Path
import importlib.util as _ilu

VAULT_ROOT = Path(__file__).resolve().parents[2]
VAULT_FILES = VAULT_ROOT / "vault" / "files"
TODAY = __import__("datetime").date.today().isoformat()

# Per-type archival rules (v1.68 S1; one-way = refuse --unarchive without --force-with-reason)
ONE_WAY_TYPES = frozenset({"working-copy", "document", "ship-artifact"})

# Governed UID shape and filename resolution have one shared authority.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.governed_path import (  # noqa: E402
    AmbiguousGovernedPath,
    is_governed_uid_shape,
    resolve_governed_path,
)


# ── YAML helpers ──────────────────────────────────────────────────────────────

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML required (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)



def _chokepoint_hex() -> str:
    """3d430852 (archive row): the event id token routes through mint()."""
    import importlib.util as _ilu
    from pathlib import Path as _P
    _spec = _ilu.spec_from_file_location(
        "_arch_mint_chokepoint", _P(__file__).resolve().parent / "tropo-mint-id.py")
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod.mint(1, kind="file", studio_root=_P(__file__).resolve().parents[2])[0]

def _split_frontmatter(text: str):
    m = re.match(r"^---\r?\n(.*?\r?\n)---\r?\n?", text, re.DOTALL)
    return (m.group(1), text[m.end():]) if m else (None, text)


def _read_entry(uid: str):
    try:
        fp = resolve_governed_path(uid, VAULT_ROOT, home="vault/files")
    except AmbiguousGovernedPath as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return None, None, None
    if fp is None:
        return None, None, None
    text = fp.read_text(encoding="utf-8", errors="replace")
    fm_str, body = _split_frontmatter(text)
    if fm_str is None:
        return None, None, fp
    try:
        fm = yaml.safe_load(fm_str)
    except Exception as e:
        print(f"ERROR: could not parse frontmatter of {uid}: {e}", file=sys.stderr)
        return None, None, fp
    return fm, body, fp


def _write_entry(fp: Path, fm: dict, body: str):
    fm_yaml = yaml.safe_dump(fm, default_flow_style=False, sort_keys=False,
                              allow_unicode=True, width=200)
    fp.write_text(f"---\n{fm_yaml}---\n{body}", encoding="utf-8")


# ── Event emission ─────────────────────────────────────────────────────────────

def _emit(event_type: str, uid: str, actor: str, reason: str, superseded_by=None):
    """Emit the archive state-flip event via the canonical emitter.

    Best-effort means THE ARCHIVE STILL SUCCEEDS. It has never meant "you will
    never learn that the event did not" -- but that is what it did for 2,233
    archived entries and zero events (f0157ac98ce8). Three stacked mechanisms
    guaranteed the silence, and all three are gone:

      1. A fallback branch appending to `vault/events.jsonl`, a path that does
         not exist (canonical is `vault/events/00-events.jsonl`), guarded by
         `if events_path.exists():` and therefore structurally dead since the
         day it was written. DELETED rather than repointed: a second writer to
         a second file is the one-fact-two-writers shape, and the canonical
         emitter is the writer.
      2. `subprocess.run(...)` with the returncode never inspected, so the
         emitter's `ERROR: unregistered event type` went to a captured pipe and
         onto the floor. Now checked and surfaced.
      3. `except Exception: pass` over the whole body. Still caught -- an emit
         failure must never fail an archive -- but never silent.
    """
    import subprocess

    data = {"actor": actor, "uid": uid, "reason": reason}
    if superseded_by:
        data["superseded_by"] = superseded_by

    try:
        result = subprocess.run(
            [sys.executable, str(VAULT_ROOT / "vault" / "tools" / "tropo-emit-event.py"),
             "--type", event_type,
             "--source", "/tools/archive",
             "--source-uid", "6cc9dcdb",
             "--lifecycle", "evergreen",
             "--subject", uid,
             "--data", json.dumps(data)],
            capture_output=True, text=True, timeout=10,
            cwd=str(VAULT_ROOT),
        )
    except Exception as exc:
        print(
            f"WARN: {uid}: event emission failed to run for '{event_type}' "
            f"({type(exc).__name__}: {exc}). The archive itself succeeded; the "
            f"bus has no record of it.",
            file=sys.stderr,
        )
        return

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        first = detail[0] if detail else f"exit {result.returncode}"
        print(
            f"WARN: {uid}: the canonical emitter REFUSED event type "
            f"'{event_type}' (exit {result.returncode}): {first} "
            f"The archive itself succeeded; the bus has no record of it.",
            file=sys.stderr,
        )


# ── Index freshen (Governed Autonomy S2, bba40cd7) ─────────────────────────────

def _freshen_index(uid: str):
    """write-owns-its-update: freshen this entry's index rows in the same
    gesture as the state flip, via the existing single-source `rebuild --only`
    transform. Best-effort (never blocks the archive/unarchive that already
    succeeded) but loud on failure -- "the write is not done until its row is";
    a silent failure here would just resurface later as a check_mint_provenance
    ERROR with a worse trail."""
    rebuild_script = VAULT_ROOT / "vault" / "tools" / "tropo-rebuild-index.py"
    if not rebuild_script.is_file():
        # This was a bare `return`, and it contradicted the docstring four lines
        # up: "loud on failure -- a silent failure here would just resurface
        # later as a check_mint_provenance ERROR with a worse trail." A missing
        # rebuild script is exactly that failure, and it was the one path that
        # took it silently -- the caller then printed [DONE] with no indication
        # the row was never written. Found by talos-t85, ruled in scope by
        # argus-a185, inside the producer that is the worked example for the
        # other four.
        print(
            f"ERROR: {uid}'s index row was NOT refreshed — "
            f"{rebuild_script.relative_to(VAULT_ROOT)} is missing from this Studio. "
            f"The archive itself succeeded and the source is committed; the index "
            f"is stale. Restore that tool, then run "
            f"'python3 vault/tools/tropo-rebuild-index.py --only {uid}'.",
            file=sys.stderr,
        )
        return
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, str(rebuild_script), "--only", uid],
            cwd=str(VAULT_ROOT), capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            print(
                f"ERROR: {uid}'s index freshen failed (exit {result.returncode}): "
                f"{result.stderr.strip()}\nRun 'python3 vault/tools/tropo-rebuild-index.py "
                f"--only {uid}' by hand.",
                file=sys.stderr,
            )
    except Exception as e:
        print(f"ERROR: {uid}'s index freshen crashed: {e}", file=sys.stderr)


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="archive() — flip entry state active↔archived with provenance + event"
    )
    parser.add_argument("uid", help="Governed UID of the entry to archive or unarchive")
    parser.add_argument("--reason", help="Why this entry is being archived")
    parser.add_argument("--superseded-by", metavar="UID", help="UID of the superseding entry")
    parser.add_argument("--unarchive", action="store_true", help="Reverse: state:archived → active")
    parser.add_argument("--force-with-reason", metavar="REASON",
                        help="Force-unarchive a one-way type with explicit justification")
    parser.add_argument("--actor", default="talos-t14", help="Who is performing the action")
    args = parser.parse_args()

    uid = args.uid.strip()
    if not is_governed_uid_shape(uid):
        print(f"ERROR: {uid!r} is not a valid governed UID", file=sys.stderr)
        return 1

    fm, body, fp = _read_entry(uid)
    if fm is None or fp is None:
        print(f"ERROR: vault entry {uid!r} not found or unreadable", file=sys.stderr)
        return 1

    entry_type = str(fm.get("type") or "document")
    current_state = str(fm.get("state") or "")
    title = str(fm.get("title") or fm.get("name") or uid)

    if args.unarchive:
        # ── Unarchive path ────────────────────────────────────────────────────
        if current_state != "archived":
            print(f"[WARN] {uid} ({title!r}) — state is {current_state!r}, not archived; no-op")
            return 0

        if entry_type in ONE_WAY_TYPES and not args.force_with_reason:
            print(
                f"ERROR: {uid} is type:{entry_type} (one-way archival type). "
                f"Pass --force-with-reason to override.",
                file=sys.stderr,
            )
            return 1

        fm["state"] = "active"
        fm.pop("archived_at", None)
        fm.pop("archived_by", None)
        fm["modified"] = TODAY
        fm["modified_by"] = args.actor
        _write_entry(fp, fm, body or "")
        _emit("tropo.entry.unarchived", uid, args.actor,
              args.force_with_reason or "unarchive requested")
        _freshen_index(uid)
        force_note = f" (forced: {args.force_with_reason!r})" if args.force_with_reason else ""
        print(f"[DONE] {uid} ({title!r}) — unarchived{force_note}")
        return 0

    # ── Archive path ──────────────────────────────────────────────────────────
    if not args.reason:
        print("ERROR: --reason is required for archiving", file=sys.stderr)
        return 1

    if current_state == "archived":
        print(f"[WARN] {uid} ({title!r}) — already state:archived; no-op")
        return 0

    superseded_by = args.superseded_by.strip() if args.superseded_by else None
    if superseded_by and not is_governed_uid_shape(superseded_by):
        print(f"ERROR: --superseded-by {superseded_by!r} is not a valid governed UID", file=sys.stderr)
        return 1

    # ── AC5 §334: explicit supersession — BOTH directional links or NEITHER ───
    #
    # Until now this tool wrote exactly one of the two links (old.superseded_by)
    # and nothing wrote new.supersedes, so a successor never knew it superseded
    # anything. Four further clauses of §334 were unimplemented with it: resolve
    # both records, no self edge, no new cycle, and no silent overwrite of a
    # different existing successor.
    #
    # EVERY CHECK RUNS BEFORE ANY WRITE. "Both links or neither" is not only
    # about the pair — a refusal must leave the record byte-identical, which it
    # cannot do if the archive write has already landed. `--superseded-by` only
    # checked the UID SHAPE before this, so a supersession could point at a
    # well-formed UID that resolves to nothing.
    successor = None
    if superseded_by:
        if superseded_by == uid:
            print(f"ERROR: {uid} cannot supersede itself — a self edge is not a "
                  f"supersession (§334). Nothing written.", file=sys.stderr)
            return 1
        s_fm, s_body, s_fp = _read_entry(superseded_by)
        if s_fm is None or s_fp is None:
            print(f"ERROR: --superseded-by {superseded_by!r} does not resolve to a "
                  f"vault entry — a well-shaped UID is not a resolved record (§334). "
                  f"Nothing written.", file=sys.stderr)
            return 1
        existing = str(fm.get("superseded_by") or "").strip()
        if existing and existing != superseded_by:
            print(f"ERROR: {uid} already declares superseded_by {existing!r}; this is a "
                  f"CONFLICTING existing successor choice and requires explicit caller "
                  f"correction before writes (§334). Re-run naming {existing!r}, or "
                  f"clear it deliberately first. Nothing written.", file=sys.stderr)
            return 1
        # No NEW supersession cycle: walk the successor's own chain and refuse if
        # it comes back to this record. Bounded by `seen` so a pre-existing cycle
        # in the substrate makes this refuse rather than spin forever.
        seen, cursor = {superseded_by}, str(s_fm.get("superseded_by") or "").strip()
        while cursor:
            if cursor == uid:
                print(f"ERROR: superseding {uid} by {superseded_by} closes a supersession "
                      f"CYCLE ({uid} -> {superseded_by} -> ... -> {uid}) (§334). "
                      f"Nothing written.", file=sys.stderr)
                return 1
            if cursor in seen:
                print(f"ERROR: the existing supersession chain from {superseded_by} is "
                      f"already circular at {cursor}; refusing to extend it (§334). "
                      f"Nothing written.", file=sys.stderr)
                return 1
            seen.add(cursor)
            nxt_fm, _nb, _nf = _read_entry(cursor)
            cursor = str((nxt_fm or {}).get("superseded_by") or "").strip()
        successor = (s_fm, s_body, s_fp)

    fm["state"] = "archived"
    fm["archived_at"] = TODAY
    fm["archived_by"] = args.actor
    if superseded_by:
        fm["superseded_by"] = superseded_by
    fm["modified"] = TODAY
    fm["modified_by"] = args.actor
    _write_entry(fp, fm, body or "")
    # The REVERSE link, which nothing wrote before. Both homes are stored
    # predicates in the relation registry (SCALAR_RELATION_HOMES), so "both
    # directional links" means two writes into two named fields — there is no
    # read-side inversion to lean on.
    if successor is not None:
        s_fm, s_body, s_fp = successor
        prior = s_fm.get("supersedes")
        if isinstance(prior, list):
            # Preserve existing predecessor entries (§334) — a successor may
            # supersede more than one record, and dropping the others to write
            # ours would lose relations this gesture never looked at.
            if uid not in prior:
                prior.append(uid)
            s_fm["supersedes"] = prior
        elif isinstance(prior, str) and prior.strip() and prior.strip() != uid:
            s_fm["supersedes"] = [prior.strip(), uid]
        else:
            s_fm["supersedes"] = uid
        s_fm["modified"] = TODAY
        s_fm["modified_by"] = args.actor
        _write_entry(s_fp, s_fm, s_body or "")
        _freshen_index(superseded_by)
    _emit("tropo.entry.archived", uid, args.actor, args.reason, superseded_by)
    _freshen_index(uid)

    sup_note = f" (superseded_by: {superseded_by})" if superseded_by else ""
    print(f"[DONE] {uid} ({title!r}) — archived{sup_note}: {args.reason!r}")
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
