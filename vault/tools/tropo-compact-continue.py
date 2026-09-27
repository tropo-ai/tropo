#!/usr/bin/env python3
"""
---
uid: 4d5ff95d
title: compact-continue — Tool
name: compact-continue
type: tool
status: active
owner: talos
domain: "Same-session re-anchor after context compaction: validate live identity, fetch, drain, report debts and work state, broadcast once. Never births, retires, or writes lineage."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-compact-continue.py --agent <slug> [--generation GEN] [--activation-run PATH] [--json] [--studio PATH] [--attest|--bind-session]"
script_path: vault/tools/tropo-compact-continue.py
belt: true
belt_invocation: "python3 vault/tools/tropo-compact-continue.py --agent <slug>"
belt_example: "python3 vault/tools/tropo-compact-continue.py --agent talos"
input:
  type: object
  properties:
    agent:
      type: string
      description: "Agent slug whose live generation is continuing (required)."
    json:
      type: boolean
      description: "Emit the re-anchor packet as JSON instead of the human report."
destructive: false
audit_required: false
writes_scope:
  - playbook-runs/*/continuation/**
  - .tropo/flags/lifecycle-locks/**
  - vault/events/**
governance_category: lifecycle
description: "One-command same-generation recovery after a context compaction. Resolves an explicit generation or observed Claude session binding against lineage and its exact completed activation run, fetches before draining events, and prints the identity card (party uid, root uid, unified entry, sleeve, clone, remote, branch, git discipline, the correlationid emit shape) plus the machine-derived ordered read list with the not-to-read rollback files named beside it (f015fcaf29b9 items 2+4). The re-anchor broadcast is HELD until --attest: the continuation run reports NOT re-anchored with N reads outstanding, and only the attest gesture — after the reads, with real per-source fingerprints written to the activation file refresh_state() reads — emits it (item 3). It has no path to born and writes no lineage."
domain_tags:
  - compact-continue
  - re-anchor
  - lifecycle
  - same-session
trigger_description: "Reach for this the moment a session was compacted or an agent cannot remember completing boot. Run it BEFORE any other work and never run born: born mints a phantom successor for a session that is still alive. Also correct when an imminent auto-compact warning appears — context pressure routes here, not to retirement."
created: 2026-08-12
created_by: talos-t41
modified: 2026-09-07
modified_by: vela-v79
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: ship
refs:
  - d5f8fe55
  - 408c158c
tags:
  - tool
  - cli
  - compact-continue
  - lifecycle
subsystem_hub:
  - 8dd772a0
---
"""

from __future__ import annotations

"""Compact-Continue Phase 1 — same-session re-anchor (dev-spec d5f8fe55).

    Continue means this same agent session keeps going. Nothing is born,
    retired, or added to permanent lineage.

The tool does not detect compaction. A harness trigger or a human says the
session was compacted; this validates that request against lineage and the
exact completed activation run, then re-establishes repository and event truth.

Deliberate absences, each one a named risk in the spec:

* no import, subprocess, string, or fallback path to ``born`` — a phantom
  successor for a live session is the P0 this feature exists to prevent;
* no worktree mutation anywhere in the call graph: fetch is the only Git write,
  and it writes only to ``.git``;
* no shell. Every subprocess is an argument array, because commit subjects are
  attacker-shaped data (``99b17d16`` carries backticks) and must render as text;
* no boot replay, milestone, memory append, or agent-voice edit.
"""

import shlex
import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

TOOL_UID = "4d5ff95d"
DEV_SPEC_UID = "d5f8fe55"

# THE ONE CANONICAL TRIGGER. Copied byte-for-byte into every live and shipped
# harness surface; the validator compares against this constant, so a reworded
# copy is a build failure rather than a surface that quietly stops working.
TRIGGER_LINE = (
    "If this agent session was compacted or auto-compacted, or you no longer "
    "remember completing boot, do not activate and never run `born`. Run "
    "`python3 vault/tools/tropo-compact-continue.py --agent <slug>` before any other work."
)
# "or resumed" left this sentence 2026-09-10 at Mike's word (metis-g130). A resume
# replays the transcript; the agent remembers boot and needs a fetch, which the
# SessionStart resume hook already does. Only a compaction discards context, and
# Claude Code fires SessionStart(compact) for manual and auto compaction alike.
# Wiring the trigger to `resume` made every idle-and-return in a cloud session run
# a false re-anchor and broadcast "compacted" to the crew when nothing was.

# Every surface that must carry TRIGGER_LINE, and what kind of copy it is.
#
# This list is the coverage contract the validator reads: a harness that gains a
# surface and does not appear here is invisible to the gate, so the list lives
# beside the trigger it distributes rather than in the validator.
#
#   markdown — the line appears as prose or a blockquote in the document;
#   json     — the line appears inside a hook command/instruction string.
# A mapping adds an explicit customer presence rule; strings stay required in
# every mode. Source validation requires ALL declared surfaces. The two local
# boot derivations are intentionally excluded by KERNEL_EXCLUDE_PATTERNS; the
# Codex hook is installed Studio config, not a shipped template. In a customer
# box these three are checked when present, without claiming installation or
# a real harness encounter. Required shipped front doors remain mandatory.
TRIGGER_SURFACES: dict = {
    # Live Argo surfaces (dogfood).
    "CLAUDE.md": "markdown",
    "AGENTS.md": "markdown",
    "START-TROPO.md": "markdown",
    "GEMINI.md": "markdown",
    ".claude/settings.json": "json",
    ".gemini/settings.json": "json",
    # Shipped templates — the canonical sources recipients receive.
    "vault/templates/root-docs/CLAUDE.md": "markdown",
    "vault/templates/root-docs/AGENTS.md": "markdown",
    "vault/templates/root-docs/START-TROPO.md": "markdown",
    "vault/templates/root-docs/GEMINI.md": "markdown",
    "vault/templates/ide-configs/.cursorrules": "markdown",
    "vault/templates/harness-configs/.claude/settings.json": "json",
    "vault/templates/harness-configs/.gemini/settings.json": "json",
    # Kernel and doctrine copies (added 2026-09-10, metis-g130): the Architecture
    # Review recorded on 2026-09-07 that the kernel pointer carried a drifted copy
    # the gate could not see because it was not listed here. Every surface that
    # repeats the sentence is a reader of it.
    ".codex/hooks.json": {"kind": "json", "customer": "if-present"},
    ".tropo/boot-config.md": "markdown",
    ".tropo/boot-digest.md": {"kind": "markdown", "customer": "if-present"},
    ".tropo/boot-fast-path.md": {"kind": "markdown", "customer": "if-present"},
    ".tropo/playbooks/agent-activation.playbook.md": "markdown",
    ".tropo/playbooks/agent-retire.playbook.md": "markdown",
    "vault/playbooks/99341618.md": "markdown",
    "vault/playbooks/e2c7d185.md": "markdown",
}

# Wording that would route a compacted session into a new generation. A surface
# carrying the trigger AND one of these is worse than one carrying neither: it
# reads as permission.
COMPACT_TO_BORN_PATTERNS: tuple = (
    r"compact\w*[^.\n]{0,80}\brun\s+`?born`?",
    r"compact\w*[^.\n]{0,80}\blineage\.py\s+born",
    r"after\s+compaction[^.\n]{0,80}\bactivate\b",
)

JOURNAL_REL = Path(".tropo-studio") / "compact-continue"
RETIREMENT_PLAYBOOK = "vault/playbooks/e2c7d185.md"
EVENT_MECHANICS_POINTER = (
    "python3 vault/tools/tropo-check-events.py --as <slug>; reply with "
    "tropo-emit-event.py --subject <recipient-party-uid> --correlationid "
    "<their-event-id> --final|--not-final — a reply without --correlationid "
    "never closes the thread and the asker is told they were not answered"
)
RECENT_COMMIT_DEFAULT = 5
GEN_RE = re.compile(r"^[A-Za-z]+\d+$")


sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import lifecycle_target as targets


class ContinueRefusal(Exception):
    """A request that must not be answered with a continuation packet."""


@dataclass
class Packet:
    status: str = "continued"
    agent: str = ""
    generation: str = ""
    same_session: bool = False
    same_generation: bool = False
    continuation_uid: str = ""
    identity: dict = field(default_factory=dict)
    activation_run: dict = field(default_factory=dict)
    git: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)
    recent_commits: list = field(default_factory=list)
    refresh: dict = field(default_factory=dict)
    broadcast: str = "pending"
    lineage_written: bool = False
    read_list: list = field(default_factory=list)
    not_to_read: list = field(default_factory=list)
    reads_outstanding: int = 0
    snapshot: dict = field(default_factory=dict)
    # f015cdfd8a8a AC3: which of the four capture states this run is in, from
    # the attempt record, not inferred from the snapshot's absence.
    snapshot_state: dict = field(default_factory=dict)
    # f015cdfd8a8a AC1: the half the identity card never answered — not "who am
    # I" but "what was I doing". Sourced or named unavailable, never inferred.
    working_position: dict = field(default_factory=dict)
    # f015cdfd8a8a, the locker's addition: what this invocation wrote. A
    # read-shaped command that leaves a permanent journal row must say so.
    wrote: list = field(default_factory=list)
    pointers: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "agent": self.agent,
            "generation": self.generation,
            "same_session": self.same_session,
            "same_generation": self.same_generation,
            "continuation_uid": self.continuation_uid,
            "identity": self.identity,
            "activation_run": self.activation_run,
            "git": self.git,
            "events": self.events,
            "recent_commits": self.recent_commits,
            "refresh": self.refresh,
            "broadcast": self.broadcast,
            "lineage_written": self.lineage_written,
            "read_list": self.read_list,
            "not_to_read": self.not_to_read,
            "reads_outstanding": self.reads_outstanding,
            "snapshot": self.snapshot,
            "snapshot_state": self.snapshot_state,
            "working_position": self.working_position,
            "wrote": self.wrote,
            "pointers": self.pointers,
        }


# --------------------------------------------------------------------------- #
# Roots and processes                                                           #
# --------------------------------------------------------------------------- #

def resolve_studio_root(explicit: Optional[str] = None) -> Path:
    """Studio root from an explicit path, else the tree this tool lives in."""
    if explicit:
        root = Path(explicit).resolve()
    else:
        root = Path(__file__).resolve().parents[2]
    if not (root / "vault").is_dir():
        raise ContinueRefusal(f"not a Studio root (no vault/): {root}")
    return root


def run(args: list, cwd: Path, timeout: int = 120) -> subprocess.CompletedProcess:
    """Every subprocess in this tool. Argument array, shell=False, always."""
    return subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        shell=False,
        timeout=timeout,
    )


def _tool(root: Path, name: str) -> Path:
    return root / "vault" / "tools" / name


# --------------------------------------------------------------------------- #
# Identity — the half that must never guess                                     #
# --------------------------------------------------------------------------- #

def read_live_generation(root: Path, slug: str, generation=None, activation_run=None) -> dict:
    try:
        return targets.resolve(root, slug, generation, activation_run, recovery=True)
    except targets.TargetError as exc:
        raise ContinueRefusal(str(exc)) from exc


