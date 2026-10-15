#!/usr/bin/env python3
"""
---
uid: f0157a0d3671
title: precompact-snapshot — Tool
name: precompact-snapshot
type: tool
status: active
owner: talos
domain: "Write the machine-knowable half of a transfer the moment compaction is imminent, not after. Fired from the PreCompact hook wired in .claude/settings.json (talos, 2026-09-07, at Mike's direct word); this file is the standalone CLI the hook calls, resolving its own agent slug from .tropo/flags/resident.json since the hook command is written once and cannot know that ahead of time. Never births, retires, writes lineage, or touches the network."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-precompact-snapshot.py [--agent <slug>] [--generation GEN] [--activation-run PATH] [--trigger manual|auto] [--studio PATH] [--json]"
script_path: vault/tools/tropo-precompact-snapshot.py
belt: true
belt_moment: boot and recover
belt_invocation: "python3 vault/tools/tropo-precompact-snapshot.py"
belt_example: "python3 vault/tools/tropo-precompact-snapshot.py --agent talos --trigger auto"
input:
  type: object
  properties:
    agent:
      type: string
      description: "Agent slug to snapshot. Optional with an observed session binding. The native hook supplies session_id and cwd; resident markers never establish caller identity."
    trigger:
      type: string
      description: "manual | auto | unknown — read from the PreCompact hook's own stdin JSON (session_id/transcript_path/cwd/hook_event_name/trigger/custom_instructions), recorded not interpreted. --trigger overrides this for manual testing; the real hook invocation pipes stdin and never passes the flag."
    json:
      type: boolean
      description: "Also print the snapshot to stdout as JSON."
destructive: false
audit_required: false
writes_scope:
  - playbook-runs/*/continuation/precompact-snapshot.json
governance_category: lifecycle
description: "f015fcaf29b9 item 5. Writes agents/<slug>/.tropo-capsule/workspace/precompact-snapshot.json: identity card, git state (local reads only — no fetch), recent self-attributed commits, every open reply_required id (local event union, no fetch), any pipeline-run this agent is the most recent actor on with its current step, and origin-watch state (honestly recorded as unknowable — watches are ephemeral background processes with no persistent record; see WAKE-DISCIPLINE.md). tropo-compact-continue.py reads this back and prints it FIRST, before re-deriving fresh truth, so the next boot can see the delta between what this session knew at compaction and what changed since. Deliberately network-free and best-effort: a hook that can time out or whose exit code besides 2 never blocks compaction must not gate on git fetch or a heavy drain, and a partial snapshot beats none — every section degrades to a recorded reason rather than raising."
domain_tags:
  - compact-continue
  - precompact
  - re-anchor
  - lifecycle
  - same-session
trigger_description: "Called by the PreCompact hook wired in .claude/settings.json, once per compaction, for both manual (/compact, /clear) and automatic (context-limit) triggers — verified against the Claude Code hooks docs directly (both before this tool was built and again before the hook was wired): PreCompact fires reliably in both cases, receives {session_id, transcript_path, cwd, hook_event_name, trigger: manual|auto, custom_instructions} on stdin (this tool reads it, bounded by select() so a manual run missing stdin can never hang), and its output cannot steer the compaction summary or reach the model at all, block or no block (a hard architectural boundary, not a gap in this tool) — hence writing beside the summary rather than attempting to ride into it. Also runnable by hand for a rehearsal or a manual pre-compact checkpoint, with --agent/--trigger overriding resident.json/stdin."
created: 2026-09-07
created_by: talos-t64
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: ship
refs:
  - d5f8fe55
  - f015fcaf29b9
  - 4d5ff95d
tags:
  - tool
  - cli
  - precompact
  - lifecycle
subsystem_hub:
  - 8dd772a0
---
"""

from __future__ import annotations

