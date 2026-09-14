#!/usr/bin/env python3
"""---
uid: 5c7e91a4
type: tool
name: tropo-supersede-release-package
title: tropo-supersede-release-package.py — retire a frozen package, pre-public, on the record
status: active
owner: metis
extraction_scope: ship
schema_version: 2
created: '2026-08-22'
created_by: metis-g110
built_under: '2fae6312'
---

tropo-supersede-release-package.py — the missing write half of `package_superseded`.

The sibling of `tropo-freeze-release-candidate.py` (2d7b6ef4). That tool decides a
freeze; this one retires one. Until now only the READ half existed:
`PACKAGE_SUPERSEDED_EVENT` was declared in `lib/release_package.py`, consumed by
`active_frozen_payload()`, asserted by the 2fae6312 test suite, and named as the
cure in two separate refusal messages — with nothing anywhere able to emit it.

v1.90.0 walked into it. The CHANGELOG ship gate fires at stage, AFTER the freeze,
so promoting `[Unreleased]` to `[1.90.0]` forced a rebuild; the rebuild produced
different bytes; and the freeze reconciliation refused with

    "One release run has one package identity ... needs package_superseded,
     not another freeze"

pointing at a door with no handle on this side.

    python3 vault/tools/tropo-supersede-release-package.py \\
        --run-dir <release run> \\
        --old-sha <the frozen digest being retired> \\
        --reason "<why the bytes people verified are not the bytes that ship>" \\
        [--new-sha <the replacement digest>] [--actor <agent-gen>]

WHAT IT REFUSES, and none of these is negotiable:

  1. no active `package_frozen` for the run — there is nothing to supersede;
  2. `--old-sha` does not match the active freeze — superseding a digest that
     is not the live one is how a stale freeze survives a supersession;
  3. the package has already been published — supersession is a PRE-PUBLIC act.
     After the fire it is a new release, not a quieter edit of an old one.

Every superseded digest keeps its receipts in the journal. Nothing is deleted:
the record says these bytes were verified, and then says they were replaced and
why. That pairing is the whole value — a release that repackaged late should be
able to prove it repackaged late.

Exit 0 when the supersession is recorded, 1 when refused, 4 on misuse.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
from lib import release_package as pkg  # noqa: E402

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_MISUSE = 4

PUBLISHED_EVENTS = ("tropo.release.published",)

#: The engine, by filename. Its own writer is the only thing allowed to author
#: run.state.json, so this tool borrows it rather than assembling a projection.
PIPELINE_RUNTIME = "9e7003b1.py"


def read_journal(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def run_uid_from(rows: List[Dict[str, Any]]) -> str:
    for row in rows:
        data = row.get("data") or {}
        for key in ("release_pipeline_run_uid", "pipeline_run_uid"):
            if data.get(key):
                return str(data[key])
    return ""


def _load_pipeline_runtime():
    """The engine, imported from this tool's own directory.

    By `__file__`, not by a resolved Studio root: this script is copied whole
    into scratch studios by the test scaffolding, and the engine that must
    write a scratch run's projection is the one sitting beside it there.
    """
    path = TOOLS_DIR / PIPELINE_RUNTIME
    spec = importlib.util.spec_from_file_location("_supersede_runtime", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_supersede_runtime"] = module
    spec.loader.exec_module(module)
    return module


def refresh_run_state(run_dir: Path, run_uid: str) -> Optional[str]:
    """Rewrite run.state.json from the journal. Returns a reason on failure.

    F1 step 5a piece F — design step5 §6 "The external writers refresh the
    projection" and §13 item 7, closing critic B's M2. This tool appends
    candidate and package rows from outside the engine, and until now nothing
    rewrote the projection afterwards. The walker (tropo-release-run.py)
    re-reads run.state.json before every binding, so after a supersession here
    it went on reading a retired candidate's passes as done instead of STALE
    with their `reverify-step` commands.

    WHAT THIS TOOL DOES NOT HOLD, and where each missing piece comes from. It
    is handed `--run-dir` and nothing else, so: `run_dir` is resolved absolute
    (the engine's writer takes `current_jsonl_path(run_folder).relative_to(
    VAULT_ROOT)`, which a relative path cannot answer); the runtime is loaded
    by path, the way tropo-build-release.py and tropo-release-run.py load it;
    `activation_uid` is read from the projection this call is replacing, which
    is the engine's own record of it; and the pipeline-run entry comes from
    `read_vault_entry(run_uid)`.

    IT NEVER RAISES, and it never returns a verdict. The supersession is
    already recorded and already proved on both axes by the time this runs; a
    projection that could not be rewritten is a stale cache, not a bad record,
    and turning it into a non-zero exit would tell an operator their
    supersession failed when it did not. The caller prints the returned reason
    on stderr — stdout carries this tool's JSON result and nothing else.
    """
    try:
        run_folder = run_dir.resolve()
        state_path = run_folder / "run.state.json"
        if not state_path.is_file():
            return (f"no run.state.json under {run_folder}; there is no projection "
                    f"to refresh (and no activation recorded to refresh it under)")
        activation_uid = str(
            (json.loads(state_path.read_text(encoding="utf-8")) or {})
            .get("activation_uid") or "").strip()
        if not activation_uid:
            return f"{state_path} names no activation_uid"
        runtime = _load_pipeline_runtime()
        entry = runtime.read_vault_entry(run_uid) or {}
        frontmatter = entry.get("frontmatter") or {}
        if not frontmatter:
            return f"no pipeline-run entry resolves for {run_uid}"
        runtime.write_run_state_json(
            run_folder, frontmatter,
            runtime.derive_state(runtime.read_events(run_folder)),
            activation_uid)
        return None
    except Exception as exc:  # noqa: BLE001 -- see the docstring: never raise
        return f"{type(exc).__name__}: {exc}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--old-sha", default=None,
                    help="the frozen digest being retired; required unless --candidate-only")
    ap.add_argument("--candidate-only", action="store_true",
                    help="skip the package half and retire only a candidate. For the case "
                         "where the freeze was already superseded and the candidate axis "
                         "was missed — which is exactly how v1.90.0 found this gap.")
    ap.add_argument("--reason", required=True,
                    help="why the verified bytes are not the shipping bytes; goes in the record")
    ap.add_argument("--new-sha", default=None)
    ap.add_argument("--actor", default="metis-g110")
    ap.add_argument("--invalidate-candidate", default=None, metavar="SHA",
                    help="also retire the CANDIDATE of the same name. Distinct event on "
                         "purpose (lib/release_package.py says so): superseding a frozen "
                         "package does not retire the candidate that produced it, and a "
                         "run with two live candidates refuses because receipts bind to a "
                         "candidate digest. v1.90.0 hit both axes in the same gesture.")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    journal = run_dir / "run.jsonl"
    if not journal.is_file():
        print(f"MISUSE: no run.jsonl under {run_dir}", file=sys.stderr)
        return EXIT_MISUSE

    rows = read_journal(journal)
    run_uid = run_uid_from(rows)
    if not run_uid:
        print("REFUSED: the run journal names no pipeline run uid", file=sys.stderr)
        return EXIT_REFUSED

    # F1 step 5a piece F, correction 2 (Argus, t75-execution-direction.md;
    # skeptic record 148). EVERY route out of the supersession that changed the
    # journal refreshes the projection — the refusals included. Reproduced
    # through this CLI: `--old-sha A --invalidate-candidate A --new-sha B`
    # before B existed retired A on both axes, exited 1 at the post-write proof
    # ("expected B live, got NONE"), and with the one refresh sitting after the
    # proofs left run.state.json saying full-validator EXECUTED and the freeze
    # eligible; the real walker then reported the run complete. A refusal that
    # has already changed the record must leave the projection describing the
    # record it changed. Exit codes, stdout and every refusal text are as they
    # were; the refresh's own failure is still one stderr line, never a raise.
    mutated = {"rows": 0, "refreshed": False}
    try:
        return _supersede(args, journal, run_dir, run_uid, rows, mutated)
    finally:
        _refresh_if_mutated(run_dir, run_uid, mutated)


def _refresh_if_mutated(run_dir: Path, run_uid: str, mutated: dict) -> None:
    """Refresh the projection once, iff this invocation appended to the journal."""
    if not mutated["rows"] or mutated["refreshed"]:
        return
    mutated["refreshed"] = True
    stale = refresh_run_state(run_dir, run_uid)
    if stale:
        print(f"WARNING: the journal was changed, but run.state.json could "
              f"not be refreshed: {stale}. The next engine action on this run "
              f"rewrites it; until then the walker reads a projection older "
              f"than the journal.", file=sys.stderr)


def _supersede(args, journal: Path, run_dir: Path, run_uid: str,
               rows: List[Dict[str, Any]], mutated: dict) -> int:
    """The supersession itself; `main()` wraps it so the refresh cannot be skipped."""
    # 3 — pre-public only.
    for row in rows:
        if pkg.event_type(row) in PUBLISHED_EVENTS:
            print("REFUSED: this run has already published. Supersession is a "
                  "pre-public act; after the fire the cure is a new release.",
                  file=sys.stderr)
            return EXIT_REFUSED

    if args.candidate_only:
        if not args.invalidate_candidate:
            print("MISUSE: --candidate-only needs --invalidate-candidate", file=sys.stderr)
            return EXIT_MISUSE
        try:
            still = pkg.active_frozen_payload(rows, run_uid)
        except pkg.PackageRefusal as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return EXIT_REFUSED
        if still:
            print(f"REFUSED: --candidate-only, but an active package_frozen "
                  f"({str(still.get('package_sha256'))[:12]}) is still live. Retire "
                  f"the package first; a candidate cannot be retired out from under "
                  f"a freeze that still points at it.", file=sys.stderr)
            return EXIT_REFUSED
        recorded = ""
    else:
        if not args.old_sha:
            print("MISUSE: --old-sha is required unless --candidate-only", file=sys.stderr)
            return EXIT_MISUSE
        # 1 + 2 — there is an active freeze and it is the one being named.
        try:
            active = pkg.active_frozen_payload(rows, run_uid)
        except pkg.PackageRefusal as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return EXIT_REFUSED
        if not active:
            print(f"REFUSED: run {run_uid} carries no active package_frozen; there "
                  f"is nothing to supersede.", file=sys.stderr)
            return EXIT_REFUSED

        recorded = str(active.get("package_sha256") or "")
        if recorded != args.old_sha:
            print(f"REFUSED: --old-sha {args.old_sha[:12]} is not the active freeze "
                  f"({recorded[:12]}). Superseding a digest that is not live is how "
                  f"a stale freeze survives its own supersession.", file=sys.stderr)
            return EXIT_REFUSED

    if not args.candidate_only:
        payload = pkg.package_superseded_payload(
            run_uid=run_uid,
            old_package_sha256=recorded,
            reason=args.reason,
            new_package_sha256=args.new_sha,
            superseded_by=args.actor,
        )
        for key in ("release_activation_uid", "activation_root_uid", "release_plan_uid", "version"):
            if active.get(key):
                payload.setdefault(key, active[key])

        event = {
            "event": pkg.PACKAGE_SUPERSEDED_EVENT,
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "actor": args.actor,
            "actor_label_resolved": "/tools/supersede-release-package",
            "step": None,
            "stage": None,
            "data": payload,
            "schema_version": 2,
            "trace_id": run_uid,
            "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": None,
        }
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        mutated["rows"] += 1

        # Prove the read side agrees: the freeze must now be gone.
        after = pkg.active_frozen_payload(read_journal(journal), run_uid)
        if after is not None:
            print("REFUSED (post-write): the supersession was appended but the active "
                  "freeze did not clear. Do not proceed; the record is inconsistent.",
                  file=sys.stderr)
            return EXIT_REFUSED

    # The candidate axis. Superseding the frozen package leaves the candidate that
    # produced it live, and a run with two live candidates refuses on the next read
    # because receipts bind to a candidate digest, not a package one. Checking one
    # invariant and not its sibling is the whole reason this needed a second pass.
    invalidated = None
    if args.invalidate_candidate:
        rows_now = read_journal(journal)
        if args.invalidate_candidate == (args.new_sha or ""):
            print("REFUSED: --invalidate-candidate names the replacement digest. "
                  "That would retire the candidate you are about to ship.",
                  file=sys.stderr)
            return EXIT_REFUSED
        seen = any(
            pkg.event_type(r) == pkg.CANDIDATE_BUILT_EVENT
            and str((r.get("data") or {}).get("candidate_sha256") or "") == args.invalidate_candidate
            for r in rows_now
        )
        if not seen:
            print(f"REFUSED: no candidate_built for {args.invalidate_candidate[:12]}; "
                  f"there is no candidate by that name to invalidate.", file=sys.stderr)
            return EXIT_REFUSED
        inv = pkg.candidate_invalidated_payload(
            run_uid, args.invalidate_candidate,
            f"superseded alongside package {recorded[:12]}: {args.reason}",
        )
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "event": pkg.CANDIDATE_INVALIDATED_EVENT,
                "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "actor": args.actor,
                "actor_label_resolved": "/tools/supersede-release-package",
                "step": None, "stage": None, "data": inv,
                "schema_version": 2, "trace_id": run_uid,
                "span_id": uuid.uuid4().hex[:16], "parent_span_id": None,
            }, ensure_ascii=False) + "\n")
        mutated["rows"] += 1
        invalidated = args.invalidate_candidate
        # Prove this side too: exactly one live candidate, and it is the new one.
        try:
            live = pkg.active_candidate(read_journal(journal), run_uid)
        except pkg.PackageRefusal as exc:
            print(f"REFUSED (post-write): candidate axis still ambiguous: {exc}",
                  file=sys.stderr)
            return EXIT_REFUSED
        live_sha = str((live or {}).get("candidate_sha256") or "")
        if args.new_sha and live_sha != args.new_sha:
            print(f"REFUSED (post-write): expected {args.new_sha[:12]} live, got "
                  f"{live_sha[:12] or 'NONE'}.", file=sys.stderr)
            return EXIT_REFUSED

    # AFTER the post-write proofs, and before the result: the record is settled
    # on both axes, so this only brings the projection up to it (piece F, §6).
    # The same refresh `main()`'s finally would make; done here so it precedes
    # the result, and the finally then has nothing left to do.
    _refresh_if_mutated(run_dir, run_uid, mutated)

    print(json.dumps({
        "superseded_package": recorded,
        "invalidated_candidate": invalidated,
        "replacement": args.new_sha,
        "run_uid": run_uid,
        "reason": args.reason,
        "active_freeze_after": None,
        "verdict": "recorded",
    }, indent=1))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