def find_activation_run(root, slug, generation, activation_run=None):
    try:
        return targets.activation(root, slug, generation, activation_run)
    except targets.TargetError as exc:
        raise ContinueRefusal(str(exc)) from exc


def recovery_path(root, identity, name):
    return root / identity['activation_run']['path'] / 'continuation' / name


def valid_artifact(data, identity):
    return (data.get('agent') == identity['agent'] and data.get('generation') == identity['gen']
            and data.get('activation_run_uid') == identity['activation_run']['run_uid']
            and data.get('run_identity_hash') == identity['activation_run']['run_identity_hash'])


# --------------------------------------------------------------------------- #
# Local continuation journal — operational crash state, never lineage           #
# --------------------------------------------------------------------------- #

def journal_path(root, slug, generation, activation=None):
    activation = activation or find_activation_run(root, slug, generation)
    return root / activation['path'] / 'continuation' / 'pending.json'


def acquire_lock(root, slug, generation, *, activation=None, timeout=10.0):
    activation = activation or find_activation_run(root, slug, generation)
    lock = targets.file_lock(root / activation['path'] / 'continuation' / 'recovery.lock')
    lock.__enter__()
    return lock


def release_lock(lock):
    lock.__exit__(None, None, None)


def load_or_open_journal(root, slug, generation, run_uid, activation=None):
    activation = activation or find_activation_run(root, slug, generation)
    path = journal_path(root, slug, generation, activation)
    if path.is_file():
        record = json.loads(path.read_text())
        if (record.get('agent') != slug or record.get('generation') != generation
                or record.get('activation_run_uid') != run_uid
                or record.get('run_identity_hash') != activation['run_identity_hash']
                or not record.get('continuation_uid')):
            raise ContinueRefusal('mismatched continuation journal')
        record['resumed'] = True
        return record
    return dict(continuation_uid=secrets.token_hex(16), agent=slug, generation=generation,
                activation_run_uid=run_uid, run_identity_hash=activation['run_identity_hash'],
                started=_now(), phases=[], resumed=False)


def save_journal(root, slug, generation, record, activation=None):
    targets.atomic_write(journal_path(root, slug, generation, activation),
                         json.dumps(record, indent=2, sort_keys=True) + '\n')


def clear_journal(root, slug, generation, activation=None):
    journal_path(root, slug, generation, activation).unlink(missing_ok=True)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# Repository truth — read-only                                                  #
# --------------------------------------------------------------------------- #

def git_state(root: Path) -> dict:
    """Fetch, then describe. No pull, merge, rebase, checkout, reset, or clean."""
    state: dict[str, Any] = {
        "fetch_status": "fetched",
        "fetch_error": "",
        "branch": "",
        "remote": "",
        "local_sha": "",
        "remote_sha": "",
        "ahead": None,
        "behind": None,
        "dirty_tracked": [],
        "untracked": [],
    }
    fetch = run(["git", "fetch", "origin"], root, timeout=180)
    if fetch.returncode != 0:
        state["fetch_status"] = "failed-local-only"
        state["fetch_error"] = (fetch.stderr or fetch.stdout).strip()[:400]

    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], root)
    remote_url = run(["git", "remote", "get-url", "origin"], root)
    if remote_url.returncode == 0:
        state["remote"] = remote_url.stdout.strip()
    if branch.returncode == 0:
        state["branch"] = branch.stdout.strip()
    local = run(["git", "rev-parse", "HEAD"], root)
    if local.returncode == 0:
        state["local_sha"] = local.stdout.strip()
    remote = run(["git", "rev-parse", "origin/main"], root)
    if remote.returncode == 0:
        state["remote_sha"] = remote.stdout.strip()
        counts = run(
            ["git", "rev-list", "--left-right", "--count", "origin/main...HEAD"], root
        )
        if counts.returncode == 0:
            parts = counts.stdout.split()
            if len(parts) == 2:
                state["behind"], state["ahead"] = int(parts[0]), int(parts[1])

    status = run(["git", "status", "--porcelain"], root)
    if status.returncode == 0:
        for line in status.stdout.splitlines():
            if not line.strip():
                continue
            code, _, path = line.partition(" ")
            if line.startswith("??"):
                state["untracked"].append(line[3:])
            else:
                state["dirty_tracked"].append(line[3:] or path.strip())
    return state


def recent_commits(root: Path, slug: str, generation: str, limit: int = RECENT_COMMIT_DEFAULT) -> list:
    """Self-attributed commits, rendered as data.

    Subjects are never interpolated into a shell. When no commit carries this
    generation's prefix, repository-recent commits are shown labelled
    ``ownership: unresolved`` rather than claimed.
    """
    prefix = f"{slug}-{generation.lower()}:"
    proc = run(
        ["git", "log", "-n", str(limit * 20), "--no-merges", "--format=%H%x00%s"],
        root,
    )
    if proc.returncode != 0:
        return []
    mine: list[dict] = []
    everything: list[dict] = []
    for line in proc.stdout.splitlines():
        sha, _, subject = line.partition("\x00")
        if not sha:
            continue
        entry = {"sha": sha[:8], "subject": subject, "ownership": "self"}
        if subject.startswith(prefix):
            mine.append(entry)
            if len(mine) >= limit:
                break
        elif len(everything) < limit:
            everything.append({**entry, "ownership": "unresolved"})
    return mine if mine else everything


# --------------------------------------------------------------------------- #
# Event truth — fetch first, spool before later phases                          #
# --------------------------------------------------------------------------- #

def drain_events(root: Path, slug: str, *, local_only: bool) -> tuple[dict, dict]:
    """Run the shipped drain once and return (summary, raw packet).

    Returned raw output is spooled by the caller BEFORE later phases run: a
    parent crash after draining must not be able to hide a message that the
    drain already marked seen.
    """
    tool = _tool(root, "tropo-check-events.py")
    summary: dict[str, Any] = {
        "state": "local-only" if local_only else "current",
        "drain_status": "ok",
        "new_events": 0,
        "unanswered_reply_required": 0,
        "debts": [],
        "error": "",
    }
    if not tool.is_file():
        summary["drain_status"] = "unavailable"
        summary["error"] = f"{tool} not found"
        return summary, {}
    proc = run([sys.executable, tool, "--as", slug, "--json"], root, timeout=180)
    if proc.returncode != 0 and not proc.stdout.strip():
        summary["drain_status"] = "failed"
        summary["error"] = (proc.stderr or "").strip()[:400]
        return summary, {}
    try:
        raw = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        summary["drain_status"] = "unparseable"
        summary["error"] = str(exc)[:200]
        return summary, {}
    unanswered = raw.get("unanswered_reply_required") or []
    summary["new_events"] = len(raw.get("new_events") or [])
    summary["unanswered_reply_required"] = len(unanswered)
    for event in unanswered[:20]:
        data = event.get("data") or {}
        summary["debts"].append(
            {
                "id": event.get("id", ""),
                "from": data.get("from", ""),
                "headline": str(data.get("headline") or "")[:120],
            }
        )
    return summary, raw


# --------------------------------------------------------------------------- #
# Precompact snapshot readback — item 5 seam (f015fcaf29b9): what the        #
# session knew at the moment compaction became imminent, printed FIRST,      #
# before any fresh truth is derived, so the delta is visible.                #
# --------------------------------------------------------------------------- #