"""precompact-snapshot — f015fcaf29b9 item 5.

WHY THIS EXISTS. Two independent compactions on 2026-09-06 lost context at
exactly the moment nothing was watching: the agent's own working memory of
what it was mid-doing (an open reply_required thread, a pipeline step it had
started) evaporated with the context window, and nothing on disk had
captured it. compact-continue (4d5ff95d) re-derives FRESH truth on the next
boot, and does it well — but "fresh" is not "what this session knew right
before it lost its memory". A hard crash, a long gap before the next boot, or
simply wanting to see the delta all need that earlier snapshot to exist.

WHY NETWORK-FREE, DELIBERATELY, UNLIKE compact-continue. This tool is called
from a hook that fires synchronously before compaction proceeds. Per the
Claude Code hooks contract (verified before building this, not assumed):
exit code 2 blocks compaction, anything else does not, and hook output
cannot influence the summary regardless of exit code. A slow or hanging
`git fetch` inside a hook risks eating the hook's timeout budget for zero
benefit -- remote truth is safely recoverable at the NEXT boot regardless,
which is exactly when compact-continue already fetches. What this tool
captures is precisely the LOCAL, in-session state that boot cannot
reconstruct any other way. Every section is best-effort: a failure in one
degrades that section with a recorded reason and never raises past main().

WHAT THIS DOES NOT DO. It does not decide the hook is CORRECT to fire, does
not touch the network, does not write lineage, does not birth or retire, and
does not attempt to influence the compaction summary -- verified as
architecturally impossible before this was designed, so the snapshot sits
BESIDE the summary as a file compact-continue reads back, not inside it.
"""

import argparse
import importlib.util
import json
import re
import select
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

TOOL_UID = "f0157a0d3671"
TOOLS_DIR = Path(__file__).resolve().parent

# Pipeline-run scan bound: this is a best-effort "which run were you touching"
# lookup, not an index. Capped so a studio with thousands of historical runs
# cannot turn a hook-fired tool into a slow directory walk.
PIPELINE_RUN_SCAN_LIMIT = 60
RECENT_COMMIT_LIMIT = 8
#: How recent this generation's last action in a run must be for the run to read CURRENT
#: (v1.102 C3, f01507b9f314 AC5). One named constant; older is history.
PIPELINE_CURRENT_MAX_AGE_HOURS = 24

# --------------------------------------------------------------------------- #
# The attempt record (f015cdfd8a8a AC3)                                        #
#                                                                              #
# Until this existed, three different states left the SAME evidence on disk —  #
# nothing:                                                                     #
#                                                                              #
#   1. the hook never fired at all (no PreCompact mechanism, or it was not     #
#      wired) — argus-A179's continuation on 2026-09-13, six days after the    #
#      hook went live, has no snapshot and nothing anywhere says why;          #
#   2. the hook fired and this tool degraded (main() below has always caught   #
#      everything and returned 0, by design — it must never block a           #
#      compaction — and it said so only on stderr, which no one reads later);  #
#   3. the hook fired, succeeded, and captured nothing worth having.           #
#                                                                              #
# A reader cannot tell those apart from an absent file, and the agent doing    #
# the reading is precisely the one with no memory to check the answer          #
# against. So the attempt writes its own record, before it can fail.           #
#                                                                              #
# HOME: the activation run's continuation directory, and THERE IS NO SECOND
# ONE. An earlier cut added a studio-level fallback for the case where no
# target resolves; it carried a caller-supplied agent slug onto a shared log
# and broke the invariant that a mismatched invocation writes nothing
# (talos-t87's red on test_observer_clone_root). Where no target resolves
# there is no attributable home, and inventing one is worse than silence.
# The ruled home, per metis-g139's item 2, is the run's continuation dir —     #
# metis-g139's ruling on this spec's open item 2, because that is the surface  #
# recovery already reads. The studio-level fallback below exists for the ONE   #
# case that ruling cannot cover: the target could not be resolved, so there is #
# no run directory to write into. The two are disjoint by construction (the    #
# run record is written once a target exists; the fallback only when none      #
# does), and recovery reads both — never one as a substitute for the other.    #
# --------------------------------------------------------------------------- #
ATTEMPT_FILENAME = "precompact-attempt.json"


def resolve_studio_root(explicit: Optional[str] = None) -> Path:
    if explicit:
        root = Path(explicit).resolve()
        if not (root / "agents").is_dir():
            raise SystemExit(f"REFUSED: {root} has no agents/ — not a Studio root")
        return root
    here = Path(__file__).resolve()
    for candidate in [here.parent.parent.parent] + list(here.parents):
        if (candidate / "agents").is_dir() and (candidate / "vault").is_dir():
            return candidate
    raise SystemExit("REFUSED: could not resolve Studio root from this file's location")


def _load_sibling(root: Path, filename: str, module_name: str):
    """Dynamically load a hyphenated sibling tool for its pure functions.
    One implementation of each fact (identity resolution, git state shape,
    the unanswered-reply scan) rather than a second copy that can drift from
    the one compact-continue and check-events already got right."""
    path = root / "vault" / "tools" / filename
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _run(args: list, cwd: Path, timeout: int = 15) -> subprocess.CompletedProcess:
    """Same no-shell discipline as compact-continue: argument arrays only,
    short timeouts (this tool must return fast from inside a hook)."""
    try:
        return subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# Git state — LOCAL READS ONLY, no fetch (see module docstring for why)         #
# --------------------------------------------------------------------------- #

def local_git_state(root: Path) -> dict:
    state: dict[str, Any] = {
        "fetched": False,
        "note": "no git fetch — precompact must return fast; origin/main here "
                "is whatever the last fetch (by any process) left on disk, "
                "not necessarily current. compact-continue fetches fresh.",
        "branch": None,
        "remote": None,
        "local_sha": None,
        "remote_sha_last_known": None,
        "ahead": None,
        "behind": None,
        "dirty_tracked": [],
        "untracked": [],
    }
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root)
    if branch.returncode == 0:
        state["branch"] = branch.stdout.strip()
    remote_url = _run(["git", "remote", "get-url", "origin"], root)
    if remote_url.returncode == 0:
        state["remote"] = remote_url.stdout.strip()
    local = _run(["git", "rev-parse", "HEAD"], root)
    if local.returncode == 0:
        state["local_sha"] = local.stdout.strip()
    # origin/main as last recorded locally — a stale read is a KNOWN stale
    # read (the field name says so), not a silent wrong answer.
    remote = _run(["git", "rev-parse", "origin/main"], root)
    if remote.returncode == 0:
        state["remote_sha_last_known"] = remote.stdout.strip()
        counts = _run(
            ["git", "rev-list", "--left-right", "--count", "origin/main...HEAD"], root
        )
        if counts.returncode == 0:
            parts = counts.stdout.split()
            if len(parts) == 2:
                state["behind"], state["ahead"] = int(parts[0]), int(parts[1])
    status = _run(["git", "status", "--porcelain"], root)
    if status.returncode == 0:
        for line in status.stdout.splitlines():
            if not line.strip():
                continue
            if line.startswith("??"):
                state["untracked"].append(line[3:])
            else:
                state["dirty_tracked"].append(line[3:].strip() or line[2:].strip())
    return state


# --------------------------------------------------------------------------- #
# Open reply_required — local event union, no fetch                            #
# --------------------------------------------------------------------------- #

def open_reply_required(root: Path, slug: str, check_events_mod) -> dict:
    result: dict[str, Any] = {
        "resolved": False,
        "party_uid": None,
        "agent_root_uid": None,
        "count": 0,
        "ids": [],
        "note": "local event union only, no fetch — may miss anything another "
                "machine pushed since this session's own last drain",
    }
    if check_events_mod is None:
        result["note"] = "tropo-check-events.py not found; section skipped"
        return result
    try:
        party_uid, agent_root_uid = check_events_mod.resolve_identity(slug)
    except SystemExit:
        result["note"] = f"could not resolve identity for {slug!r}"
        return result
    result["resolved"] = True
    result["party_uid"] = party_uid
    result["agent_root_uid"] = agent_root_uid
    try:
        unanswered = check_events_mod.scan_unanswered_rr(party_uid, agent_root_uid)
    except Exception as exc:  # noqa: BLE001 — best-effort section, never raise past main()
        result["note"] = f"scan failed: {exc}"[:300]
        return result
    result["count"] = len(unanswered)
    for event in unanswered[:20]:
        data = event.get("data") or {}
        result["ids"].append({
            "id": event.get("id", ""),
            "from": data.get("from", ""),
            "headline": str(data.get("headline") or "")[:120],
        })
    return result