def read_snapshot(root: Path, slug: str, identity) -> dict:
    """The machine-knowable half of a transfer, captured pre-compaction.

    Written by tropo-precompact-snapshot.py under the agent's workspace.
    Absence is recorded honestly — a snapshot that never fired is signal,
    not noise. Malformed degrades to a reason, never a crash.
    """
    rel = recovery_path(root, identity, "precompact-snapshot.json").relative_to(root)
    path = root / rel
    if not path.is_file():
        legacy = Path('agents') / slug / '.tropo-capsule/workspace/precompact-snapshot.json'
        return {
            'present': False, 'path': str(rel),
            'reason': 'no snapshot for this activation run',
            'legacy_context': ({'path': str(legacy), 'identity_basis': 'unbound-historical-context'}
                               if (root / legacy).is_file() else None),
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        return {"present": False, "path": str(rel), "reason": f"malformed: {exc}"}
    if not valid_artifact(data, identity):
        raise ContinueRefusal('snapshot identity does not match activation target')
    return {"present": True, "path": str(rel), "data": data}


#: The four states a capture can be in, as this tool reports them. Named as a
#: module constant so the test can assert the set rather than string literals
#: scattered across two files — the second reader is how these drift.
SNAPSHOT_STATES = (
    "succeeded",          # a snapshot exists and carries at least one resolved section
    "succeeded-empty",    # a snapshot exists and every section degraded
    "attempted-failed",   # the hook fired, the capture did not finish
    "never-attempted",    # no snapshot AND no attempt record: nothing ever ran
)


def read_attempt_record(root: Path, slug: str, identity) -> dict:
    """The producer-side evidence that a capture was TRIED (f015cdfd8a8a AC3).

    Written by tropo-precompact-snapshot.py before its capture runs, in the
    activation run's continuation directory (metis-g139's ruling). That is the
    ONLY home: an attempt whose target could not be resolved is not recorded
    anywhere, because there is no attributable place to record it and a
    caller-supplied slug on a shared log is not one.
    """
    result = {"present": False, "source": None, "record": None, "path": None}
    rel = recovery_path(root, identity, "precompact-attempt.json").relative_to(root)
    path = root / rel
    if path.is_file():
        try:
            result.update({
                "present": True, "source": "activation-run",
                "record": json.loads(path.read_text(encoding="utf-8", errors="replace")),
                "path": str(rel),
            })
            return result
        except (OSError, json.JSONDecodeError) as exc:
            # An unreadable attempt record still proves an attempt happened.
            # Losing that to a parse error would hand the reader the exact
            # silence this whole criterion exists to remove.
            result.update({"present": True, "source": "activation-run",
                           "record": {"outcome": "unknown",
                                      "reason": f"attempt record unreadable: {exc}"},
                           "path": str(rel)})
            return result
    # NO STUDIO-LEVEL FALLBACK IS READ, because none is written any more.
    # The writer had one and it was removed: it attributed rows from a
    # caller-supplied --agent onto a shared log, and it broke the invariant
    # that a mismatched invocation writes nothing. A reader kept alive for a
    # file nothing writes is a declared primitive with no producer — the
    # mirror image of the family this contract exists to catch — so it goes
    # in the same change rather than being left to look like a feature.
    return result


def snapshot_state(snapshot: dict, attempt: dict) -> dict:
    """Which of SNAPSHOT_STATES this run is in, and on what evidence.

    THE POINT OF THIS FUNCTION, stated plainly because a naive version of it
    passes its own test: before it, "no snapshot was ever attempted", "one was
    attempted and failed" and "one succeeded and is empty" all printed the same
    absent-file line. A reader could not separate them, and neither could an
    assertion written against that line. Each state below is decided by a
    DIFFERENT artifact, so removing any one of them changes the verdict.
    """
    if snapshot.get("present"):
        data = snapshot.get("data") or {}
        sections = data.get("sections") or {}
        count = sections.get("count")
        if count is None:
            # A snapshot written before the sections stamp existed. Say so
            # rather than grading it: an unmeasurable capture reported as
            # non-empty would be the confident wrong answer this spec's
            # risk section names as worse than nothing.
            return {
                "state": "succeeded",
                "why": "snapshot present; written before the sections stamp, "
                       "so its emptiness is unmeasured rather than known-false",
                "sections": None,
                "evidence": data.get("written_at"),
            }
        if count == 0:
            return {
                "state": "succeeded-empty",
                "why": f"snapshot present and every section degraded "
                       f"(0 of {sections.get('of')} resolved) — the capture ran "
                       f"and captured nothing worth reading",
                "sections": sections,
                "evidence": data.get("written_at"),
            }
        return {
            "state": "succeeded",
            "why": f"snapshot present, {count} of {sections.get('of')} sections resolved",
            "sections": sections,
            "evidence": data.get("written_at"),
        }
    if attempt.get("present"):
        record = attempt.get("record") or {}
        outcome = str(record.get("outcome") or "unknown")
        return {
            "state": "attempted-failed",
            "why": (
                f"no snapshot, but an attempt is on record ({outcome})"
                + (f": {record.get('reason')}" if record.get("reason") else "")
                + f" [via {attempt.get('source')}]"
            ),
            "sections": None,
            "evidence": record.get("attempted_at"),
            "attempt_source": attempt.get("source"),
            "attempt_path": attempt.get("path"),
        }
    return {
        "state": "never-attempted",
        "why": "no snapshot and no attempt record: nothing ran at compaction "
               "time. On a harness with no PreCompact mechanism (Codex has "
               "none) this is the expected state, not a fault.",
        "sections": None,
        "evidence": None,
    }


def continuation_kind(snapshot: dict, continuation_uid: str) -> dict:
    """Did this continuation follow a COMPACTION, or only a resume?

    The tool cannot observe a compaction; its own docstring says so. But the
    PreCompact hook fires once per compaction and ONLY on a compaction, and the
    snapshot it writes stamps `written_at` and a `trigger` read from that hook's
    own stdin. So an unconsumed snapshot is evidence a compaction happened, and
    its absence is evidence one did not.

    This exists because the broadcast used to claim "compacted and re-anchored"
    on every run, including plain resumes. orpheus-o38 emitted exactly that
    false claim on 2026-09-07 and had to correct it on the bus; argus-a161 had
    to correct the same class on 2026-08-29. Derive the claim from evidence the
    compaction itself produced, never from the fact that this tool ran.

    Consumption matters: a snapshot from last week's compaction must not make
    today's resume look like one. The first continuation to read a snapshot
    stamps its own uid into it; later runs see it consumed and say `resume`.
    """
    if not snapshot.get("present"):
        return {
            "kind": "resume",
            "why": snapshot.get("reason") or "no precompact snapshot on disk",
            "evidence": None,
        }
    data = snapshot.get("data") or {}
    consumed_by = data.get("consumed_by")
    if consumed_by and consumed_by != continuation_uid:
        return {
            "kind": "resume",
            "why": f"snapshot already consumed by continuation {consumed_by[:12]}",
            "evidence": data.get("written_at"),
        }
    return {
        "kind": "compaction",
        "why": f"precompact snapshot written_at {data.get('written_at')} "
               f"(trigger={data.get('trigger')}), not yet consumed",
        "evidence": data.get("written_at"),
    }


def mark_snapshot_consumed(root: Path, slug: str, continuation_uid: str, identity) -> None:
    """Stamp this continuation into the snapshot so it is claimed only once.

    Best-effort: a failure here must never break a continuation. The cost of
    missing the stamp is one extra `compaction` verdict, which is the safe
    direction — over-reporting a compaction wastes a read, under-reporting one
    skips it.
    """
    rel = recovery_path(root, identity, "precompact-snapshot.json").relative_to(root)
    path = root / rel
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if not valid_artifact(data, identity):
            raise ContinueRefusal('snapshot identity mismatch before consumption')
        if data.get("consumed_by"):
            return
        data["consumed_by"] = continuation_uid
        data["consumed_at"] = _now()
        targets.atomic_write(path, json.dumps(data, indent=2) + "\n")
    except (OSError, json.JSONDecodeError):
        pass


# --------------------------------------------------------------------------- #
# Identity card — item 4 (f015fcaf29b9): who/where you are, inline            #
# --------------------------------------------------------------------------- #

def _frontmatter(path: Path) -> dict:
    """First YAML frontmatter block of a governed file, as a dict. {} on none."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return {}
    try:
        end = text.index("\n---", 3)
        block = text[3:end]
    except ValueError:
        return {}
    fields: dict = {}
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z0-9_]+):\s*(.*)$", line)
        if m:
            fields[m.group(1)] = m.group(2).strip().strip("\"'")
    return fields


def identity_card(root: Path, slug: str, identity: dict) -> dict:
    """Party uid, root uid, unified entry, live sleeve, clone, remote, branch.

    Resolved from the activation pointer and the unified entry — the same
    files boot reads — never from memory. Absent fields degrade to None
    rather than refusing: a partial card beats reconstructing identity from
    four unnamed files by hand, which is the defect this closes.
    """
    card: dict = {
        "slug": slug,
        "generation": identity.get("gen"),
        "identity_basis": identity.get("identity_basis"),
        "latest_generation": identity.get("latest_generation"),
        "party_uid": None,
        "agent_root_uid": None,
        "unified_entry": None,
        "sleeve": identity.get("model"),
        "clone_path": str(root),
    }
    pointer = root / "agents" / slug / f"{slug}-activation.md"
    entry_rel: Optional[str] = None
    entry_uid: Optional[str] = None
    if pointer.is_file():
        entry_uid = _frontmatter(pointer).get("agent_uid")
    if not entry_uid:
        # Registry fallback: studios predating the thin-pointer shape carry
        # the agent_uid here. Resolution prefers the pointer, settles for
        # the registry, and degrades to a partial card over refusing.
        registry = (
            root / ".tropo-studio" / "registries" / "agent-registry.yaml"
        )
        if registry.is_file():
            m = re.search(
                rf"^\s*- name:\s*{re.escape(slug)}\s*$"
                r"(?:.*\n)*?^\s*agent_uid:\s*([0-9a-f]{8})\s*$",
                registry.read_text(encoding="utf-8", errors="replace"),
                re.M,
            )
            if m:
                entry_uid = m.group(1)
    if entry_uid:
        entry_rel = f"vault/agents/{entry_uid}.md"
        card["unified_entry"] = entry_rel
        entry_path = root / entry_rel
        if entry_path.is_file():
            efm = _frontmatter(entry_path)
            card["party_uid"] = efm.get("party_uid")
            card["agent_root_uid"] = efm.get("agent_root_uid")
            # Sleeve belongs to the requested birth, not the shared successor entry.
    if not card["sleeve"]:
        lineage_file = root / "agents" / slug / "lineage.jsonl"
        if lineage_file.is_file():
            for line in lineage_file.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("t") == "born" and str(row.get("gen")) == str(
                    card["generation"]
                ):
                    card["sleeve"] = row.get("model")
                    break
    card["emit_shape"] = (
        "tropo-emit-event.py --as <slug> --subject <party-uid> "
        "--correlationid <event-id> --final|--not-final"
    )
    card["git_discipline"] = (
        "fetch before you drain (git fetch origin), push after every emit; "
        "the local tree is a snapshot, origin/main is the bus"
    )
    return card


# --------------------------------------------------------------------------- #
# Derived read list — item 2: the specific current files, not folder pointers #
# --------------------------------------------------------------------------- #

# The retired v1/v2 memory surfaces. ONE list, used by the read-list builder
# below — there were two hand-maintained copies of this until 2026-09-07, which
# is the same "second source of truth" defect this tool exists to warn about.
#
# Where they live changed with the 2026-09-07 restructure: MEMORY.md is deleted
# outright (a stub whose only job was to say which surface is current, and which
# said the wrong one for four months), while memory-current.md and
# short-term-memory.jsonl move into history/. Agents not yet restructured
# (directors, and any capsule never cut over to v3) still have them at the top
# level, so both locations are probed and only what EXISTS is reported.
def _memory_surfaces():
    """The Phase-2 name resolver (f0153a6df07f), imported the way this tool
    already imports event_identity: lazily, so a partial toolchain degrades to
    an ImportError at the call rather than at module load."""
    lib_parent = Path(__file__).resolve().parent
    if str(lib_parent) not in sys.path:
        sys.path.insert(0, str(lib_parent))
    from lib import memory_surfaces  # type: ignore

    return memory_surfaces


# NOT part of the Phase-2 rename, and the annex's `silent-behaviour-change`
# reading of this tuple is wrong (talos-t65, 2026-09-08). These are AGENT-scope
# names, probed per agent folder; `memory-current.md` in an agent folder is the
# retired v2 file, which is what this list is for. The rename targets the
# STUDIO-scope `.tropo-studio/memory/memory-current.md`, a different file that
# this loop never looks at. The live trap is the opposite one: never add
# `memory.md` or `memories.jsonl` here, or the surface an agent must boot-read
# gets labelled "legacy — never boot-read" the moment step 2 lands.
ROLLBACK_SURFACES: tuple = (
    "memory-current.md",
    "short-term-memory.jsonl",
    "MEMORY.md",
    "living-transfer",
)


def _predecessor_generation(root: Path, slug: str, current: str) -> Optional[str]:
    """Last retired gen before the current born, from the lineage append log."""
    lineage_file = root / "agents" / slug / "lineage.jsonl"
    if not lineage_file.is_file():
        return None
    predecessor: Optional[str] = None
    for line in lineage_file.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = row.get("t")
        gen = str(row.get("gen", ""))
        if t == "retired":
            predecessor = gen
        elif t == "born" and gen == str(current):
            return predecessor
    return predecessor


def derive_read_list(root: Path, slug: str, identity: dict, card: dict) -> tuple:
    """(read_list, not_to_read). What the unified entry names as CURRENT.

    Ordered: soul-bearing entry first, then memory, then the predecessor
    letter, then doctrine. Each entry is a specific file, present or named
    as absent-with-reason — never a folder pointer a reader must interpret.
    """
    gen = identity.get("gen")
    # Phase 2 (f0153a6df07f): resolve memory.md, fall back to agent-memory.md.
    # A continuation hands its agent a read LIST — naming a file that is not
    # there is the one thing this function must never do, and after step 2 a
    # hardcoded old name would do exactly that for every agent in the studio.
    memory_rel = _memory_surfaces().agent_index(root, slug).relative_to(root).as_posix()
    predecessor = _predecessor_generation(root, slug, str(gen))
    letter_rel = (
        f"agents/{slug}/transfers/{predecessor}.md" if predecessor else None
    )
    read_list: list = []
    if card.get("unified_entry"):
        read_list.append(
            {
                "path": card["unified_entry"],
                "why": "your unified entry — §Charter identity, §Status-Notes current state",
            }
        )
    read_list.append(
        {
            "path": memory_rel,
            "why": "§Top-of-Mind carries the binding memory doctrine",
        }
    )
    if letter_rel:
        present = (root / letter_rel).is_file()
        read_list.append(
            {
                "path": letter_rel,
                "why": (
                    "your predecessor's handover letter"
                    if present
                    else "predecessor letter unavailable; read "
                    "§Living-Transfer-from-Predecessor in the memory "
                    "surface instead (absence is not evidence no letter existed)"
                ),
            }
        )
    read_list.append(
        {
            "path": ".tropo/boot-digest.md",
            "why": "the binding doctrine digest (fingerprint-gated)",
        }
    )
    mem_dir = f"agents/{slug}/.tropo-capsule/memory"
    # Derived from ROLLBACK_SURFACES and from what is actually on disk, so a
    # restructured capsule and an un-migrated one both report truthfully. Naming
    # a file that is not there teaches a reader the tool does not know the tree.
    not_to_read = []
    for name in ROLLBACK_SURFACES:
        if name == "living-transfer":
            continue  # lives under transfers/, handled by the read list itself
        for rel in (f"{mem_dir}/{name}", f"{mem_dir}/history/{name}"):
            if (root / rel).exists():
                not_to_read.append({
                    "path": rel,
                    "why": "v1/v2 legacy — retained rollback, never boot-read",
                })
    for item in read_list:
        item['present'] = (root / item['path']).is_file()
        if not item['present']:
            item['unavailable_reason'] = 'source file is absent; it cannot be read or attested'
            item['why'] = f"unavailable — {item['unavailable_reason']}; expected role: {item['why']}"
    return read_list, not_to_read


def _file_sha(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def reads_outstanding(root: Path, slug: str, read_list: list, identity, continuation_uid) -> int:
    """Reads not yet attested: absent attestation, unattested files, or drift.

    The attestation file is the one refresh_state() already reads
    (agents/<slug>/<slug>-compact-continue-activation.md). A read counts
    outstanding when its file exists, is not recorded there, or its hash
    has changed since it was.
    """
    attest = recovery_path(root, identity, "attestation.md")
    attested: dict = {}
    if attest.is_file():
        text = attest.read_text(encoding="utf-8", errors="replace")
        try:
            artifact = json.loads(text.splitlines()[1])
        except (ValueError, IndexError):
            raise ContinueRefusal('invalid attestation identity')
        if not valid_artifact(artifact, identity) or not artifact.get('continuation_uid'):
            raise ContinueRefusal('attestation identity mismatch')
        if artifact.get('continuation_uid') != continuation_uid:
            return sum(_file_sha(root / item['path']) is not None for item in read_list)
        # Paired lines: `source: <rel>` (what refresh_state parses) beside
        # `source_hash: <rel> <sha256>` (what the outstanding-check parses).
        # The bare form stays authoritative for presence; the hash line adds
        # drift detection without breaking the other reader.
        attested = dict(
            re.findall(
                r"^\s*-?\s*source_hash:\s*(\S+)\s+([0-9a-f]{64})\s*$", text, re.M
            )
        )
    outstanding = 0
    for item in read_list:
        rel = item["path"]
        digest = _file_sha(root / rel)
        if digest is None:
            continue  # absent-with-reason entries carry no attestation duty
        if attested.get(rel) != digest:
            outstanding += 1
    return outstanding


# --------------------------------------------------------------------------- #
# Refresh — Phase-2 seam, interface only                                        #
# --------------------------------------------------------------------------- #

def refresh_state(root: Path, slug: str, identity, continuation_uid) -> dict:
    """``absent | stale | fresh``. Phase 1 never creates or edits the file."""
    rel = recovery_path(root, identity, "attestation.md").relative_to(root)
    path = root / rel
    if not path.is_file():
        return {"status": "absent", "path": None, "sources_checked": []}
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        artifact = json.loads(text.splitlines()[1])
    except (ValueError, IndexError):
        raise ContinueRefusal('invalid attestation identity')
    if not valid_artifact(artifact, identity) or not artifact.get('continuation_uid'):
        raise ContinueRefusal('attestation identity mismatch')
    if artifact.get('continuation_uid') != continuation_uid:
        return {'status': 'absent', 'path': str(rel), 'sources_checked': []}
    fingerprints = re.findall(
        r"^\s*-?\s*sources_fingerprint:\s*([0-9a-f]{64})\s*$", text, re.M
    )
    checked: list[dict] = []
    stale = False
    for line in re.findall(r"^\s*-?\s*source:\s*(\S+)\s*$", text, re.M):
        source = root / line
        checked.append({"source": line, "present": source.is_file()})
        if not source.is_file():
            stale = True
    if not fingerprints:
        stale = True
    return {
        "status": "stale" if stale else "fresh",
        "path": str(rel),
        "sources_checked": checked,
    }


# --------------------------------------------------------------------------- #
# Broadcast — exactly one per continuation UID                                  #
# --------------------------------------------------------------------------- #

def broadcast_exists(root: Path, continuation_uid: str) -> bool:
    """Dedupe on ``data.continuation_uid`` in the canonical event union only.

    No headline substring or top-level lookalike field can satisfy this: a
    crash-after-emit retry has to find the real payload or emit nothing.
    """
    lib = root / "vault" / "tools" / "lib"
    events: list[dict] = []
    if str(lib.parent) not in sys.path:
        sys.path.insert(0, str(lib.parent))
    try:
        from lib import event_identity  # type: ignore

        events = event_identity.load_event_union(root)
    except Exception:
        events = []
        for path in sorted((root / "vault" / "events").rglob("*.jsonl")):
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    for event in events:
        if not isinstance(event, dict):
            continue
        data = event.get("data")
        if isinstance(data, dict) and data.get("continuation_uid") == continuation_uid:
            return True
    return False


def emit_broadcast(root: Path, slug: str, packet: Packet) -> tuple[str, str]:
    """Emit the one crew event. Failure is warn-safe, never fatal.

    Only ever called from the attest gesture — a continuation run alone
    never claims re-anchoring. The headline asserts reads attested because
    that is the only state from which this is reachable (item 3,
    f015fcaf29b9: the crew was previously told "re-anchored" before any
    read happened — a false signal by design).

    It does NOT assert a compaction. Whether one happened is derived from the
    PreCompact snapshot (see continuation_kind), because this tool cannot
    observe a compaction and used to claim one on every run — including plain
    resumes, which produced two false crew broadcasts in ten days.
    """
    if broadcast_exists(root, packet.continuation_uid):
        return "emitted", "already observed in the event union"
    tool = _tool(root, "tropo-emit-event.py")
    if not tool.is_file():
        return "pending", f"{tool} not found"
    kind = continuation_kind(packet.snapshot or {}, packet.continuation_uid)
    unavailable_sources = [item['path'] for item in packet.read_list if not item.get('present', True)]
    attested_sources = [item['path'] for item in packet.read_list if item.get('present', True)]
    read_claim = ('reads attested for available sources; '
                  f'{len(unavailable_sources)} unavailable')
    payload = {
        "category": "crew-state",
        "t": "continued",
        "agent": slug,
        "gen": packet.generation,
        "continuation_uid": packet.continuation_uid,
        "debts": packet.events.get("unanswered_reply_required", 0),
        "fetch_status": packet.git.get("fetch_status", "fetched"),
        "refresh": packet.refresh.get("status", "absent"),
        "reads_attested": True,
        "attestation_scope": "available sources only",
        "attested_sources": attested_sources,
        "unavailable_sources": unavailable_sources,
        "identity_basis": packet.identity.get("identity_basis"),
        # Run identity only: which unrelated journals discovery skipped is this
        # session's diagnostic, not crew state (f0156977c6a0).
        "activation_run": {k: v for k, v in packet.activation_run.items() if k != "skipped_journals"},
        "observed_at": _now(),
        "continuation_kind": kind["kind"],
        "kind_evidence": kind["why"],
        "headline": (
            f"{slug} {packet.generation} compacted and re-anchored ({read_claim})"
            if kind["kind"] == "compaction"
            else f"{slug} {packet.generation} re-anchored on resume — NO compaction "
                 f"detected ({read_claim}); {kind['why']}"
        ),
    }
    proc = run(
        [
            sys.executable,
            tool,
            "--type",
            "tropo.broadcast.crew",
            "--source",
            f"/agents/{slug}",
            "--as",
            slug,
            "--lifecycle",
            "ephemeral",
            "--data",
            json.dumps(payload),
        ],
        root,
        timeout=120,
    )
    if proc.returncode != 0:
        return "pending", (proc.stderr or proc.stdout).strip()[:400]
    return "emitted", ""


# --------------------------------------------------------------------------- #
# The attest gesture — item 3: broadcast only after the reads are attested     #
# --------------------------------------------------------------------------- #

_ATTEST_BEGIN = (
    "<!-- BEGIN tropo-compact-continue attestation "
    "(auto-managed by --attest; safe to remove, recreated on next attest) -->"
)
_ATTEST_END = "<!-- END tropo-compact-continue attestation -->"


def _governed_uid(text: str) -> Optional[str]:
    """The uid: value if this file's YAML frontmatter declares one -- the
    marker of a real governed vault artifact (CLAUDE.md: 'Add a uid: to
    YAML frontmatter; the index picks it up'). None for a plain prior
    --attest pointer (no frontmatter at all in the pre-uid shape) or a
    file that does not exist. Read as raw text, not parsed as YAML: this
    function only ever needs to ANSWER "is this governed", never to
    understand the frontmatter's shape -- a real YAML parse-and-reserialize
    is exactly the lossy step (2026-09-07 incident, f0153f5ac5a6) that must
    never happen to a file this function says yes to."""
    if not text.startswith("---\n"):
        return None
    try:
        end = text.index("\n---", 3)
    except ValueError:
        return None
    match = re.search(r"^\s*uid:\s*[\"']?(\S+?)[\"']?\s*$", text[3:end], re.M)
    return match.group(1) if match else None


def _attestation_header_and_body(
    slug: str, identity: dict, root: Path, read_list: list
) -> tuple:
    """(header_lines, body_lines): computed once, shared verbatim by both
    write paths below so the fresh-write and preserve-and-append shapes can
    never drift apart into two sources of the same fact. header is
    attested_at/attested_by; body is the source/hash/fingerprint content --
    unchanged from before this fix."""
    header = [
        f"attested_at: {_now()}",
        f"attested_by: {slug}-{identity.get('gen')}",
    ]
    body: list = []
    fingerprint_material: list[str] = []
    for item in read_list:
        digest = _file_sha(root / item["path"])
        if digest is None:
            body.append(f"# absent (no attestation duty): {item['path']}")
            continue
        body.append(f"source: {item['path']}")
        body.append(f"source_hash: {item['path']} {digest}")
        fingerprint_material.append(digest)
    combined = (
        hashlib.sha256("\n".join(fingerprint_material).encode()).hexdigest()
        if fingerprint_material
        else hashlib.sha256(b"no-sources").hexdigest()
    )
    body.append("")
    body.append(f"sources_fingerprint: {combined}")
    return header, body


def write_attestation(root, slug, identity, read_list, continuation_uid):
    path = recovery_path(root, identity, 'attestation.md')
    header, body = _attestation_header_and_body(slug, identity, root, read_list)
    record = dict(agent=slug, generation=identity['gen'],
                  activation_run_uid=identity['activation_run']['run_uid'],
                  run_identity_hash=identity['activation_run']['run_identity_hash'],
                  continuation_uid=continuation_uid)
    targets.atomic_write(path, '\n'.join(['# Compact-continue read attestation',
                         json.dumps(record, sort_keys=True)] + header + body) + '\n')
    return path


def attest_reads(root: Path, slug: str, generation=None, activation_run=None) -> Packet:
    """`--attest`: record the reads, then and only then emit the broadcast.

    Refuses when there is no continuation journal to attest against — an
    attestation with no continuation behind it is just a broadcast license.
    """
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]

    prepared_git = git_state(root)
    prepared_events = drain_events(root, slug, local_only=prepared_git['fetch_status'] != 'fetched')
    lifecycle = targets.lifecycle_lock(root, slug)
    lifecycle.__enter__()
    lock = None
    try:
        identity = read_live_generation(root, slug, generation, activation['path'])
        lock = acquire_lock(root, slug, generation, activation=activation)
        if not journal_path(root, slug, generation, activation).is_file():
            raise ContinueRefusal('no pending continuation to attest; run the target continuation first')
        snapshot = read_snapshot(root, slug, identity)
        journal = load_or_open_journal(root, slug, generation, activation["run_uid"], activation)
        packet = Packet(
            agent=slug,
            generation=generation,
            continuation_uid=journal["continuation_uid"],
            activation_run=activation,
            same_session=identity["identity_basis"] == "observed-session-binding",
            same_generation=identity["identity_basis"] == "observed-session-binding",
        )
        packet.snapshot = snapshot
        packet.git = prepared_git
        packet.identity = identity_card(root, slug, identity)
        packet.read_list, packet.not_to_read = derive_read_list(
            root, slug, identity, packet.identity
        )
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)

        write_attestation(root, slug, identity, packet.read_list, packet.continuation_uid)
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)
        packet.reads_outstanding = reads_outstanding(root, slug, packet.read_list, identity, packet.continuation_uid)
        if packet.reads_outstanding:
            packet.status = "attest-refused-drift"
            packet.broadcast = "held"
            return packet

        summary, _raw = prepared_events
        packet.events = summary
        state, detail = emit_broadcast(root, slug, packet)
        packet.broadcast = state
        if state == "emitted":
            # Claim the snapshot so a later resume cannot inherit this
            # compaction's evidence and re-announce a compaction that already
            # happened. Stamped only after the broadcast actually lands.
            mark_snapshot_consumed(root, slug, packet.continuation_uid, identity)
            packet.status = "attested"
            clear_journal(root, slug, generation, activation)
        else:
            packet.status = "attested-degraded"
            journal["broadcast_pending"] = detail
            save_journal(root, slug, generation, journal, activation)
        return packet
    finally:
        if lock is not None:
            release_lock(lock)
        lifecycle.__exit__(None, None, None)


# --------------------------------------------------------------------------- #
# Working position (f015cdfd8a8a AC1) — not "who am I", which the identity     #
# card already answered well, but "what was I DOING".                          #
#                                                                              #
# argus-a185 measured this before speccing it: run against a session with no   #
# snapshot, the tool already returned identity, git, the drain and a read list #
# in 1.17 s. The gap was never orientation. It was the working position, and   #
# it is the state an agent that has lost its context most needs and can least  #
# reconstruct.                                                                 #
#                                                                              #
# THE DISCIPLINE, and it governs every line below: an unnamed gap is           #
# indistinguishable from a fact that does not exist. The reader has no memory  #
# to check this answer against, so a confident partial answer is worse than a  #
# partial answer that names what it could not reach. Every source reports      #
# itself read or unavailable-with-a-reason. Nothing here is inferred.          #
# --------------------------------------------------------------------------- #

#: Bound on the source walk. Set above this Studio's corpus on purpose — at
#: 5,848 files the whole walk is ~1 s, so the cap is protection against a
#: pathological Studio, not a routine narrowing. It is REPORTED when it bites,
#: because a silently truncated list of "your open work" is exactly the
#: confident wrong answer this contract forbids.
OPEN_WORK_SCAN_CAP = 25000
#: The PACKET's list cap. Raised 40 -> 200 for metis-g141, 2026-09-19: she
#: could confirm recovery's TOTAL against her board but not the SET, because
#: the list stopped at 40 of 114. A number two readers agree on while their
#: sets differ is the weaker claim, and the cap was making the stronger one
#: uncheckable. The human render slices to 8 independently, so this costs no
#: noise on the rendered surface — only the JSON grows, which is the surface a
#: verifier reads.
OPEN_WORK_RETURN_CAP = 200
RECENT_DECISION_CAP = 10


def board_work_types(root: Path) -> Optional[frozenset]:
    """The work-type set the founder's own board counts, loaded from that board.

    THREE sets already answer some version of "what counts as work" in this
    Studio, and they are not the same set:

      lib/work_item_types.WORK_ITEM_TYPES  24 types — which types FLOW through
                                           a lifecycle (includes note, document,
                                           project, activation)
      tropo-studio-status.py WORK_TYPES     9 types — what the founder's board
                                           counts as an open work item
      lib/orient_boot_current.WORK_TYPES    6 types — what the boot packet ranks

    Recovery asks the board's question — "what work was I doing" — so it reads
    the board's set, from the board, rather than choosing among the three or
    adding a fourth. Measured 2026-09-19: the board's set gives 113 items for
    argus where the lifecycle set gives 514, and a compacted agent handed 514
    would be reading a different number than the principal beside it.

    The collision itself is filed, not cured here: curing it means migrating
    three readers, which is not this contract's subject.

    Returns None when the set cannot be loaded. The caller reports open work
    UNAVAILABLE in that case rather than substituting a private literal.
    """
    tool = _tool(root, "tropo-studio-status.py")
    if not tool.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("studio_status_for_recovery", tool)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        types = getattr(module, "WORK_TYPES", None)
        return frozenset(types) if types else None
    except Exception:  # noqa: BLE001 — a degraded section, never a failed recovery
        return None


def _scalar(value: Any) -> str:
    """A frontmatter scalar as a COMPARABLE value: inline comment removed.

    This Studio writes rulings into frontmatter as YAML inline comments, and
    they are load-bearing prose:

        owner: argus   # the graph contract's owner; this changes what AC12 proves
        status: closed # closed 2026-09-19 by metis-g140 (clean start): items 1 to 3 …

    `_frontmatter` above keeps everything after the colon, so those read as
    `"argus   # the graph…"` and `"closed # closed 2026-09-19…"`. Measured
    2026-09-19: six records whose status is `closed` with a trailing note were
    reported by the first cut of this function as OPEN WORK, because the
    closed-status set quite correctly does not contain
    `"closed   # closed 2026-09-19 by metis-g140 …"`.

    Handing a compacted agent six finished items as live work is the confident
    wrong answer this contract's risk section names. Normalised here, in the
    reader, rather than in the shared `_frontmatter`, whose other callers this
    contract has not tested — the shared defect is filed separately.
    """
    text = str(value).strip()
    if text[:1] in ('"', "'"):
        return text.strip("\"'")
    cut = text.find(" #")
    if cut != -1:
        text = text[:cut]
    return text.strip().strip("\"'")


def _normalized(frontmatter: dict) -> dict:
    """Every scalar comparable, so the shared predicates get clean input."""
    return {key: _scalar(value) for key, value in frontmatter.items()}


def _owns(frontmatter: dict, slug: str) -> bool:
    """Owned by this agent, or by any GENERATION of this agent.

    Records carry both shapes — `owner: argus` and `owner: argus-a123` — and
    the founder's board matches by prefix for exactly that reason. An exact
    match alone missed every generation-stamped record: 10 of the 13 the first
    cut of this function was short.
    """
    slug = slug.lower()
    for field_name in ("assigned_to", "owner"):
        value = _scalar(frontmatter.get(field_name, "")).lower()
        if value == slug or value.startswith(slug + "-"):
            return True
    return False


def open_work(root: Path, slug: str) -> dict:
    """This agent's open work, read from the records themselves.

    WHY NOT THE ORIENT PACKET, which computes a better version of this: it
    depends on the composed index, the viewer projection and an index write
    lock. Every one of those is a thing that can be broken at the moment
    recovery is needed, and a recovery tool that fails when the Studio is
    unhealthy has inverted its own purpose. Orient stays the right answer at
    boot; this is the floor underneath it.

    WHY THE INDEX IS NOT USED AT ALL, not even to narrow, and this was
    MEASURED rather than reasoned: the first cut of this function used
    `00-index.jsonl` to pick candidates and then asserted each from its own
    frontmatter, which looked like a faithful reading of the boot rule
    (derived reads FIND, frontmatter ASSERTS). It is not. A record the index
    does not know is yours is never asserted at all, so the narrowing decides
    the answer it was supposed to only speed up. On this Studio, 2026-09-19:
    1,117 index rows name argus against 1,503 source files that do — 487
    records whose own frontmatter names the owner are invisible to it.
    Recovery reported 100 open items where the founder's board reported 113.

    The whole walk costs 1.05 s over 5,848 files. Under-reporting a compacted
    agent's own open work to save one second is not a trade this contract is
    allowed to make, so the index path is gone rather than fixed.

    The open/closed predicate is `lib.open_work.is_open` — the one declared
    source for it (f0154d5d9753). A second copy of that status set here is the
    defect that module was filed against.
    """
    result: dict[str, Any] = {
        "status": "unavailable",
        "why": None,
        "finder": None,
        "items": [],
        "total": 0,
        # TWO questions, two fields — metis-g141 as non-author, 2026-09-19.
        # One `truncated` flag answered both, and a reader seeing 40 items
        # beside `truncated: False` reads "this is all of them" when it means
        # "the scan was not capped". A reader that cannot tell two states
        # apart is the crew pin f015a7546c60, here in a field name.
        "scan_capped": False,    # the WALK stopped early: `total` is a floor
        "items_capped": False,   # the LIST is shorter than `total`, which is exact
        "scanned": 0,
    }
    files_dir = root / "vault" / "files"
    if not files_dir.is_dir():
        result["why"] = "no vault/files/ — this Studio has no governed records to read"
        return result

    try:
        from lib.open_work import is_open  # the one declared predicate
    except Exception as exc:  # noqa: BLE001
        result["why"] = f"lib.open_work unavailable ({exc}); refusing to hand-roll the predicate"
        return result

    work_types = board_work_types(root)
    if work_types is None:
        # Deliberately NOT a fallback literal. Three sets answering "what
        # counts as work" already exist in this Studio (see board_work_types);
        # a private fourth one inside a recovery tool is how the count that
        # reaches a compacted agent silently stops matching the board its
        # principal is reading. Unavailable-and-named is the contract.
        result["why"] = ("the work-type set could not be loaded from "
                         "tropo-studio-status.py; open work is not reported "
                         "rather than reported against a private copy of the set")
        return result
    result["work_types"] = sorted(work_types)

    result["finder"] = "source walk over vault/files (the index is not consulted; see docstring)"
    sources = sorted(files_dir.glob("*.md"))
    result["scanned"] = len(sources)
    if len(sources) > OPEN_WORK_SCAN_CAP:
        result["scan_capped"] = True
        sources = sources[:OPEN_WORK_SCAN_CAP]

    items = []
    for path in sources:
        try:
            frontmatter = _normalized(_frontmatter(path))
        except OSError:
            continue
        if not frontmatter or not _owns(frontmatter, slug):
            continue
        if frontmatter.get("type", "").lower() not in work_types:
            continue
        if not is_open(frontmatter):
            continue
        items.append({
            "uid": frontmatter.get("uid", ""),
            "type": frontmatter.get("type", ""),
            "status": frontmatter.get("status", ""),
            "state": frontmatter.get("state", ""),
            "title": str(frontmatter.get("title", ""))[:110],
            "path": str(path.relative_to(root)),
        })
    result["total"] = len(items)
    result["items"] = items[:OPEN_WORK_RETURN_CAP]
    result["items_capped"] = len(items) > OPEN_WORK_RETURN_CAP
    result["status"] = "read"
    # The two caps are reported separately because they mean opposite things
    # about `total`: a capped LIST leaves the total exact, a capped SCAN makes
    # it a floor. Both can be true at once, so both are said.
    reasons = []
    if result["items_capped"]:
        reasons.append(f"{len(items)} open records; the first {OPEN_WORK_RETURN_CAP} "
                       f"are listed and the total is EXACT")
    if result["scan_capped"]:
        reasons.append(f"scan capped at {OPEN_WORK_SCAN_CAP} of {result['scanned']} "
                       f"files — this list is INCOMPLETE and the total is a FLOOR")
    if reasons:
        result["why"] = "; ".join(reasons)
    return result


def pipeline_position(root: Path, slug: str, generation: str) -> dict:
    """Which pipeline run this agent last acted on, and at which step.

    Delegates to tropo-precompact-snapshot.py's `current_pipeline_work`, loaded
    lazily rather than reimplemented. That tool already got this right and its
    docstring carries the bound and the caveats; a second implementation here
    is the one-fact-two-readers family this Studio measures as its most
    expensive. Lazy, not module-level, because the snapshot tool loads THIS
    module for its own pure functions — importing eagerly in both directions
    is a cycle.
    """
    result: dict[str, Any] = {"status": "unavailable", "why": None, "run": None}
    tool = _tool(root, "tropo-precompact-snapshot.py")
    if not tool.is_file():
        result["why"] = f"{tool.name} not found; pipeline position not derivable"
        return result
    try:
        spec = importlib.util.spec_from_file_location(
            "precompact_snapshot_for_recovery", tool)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        work = module.current_pipeline_work(root, slug, generation)
    except Exception as exc:  # noqa: BLE001 — a degraded section, never a failed recovery
        result["why"] = f"pipeline scan failed: {exc}"[:300]
        return result
    result["status"] = "read" if work.get("resolved") else "read-empty"
    result["run"] = work
    if not work.get("resolved"):
        result["why"] = work.get("note")
    return result


def recent_decisions(root: Path, slug: str, identity: dict) -> dict:
    """What this agent said on the bus recently — its own emissions, not its inbox.

    DELIBERATELY READS ALREADY-SEEN HISTORY. The spec's Implementation
    Contract item 3: a drained inbox is not an idle agent, and the message
    cursor is not the boundary of what is worth recovering. An agent that
    drained everything before compacting has a cursor that says nothing and a
    history that says everything. Reading only the unseen tail would return
    cleanly and look like an answer, which is the case most likely to be got
    wrong.

    HONEST LIMIT, and it is named in the output rather than papered over: until
    its sibling contract f0152aba5a10 lands, an event does not carry the work
    it is about. So this returns what was SAID and cannot reliably return what
    it was said ABOUT. metis-g139 ruled the degrade (open item 1): degrade, and
    say so. This does.
    """
    result: dict[str, Any] = {
        "status": "unavailable",
        "why": None,
        "items": [],
        "work_reference": {
            "available": False,
            "why": "events do not yet name the work they are about; that is "
                   "sibling contract f0152aba5a10, unbuilt. These rows are "
                   "what was SAID, not what it was said ABOUT.",
        },
    }
    party = identity.get("party_uid")
    streams = root / "vault" / "events" / "streams"
    if not streams.is_dir():
        result["why"] = "no vault/events/streams/ — no bus history on this machine"
        return result
    if not party:
        result["why"] = "party uid unresolved; cannot tell this agent's emissions from anyone's"
        return result
    rows: list = []
    try:
        for stream in sorted(streams.glob("*.jsonl")):
            try:
                lines = stream.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines[-400:]:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # FIELD NAMES ARE READ FROM THE SCHEMA, NOT GUESSED. The bus
                # writes CloudEvents: the emitter is `source_uid` and the clock
                # is `time`. The first cut of this function read `data.from`
                # and `ts`/`at`, which exist nowhere in the envelope — so every
                # row sorted on an empty string and the "recent" five were
                # whatever happened to sit at the tail of file order. It
                # returned rows from four months earlier and looked right.
                # That is this spec's own named risk (a recovery that fills
                # gaps plausibly) reproduced inside the cure for it.
                origin = str(event.get("source_uid") or "")
                source = str(event.get("source") or "")
                if origin != party and f"/agents/{slug.lower()}" != source.lower():
                    continue
                data = event.get("data")
                if isinstance(data, str):
                    # Some rows carry `data` as a repr string rather than an
                    # object. Recovering a headline from it is not worth a
                    # parser; the row still counts and says so.
                    headline = data[:140]
                else:
                    data = data or {}
                    headline = str(data.get("headline") or data.get("subject") or "")[:140]
                stamp = str(event.get("time") or "")
                if not stamp:
                    continue
                rows.append({
                    "id": event.get("id", ""),
                    "at": stamp,
                    "type": event.get("type", ""),
                    "headline": headline,
                })
    except OSError as exc:
        result["why"] = f"stream read failed: {exc}"[:200]
        return result
    rows.sort(key=lambda r: r.get("at") or "", reverse=True)
    result["items"] = rows[:RECENT_DECISION_CAP]
    result["status"] = "read" if rows else "read-empty"
    if not rows:
        result["why"] = "no emissions found for this party in the scanned stream tails"
    return result


WORKING_TODO_CAP = 25


def working_todo(root: Path, slug: str = "") -> dict:
    """The working to-do list — the state most worth recovering, now READABLE.

    §Current State item 5 said the working to-do an agent keeps mid-session is
    harness-private, so it dies at compaction and the Studio has never been able
    to see it — "the single largest known gap in recovery", named rather than
    silently empty. Its Studio home was the list capsule, and this function's own
    refusal named it as `unbuilt`.

    IT IS BUILT. Capsule `f0153dc39b04`, dev-spec `f0152f241971`, ten criteria,
    `list_kind: working` and `working_list()` as the lookup. So the refusal is now
    the stale half of a declared-but-not-wired pair, and this is the wiring.

    THE THREE OUTCOMES ARE CARRIED THROUGH, NOT FLATTENED, because collapsing them
    is the exact defect `working_list` was shaped to prevent (`f0156ff72bc9`):

      found      — here is what you were doing. AVAILABLE; the gap is closed.
      absent     — you own no working list. Still a NAMED GAP, because the
                   Studio genuinely cannot tell you what you were doing; the
                   difference is that now it also names the cure.
      unreadable — the list is right there with your work in it and a line is
                   corrupt. Also a gap, and it must never read like `absent`:
                   an agent told "absent" makes a SECOND working list beside the
                   one holding everything they were doing.

    ABSENT AND UNREADABLE ARE BOTH `unavailable` AND THAT IS NOT A COLLAPSE.
    `f0156ff72bc9`'s rule is that they must never PRINT ALIKE, and they do not:
    different `outcome`, and `why` lines that say opposite things — one tells you
    to create a list, the other tells you not to. Bucketing them together is what
    keeps Implementation Contract item 5 honest, which is that a source which
    cannot answer is NAMED. What changed today is that a source which CAN answer
    now does.

    A RECOVERY TOOL MAY NOT FAIL TO BOOT. Mike's standing rule, verbatim: "I NEVER
    EVER want to see my agents telling me they are failing to boot." So the import
    is defensive and every failure becomes a NAMED unavailable — never a traceback
    on the one path an agent reaches when it has already lost its context.
    """
    if not slug:
        return {"status": "unavailable", "items": [],
                "why": "no agent slug was resolved, so no working list could be "
                       "looked up"}
    try:
        sys.path.insert(0, str(Path(root) / "vault" / "tools"))
        from lib import list_rows  # noqa: PLC0415
        result = list_rows.working_list(Path(root), slug)
    except Exception as exc:  # noqa: BLE001 — see the docstring: never raise here
        return {"status": "unavailable", "items": [],
                "why": f"the working-list reader could not be used "
                       f"({type(exc).__name__}: {exc}); the list substrate may be "
                       f"missing from this checkout"[:300]}

    outcome = result.get("outcome")
    if outcome == "absent":
        return {
            "status": "unavailable", "outcome": "absent", "uid": None, "items": [],
            "why": f"{slug} owns no working list, so what {slug} was doing is not "
                   f"recorded anywhere the Studio can read. The cure is one "
                   f"command: `python3 vault/tools/tropo-list.py new --title "
                   f"\"{slug} — working to-do\" --as {slug} --kind working`, and "
                   f"the next compaction recovers it.",
        }
    if outcome == "unreadable":
        return {
            "status": "unavailable", "outcome": "unreadable",
            "uid": result.get("uid"), "items": [],
            "why": f"{slug}'s working list {result.get('uid')} EXISTS and could not "
                   f"be read ({result.get('reason')}). Do not create a second one — "
                   f"your rows are in that file; repair it.",
        }

    # A row with NO `item_status` counts as OPEN, deliberately. `item_status` is
    # optional by the capsule and `add` does not stamp one, so "unstated" is the
    # normal state of a just-added row — found by adding seven real rows and
    # watching every one come back with no status. Erring the other way would
    # hide work an agent had just written down, which is the whole failure this
    # source exists to prevent.
    rows = result.get("rows") or []
    finished = {"done", "dropped"}
    open_rows = [r for r in rows if str(r.get("item_status") or "") not in finished]
    try:
        open_rows = list_rows.order_rows(open_rows, "item_rank")
    except Exception:  # noqa: BLE001 — ordering is a nicety, never a failure
        pass
    items = [
        {k: v for k, v in (
            ("item_id", r.get("item_id")),
            ("item_rank", r.get("item_rank")),
            ("item_status", r.get("item_status")),
            ("item_text", str(r.get("item_text") or "")[:220]),
            ("item_record", r.get("item_record")),
        ) if v is not None}
        for r in open_rows[:WORKING_TODO_CAP]
    ]
    return {
        "status": "read" if items else "read-empty",
        "outcome": "found",
        "uid": result.get("uid"),
        "items": items,
        "open_count": len(open_rows),
        "total_rows": len(rows),
        "why": "" if items else
               f"{slug}'s working list {result.get('uid')} has {len(rows)} row(s) "
               f"and none of them are open — the finished ones are still there.",
    }


def working_position(root: Path, slug: str, identity: dict, generation: str) -> dict:
    """Assemble the four sources and declare, per source, which one answered.

    The `unavailable` list is the contract's whole point (Implementation
    Contract item 5). It is a first-class field, not a footnote, because the
    agent reading it cannot detect a gap that is not named.
    """
    work = open_work(root, slug)
    pipeline = pipeline_position(root, slug, generation)
    decisions = recent_decisions(root, slug, identity)
    todo = working_todo(root, slug)
    sections = {
        "open_work": work,
        "pipeline": pipeline,
        "recent_decisions": decisions,
        "working_todo": todo,
    }
    unavailable = [
        {"source": name, "why": section.get("why")}
        for name, section in sections.items()
        if section.get("status") == "unavailable"
    ]
    return {
        **sections,
        "unavailable": unavailable,
        # Asserted explicitly so a test can hold it: none of the above is read
        # from the inbox cursor. A drained inbox must never read as an idle
        # agent, and the way to keep that true is to not source position from
        # the cursor at all.
        "derived_from_inbox_cursor": False,
        "sources_read": [name for name, section in sections.items()
                         if section.get("status", "").startswith("read")],
    }


# --------------------------------------------------------------------------- #
# The gesture                                                                   #
# --------------------------------------------------------------------------- #

def continue_session(root: Path, slug: str, generation=None, activation_run=None) -> Packet:
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]

    prepared_git = git_state(root)
    prepared_events = drain_events(root, slug, local_only=prepared_git['fetch_status'] != 'fetched')
    lifecycle = targets.lifecycle_lock(root, slug)
    lifecycle.__enter__()
    lock = None
    try:
        identity = read_live_generation(root, slug, generation, activation['path'])
        lock = acquire_lock(root, slug, generation, activation=activation)
        snapshot = read_snapshot(root, slug, identity)
        journal = load_or_open_journal(root, slug, generation, activation["run_uid"], activation)
        save_journal(root, slug, generation, journal, activation)

        packet = Packet(
            agent=slug,
            generation=generation,
            continuation_uid=journal["continuation_uid"],
            activation_run=activation,
            same_session=identity["identity_basis"] == "observed-session-binding",
            same_generation=identity["identity_basis"] == "observed-session-binding",
        )
        packet.snapshot = snapshot
        # AC3: decide the capture state from the attempt record, not from the
        # snapshot's absence. Absence is reported, never inferred.
        packet.snapshot_state = snapshot_state(
            snapshot, read_attempt_record(root, slug, identity))
        # The locker's addition, folded under AC3's family: this command reads
        # like a read and leaves a permanent journal row. Say so in its own
        # output rather than letting --help's "never claims re-anchored" be
        # taken to mean "writes nothing" — which is what argus-a185 took it to
        # mean, producing a continuation directory for a session that was
        # never compacted.
        packet.wrote = [{
            "path": str(journal_path(root, slug, generation, activation).parent
                        .relative_to(root)),
            "what": "a continuation journal for this run",
            "why": "it is the durable spool --attest picks up; a crash after "
                   "the drain must not be able to hide a message already "
                   "marked seen",
            "lineage": "untouched",
        }]
        packet.git = prepared_git
        journal["phases"].append("git")
        save_journal(root, slug, generation, journal, activation)

        summary, raw = prepared_events
        # Durable spool BEFORE any later phase can crash the process.
        journal["events_raw"] = raw
        journal["phases"].append("events")
        save_journal(root, slug, generation, journal, activation)
        packet.events = summary

        packet.recent_commits = recent_commits(root, slug, generation)
        packet.identity = identity_card(root, slug, identity)
        # AC1: "what was I doing", from the Studio's own records. Derived AFTER
        # the identity card because it needs the resolved party uid, and
        # deliberately NOT from the events cursor (AC2, case one).
        packet.working_position = working_position(
            root, slug, packet.identity, generation)
        packet.read_list, packet.not_to_read = derive_read_list(
            root, slug, identity, packet.identity
        )
        packet.reads_outstanding = reads_outstanding(root, slug, packet.read_list, identity, packet.continuation_uid)
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)
        packet.pointers = {
            "retirement_playbook": RETIREMENT_PLAYBOOK,
            "event_mechanics": EVENT_MECHANICS_POINTER,
            "attest_command": (
                f"python3 vault/tools/tropo-compact-continue.py "
                f"--agent {slug} --generation {generation} --activation-run {shlex.quote(activation['path'])} --attest"
            ),
        }

        # Item 3 (f015fcaf29b9): the broadcast is HELD until --attest. A run
        # that only names pointers has not re-anchored anything; the crew is
        # not told otherwise. The journal survives so --attest can pick up
        # this exact continuation uid. Only a prior attestation whose
        # fingerprints still cover these bytes earns plain "continued" —
        # zero outstanding files is not attestation, it is nothing to read.
        packet.broadcast = "held"
        # Status reads the HASH-BASED drift detector, never refresh_state():
        # refresh_state is presence-only (files exist) and cannot see content
        # drift after attest — T64's second-read defect, reproduced live. Plain
        # "continued" requires an attestation on record AND zero outstanding
        # (hashes matching); drift or no attestation -> pending-attest.
        attested_current = (
            packet.refresh.get("status") != "absent"
            and packet.reads_outstanding == 0
        )
        packet.status = "continued" if attested_current else "continued-pending-attest"
        journal["broadcast_pending"] = "awaiting --attest (reads outstanding)"
        journal["phases"].append("broadcast-held")
        save_journal(root, slug, generation, journal, activation)
        return packet
    finally:
        if lock is not None:
            release_lock(lock)
        lifecycle.__exit__(None, None, None)


RECOVERY_PACKET_NAME = "recovery-packet.json"
RECOVERY_PACKET_FIRST = "recovery-packet-first.json"


def save_recovery_packet(root: Path, packet: "Packet") -> list[dict]:
    """Write the recovery packet to the activation run, on EVERY run, no flag.

    metis-g142's finding, scoring AC6 of `f015cdfd8a8a` on my own real
    trigger:auto compaction this morning: *"AC6 says the agent 'records the
    packet' and a non-author scores THAT PACKET. There is no packet. G141's
    letter briefed him to save it with --json... A BRIEFING IS NOT A MECHANISM:
    he was told in writing and the step still did not happen, because nothing in
    the continue path requires the packet. Declared-but-not-wired, inside the
    acceptance criterion of the member meant to cure it."*

    She was right, and she is describing me. Her recommendation, verbatim:
    *"Either the continue path writes the packet by default, or AC6 names the
    attestation and says what it must contain. Control either way: run a
    continue and require the packet to exist with nobody told to save it."*
    This is the first branch, and that control is the test.

    TWO FILES, BECAUSE THEY ANSWER DIFFERENT QUESTIONS. `recovery-packet.json`
    is the latest and is overwritten every run. `recovery-packet-first.json` is
    written ONCE and never again — it is what the agent knew at its FIRST
    recovery, which is the only packet AC6's question is really about, and a
    later run must not be able to quietly improve it.

    IT NEVER RAISES. This runs on the one command an agent reaches after it has
    already lost its context, and Mike's rule is standing: "I NEVER EVER want to
    see my agents telling me they are failing to boot." A packet that cannot be
    written is reported in the run's own output, never as a traceback.
    """
    try:
        run = (getattr(packet, "activation_run", None) or {}).get("path")
        if not run:
            return [{"path": "", "what": "recovery packet NOT written",
                     "why": "no activation run resolved, so there is nowhere it "
                            "belongs", "lineage": "untouched"}]
        folder = Path(root) / run / "continuation"
        folder.mkdir(parents=True, exist_ok=True)
        latest = folder / RECOVERY_PACKET_NAME
        first = folder / RECOVERY_PACKET_FIRST
        write_first = not first.exists()

        # The rows go onto the packet BEFORE it is serialized, so the file on
        # disk names itself and is byte-identical to what --json prints. A
        # packet that does not mention the artifact it IS would be one more
        # record disagreeing with its own world.
        wrote = [{
            "path": str(latest.relative_to(root)),
            "what": "the recovery packet, written by the tool on every run",
            "why": "AC6 of f015cdfd8a8a scores THIS artifact, and a briefing to "
                   "save it by hand is not a mechanism (metis-g142)",
            "lineage": "untouched",
        }]
        if write_first:
            wrote.append({
                "path": str(first.relative_to(root)),
                "what": "what this agent knew at its FIRST recovery",
                "why": "create-only: a later run must not be able to quietly "
                       "improve the packet AC6 is asking about",
                "lineage": "untouched",
            })
        packet.wrote = list(getattr(packet, "wrote", None) or []) + wrote

        body = json.dumps(packet.to_dict(), indent=2, sort_keys=True)
        latest.write_text(body, encoding="utf-8")
        if write_first:
            first.write_text(body, encoding="utf-8")
        return []
    except Exception as exc:  # noqa: BLE001 — see the docstring: never raise here
        return [{"path": "", "what": "recovery packet NOT written",
                 "why": f"{type(exc).__name__}: {exc}"[:200],
                 "lineage": "untouched"}]


def render_human(packet: Packet) -> str:
    git = packet.git
    ident = packet.identity or {}
    snap = packet.snapshot or {}
    lines = [
        "=" * 72,
        f"Compact-Continue — {packet.agent} {packet.generation} "
        f"({'same session, same generation' if packet.same_session else 'explicit target; session unobserved'})",
        "=" * 72,
        "",
        "PRECOMPACT SNAPSHOT (what this session knew when compaction hit):",
    ]
    if snap.get("present"):
        data = snap.get("data") or {}
        lines.append(f"  written:       {data.get('written_at', 'unknown')} (trigger: {data.get('trigger', '?')})")
        open_rr = data.get("open_reply_required")
        if open_rr:
            lines.append(f"  open rr:       {json.dumps(open_rr)[:100]}")
        pipeline = data.get("pipeline_work")
        if pipeline:
            lines.append(f"  pipeline:      {json.dumps(pipeline)[:100]}")
        lines.append(f"  full:          {snap.get('path')}")
        lines.append("  (the delta between this and the fresh state below is yours to read)")
    else:
        lines.append(f"  {snap.get('reason', 'absent')} — {snap.get('path', '')}")
    state = packet.snapshot_state or {}
    if state:
        lines.append(f"  capture state: {state.get('state')} — {state.get('why')}")
    if snap.get('legacy_context'):
        lines.append(f"  Historical snapshot (unbound; not caller identity): {snap['legacy_context']['path']}")
    lines += [
        "",
        "IDENTITY CARD (who and where you are — read this first):",
        f"  agent:         {packet.agent} ({packet.generation})",
        f"  identity_basis: {ident.get('identity_basis')}",
        f"  latest generation: {ident.get('latest_generation')} (context only)",
        f"  party uid:     {ident.get('party_uid') or 'UNRESOLVED — resolve before emitting'}",
        f"  root uid:      {ident.get('agent_root_uid') or 'unknown'}",
        f"  unified entry: {ident.get('unified_entry') or 'unknown'}",
        f"  sleeve:        {ident.get('sleeve') or 'unknown'}",
        f"  clone:         {ident.get('clone_path', '')}",
        f"  git:           branch {git.get('branch', '?')} | remote "
        f"{git.get('remote', '?')} | fetch {git.get('fetch_status', '?')}"
        + (f" — {git.get('fetch_error')}" if git.get("fetch_error") else ""),
        f"  discipline:    {ident.get('git_discipline', '')}",
        f"  emit shape:    {ident.get('emit_shape', '')}",
        "",
        f"Status:        {packet.status}",
        f"Continuation:  {packet.continuation_uid}",
        f"Activation:    {packet.activation_run.get('run_uid', '')} "
        f"({packet.activation_run.get('path', '')})",
        *[f"Skipped:       {s['path']} (unreadable; not named for this target: {s['reason']})"
          for s in packet.activation_run.get('skipped_journals', [])],
        f"Lineage:       unchanged (nothing born, nothing retired)",
        "",
        f"               local {git.get('local_sha', '')[:8]} | "
        f"origin/main {git.get('remote_sha', '')[:8]} | "
        f"ahead {git.get('ahead')} behind {git.get('behind')}",
        f"               dirty {len(git.get('dirty_tracked', []))} tracked, "
        f"{len(git.get('untracked', []))} untracked",
        "",
        f"Events:        {packet.events.get('state', '?')} | "
        f"{packet.events.get('new_events', 0)} new | "
        f"{packet.events.get('unanswered_reply_required', 0)} unanswered reply_required",
    ]
    if packet.events.get("state") == "local-only":
        lines.append(
            "               fetch failed: remote debt is NOT known to be zero"
        )
    for debt in packet.events.get("debts", [])[:5]:
        lines.append(f"                 - {debt['id']} {debt['from']}: {debt['headline']}")
    lines.append("")
    lines.append("Recent work:")
    for commit in packet.recent_commits:
        lines.append(
            f"                 {commit['sha']} [{commit['ownership']}] {commit['subject']}"
        )
    lines.append("")
    position = packet.working_position or {}
    if position:
        work = position.get("open_work") or {}
        pipeline = position.get("pipeline") or {}
        decisions = position.get("recent_decisions") or {}
        todo = position.get("working_todo") or {}
        lines.append("WORKING POSITION — what you were doing (sourced, never inferred):")

        # The working to-do goes FIRST and is never elided. It is the only source
        # here written BY the agent ABOUT the agent's own next move; the other
        # three are inferred from the substrate. It was captured into the recovery
        # packet from the day it was wired and never rendered, so it reached a JSON
        # file nobody reads at boot and not the screen — and because the only line
        # that mentioned it was the `unavailable` loop below, a list that FAILED
        # printed and a list that WORKED stayed silent. Exactly inverted, and the
        # feature's whole purpose ("the single largest known gap in recovery")
        # was invisible whenever it was working. Found the hard way: I compacted,
        # read this report, and got my own notes from the harness instead of from
        # here, where row r31 said READ FIRST AFTER COMPACT. [talos-t87, 2026-09-20]
        todo_read = todo.get("status", "").startswith("read")
        items = todo.get("items") or []
        if todo_read and not items:
            # FOUND-BUT-EMPTY is its own outcome and must not wear the found
            # sentence with a zero in it ("0 row(s) — YOUR OWN WORDS about your
            # next move" reads like a defect). The list answered; it is simply
            # empty, and that is a different world from "no list" and from
            # "unreadable". Same rule as f0156ff72bc9, one layer down: the three
            # must not print alike, and neither must the fourth.
            lines.append("  working to-do: your list is present and EMPTY — you recorded "
                         "nothing before compacting. Nothing was lost; there was nothing "
                         "to lose.")
        elif todo_read:
            # "in the list's own order" and not "newest last": the rows come back
            # ordered by `item_rank`, which is the list's ordering and not a
            # timestamp — r4 can legitimately follow r31. Labelling it chronological
            # would be an unverified claim about ordering printed as a fact.
            lines.append(f"  working to-do: {len(items)} row(s) — YOUR OWN WORDS about your "
                         f"next move, in the list's own order (item_rank); last {min(len(items), 6)} shown")
            for item in items[-6:]:
                rec = f" [{item['item_record']}]" if item.get("item_record") else ""
                lines.append(f"                 {item.get('item_id')}{rec} "
                             f"{item.get('item_text')}")
        else:
            lines.append(f"  working to-do: UNAVAILABLE — {todo.get('why')}")

        if work.get("status") == "read":
            lines.append(f"  open work:     {work.get('total', 0)} record(s) "
                         f"[{work.get('finder')}]")
            for item in (work.get("items") or [])[:8]:
                lines.append(f"                 {item.get('uid')} {item.get('type')}/"
                             f"{item.get('status')} — {item.get('title')}")
            if work.get("why"):
                lines.append(f"                 ({work['why']})")
        else:
            lines.append(f"  open work:     UNAVAILABLE — {work.get('why')}")
        run = (pipeline.get("run") or {})
        if pipeline.get("status") == "read":
            lines.append(f"  pipeline:      {run.get('run_folder')} "
                         f"step={run.get('current_step')} "
                         f"(last acted {run.get('last_actor_event_ts')})")
        else:
            lines.append(f"  pipeline:      none found — {pipeline.get('why')}")
        if decisions.get("status", "").startswith("read"):
            lines.append(f"  you last said ({len(decisions.get('items') or [])} on the bus, "
                         f"already-seen history included deliberately):")
            for item in (decisions.get("items") or [])[:5]:
                lines.append(f"                 {item.get('at')} {item.get('headline')}")
        else:
            lines.append(f"  recent bus:    UNAVAILABLE — {decisions.get('why')}")
        for gap in position.get("unavailable") or []:
            lines.append(f"  UNAVAILABLE:   {gap.get('source')} — {gap.get('why')}")
        lines.append("")
    if packet.wrote:
        lines.append("THIS RUN WROTE (a read-shaped command that leaves a record says so):")
        for written in packet.wrote:
            lines.append(f"  {written.get('path')} — {written.get('what')}")
            lines.append(f"           ({written.get('why')}; lineage {written.get('lineage')})")
        lines.append("")
    lines.append("READ LIST — these specific files, in order (then attest):")
    for item in packet.read_list:
        label = 'read' if item.get('present', True) else 'unavailable'
        lines.append(f"  {label}:    {item['path']}")
        lines.append(f"           ({item['why']})")
    for item in packet.not_to_read:
        lines.append(f"  NOT read: {item['path']} — {item['why']}")
    lines.append("")
    if packet.reads_outstanding:
        lines.append(
            f"NOT re-anchored: {packet.reads_outstanding} read(s) outstanding."
        )
        lines.append(
            "  The crew is NOT told you are re-anchored until they are done."
        )
    elif packet.refresh.get("status") != "absent":
        lines.append("Reads attested for these bytes (broadcast dedupe owns re-emits).")
    else:
        lines.append("No attestation on record — run --attest after the reads.")
    lines.append(f"Attest:        {packet.pointers.get('attest_command', '--attest')}")
    lines.append(f"Broadcast:     {packet.broadcast}")
    lines.append(f"Refresh:       {packet.refresh.get('status', 'absent')}")
    lines.append(f"Retirement:    {packet.pointers.get('retirement_playbook', '')}")
    lines.append(f"Events how-to: {packet.pointers.get('event_mechanics', '')}")
    lines.append("=" * 72)
    return "\n".join(lines)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Same-session re-anchor after context compaction. Never births, "
            "retires, or writes lineage."
        )
    )
    # Required for a continuation, but --print-trigger is a pure read that
    # harness authors and the trigger-copy validator call without an agent.
    parser.add_argument("--generation")
    parser.add_argument("--activation-run")
    parser.add_argument("--bind-session", action="store_true")
    parser.add_argument("--agent", default=None, help="agent slug (required)")
    parser.add_argument("--json", action="store_true", help="emit the packet as JSON")
    parser.add_argument("--studio", default=None, help="studio root (default: auto)")
    parser.add_argument(
        "--print-trigger",
        action="store_true",
        help="print the canonical trigger line and exit",
    )
    parser.add_argument(
        "--attest",
        action="store_true",
        help=(
            "after doing the read list: record the attestation (real "
            "fingerprints) and emit the held broadcast. Without this flag "
            "the run never claims re-anchored."
        ),
    )
    args = parser.parse_args(argv)

    if args.print_trigger:
        print(TRIGGER_LINE)
        return 0
    if not args.agent:
        parser.error("--agent is required (the tool never infers an agent slug)")

    try:
        root = resolve_studio_root(args.studio)
        if args.bind_session:
            result = targets.bind(root, args.agent, args.generation, args.activation_run)
            # The durable half of the binding (f0159d2e3913): one session line in the
            # bound Studio's tool-call log, so any machine can attribute this
            # session's calls at read time. A write failure never fails the bind, and
            # neither does a missing log module (Argus A195's ruling, evt 1413).
            try:
                from lib import tool_log
            except ImportError as exc:
                result["tool_log_session_line"] = (
                    f"skipped: tool_log unavailable: {type(exc).__name__}: {exc}")
            else:
                result["tool_log_session_line"] = tool_log.write_session(
                    root, result.get("agent"), result.get("generation"))
            print(json.dumps(result))
            return 0
        packet = (
            attest_reads(root, args.agent, args.generation, args.activation_run)
            if args.attest
            else continue_session(root, args.agent, args.generation, args.activation_run)
        )
    except (ContinueRefusal, targets.TargetError) as exc:
        if args.json:
            print(json.dumps({"status": "refused", "reason": str(exc)}, indent=2))
        else:
            print(f"REFUSED: {exc}", file=sys.stderr)
        return 2

    # EVERY path, both --attest and the plain run, and deliberately NOT behind
    # --json: a flag the agent has to remember is the briefing metis-g142's
    # finding says does not work. The packet is appended to `wrote` first so the
    # run's own "THIS RUN WROTE" section names it.
    # `save_recovery_packet` appends its own rows to `packet.wrote` before it
    # serializes, so the file on disk names itself; anything it RETURNS is a
    # failure row, which still has to reach the agent's eyes.
    #
    # DO NOT "SIMPLIFY" THIS BACK TO `packet.wrote = (packet.wrote or []) +
    # save_recovery_packet(...)`. That is what it said, and Python evaluates the
    # left operand FIRST: the one-row list is captured, the call then appends two
    # rows to packet.wrote, and the assignment overwrites all of it with the
    # stale capture. The file on disk listed three artifacts while the agent's
    # own screen listed one — two readers of one fact with only one updated, in
    # the very tool that exists to tell an agent the truth about its own state.
    failures = save_recovery_packet(root, packet)
    if failures:
        packet.wrote = list(getattr(packet, "wrote", None) or []) + failures

    if args.json:
        print(json.dumps(packet.to_dict(), indent=2, sort_keys=True))
    else:
        print(render_human(packet))
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