# --------------------------------------------------------------------------- #
# Pipeline work — best-effort: which run was this agent most recently touching #
# --------------------------------------------------------------------------- #

def _parse_ts(value) -> Optional[datetime]:
    """A run row's stamp in UTC, or None. A date-only stamp is the start of its UTC day."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _born(root: Path, slug: str, generation: Optional[str]) -> dict:
    """The live generation's born row, through compact-continue's ONE born-row reader (the
    sibling import this tool already uses for the identity card), never a second reader."""
    compact_mod = _load_sibling(root, "tropo-compact-continue.py", "compact_continue_for_born")
    if compact_mod is None:
        return {"known": False, "born_at": None, "born_at_text": None, "date_only": False,
                "why": "tropo-compact-continue.py not found; born_at unknown"}
    return compact_mod.born_row(root, slug, generation)


def current_pipeline_work(root: Path, slug: str, generation: Optional[str], *,
                          born: Optional[dict] = None) -> dict:
    """Which pipeline run this generation is working, bounded (v1.102 C3, f01507b9f314 AC5).

    A run is CURRENT only when this agent's last action in it came after this generation's
    born_at AND within PIPELINE_CURRENT_MAX_AGE_HOURS. `resolved` means a current run and
    nothing else. When runs name the agent but none is current, `history` names the one
    with the agent's NEWEST action (never the most recently modified file) with its age and
    the bound it failed. Every candidate is read: the scan never stops at the first run by
    mtime, because another actor's newer write can put a predecessor's run ahead of the one
    this generation acted on an hour ago. T96, born 2026-09-27T17:05Z, was reported working
    dev-pipeline-f015d20e9bf8, last acted 2026-09-26T14:00Z; that is history.
    """
    result: dict[str, Any] = {
        "resolved": False,
        "run_folder": None,
        "run_status": None,
        "current_step": None,
        "eligible_steps": [],
        "last_actor_event_ts": None,
        "history": None,
        "born_at": None,
        "max_age_hours": PIPELINE_CURRENT_MAX_AGE_HOURS,
        "note": "best-effort: runs naming this agent's slug or slug-generation as actor in "
                "their own recent rows, scanned local-only and bounded — not an index; "
                f"current means acted on after this generation's born_at and within "
                f"{PIPELINE_CURRENT_MAX_AGE_HOURS} h",
    }
    born = born if born is not None else _born(root, slug, generation)
    result["born_at"] = {"at": born.get("born_at_text"), "known": bool(born.get("known")),
                         "date_only": bool(born.get("date_only")), "why": born.get("why")}
    runs_dir = root / "vault" / "pipeline-runs"
    if not runs_dir.is_dir():
        result["note"] = "no vault/pipeline-runs/ directory"
        return result
    candidates = sorted(
        (p for p in runs_dir.iterdir() if p.is_dir()),
        key=lambda p: (p / "run.jsonl").stat().st_mtime
        if (p / "run.jsonl").is_file() else 0,
        reverse=True,
    )[:PIPELINE_RUN_SCAN_LIMIT]
    slug_l = slug.lower()
    gen_actor = f"{slug_l}-{generation.lower()}" if generation else None
    now = datetime.now(timezone.utc)
    born_at = born.get("born_at") if born.get("known") else None
    named: list = []
    for run_dir in candidates:
        journal = run_dir / "run.jsonl"
        if not journal.is_file():
            continue
        last_match_ts = None
        try:
            lines = journal.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines[-200:]:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            actor = str(row.get("actor") or "").lower()
            if actor == slug_l or (gen_actor and actor == gen_actor):
                last_match_ts = row.get("ts") or row.get("timestamp") or last_match_ts
        if last_match_ts is None:
            continue
        stamp = _parse_ts(last_match_ts)
        age = round((now - stamp).total_seconds() / 3600, 1) if stamp else None
        if born_at is None:
            bound = "this generation's born_at is unknown, so no run reads current"
        elif stamp is None:
            bound = f"its last action's stamp {last_match_ts!r} does not parse"
        elif stamp < born_at:
            bound = f"acted before this generation's born_at ({born.get('born_at_text')})"
        elif age > PIPELINE_CURRENT_MAX_AGE_HOURS:
            bound = f"acted more than {PIPELINE_CURRENT_MAX_AGE_HOURS} h ago"
        else:
            bound = None
        named.append({"run_dir": run_dir, "ts": last_match_ts, "stamp": stamp, "age": age,
                      "bound": bound})
    if not named:
        result["note"] += "; no run in the scanned set names this agent as actor"
        return result
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    current = [c for c in named if c["bound"] is None]
    if not current:
        newest = max(named, key=lambda c: c["stamp"] or oldest)
        result["history"] = {"run_folder": str(newest["run_dir"].relative_to(root)),
                             "last_actor_event_ts": newest["ts"], "age_hours": newest["age"],
                             "bound": newest["bound"]}
        result["note"] += (f"; {len(named)} run(s) name this agent and none is current: the "
                           f"newest action is history")
        return result
    chosen = max(current, key=lambda c: c["stamp"] or oldest)
    state_path = chosen["run_dir"] / "run.state.json"
    state: dict = {}
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            state = {}
    result.update({
        "resolved": True,
        "run_folder": str(chosen["run_dir"].relative_to(root)),
        "run_status": state.get("run_status"),
        "current_step": state.get("current_step"),
        "eligible_steps": state.get("eligible_steps") or [],
        "last_actor_event_ts": chosen["ts"],
    })
    return result


def origin_watch_state() -> dict:
    return {
        "resolved": False,
        "note": "not observable from disk by design — an origin watch (per "
                "WAKE-DISCIPLINE.md) is an ephemeral background process this "
                "session started; the doctrine keeps no persistent record of "
                "one being armed. Honest absence, not a missing feature.",
    }


sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import lifecycle_target as targets


def build_snapshot(root: Path, slug: str, trigger: str, target_identity) -> dict:
    compact_mod = _load_sibling(
        root, "tropo-compact-continue.py", "compact_continue_for_snapshot")
    check_events_mod = _load_sibling(
        root, "tropo-check-events.py", "check_events_for_snapshot")

    generation = None
    identity: dict = {"note": "tropo-compact-continue.py not found; identity "
                               "card unavailable"}
    if compact_mod is not None:
        try:
            live = target_identity
            generation = str(live.get("gen") or "") or None
            identity = compact_mod.identity_card(root, slug, live)
        except Exception as exc:  # noqa: BLE001 — best-effort, never raise
            identity = {"note": f"identity resolution failed: {exc}"[:300]}

    recent_commits: list = []
    if compact_mod is not None and generation:
        try:
            recent_commits = compact_mod.recent_commits(
                root, slug, generation, limit=RECENT_COMMIT_LIMIT)
        except Exception as exc:  # noqa: BLE001
            recent_commits = [{"error": f"recent_commits failed: {exc}"[:300]}]

    snapshot = {
        "written_by": "tropo-precompact-snapshot.py",
        "tool_uid": TOOL_UID,
        "written_at": _now(),
        "agent": slug,
        "generation": target_identity["gen"],
        "identity_basis": target_identity["identity_basis"],
        "latest_generation": target_identity["latest_generation"],
        "activation_run": target_identity["activation_run"]["path"],
        "activation_run_uid": target_identity["activation_run"]["run_uid"],
        "run_identity_hash": target_identity["activation_run"]["run_identity_hash"],
        "trigger": trigger,
        "identity": identity,
        "git": local_git_state(root),
        "recent_commits": recent_commits,
        "open_reply_required": open_reply_required(root, slug, check_events_mod),
        "pipeline_work": current_pipeline_work(root, slug, generation),
        "origin_watch": origin_watch_state(),
    }
    return snapshot


def write_snapshot(root: Path, slug: str, snapshot: dict) -> Path:
    identity = targets.resolve(root, slug, snapshot['generation'], snapshot['activation_run'],
                               recovery=True, completed=False)
    with targets.lifecycle_lock(root, slug):
        identity = targets.resolve(root, slug, snapshot['generation'], snapshot['activation_run'],
                                   recovery=True, completed=False)
        directory = root / identity['activation_run']['path'] / 'continuation'
        with targets.file_lock(directory / 'recovery.lock'):
            if (snapshot['activation_run_uid'] != identity['activation_run']['run_uid'] or
                    snapshot['run_identity_hash'] != identity['activation_run']['run_identity_hash']):
                raise targets.TargetError('snapshot activation identity changed')
            target = directory / 'precompact-snapshot.json'
            targets.atomic_write(target, json.dumps(snapshot, indent=2, sort_keys=True) + '\n')
    return target


def sections_resolved(snapshot: dict) -> dict:
    """Which of the snapshot's five best-effort sections actually resolved.

    This is what makes "succeeded and is empty" a distinguishable third state
    rather than a guess. Every section in this tool degrades to a recorded
    reason instead of raising, which is correct for a hook — but it means a
    snapshot file existing is NOT evidence that it carries anything. A reader
    with no memory cannot tell a rich capture from a hollow one by presence.
    """
    identity = snapshot.get("identity") or {}
    rr = snapshot.get("open_reply_required") or {}
    pipeline = snapshot.get("pipeline_work") or {}
    git = snapshot.get("git") or {}
    resolved = {
        # An identity card that is only a `note` is a degraded section; a real
        # one carries the party uid recovery needs to emit anything at all.
        "identity": bool(identity.get("party_uid")),
        "git": bool(git.get("local_sha")),
        "recent_commits": bool(snapshot.get("recent_commits")),
        "open_reply_required": bool(rr.get("resolved")),
        "pipeline_work": bool(pipeline.get("resolved")),
    }
    return {
        "resolved": resolved,
        "count": sum(1 for ok in resolved.values() if ok),
        "of": len(resolved),
        # origin_watch is excluded on purpose: it is honestly unknowable from
        # disk (see origin_watch_state), so counting it would make every
        # snapshot look one section poorer than it is.
        "note": "origin_watch excluded — unknowable from disk by design",
    }


def clear_attempt(root: Optional[Path], identity: Optional[dict]) -> None:
    """Remove the in-progress record once the snapshot exists. Never raises."""
    try:
        if root is None or identity is None:
            return
        run_path = (identity.get("activation_run") or {}).get("path")
        if run_path:
            (Path(root) / run_path / "continuation" / ATTEMPT_FILENAME).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 — a cleanup may never break a hook
        return


def record_attempt(root: Optional[Path], identity: Optional[dict], slug: Optional[str],
                   trigger: str, outcome: str, *, reason: Optional[str] = None,
                   snapshot_path: Optional[str] = None,
                   sections: Optional[dict] = None) -> None:
    """Record that a capture was ATTEMPTED, whatever became of it.

    Never raises. This runs inside a PreCompact hook, and a tool whose whole
    contract is "must never block a compaction" cannot acquire a new way to
    fail while recording that it failed. Every path here is wrapped; a lost
    attempt record costs a reader one distinguishable state, which is strictly
    better than costing the agent its compaction.

    `outcome` is one of: in-progress | succeeded | failed.
    "in-progress" left behind on disk is itself meaningful — it means this
    process died between resolving a target and finishing, which no exception
    handler could have caught.
    """
    record = {
        "written_by": "tropo-precompact-snapshot.py",
        "tool_uid": TOOL_UID,
        "attempted_at": _now(),
        "agent": slug,
        "trigger": trigger,
        "outcome": outcome,
        "reason": (str(reason)[:500] if reason is not None else None),
        "snapshot_path": snapshot_path,
        "sections": sections,
    }
    try:
        if root is None:
            return
        if identity is not None:
            run_path = (identity.get("activation_run") or {}).get("path")
            if run_path:
                record["activation_run"] = run_path
                record["activation_run_uid"] = (
                    identity.get("activation_run") or {}).get("run_uid")
                directory = Path(root) / run_path / "continuation"
                directory.mkdir(parents=True, exist_ok=True)
                targets.atomic_write(
                    directory / ATTEMPT_FILENAME,
                    json.dumps(record, indent=2, sort_keys=True) + "\n")
                return
        # NO RESOLVABLE TARGET: NOTHING IS WRITTEN, and that is a deliberate
        # reversal. An earlier version appended to a studio-level log here so
        # the attempt was never lost. Two things were wrong with it, and
        # talos-t87's red on test_observer_clone_root_f015eb7acf96 surfaced
        # both:
        #
        #   1. THE ATTRIBUTION WAS CALLER-CONTROLLED. The row carried `agent`
        #      straight from --agent, unverified, on a SHARED log — so any
        #      caller could write rows attributed to another agent. "A
        #      provenance field a caller can supply is a gate defended with a
        #      caller-controlled value."
        #   2. IT BROKE A REAL INVARIANT. An invocation whose session/root does
        #      not match is required to write NOTHING (`refuse_without_writes`,
        #      10 cases). Turning that into a write was a behaviour change
        #      nobody asked for, hidden inside a fix about honest absence.
        #
        # AC3 is untouched by this: the state it measures is a capture that had
        # a resolvable run and still produced no snapshot — A179's case
        # exactly. Where no target resolves there is no attributable home, and
        # inventing one is worse than the silence.
        return
    except Exception:  # noqa: BLE001 — see docstring; recording must never raise
        return


def render_human(snapshot: dict, target: Path) -> str:
    git = snapshot.get("git") or {}
    rr = snapshot.get("open_reply_required") or {}
    pipe = snapshot.get("pipeline_work") or {}
    lines = [
        f"precompact-snapshot: {snapshot.get('agent')} "
        f"{snapshot.get('generation') or '?'} — written {snapshot.get('written_at')} "
        f"(trigger={snapshot.get('trigger')})",
        f"  -> {target}",
        f"  git: branch {git.get('branch')} | dirty {len(git.get('dirty_tracked', []))} "
        f"tracked, {len(git.get('untracked', []))} untracked | "
        f"ahead {git.get('ahead')} behind {git.get('behind')} (last-known origin)",
        f"  open reply_required: {rr.get('count', 0)}",
        f"  pipeline work: "
        + (f"{pipe.get('run_folder')} step={pipe.get('current_step')}"
           if pipe.get("resolved") else "none found"),
    ]
    return "\n".join(lines)


def _resolve_resident_agent(root: Path) -> str:
    """The real PreCompact hook command is written once in settings.json and
    fires unattended -- it cannot know ahead of time which agent slug is
    resident in this clone (that changes across births/retirements). Read
    the same marker the boot topology already maintains for exactly this
    (WAKE-DISCIPLINE v1.2.0 one-agent-one-clone) rather than hardcode a slug
    into the hook command, which would go silently wrong the day this clone's
    resident agent changes. Raises on any failure -- caught by main()'s
    existing degrade-and-exit-0 handling, same as every other setup failure.
    """
    flag_path = root / ".tropo" / "flags" / "resident.json"
    data = json.loads(flag_path.read_text(encoding="utf-8"))
    slug = data.get("agent")
    if not slug or not isinstance(slug, str):
        raise ValueError(f"{flag_path} names no usable 'agent' field")
    return slug


def _read_stdin_hook_payload() -> dict:
    """Best-effort read of the PreCompact hook's own stdin JSON contract:
    {session_id, transcript_path, cwd, hook_event_name, trigger,
    custom_instructions}. A real hook invocation always pipes this and
    closes stdin immediately; a manual/test invocation may leave stdin
    open with nothing arriving. select() bounds the wait so a bare manual
    run can never hang -- this must never be the reason a hook is slow.
    Degrades to {} on anything but a clean parse: not-ready, empty, bad
    JSON, or a non-object payload.
    """
    try:
        if sys.stdin.isatty():
            return {}
        ready, _, _ = select.select([sys.stdin], [], [], 0.2)
        if not ready:
            return {}
        raw = sys.stdin.read()
        if not raw.strip():
            return {}
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Write the machine-knowable half of a transfer, the moment "
            "compaction is imminent. Never births, retires, or touches the "
            "network. Always exits 0 — this tool must never be the reason a "
            "PreCompact hook blocks compaction."
        )
    )
    parser.add_argument(
        "--agent", default=None,
        help="agent slug. Optional -- defaults to the resident agent named "
             "in .tropo/flags/resident.json. The real hook invocation never "
             "passes this: the command is written once in settings.json and "
             "has no way to know ahead of time which agent is resident.")
    parser.add_argument(
        "--trigger", default=None, choices=["manual", "auto", "unknown"],
        help="override the trigger instead of reading it from the hook's "
             "own stdin JSON (manual testing only -- a real hook invocation "
             "never passes this either, it pipes stdin)")
    parser.add_argument("--generation")
    parser.add_argument("--activation-run")
    parser.add_argument("--studio", default=None, help="studio root (default: auto)")
    parser.add_argument("--json", action="store_true",
                        help="also print the snapshot to stdout as JSON")
    args = parser.parse_args(argv)

    hook_payload = _read_stdin_hook_payload()

    # Resolved OUTSIDE the try so the failure handler can still name them.
    # The trigger in particular is knowable before anything can go wrong, and
    # "an auto-compaction was attempted and the capture died" is a materially
    # different thing for a reader to learn than "something happened".
    root: Optional[Path] = None
    identity: Optional[dict] = None
    agent_slug: Optional[str] = (args.agent or "").strip().lower() or None
    trigger = args.trigger or hook_payload.get("trigger") or "unknown"
    if trigger not in ("manual", "auto", "unknown"):
        trigger = "unknown"

    try:
        root = resolve_studio_root(args.studio)
        root = targets.native_work_root(root, hook_payload or None, args.agent)
        identity = targets.resolve(root, args.agent, args.generation, args.activation_run,
                                   recovery=True, completed=False, payload=hook_payload or None)
        agent_slug = identity['agent'].strip().lower()
        # The attempt is on disk BEFORE the capture runs. Everything below this
        # line can fail; none of it can erase the fact that it was tried.
        record_attempt(root, identity, agent_slug, trigger, "in-progress")
        snapshot = build_snapshot(root, agent_slug, trigger, identity)
        sections = sections_resolved(snapshot)
        snapshot["sections"] = sections
        target = write_snapshot(root, agent_slug, snapshot)
        # SUCCESS CLEARS THE ATTEMPT RECORD rather than overwriting it with a
        # "succeeded" row, and the reasoning is worth keeping: on the success
        # path the SNAPSHOT ITSELF is the evidence, so a second file beside it
        # says nothing the first does not. Leaving one there doubled the writes
        # in a hook's hot path and added a file to a run directory that
        # talos-t87's suite quite correctly asserts the exact contents of.
        #
        # The in-progress write above still earns its place: it is the only
        # thing that survives a HARD KILL between resolving the target and
        # finishing the capture, which no exception handler can catch. An
        # in-progress record left on disk means exactly that, and AC3's three
        # states are unaffected — absent snapshot + attempt = attempted-failed,
        # absent both = never-attempted, snapshot present = succeeded.
        clear_attempt(root, identity)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — never block a hook, not even
        # on the SystemExit resolve_studio_root raises when a studio root
        # can't be found -- this tool's contract is stricter than that
        # shared helper's own callers, so it degrades here rather than
        # letting a bare SystemExit escape main() with a non-zero code.
        record_attempt(root, identity, agent_slug, trigger, "failed", reason=exc)
        # TRUTHFUL EITHER WAY. The attempt is only recorded when a target
        # resolved; with no target this wrote nothing, and saying otherwise
        # would be the confident-wrong-answer this whole contract forbids —
        # inside its own failure handler.
        recorded = identity is not None
        print(
            "precompact-snapshot: degraded, wrote nothing"
            + (" except the ATTEMPT, so recovery can tell this from a hook that "
               "never fired" if recorded else " (no resolvable target to record against)")
            + f" ({exc})",
            file=sys.stderr,
        )
        return 0

    if args.json:
        print(json.dumps(snapshot, indent=2, sort_keys=True))
    else:
        print(render_human(snapshot, target))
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
