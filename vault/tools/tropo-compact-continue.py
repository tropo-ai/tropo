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
cli_command: "python3 vault/tools/tropo-compact-continue.py --agent <slug> [--generation GEN] [--activation-run PATH] [--json] [--studio PATH] [--attest|--bind-session|--print-drained {history,overflow}|--probe-recovery-readers]"
script_path: vault/tools/tropo-compact-continue.py
belt: true
belt_moment: boot and recover
belt_invocation: "python3 vault/tools/tropo-compact-continue.py --agent <slug>"
belt_hint: "Same generation: never `born`."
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
    probe_recovery_readers:
      type: boolean
      description: "Read only, with agent: print working_todo's dict for that owner unchanged and the print rule's counts on the post-upgrade battery's synthetic fixture, as one JSON object, and exit. Never continues, fetches, drains, binds, attests or snapshots; refused beside any other flag (dev-spec f0152d36c336, exercise C)."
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
trigger_description: "Reach for this the moment a session was compacted or its context opens with a summary of its own earlier part. Run it BEFORE any other work and never run born: born mints a phantom successor for a session that is still alive. Also correct when an imminent auto-compact warning appears — context pressure routes here, not to retirement."
created: 2026-08-12
created_by: talos-t41
modified: 2026-10-07
modified_by: talos-t110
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
    "If this agent session was compacted or auto-compacted, or your context opens "
    "with a summary of an earlier part of this same session, do not activate and never run `born`. Run "
    "`python3 vault/tools/tropo-compact-continue.py --agent <slug>` before any other work."
)
# "or you no longer remember completing boot" left this sentence 2026-12-06 (argus-a224,
# task f0156db766f2; wording by argus-a223, Mike 4 December: "Yes, I approve"). It was
# literally true of every brand-new agent: in the owner pilot fresh sessions ran
# compaction recovery first, and one asked the person for an activation-run path.
# Known gap, on the record: a session that lost its context with no summary and no
# notice matched the old words and does not match these (Talos T126's state table).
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
    # The docs page a reader lands on after a compaction (dev-spec f015da656468 AC12): it
    # quotes the line for people and ships in every box, so a reworded copy there is a
    # validator failure like any other surface. Added 2026-09-29 by talos-t101.
    "vault/files/my-ai-session-was-compacted-f015c99b27b1.md": "markdown",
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
#: The recovery's closing line (f0155821f22d, Argus A219 24 Oct 2026). It used to be a bare pointer to the retirement playbook, which an
#: agent whose compaction summary named a closing step read as a pointer to the procedure; the doctrine says a compaction routes HERE,
#: never to retirement. A printed sentence, not a gate: nothing in this tool refuses anything.
RETIREMENT_RULE = (
    "compaction never authorizes retirement; only the principal's explicit word, quoted in this session, ends your session. "
    "An offer or a list of options (\"retire if you want\"), or a summary that quotes one, is not that word. "
    "If Mike has ended it, the procedure is " + RETIREMENT_PLAYBOOK
)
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
    # f0153bb9806c layer 1: the post-compaction check-in, drafted from the position and the open conversations.
    checkin: dict = field(default_factory=dict)
    # f015cdfd8a8a, the locker's addition: what this invocation wrote. A
    # read-shaped command that leaves a permanent journal row must say so.
    wrote: list = field(default_factory=list)
    pointers: dict = field(default_factory=dict)
    #: why a written broadcast is not on origin; "" when there is nothing to say.
    broadcast_detail: str = ""

    def to_dict(self) -> dict:
        return {
            **({"broadcast_detail": self.broadcast_detail} if self.broadcast_detail else {}),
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
            "checkin": self.checkin,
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


def commit_is_self(subject: str, slug: str, generation: str) -> bool:
    """This generation's commit, by its subject alone (C3 AC5): the crew's form
    `<slug> <GEN>:` (368 of the last 400 subjects on 2026-09-28) or the older
    `<slug>-<gen>:`, compared case-insensitively. No trailer is read: every trailer in
    the last 400 commits names a Claude model, and every author is Maz."""
    head = subject.lower()
    return any(head.startswith(form.lower()) for form in
               (f"{slug} {generation}:", f"{slug}-{generation}:"))


def read_commits(root: Path, slug: str, generation: str,
                 limit: int = RECENT_COMMIT_DEFAULT) -> tuple:
    """(commits, outcome). Commits carry their author as data; subjects are never
    interpolated into a shell. When no commit is this generation's, repository-recent
    commits are shown labelled ``ownership: unresolved`` rather than claimed.

    outcome is `{"state": found|none|absent|failed, "why"}`, four distinct answers
    where a failed `git log` used to return [] and read like an empty history:
    none is a work tree on an unborn branch, absent a root that is not a work tree,
    failed a log that exits nonzero in a work tree that has commits.
    """
    proc = run(
        ["git", "log", "-n", str(limit * 20), "--no-merges", "--format=%H%x00%an%x00%s"],
        root,
    )
    if proc.returncode != 0:
        inside = run(["git", "rev-parse", "--is-inside-work-tree"], root)
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return [], {"state": "absent", "why": f"{root} is not a git work tree"}
        head = run(["git", "symbolic-ref", "-q", "HEAD"], root)
        if head.returncode == 0 and run(
                ["git", "rev-parse", "-q", "--verify", head.stdout.strip()], root).returncode != 0:
            return [], {"state": "none",
                        "why": f"{head.stdout.strip()} has no commits yet (an unborn branch)"}
        return [], {"state": "failed",
                    "why": f"git log exited {proc.returncode}: "
                           f"{(proc.stderr or proc.stdout).strip()[:300]}"}
    mine: list[dict] = []
    everything: list[dict] = []
    for line in proc.stdout.splitlines():
        sha, _, rest = line.partition("\x00")
        author, _, subject = rest.partition("\x00")
        if not sha:
            continue
        entry = {"sha": sha[:8], "subject": subject, "author": author, "ownership": "self"}
        if commit_is_self(subject, slug, generation):
            mine.append(entry)
            if len(mine) >= limit:
                break
        elif len(everything) < limit:
            everything.append({**entry, "ownership": "unresolved"})
    commits = mine if mine else everything
    if not commits:
        return [], {"state": "none", "why": "the log is empty"}
    return commits, {"state": "found",
                     "why": (f"{len(mine)} of this generation's own commits" if mine else
                             f"none is {slug} {generation}'s; {len(everything)} recent commits "
                             f"shown unresolved")}


def recent_commits(root: Path, slug: str, generation: str, limit: int = RECENT_COMMIT_DEFAULT) -> list:
    """The commits alone, for callers that keep a list (tropo-precompact-snapshot.py counts
    a non-empty result as a resolved section); read_commits carries the outcome."""
    return read_commits(root, slug, generation, limit)[0]


# --------------------------------------------------------------------------- #
# Event truth — fetch first, spool before later phases                          #
# --------------------------------------------------------------------------- #

_CHECK_EVENTS_MODULES: dict = {}


def check_events_module(root: Path):
    """The Studio's own tropo-check-events.py, loaded once per path for the names this tool
    imports rather than copies (C3 items 3 and 4): MESSAGING_TYPES, _BODY_FIELDS and
    _renderable_body. The Studio's copy, never this file's neighbour, so a recovery run in
    another Studio reads that Studio's fields.

    Any failure to load it, a SystemExit at import included, is raised as ImportError naming
    the file, so each caller's degraded branch handles it: a copy that is missing, broken or
    exits on import must cost a recovery one section, never the whole report (sa.skeptic 227,
    finding 3)."""
    path = _tool(root, "tropo-check-events.py")
    key = str(path)
    if key not in _CHECK_EVENTS_MODULES:
        spec = importlib.util.spec_from_file_location(
            f"check_events_for_recovery_{len(_CHECK_EVENTS_MODULES)}", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:  # noqa: BLE001 - a SystemExit at import too
            sys.modules.pop(spec.name, None)
            raise ImportError(f"{path} could not be loaded: {type(exc).__name__}: {exc}") from exc
        _CHECK_EVENTS_MODULES[key] = module
    return _CHECK_EVENTS_MODULES[key]


def event_text(root: Path, data) -> str:
    """An event's text through check-events' shared body fields, IN FULL: that tool's own
    renderer cuts at 120 characters, and a recovery must never cut a drained message."""
    if isinstance(data, str):
        return data
    if not isinstance(data, dict):
        return ""
    try:
        renderer = check_events_module(root)._renderable_body
    except Exception as exc:  # noqa: BLE001 - a missing renderer must not lose a drained message
        # The Studio's check-events is missing or will not load (sa.skeptic 227, finding 3).
        # The event was drained, so it is still shown, whole, as its raw data, and says why.
        return (f"(check-events' renderer unavailable: {type(exc).__name__}: {exc}; raw data "
                f"follows) {json.dumps(data, sort_keys=True)}")
    return renderer(data)


def drained_entry(root: Path, event: dict) -> dict:
    """What a recovery shows of one drained event: sender, time and full text."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    return {"id": event.get("id", ""), "type": event.get("type", ""),
            "from": data.get("from") or event.get("source_uid") or event.get("source") or "?",
            "time": event.get("time", ""), "reply_required": bool(data.get("reply_required")),
            "text": event_text(root, event.get("data"))}


def drain_events(root: Path, slug: str, *, local_only: bool) -> tuple[dict, dict]:
    """Run the shipped drain once and return (summary, raw packet).

    The caller spools the raw new events BEFORE any step that can refuse (C3 AC3): a
    parent crash or a refusal after draining must not be able to hide a message the
    drain already marked seen. `drained_events` is every NEWLY drained event with its
    sender, time and full text; an unanswered request seen before is a debt, never new.
    """
    tool = _tool(root, "tropo-check-events.py")
    summary: dict[str, Any] = {
        "state": "local-only" if local_only else "current",
        "drain_status": "ok",
        "new_events": 0,
        "drained_events": [],
        "unanswered_reply_required": 0,
        "debts": [],
        "debt_senders": [],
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
    new_events = [e for e in raw.get("new_events") or [] if isinstance(e, dict)]
    summary["drained_events"] = [drained_entry(root, e) for e in new_events]
    summary["new_events"] = len(summary["drained_events"])
    summary["unanswered_reply_required"] = len(unanswered)
    seen_senders = set()
    for event in unanswered:
        # EVERY sender, not the first 20 debts: the check-in goes to each agent waiting on an answer, a request with no `from` text
        # still names its sender by `source_uid`, and one agent (vela) owes 25 (a reviewer's finding, 24 Oct 2026).
        sender = event.get("source_uid") or (event.get("data") or {}).get("from") or ""
        if sender and sender not in seen_senders:
            seen_senders.add(sender)
            summary["debt_senders"].append({"from": str((event.get("data") or {}).get("from") or ""),
                                            "from_uid": str(event.get("source_uid") or "")})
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
# The drained-events spool (C3 AC3): one file per open continuation, appended by   #
# every continue run, printed and cleared only by an attested --attest.          #
# --------------------------------------------------------------------------- #

SPOOL_NAME = "drained-events.jsonl"
#: Where an attested attest's clear MOVES the lines its report named (history, overflow), one
#: {"class", "event"} record per line, so the --print-drained command that report printed
#: still prints them once the spool is cleared (sa.skeptic 231, ruling 1). Git-ignored with
#: the spool: the ignore line is drained-events*.jsonl.
WITHHELD_NAME = "drained-events.withheld.jsonl"


def spool_path(root: Path, activation: dict) -> Path:
    return root / activation["path"] / "continuation" / SPOOL_NAME


#: The spool's own lock (sa.skeptic 231, ruling 2: design A with the graft the builder ruled in
#: sa.skeptic 235). append_spool and clear_after_print's spool IO serialise on it, so no line
#: appended here lands on a file the clear then replaces or unlinks. It is NOT recovery.lock:
#: attest holds recovery.lock across emit_broadcast's tropo-emit-event subprocess, and a continue
#: run holds it across its whole packet build, so an append waiting on that lock could wait
#: seconds with what the drain consumed only in this process's memory. Every holder of
#: spool.lock holds it across file IO only: never across a subprocess, an emit or the journal
#: clear. Lock order: the clear takes recovery.lock, then spool.lock; the append takes
#: spool.lock alone and waits on nothing while it holds it, so there is no cycle.
SPOOL_LOCK_NAME = "spool.lock"
#: How long a spool.lock taker waits before it goes on without the lock. Design B measured
#: the spool's critical sections on a kept 2.9 MB fresh-clone flood spool (plans.json r2-sidecar
#: and the race judges, sa.skeptic 235): read_spool 49 ms, the append 18 ms, the reclaim (design
#: B's clear) 16 ms. 5 s is two orders of magnitude over the longest, so only a holder that
#: is stopped (SIGSTOP, a debugger), never one that is working, runs it out. Past it the append
#: still appends and says so, because it runs before any step that can refuse (C3 AC3) and so
#: this lock must not refuse; the clear keeps the whole spool for the next attest and says so.
#: A repeat at worst, never a lost line and never a hang.
SPOOL_LOCK_WAIT = 5.0
SPOOL_LOCK_POLL = 0.05


def spool_lock_path(root: Path, activation: dict) -> Path:
    return root / activation["path"] / "continuation" / SPOOL_LOCK_NAME


def _flock_now(handle) -> bool:
    """One try at the lock `handle` is open on, without blocking: False when another holder
    has it. Through the lib's own guarded fcntl, the primitive file_lock takes."""
    try:
        targets.fcntl.flock(handle, targets.fcntl.LOCK_EX | targets.fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def acquire_spool_lock(root: Path, activation: dict, *, wait: float) -> tuple:
    """spool.lock: `(handle, "")` once held, else `(None, why)`. It polls for at most `wait`
    seconds and never raises: a lock it cannot take costs the lock, never the caller's work.
    flock is per open file, so it excludes a holder in this process as in another."""
    path = spool_lock_path(root, activation)
    if getattr(targets, "fcntl", None) is None:
        return None, f"this host has no fcntl, so {path.name} cannot be taken"
    handle = None
    deadline = time.monotonic() + wait
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+")
        while not _flock_now(handle):
            if time.monotonic() >= deadline:
                handle.close()
                return None, f"another run held {path.name} for more than {wait:g}s"
            time.sleep(SPOOL_LOCK_POLL)
    except OSError as exc:
        if handle is not None:
            handle.close()
        return None, f"{path.name} could not be locked: {type(exc).__name__}: {exc}"
    return handle, ""


def release_spool_lock(handle) -> None:
    if handle is not None:
        try:
            targets.fcntl.flock(handle, targets.fcntl.LOCK_UN)
        finally:
            handle.close()


def append_spool(root: Path, activation: dict, raw: dict) -> tuple:
    """Append each newly drained raw event, by id, never replacing what is there: a second
    continue run before attest resumes the same continuation and keeps the first run's
    events. Created if absent, even when this drain brought nothing.

    Under spool.lock, which clear_after_print holds from its read of the spool to its replace
    or unlink, so no line appended here is lost to a clear (sa.skeptic 231, ruling 2). The wait
    is SPOOL_LOCK_WAIT and never refuses: past it the events are appended without the lock, and
    the run says so. Returns `(path, unlocked)`: unlocked is "" when the lock was held, else why
    it was not. The lock is let go before this returns."""
    lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)
    try:
        path = _append_spool(root, activation, raw)
    finally:
        release_spool_lock(lock)
    return path, unlocked


def _append_spool(root: Path, activation: dict, raw: dict) -> Path:
    """The append itself, under append_spool's lock."""
    path = spool_path(root, activation)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                seen.add(json.loads(line).get("id"))
            except (ValueError, AttributeError):
                continue
    fresh = [e for e in (raw or {}).get("new_events") or []
             if isinstance(e, dict) and e.get("id") not in seen]
    with path.open("a", encoding="utf-8") as handle:
        for event in fresh:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
    return path


def read_spool(root: Path, activation: dict) -> dict:
    """`{outcome: events|none|absent|malformed, events, path, why, bad_lines}`. Absent is the
    shape of a continuation the old tool opened, which never wrote one. A line that does not
    parse is skipped and NAMED in `bad_lines`, and every event around it is still read: one
    torn line must not hide the events after it, and the line stays in the spool, since
    clear_after_print removes only what an attest printed (sa.skeptic 227, finding 2).
    Malformed is a spool with no readable event and at least one bad line, or one that cannot
    be read at all."""
    path = spool_path(root, activation)
    rel = path.relative_to(root).as_posix()
    result = {"outcome": "absent", "events": [], "path": rel, "why": "", "bad_lines": []}
    if not path.exists():
        result["why"] = (f"no spool at {rel}: a continuation the old tool opened never wrote "
                         f"one, so what its drain consumed is not on disk")
        return result
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        result.update(outcome="malformed", why=f"{rel} could not be read: {type(exc).__name__}: {exc}")
        return result
    events = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            result["bad_lines"].append(f"{rel}:{number} does not parse ({exc})")
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            result["bad_lines"].append(f"{rel}:{number} is not an event object")
    result["events"] = [drained_entry(root, e) for e in events]
    if events:
        result["outcome"] = "events"
    elif result["bad_lines"]:
        result.update(outcome="malformed", why="; ".join(result["bad_lines"]))
    else:
        result.update(outcome="none",
                      why=f"{rel} holds no events: the continue drain brought nothing new")
    return result


def delete_spool(root: Path, activation: dict) -> None:
    spool_path(root, activation).unlink(missing_ok=True)


def withheld_path(root: Path, activation: dict) -> Path:
    return root / activation["path"] / "continuation" / WITHHELD_NAME


def read_withheld(root: Path, activation: dict, name: str) -> dict:
    """`{path, exists, events, bad_lines}`: the events of class `name` that attested attests
    moved out of the spool, each shown as the spool's are. A line that does not parse is named
    in `bad_lines`, never hidden. A pure read."""
    path = withheld_path(root, activation)
    rel = path.relative_to(root).as_posix()
    result = {"path": rel, "exists": path.is_file(), "events": [], "bad_lines": []}
    if not result["exists"]:
        return result
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        result["bad_lines"].append(f"{rel} could not be read: {type(exc).__name__}: {exc}")
        return result
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:   # worded apart from read_spool's line on purpose
            result["bad_lines"].append(f"{rel}:{number} is not JSON ({exc})")
            continue
        if not isinstance(record, dict) or not isinstance(record.get("event"), dict):
            result["bad_lines"].append(f"{rel}:{number} is not a moved event")
        elif record.get("class") == name:
            result["events"].append(drained_entry(root, record["event"]))
    return result


# --------------------------------------------------------------------------- #
# The print rule (C3 AC3, bounded amendment of 2026-09-28, argus-a204 on Mike's word). #
# --------------------------------------------------------------------------- #

#: The most drained events of this generation a recovery prints in full. One named constant.
DRAINED_PRINT_CAP = 100

#: The two classes a recovery names instead of printing; never merged. Read through
#: withheld_why, which fills in the cap in force when the report is built.
WITHHELD_WHY = {
    "history": ("dated before this generation's born_at: drain receipts are per clone and "
                "git-ignored, so the first drain in a fresh clone, a new worktree or a "
                "re-provisioned VM delivers every event ever addressed to the agent"),
    "overflow": "this generation's events beyond the newest {cap}",
}


def withheld_why(name: str) -> str:
    """Why a class is named and not printed. The overflow sentence names DRAINED_PRINT_CAP as it
    is when the report is built, never as it was at import: an f-string here said "beyond the
    newest 100" beside a cap of 2 (sa.skeptic 231, overflow-why-text-baked-at-import)."""
    return WITHHELD_WHY[name].format(cap=DRAINED_PRINT_CAP)


def event_stamp(event: dict):
    """A drained event's time as a UTC datetime, or None when it does not read. A withheld
    class is ordered and dated by this, never by the raw string: an offset stamp beside a Z
    stamp, or a fractional second beside a whole one, sorts wrong as text, and a time that does
    not read is no time at all (sa.skeptic 231, history-order-raw-string-sort)."""
    return parse_stamp(event.get("time"))[0]


def drained_command(slug: str, generation: str, activation: dict) -> str:
    """The command that prints a withheld class of this continuation's spool, whole."""
    return (f"python3 vault/tools/tropo-compact-continue.py --agent {slug} --generation "
            f"{generation} --activation-run {activation['path']} --print-drained")


def bound_drained(entries: list, born: dict, spool_rel: str, command: str) -> dict:
    """What every exit path prints of the drained events: the continue run, attest, both
    refusal shapes and the escaping error (C3 AC3, bounded amendment of 2026-09-28).

    Printed in full: events dated at or after this generation's born_at (born_row), newest
    first, up to DRAINED_PRINT_CAP. Named, never printed: events dated before born_at
    (history) and this generation's events over the cap (overflow), each one line with its
    count, oldest and newest time, the spool path and the command that prints it. An event
    whose time does not read is never history and never the first over the cap: it cannot be
    shown to be older than any other, so the cap withholds the oldest dated events before it,
    and it is printed after the dated ones. When
    born_at is unknown every event is eligible, and the result says so. A clone with no drain
    receipts delivered 2,592 events to talos and 4,079 to argus on 2026-09-28; printed whole
    they were 2.1 MB of report after a compaction.

    `{printed, withheld, born_known, born, accounted}`: `accounted` is every id the report
    accounts for, printed or named, which an attested attest clears from the spool."""
    born_at = born.get("born_at") if born.get("known") else None
    history, dated, undated = [], [], []
    for index, entry in enumerate(entries):
        stamp, _date_only = parse_stamp(entry.get("time"))
        if stamp is None:
            undated.append(entry)
        elif born_at is not None and stamp < born_at:
            history.append(entry)
        else:
            dated.append((stamp, index, entry))
    dated.sort(key=lambda item: (item[0], item[1]), reverse=True)   # newest first
    eligible = [entry for _stamp, _index, entry in dated] + undated
    # The cap withholds the oldest DATED events first: an undated event keeps its slot, printed
    # after the dated ones (sa.skeptic 231, undated-first-withheld-and-named-by-garbage).
    timed, untimed = eligible[:len(dated)], eligible[len(dated):]
    room = max(DRAINED_PRINT_CAP - len(untimed), 0)
    printed = timed[:room] + untimed[:DRAINED_PRINT_CAP]
    overflow = timed[room:] + untimed[DRAINED_PRINT_CAP:]
    withheld = []
    for name, events in (("history", history), ("overflow", overflow)):
        if not events:
            continue
        # Oldest and newest by the parsed stamp; a time that does not read names nothing.
        stamped = sorted((e for e in events if event_stamp(e) is not None), key=event_stamp)
        withheld.append({"class": name, "count": len(events),
                         "oldest": stamped[0].get("time") if stamped else None,
                         "newest": stamped[-1].get("time") if stamped else None,
                         "spool": spool_rel, "command": f"{command} {name}",
                         "why": withheld_why(name)})
    history.sort(key=event_stamp, reverse=True)
    return {"printed": printed, "withheld": withheld, "born_known": born_at is not None,
            "born_text": born.get("born_at_text") if born_at is not None else born.get("why"),
            "accounted": [e.get("id") for e in entries if e.get("id")],
            # For --print-drained and the attest's move; never copied into a packet or a refusal.
            "members": {"history": history, "overflow": overflow}}


def print_withheld(root: Path, slug: str, generation, activation_run, name: str,
                   as_json: bool = False) -> int:
    """`--print-drained history|overflow`: one class a report named, whole, newest first. A pure
    read of this continuation's spool, by the same print rule, and of the withheld file: an
    attested attest MOVES the lines its report named out of the spool into that file, so the
    command the report printed still prints them after the clear (sa.skeptic 231, ruling 1).
    With --json, one JSON document (ruling 6)."""
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]
    spool = read_spool(root, activation)
    members = []
    if spool["outcome"] == "events":
        bounded = bound_drained(spool["events"], born_row(root, slug, generation), spool["path"],
                                drained_command(slug, generation, activation))
        members = list(bounded["members"][name])
    sources = [spool["path"]] if members else []
    moved = read_withheld(root, activation, name)
    seen = {e.get("id") for e in members if e.get("id")}
    for event in moved["events"]:
        if event.get("id") and event.get("id") in seen:
            continue   # a clear interrupted after its move leaves a line in both: shown once
        seen.add(event.get("id"))
        members.append(event)
        if moved["path"] not in sources:
            sources.append(moved["path"])
    from datetime import datetime, timezone
    floor = datetime.min.replace(tzinfo=timezone.utc)   # an undated event sorts last
    # Newest first by the parsed stamp (sa.skeptic 231, history-order-raw-string-sort): this
    # sort, over the spool's class and the withheld file together, decides the printed order.
    members.sort(key=lambda e: event_stamp(e) or floor, reverse=True)
    held = {"events": f"holds no {name} event", "none": "is empty", "absent": "does not exist"}
    none = "" if members else (
        f"{spool['path']} {held.get(spool['outcome']) or 'does not read: ' + spool['why']}; "
        f"{moved['path']} " + (f"holds no {name} event" if moved["exists"] else "does not exist"))
    if as_json:
        print(json.dumps({"class": name, "count": len(members), "why": withheld_why(name),
                          "sources": sources, "none": none, "unreadable": moved["bad_lines"],
                          "events": members}, indent=2, sort_keys=True))
        return 0
    if members:
        print(f"{name.upper()}: {len(members)} drained event(s), {withheld_why(name)}; from "
              f"{' and '.join(sources)}, newest first:")
    else:
        print(f"No drained events to print ({name}): {none}")
    for event in members:
        print(f"  - {event.get('time')} from {event.get('from')} [{event.get('type')}] {event.get('id')}")
        for line in _indented(event.get("text") or "(no text in any shared body field)", "      "):
            print(line)
    for bad in moved["bad_lines"]:
        print(f"  unreadable:  {bad} — kept in the withheld file, never printed")
    return 0


def withheld_lines(bounded: dict) -> list:
    """The report's lines for what was drained and not printed, or that nothing was."""
    lines = []
    if not bounded.get("born_known"):
        lines.append(f"  born_at:     UNKNOWN ({bounded.get('born_text')}): every drained event is "
                     f"eligible to print, none is history")
    for group in bounded.get("withheld") or []:
        label = "HISTORY" if group["class"] == "history" else "OVER THE CAP"
        lines.append(f"  withheld:    {label}: {group['count']} event(s) {group['why']}; oldest "
                     f"{group['oldest']}, newest {group['newest']}; all in {group['spool']} (an "
                     f"attested attest moves them to {WITHHELD_NAME} beside it); "
                     f"print them: {group['command']}")
    if not bounded.get("withheld") and bounded.get("printed"):
        lines.append("  withheld:    none: every drained event is printed above")
    return lines


_BUS_LINE = re.compile(r"^bus: (?:quiet|(\d+) new for \S+, (\d+) reply_required unanswered)\s*$")


def arrivals_since(root: Path, slug: str) -> dict:
    """What arrived since the continue drain, read-only (`tropo-check-events.py --count-only`
    writes nothing). `{outcome: counted|quiet|absent|failed, new, unanswered, command, why}`.
    The count comes from the `bus:` line: run_count_only exits 0 on both of its lines, so a
    nonzero exit or no bus: line is a FAILED read, never quiet."""
    tool = _tool(root, "tropo-check-events.py")
    result = {"outcome": "failed", "new": None, "unanswered": None,
              "command": f"python3 vault/tools/tropo-check-events.py --as {slug}", "why": ""}
    if not tool.is_file():
        result.update(outcome="absent", why=f"{tool.name} not found; arrivals since are not known")
        return result
    proc = run([sys.executable, tool, "--as", slug, "--count-only"], root, timeout=180)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("bus:")]
    match = _BUS_LINE.match(lines[-1]) if lines else None
    if proc.returncode != 0 or match is None:
        result["why"] = (f"--count-only exited {proc.returncode} with "
                         f"{'no bus: line' if not lines else repr(lines[-1])}: "
                         f"{(proc.stderr or '').strip()[:200]}")
        return result
    if match.group(1) is None:
        result.update(outcome="quiet", new=0, unanswered=0)
    else:
        result.update(outcome="counted", new=int(match.group(1)), unanswered=int(match.group(2)))
    return result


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


def continuation_kind(snapshot: dict, attempt: dict, continuation_uid: str) -> dict:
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

    AND IT SAYS `unknown` WHEN IT CANNOT KNOW (C3 AC7). The attempt record is a
    required argument, read by the continue run and by attest alike. The capture
    tool writes it before capturing, rewrites it failed on an error and clears it
    only on success, so a record on disk means the PreCompact hook fired and the
    capture did not finish: evidence of a compaction whose snapshot is missing, never
    a resume. Beside a snapshot consumed by another continuation it is from a later
    capture (a success would have cleared it). Nothing consumes the record, so later
    resumes in the same run read the same unknown until a successful capture clears
    it. With neither a snapshot nor a record there is no evidence either way.
    """
    data = (snapshot.get("data") or {}) if snapshot.get("present") else {}
    consumed_by = data.get("consumed_by")
    if snapshot.get("present") and not (consumed_by and consumed_by != continuation_uid):
        return {
            "kind": "compaction",
            "why": f"precompact snapshot written_at {data.get('written_at')} "
                   f"(trigger={data.get('trigger')}), not yet consumed",
            "evidence": data.get("written_at"),
        }
    if attempt.get("present"):
        record = attempt.get("record") or {}
        beside = (f"beside a snapshot consumed by continuation {consumed_by[:12]}, so it "
                  f"comes from a later capture" if snapshot.get("present") else "with no snapshot")
        return {
            "kind": "unknown",
            "why": f"a precompact attempt record ({record.get('outcome') or 'unknown'}, "
                   f"attempted_at {record.get('attempted_at')}) is on disk {beside}: the hook "
                   f"fired and the capture did not finish, so whether this continuation "
                   f"follows that compaction is not knowable",
            "evidence": record.get("attempted_at"),
        }
    if snapshot.get("present"):
        return {
            "kind": "resume",
            "why": f"snapshot already consumed by continuation {consumed_by[:12]}",
            "evidence": data.get("written_at"),
        }
    return {
        "kind": "unknown",
        "why": "neither a precompact snapshot nor an attempt record was found"
               + (f" ({snapshot.get('reason')})" if snapshot.get("reason") else "")
               + ": no evidence either way",
        "evidence": None,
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


def parse_stamp(value) -> tuple:
    """(datetime in UTC or None, date_only). A date-only stamp is the start of its UTC day."""
    from datetime import datetime, timezone

    text = str(value or "").strip()
    if not text:
        return None, False
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc), True
        except ValueError:
            return None, False
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc), False


def born_row(root: Path, slug: str, generation) -> dict:
    """The live generation's `born` row in lineage, read ONCE for every reader of it (C3 item 5).

    `{row, born_at, born_at_text, date_only, known, why}`. The identity card reads the
    sleeve from `row`; the pipeline bound and the session trail read `born_at`. A date-only
    `at` (the live shape of po P1, stratus G1, cosmo C11 and tropo T1) is the start of its
    UTC day and says so; a born row with no `at`, or no born row, leaves `born_at` unknown.
    tropo-precompact-snapshot.py reaches this through its sibling import of this tool.
    """
    result = {"row": None, "born_at": None, "born_at_text": None, "date_only": False,
              "known": False, "why": ""}
    lineage_file = root / "agents" / slug / "lineage.jsonl"
    try:
        lines = lineage_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        result["why"] = f"lineage unreadable ({type(exc).__name__}); born_at unknown"
        return result
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("t") == "born" and str(row.get("gen")) == str(generation):
            result["row"] = row
    row = result["row"]
    if row is None:
        result["why"] = f"no born row for {generation} in lineage; born_at unknown"
        return result
    stamp, date_only = parse_stamp(row.get("at"))
    result.update(born_at_text=row.get("at"), date_only=date_only)
    if stamp is None:
        result["why"] = (f"{generation}'s born row carries no readable at "
                         f"({row.get('at')!r}); born_at unknown")
        return result
    result.update(born_at=stamp, known=True,
                  why=(f"born {row.get('at')}, a date-only stamp read as the start of that UTC day"
                       if date_only else f"born {row.get('at')}"))
    return result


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
        # Found by uid, whatever the file is called (v1.106 item 7, task f01566e2bc2a); the bare
        # name when the resolver finds nothing. Two files claiming the uid name neither: the
        # card stays partial and says why, and the read list names no file for the entry.
        from lib.boot_identity import governed_record
        entry_path, entry_rel, problem = governed_record(root, entry_uid, "vault/agents")
        if problem:
            card["unified_entry_problem"] = problem
            entry_path = None
        else:
            card["unified_entry"] = entry_rel
        if entry_path is not None and entry_path.is_file():
            efm = _frontmatter(entry_path)
            card["party_uid"] = efm.get("party_uid")
            card["agent_root_uid"] = efm.get("agent_root_uid")
            # Sleeve belongs to the requested birth, not the shared successor entry.
    if not card["sleeve"]:
        card["sleeve"] = (born_row(root, slug, card["generation"]).get("row") or {}).get("model")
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


# --------------------------------------------------------------------------- #
# The boot view at continuation (f01592f200c8 step 6, AC12). ONE declaration   #
# drives the observer and recovery: the view is offered only when the fast     #
# path's tropo-boot-read markers declare it, read by boot_reads' own parser.   #
# Until the cutover declares it, continuation offers today's list unchanged.   #
# --------------------------------------------------------------------------- #

VIEW_REL = "agents/{slug}/.tropo-capsule/boot-view.md"


def view_declared(root: Path, slug: str, card: dict) -> tuple:
    """(declared, why). True only when the fast path's markers name this agent's view."""
    entry = (card or {}).get("unified_entry")
    # The entry may be `<slug>-<uid>.md` (task f01566e2bc2a); its header says which uid it is.
    agent_uid = None
    if entry:
        from lib.governed_path import uid_of_record
        try:
            head = (Path(root) / entry).read_text(encoding="utf-8", errors="replace")[:2000]
        except OSError:
            head = ""
        declared = re.search(r"(?m)^uid:\s*(\S+)", head)
        agent_uid = uid_of_record(entry, declared.group(1) if declared else None)
    try:
        from lib import boot_reads
        _section, items = boot_reads.default_declarations(Path(root), dict(slug=slug, agent_uid=agent_uid))
    except Exception as exc:  # noqa: BLE001 - an unreadable declaration offers today's list, said
        return False, f"the fast path's declarations could not be read ({type(exc).__name__}: {exc})"
    want = VIEW_REL.format(slug=slug)
    if any(item.get("path") == want for item in items):
        return True, ""
    return False, "the fast path does not declare the boot view"


def view_status(path: Path) -> str:
    """The view file's own header status, or absent / unreadable / unknown."""
    if not path.is_file():
        return "absent"
    try:
        head = path.read_text(encoding="utf-8").split("\n---\n", 1)[0]
    except (OSError, UnicodeDecodeError):
        return "unreadable"
    m = re.search(r"^status: (\S+)\s*$", head, re.M)
    return m.group(1) if m else "unknown"


def rebuild_view(root: Path, slug: str, generation: str, activation_run=None) -> dict:
    """Rebuild this generation's view with operation continue: no birth, no new run.

    The continuation is bound to ONE activation run; orient's default (the newest run folder of the
    generation, by name) can name another when a generation has two (A209's pre-gate review 8), so
    the bound run is passed."""
    argv = [sys.executable, str(Path(__file__).resolve().parent / "tropo-orient.py"), "--root", str(root),
            "--boot", "--as", slug, "--generation", generation, "--view", "--view-operation", "continue"]
    if activation_run:
        argv += ["--activation-run", str(activation_run)]
    try:
        done = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        return dict(exit=None, line=f"the view could not be rebuilt: {type(exc).__name__}: {exc}")
    lines = [ln for ln in (done.stdout + done.stderr).splitlines() if ln.strip()]
    return dict(exit=done.returncode, line=(lines[0] if lines else "")[:300])


def offering(root: Path, read_list: list) -> dict:
    """What a continuation OFFERED, as attest compares it: the mode, the ordered paths with
    their attest and optional flags, and the view's digest in view mode."""
    mode = "view" if read_list and read_list[0].get("role") == "boot-view" else "fallback"
    out = dict(mode=mode, paths=[dict(path=item["path"], attest=carries_attestation(item),
                                      optional=bool(item.get("optional"))) for item in read_list])
    if mode == "view":
        out["view_sha256"] = _file_sha(root / read_list[0]["path"])
    return out


def offering_changes(offered: dict, now: dict) -> list:
    """Each difference between what continue offered and what attest re-derives, named."""
    changes = []
    if offered.get("mode") != now.get("mode"):
        changes.append(f"mode {offered.get('mode')} -> {now.get('mode')}")
    if [p.get("path") for p in offered.get("paths") or []] != [p["path"] for p in now["paths"]]:
        changes.append("paths {} -> {}".format([p.get("path") for p in offered.get("paths") or []],
                                               [p["path"] for p in now["paths"]]))
    else:
        for was, is_ in zip(offered.get("paths") or [], now["paths"]):
            for flag in ("attest", "optional"):
                if bool(was.get(flag)) != bool(is_[flag]):
                    changes.append(f"{is_['path']}: {flag} {was.get(flag)} -> {is_[flag]}")
    if offered.get("view_sha256") != now.get("view_sha256"):
        changes.append("the view's digest changed since it was offered")
    return changes


def derive_read_list(root: Path, slug: str, identity: dict, card: dict, view_rebuild: Optional[dict] = None) -> tuple:
    """(read_list, not_to_read). What the unified entry names as CURRENT.

    Ordered: soul-bearing entry first, then memory, then the predecessor
    letter, then doctrine. Each entry is a specific file, present or named
    as absent-with-reason — never a folder pointer a reader must interpret.

    With the boot view declared by the fast path (f01592f200c8 AC12) and built, the list is
    the view first, then the digest, then the session trail; the view stands in for the
    unified entry, agent memory, studio index and letter. Declared but not usable (absent,
    unreadable, unavailable, or not rebuilt for this continuation: `view_rebuild`, the
    journaled result, whose exit was not 0), it is today's list with a not_to_read note
    naming why. Continue and attest pass the same journaled result, so they derive alike.
    """
    gen = identity.get("gen")
    declared, why_not = view_declared(root, slug, card)
    view_rel = VIEW_REL.format(slug=slug)
    view_note = None
    if declared:
        state = view_status(root / view_rel)
        if isinstance(view_rebuild, dict) and view_rebuild.get("exit") != 0:
            state = "not rebuilt for this continuation ({})".format(view_rebuild.get("line") or "no output")
        if state in ("complete", "degraded"):
            read_list = [
                {"path": view_rel, "role": "boot-view",
                 "why": f"your boot view, rebuilt for this continuation (status {state}): identity, "
                        "letter, next work, operations, memory and the toolbelt; read every part its "
                        "header lists"},
                {"path": ".tropo/boot-digest.md", "why": "the binding doctrine digest (fingerprint-gated)"},
                session_trail(root, slug, identity),
            ]
            for item in read_list:
                st, reason = source_state(root / item["path"])
                item["state"], item["present"] = st, st == "present"
                if not item["present"]:
                    item["unavailable_reason"] = reason
            return read_list, []
        view_note = {"path": view_rel, "why": f"the boot view is declared but {state}; today's read list is "
                                              "offered instead"}
    # Phase 2 (f0153a6df07f): resolve memory.md, fall back to agent-memory.md.
    # A continuation hands its agent a read LIST — naming a file that is not
    # there is the one thing this function must never do, and after step 2 a
    # hardcoded old name would do exactly that for every agent in the studio.
    memory_rel = _memory_surfaces().agent_index(root, slug).relative_to(root).as_posix()
    predecessor = _predecessor_generation(root, slug, str(gen))
    letter_rel = (
        f"agents/{slug}/transfers/{predecessor}.md" if predecessor else None
    )
    surfaces = _memory_surfaces()
    studio_rel = surfaces.studio_index(root).relative_to(root).as_posix()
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
    # C3 AC6: the studio memory index, at the path the resolver chooses (never a literal
    # name: memory-current.md is being renamed). Attested with drift like any read-list
    # file: several agents write it, so a crewmate's write after attest re-outstands it.
    read_list.append(
        {
            "path": studio_rel,
            "role": "studio-index",
            "why": "the studio memory index — crew-class pins every executive shares "
                   "(attested with drift: a crewmate's write after attest makes it outstanding)",
        }
    )
    if letter_rel:
        present = (root / letter_rel).is_file()
        # C3 AC6: OPTIONAL at a same-generation recovery, the only case this tool runs
        # (derive_read_list's two callers are continue_session and attest_reads). The
        # letter at a generation's birth is boot's (orient_boot_current.predecessor_letter).
        read_list.append(
            {
                "path": letter_rel,
                "optional": True,
                "attest": False,
                "why": (
                    "your predecessor's handover letter — optional at a same-generation "
                    "recovery, and not attested"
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
    read_list.append(session_trail(root, slug, identity))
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
        state, reason = source_state(root / item['path'])
        item['state'] = state
        item['present'] = state == "present"
        if not item['present']:
            item['unavailable_reason'] = reason
            label = "UNREADABLE" if state == "unreadable" else "unavailable"
            item['why'] = f"{label} — {reason}; expected role: {item['why']}"
    if view_note:
        not_to_read.append(view_note)
    return read_list, not_to_read


def source_state(path: Path) -> tuple:
    """("present"|"absent"|"unreadable", reason). A path that exists and raises on read is
    UNREADABLE, never absent: a reader told "absent" goes looking for a file it already has."""
    if not path.exists():
        return "absent", "source file is absent; it cannot be read or attested"
    try:
        with path.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        return "unreadable", (f"source exists and could not be read "
                              f"({type(exc).__name__}: {exc}); name it, never read it as absent")
    return "present", ""


def carries_attestation(item: dict) -> bool:
    """THE ONE RULE for which read-list entries are attested (C3 AC6), read in all four
    places: write_attestation's hashes, reads_outstanding, refresh_state (which reads the
    source lines write_attestation writes) and the broadcast's attested_sources. An absent
    file carries no duty; the predecessor letter is optional at recovery; the session trail
    is shown and never attested, because the agent appends to its own log mid-session."""
    return bool(item.get("present", True)) and item.get("attest", True) is not False


#: Lines the trail shows at most; the count of the rest is stated.
TRAIL_LINE_CAP = 40


def session_trail(root: Path, slug: str, identity: dict) -> dict:
    """The agent's own episodic lines of THIS generation (C3 AC6), riding on the agent log's
    read-list entry. Shown, never attested.

    A line carrying a `generation` field is selected by it, whatever its stamp: T97 and T98
    both wrote date-only lines stamped 2026-09-28, which no born_at rule separates. born_at
    bounds only a line without one. A line neither can place (no generation field and a
    date-only stamp on the birth day, or any stamp when born_at is unknown) is shown under
    a label saying so, never merged into the bounded lines and never dropped.
    """
    log = _memory_surfaces().agent_log(root, slug)
    rel = log.relative_to(root).as_posix()
    gen = str(identity.get("gen") or "")
    entry = {"path": rel, "role": "trail", "attest": False, "outcome": "absent",
             "lines": [], "unplaced": [], "omitted": 0, "born_at": None,
             "why": "your session trail — this generation's own lines (shown, never attested)"}
    if not log.exists():
        return entry
    try:
        raw_lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        entry.update(outcome="unreadable", error=f"{type(exc).__name__}: {exc}")
        return entry
    born = born_row(root, slug, gen)
    entry["born_at"] = {"at": born.get("born_at_text"), "known": born["known"],
                        "date_only": born["date_only"], "why": born["why"]}
    selected, unplaced = [], []
    for raw in raw_lines:
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(line, dict):
            continue
        stamp_text = line.get("ts") or line.get("at")
        shown = {"at": stamp_text, "generation": line.get("generation"),
                 "text": str(line.get("text") or line.get("note") or "")}
        if line.get("generation") not in (None, ""):
            if str(line["generation"]).upper() == gen.upper():
                selected.append(shown)
            continue
        placed = _since_born(stamp_text, born)
        if placed is True:
            selected.append(shown)
        elif placed is None:
            unplaced.append(shown)
    entry["omitted"] = max(len(selected) - TRAIL_LINE_CAP, 0)
    entry["lines"] = selected[-TRAIL_LINE_CAP:]
    entry["unplaced"] = unplaced[-TRAIL_LINE_CAP:]
    entry["outcome"] = "found" if selected else "none"
    return entry


def _since_born(stamp_text, born: dict):
    """True after born_at, False before it, None when the two cannot be ordered."""
    if not born["known"]:
        return None
    stamp, date_only = parse_stamp(stamp_text)
    if stamp is None:
        return None
    born_at = born["born_at"]
    if date_only or born["date_only"]:
        if stamp.date() == born_at.date():
            return None if date_only and not born["date_only"] else stamp >= born_at
        return stamp.date() > born_at.date()
    return stamp >= born_at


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
    other_continuation = False
    if attest.is_file():
        text = attest.read_text(encoding="utf-8", errors="replace")
        try:
            artifact = json.loads(text.splitlines()[1])
        except (ValueError, IndexError):
            raise ContinueRefusal('invalid attestation identity')
        if not valid_artifact(artifact, identity) or not artifact.get('continuation_uid'):
            raise ContinueRefusal('attestation identity mismatch')
        # An attestation of ANOTHER continuation covers nothing here: every present read
        # is outstanding, as before. Its hashes are still read, so the report can name
        # what CHANGED since that attest (C3 AC6: a crewmate's write to the studio index).
        other_continuation = artifact.get('continuation_uid') != continuation_uid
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
        if not carries_attestation(item):
            continue  # absent, optional or shown-only: no attestation duty (the one rule)
        rel = item["path"]
        digest = _file_sha(root / rel)
        if digest is None:
            continue  # absent-with-reason entries carry no attestation duty
        if other_continuation or attested.get(rel) != digest:
            outstanding += 1
            # C3 AC6: the report NAMES what is outstanding, and which changed.
            item["outstanding"] = (
                "changed since the last attest" if rel in attested and attested[rel] != digest
                else "not yet attested by this continuation" if other_continuation
                else "not yet attested")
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

def find_broadcast(root: Path, continuation_uid: str) -> Optional[dict]:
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
            return event
    return None


def broadcast_exists(root: Path, continuation_uid: str) -> bool:
    return find_broadcast(root, continuation_uid) is not None


# f015389f50fe: both senders below WRITE with --no-push (quick, so it can happen under recovery.lock) and PUSH
# afterwards, outside every lock. The stream line is the record of the operation: a retry finds it by its own key and
# delivers that event, never a second one.

#: tropo-emit-event's exit for "written, not on origin" (its EXIT_NOT_SENT).
EMIT_WRITTEN_NOT_SENT = 13


def _printed_id(out) -> str:
    for line in reversed((out or "").strip().splitlines()):
        try:
            found = json.loads(line).get("id")
        except (ValueError, AttributeError):
            continue
        if found:
            return str(found)
    return ""


def _write_event(root: Path, args: list, find) -> tuple[bool, str, str]:
    """`(written, event_id, detail)` for one emit run with --no-push. `find` looks the event up in the streams by its
    own key, for a command that did not answer or an exit 13 whose printed id is not there."""
    from lib import delivery  # noqa: PLC0415
    try:
        proc = run(args + ["--no-push"], root, timeout=120)
    except subprocess.TimeoutExpired:
        found = find()
        return bool(found), found, "the emit command did not answer in time"
    said = (proc.stderr or proc.stdout or "").strip()
    event_id = _printed_id(proc.stdout)
    if proc.returncode == 0:
        return True, event_id, ""
    if proc.returncode == EMIT_WRITTEN_NOT_SENT:
        if not delivery.written_stream(root, event_id):
            event_id = find()
        if event_id:
            return True, event_id, said
    return False, "", said


def _confirmed_on_origin(root: Path, event_id: str) -> bool:
    """Positive proof: this exact event is in origin's copy (as last fetched). Anything missing is False."""
    from lib import delivery  # noqa: PLC0415
    relative = delivery.written_stream(root, event_id)
    return bool(relative) and delivery.on_origin(root, relative, [event_id])


def _not_on_origin(root: Path, event_id: str) -> bool:
    """Written and still owed a push: there is an origin and it is not proven to hold the event. False where there is
    nowhere to send (no origin) or no id to check."""
    from lib import delivery  # noqa: PLC0415
    return bool(event_id) and delivery.has_origin(root) and not _confirmed_on_origin(root, event_id)


def _snapshot_mark(snapshot: dict):
    """Which compaction a snapshot is evidence of, or None."""
    return (snapshot.get("data") or {}).get("written_at") if snapshot.get("present") else None


def emit_broadcast(root: Path, slug: str, packet: Packet, attempt: dict) -> tuple[str, str]:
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
    def written_id() -> str:
        return str((find_broadcast(root, packet.continuation_uid) or {}).get("id") or "")

    existing = find_broadcast(root, packet.continuation_uid)
    if existing is not None:
        if _not_on_origin(root, existing.get("id")):
            return "unsent", f"NOT SENT: the broadcast is written ({existing.get('id')}) and not on origin yet"
        return "emitted", "already observed in the event union"
    tool = _tool(root, "tropo-emit-event.py")
    if not tool.is_file():
        return "pending", f"{tool} not found"
    kind = continuation_kind(packet.snapshot or {}, attempt, packet.continuation_uid)
    unavailable_sources = [item['path'] for item in packet.read_list if not item.get('present', True)]
    attested_sources = [item['path'] for item in packet.read_list if carries_attestation(item)]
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
            else f"{slug} {packet.generation} re-anchored; compaction not determinable "
                 f"({read_claim}); {kind['why']}"
            if kind["kind"] == "unknown"
            else f"{slug} {packet.generation} re-anchored on resume — NO compaction "
                 f"detected ({read_claim}); {kind['why']}"
        ),
    }
    written, event_id, detail = _write_event(
        root,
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
        written_id,
    )
    if not written:
        return "pending", detail[:400]
    if _not_on_origin(root, event_id):
        return "unsent", f"NOT SENT: the broadcast is written ({event_id}), not pushed yet"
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
        if item.get("present", True) and not carries_attestation(item):
            body.append(f"# shown, not attested (no attestation duty): {item['path']}")
            continue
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


def rebuild_position(root: Path, slug: str, identity: dict, generation: str) -> tuple:
    """(working_position, recent_commits, commits outcome, snapshot_state, pointers) for an
    attest, from the SAME functions the continue run uses (C3 AC2): attest used to write a
    packet with none of them, and the on-disk packets of T92, G147 and T96 read
    working_position {} and 0 commits. Called before the lifecycle lock is taken."""
    card = identity_card(root, slug, identity)
    position = working_position(root, slug, card, generation)
    commits, outcome = read_commits(root, slug, generation)
    state = snapshot_state(read_snapshot(root, slug, identity),
                           read_attempt_record(root, slug, identity))
    return position, commits, outcome, state, recovery_pointers(
        slug, generation, identity["activation_run"])


def attest_events(root: Path, activation: dict, arrivals: dict, journal: dict, *,
                  slug: str, generation: str) -> dict:
    """What an attest reports of the bus, having drained nothing (C3 AC3): the continue
    runs' spool by the print rule (this generation in full up to the cap, the rest named),
    and the read-only count of what arrived since. The unanswered count comes from that count
    when it could be read, else from the continue drain the journal kept, and says which, so
    the broadcast's debts is never a silent 0. `accounted` is every spool id the report
    accounts for, printed or named, which an attested attest clears."""
    spool = read_spool(root, activation)
    bounded = bound_drained(spool["events"], born_row(root, slug, generation), spool["path"],
                            drained_command(slug, generation, activation))
    continued = journal.get("events_summary") or {}
    counted = arrivals.get("outcome") in ("counted", "quiet")
    # A continue drain that could not read the bus appends nothing, so its spool reads empty:
    # that is "not known", never "nothing new" (sa.skeptic 227, finding 1). The journal keeps
    # the drain's own status and error, and attest says which drain failed and why.
    drain = continued.get("drain_status")
    drain_failed = ""
    if drain and drain != "ok":
        drain_failed = (f"the continue drain did not read the bus ({drain}"
                        + (f": {continued.get('error')}" if continued.get("error") else "")
                        + "), so what it would have consumed is not known")
        if spool["outcome"] == "none":
            spool.update(outcome="drain-failed", why=drain_failed)
    return {
        "state": continued.get("state") or "unknown",
        "drain_status": "not-drained-at-attest",
        "drained_events": bounded["printed"],
        "drained_withheld": bounded["withheld"],
        "drained_born_known": bounded["born_known"],
        "drained_born": bounded["born_text"],
        "accounted": bounded["accounted"],
        # Each NAMED id with its class: the clear moves those lines to the withheld file.
        "named": {e.get("id"): name for name, events in bounded["members"].items()
                  for e in events if e.get("id")},
        "new_events": len(spool["events"]),
        "spool": {**{k: spool[k] for k in ("outcome", "path", "why")},
                  "bad_lines": spool.get("bad_lines") or [], "drain_failed": drain_failed},
        "arrivals": arrivals,
        "unanswered_reply_required": (arrivals["unanswered"] if counted
                                      else continued.get("unanswered_reply_required") or 0),
        "unanswered_source": "count-only (live)" if counted else "the continue drain (journal)",
        "debts": continued.get("debts") or [],
        "debt_senders": continued.get("debt_senders") or [],
        "error": "",
    }


def clear_after_print(root: Path, packet: Packet) -> None:
    """After an attested attest's report is printed: clear the journal, and remove from the
    spool exactly the events that report accounted for, printed or named (a continue run
    racing this one may have appended more after attest read the spool, and those stay for
    the next attest). A NAMED line is moved, not dropped: appended to the withheld file BEFORE
    the spool is rewritten, so the --print-drained command the report printed still prints
    it, and a clear interrupted between the two leaves it in both, never in neither
    (sa.skeptic 231, ruling 1). Under the recovery lock; the spool's own IO (the read, the move
    and the replace or unlink) also under spool.lock, which append_spool takes, so a line a
    continue run appends meanwhile lands before the read or after the replace, never between
    (ruling 2). spool.lock is never held across the journal clear. A clear that cannot take it
    within SPOOL_LOCK_WAIT removes nothing and says so: the next attest prints or names every
    line again."""
    printed = set(getattr(packet, "accounted_to_clear", None) or [])
    named = getattr(packet, "named_to_move", None) or {}
    activation = packet.activation_run
    lock = acquire_lock(root, packet.agent, packet.generation, activation=activation)
    spool_lock = None
    try:
        journal_file = journal_path(root, packet.agent, packet.generation, activation)
        try:
            current = json.loads(journal_file.read_text(encoding="utf-8")).get("continuation_uid")
        except (OSError, ValueError, AttributeError):
            current = packet.continuation_uid
        if current == packet.continuation_uid:
            clear_journal(root, packet.agent, packet.generation, activation)
        path = spool_path(root, activation)
        # spool.lock around the spool's IO only (ruling 2): from here to the replace or unlink.
        spool_lock, unlocked = acquire_spool_lock(root, activation, wait=SPOOL_LOCK_WAIT)
        if unlocked:   # the whole spool stays for the next attest: a repeat, never a loss
            print(f"SPOOL NOT CLEARED: {path.relative_to(root).as_posix()} ({unlocked}); every "
                  f"line stays for the next attest, which prints or names it again", file=sys.stderr)
            return
        if not path.is_file():
            return
        kept, moved = [], []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
                event_id = event.get("id")
            except (ValueError, AttributeError):
                event, event_id = None, None
            if line.strip() and event_id not in printed:
                kept.append(line)
            elif event_id in named:
                moved.append(json.dumps({"class": named[event_id], "event": event}, sort_keys=True))
        if moved:
            with withheld_path(root, activation).open("a", encoding="utf-8") as handle:
                handle.write("\n".join(moved) + "\n")
        if kept:
            targets.atomic_write(path, "\n".join(kept) + "\n")
        else:
            delete_spool(root, activation)
    finally:
        try:
            release_spool_lock(spool_lock)
        finally:
            release_lock(lock)


#: The recovery events this run wrote that origin has not confirmed (f015389f50fe; Argus A228,
#: evt_b51c083be28ac6fe_00004140). Its own file, not the journal: the reads complete once, and this outlives them until
#: origin holds the events. Each entry: {id, continuation_uid, snapshot, kind: attest | crew | message}.
PENDING_SEND_NAME = "pending-send.json"


def pending_path(root: Path, activation: dict) -> Path:
    return root / activation["path"] / "continuation" / PENDING_SEND_NAME


class PendingUnreadable(Exception):
    """The record of unsent events is there and cannot be trusted. Its bytes are retry evidence: nothing writes over
    them, and nothing is emitted as if nothing were owed (Argus A228, evt_b51c083be28ac6fe_00004146)."""


def read_pending(root: Path, activation: dict) -> list:
    """The owed events. Only an ABSENT file is empty."""
    path = pending_path(root, activation)
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))["events"]
        if not isinstance(entries, list) or not all(isinstance(e, dict) and e.get("id") for e in entries):
            raise ValueError("not a list of events with ids")
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PendingUnreadable(
            f"NOT SENT: the record of unsent events cannot be read ({type(exc).__name__}): "
            f"{path.relative_to(root).as_posix()}. It is left as it is and nothing was written or sent. Repair the file, "
            "then run --attest again.") from exc
    return entries


def save_pending(root: Path, activation: dict, entries: list) -> None:
    """Under recovery.lock."""
    path = pending_path(root, activation)
    if entries:
        targets.atomic_write(path, json.dumps({"events": entries}, indent=2, sort_keys=True) + "\n")
    else:
        path.unlink(missing_ok=True)


def remember_pending(root: Path, activation: dict, added: list) -> None:
    """Under recovery.lock."""
    known = {entry["id"] for entry in added}
    save_pending(root, activation, [e for e in read_pending(root, activation) if e.get("id") not in known] + added)


def _deliver_entries(root: Path, slug: str, entries: list) -> dict:
    """Push written recovery events, with no lock held. {id: (why, unsent commit, file)} for those origin lacks."""
    from lib import delivery  # noqa: PLC0415
    owed: dict = {}
    files: dict = {}
    for entry in entries:
        relative = delivery.written_stream(root, entry["id"])
        if relative is None:
            owed[entry["id"]] = ("it cannot be found in this folder", "", "")
        else:
            files.setdefault(relative, []).append(entry)
    for relative, batch in files.items():
        every = [entry["id"] for entry in batch]
        try:
            # ONE guarded send for all this run owes in the file, its messages included: a recipient in the batch does
            # not authorize anyone else's lines (Argus A228, evt_b51c083be28ac6fe_00004145). Ordinary messages sent with
            # the emit command are delivered as before.
            sent, why, sha = delivery.send_written(root, slug, relative, every)
        except Exception as exc:  # noqa: BLE001 - a recovery may not fail on a push
            sent, why, sha = False, f"delivery failed ({type(exc).__name__}: {exc})"[:240], ""
        if not sent:
            owed.update({i: (why, sha, relative) for i in every if not delivery.on_origin(root, relative, [i])})
    return owed


def _confirm_pending(root: Path, slug: str, generation: str, activation: dict, confirmed: set) -> None:
    """Drop what origin now holds from the record. An attest broadcast that arrived claims its snapshot, if that is
    still the compaction it announced."""
    lifecycle = targets.lifecycle_lock(root, slug)
    lifecycle.__enter__()
    lock = None
    try:
        identity = read_live_generation(root, slug, generation, activation["path"])
        lock = acquire_lock(root, slug, generation, activation=identity["activation_run"])
        entries = read_pending(root, activation)
        mark = _snapshot_mark(read_snapshot(root, slug, identity))
        for entry in entries:
            if entry.get("id") in confirmed and entry.get("kind") == "attest" and entry.get("snapshot") == mark:
                mark_snapshot_consumed(root, slug, entry.get("continuation_uid"), identity)
        save_pending(root, activation, [e for e in entries if e.get("id") not in confirmed])
    finally:
        if lock is not None:
            release_lock(lock)
        lifecycle.__exit__(None, None, None)


def send_pending(root: Path, slug: str, generation: str, activation: dict) -> Optional[dict]:
    """Retry what this run still owes origin. None when nothing is pending; else {ids, detail}, where `detail` is empty
    once everything is on origin. It writes no event, and never raises."""
    try:
        entries = read_pending(root, activation)
    except PendingUnreadable as exc:
        return {"ids": [], "detail": str(exc)}
    if not entries:
        return None
    ids = [entry["id"] for entry in entries]
    try:
        owed = _deliver_entries(root, slug, entries)
    except Exception as exc:  # noqa: BLE001
        return {"ids": ids, "detail": f"NOT SENT: the retry failed ({type(exc).__name__}: {exc}). Written "
                                      f"({', '.join(ids)}); do not send again."[:400]}
    try:
        _confirm_pending(root, slug, generation, activation, set(ids) - set(owed))
    except Exception as exc:  # noqa: BLE001 - what reached origin is sent whatever becomes of the record. A generation
        # retired while this pushed is inspection only, so its record stays; a live one clears it on a later run.
        print(f"NOTE: the record of unsent events was not updated ({type(exc).__name__}: {exc})", file=sys.stderr)
    if not owed:
        return {"ids": ids, "detail": ""}
    why = next(iter(owed.values()))[0]
    return {"ids": sorted(owed), "detail": f"NOT SENT: {why}. Written ({', '.join(sorted(owed))}); do not send again. "
                                           "Once that is cleared, run --attest again."}


def retry_attest(root: Path, slug: str, generation=None, activation_run=None) -> Optional[dict]:
    """`--attest` with its reads already complete and a send still owed: deliver it. None when this is not that case."""
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]
    if journal_path(root, slug, generation, activation).is_file():
        return None
    try:
        entries = read_pending(root, activation)
    except PendingUnreadable as exc:
        return {"status": "attested", "continuation_uid": "", "broadcast": "unsent", "broadcast_detail": str(exc)}
    if not entries:
        return None
    mark = _snapshot_mark(read_snapshot(root, slug, identity))
    if mark and all(entry.get("snapshot") != mark for entry in entries):
        return None  # a newer compaction since: it needs its own continuation, and attest says so
    outcome = send_pending(root, slug, generation, activation)
    if outcome is None:  # another run cleared the record: sent only if origin is proven to hold every one
        arrived = all(_confirmed_on_origin(root, str(entry.get("id"))) for entry in entries)
        outcome = {"detail": "" if arrived else "NOT SENT: origin does not hold "
                                                f"{', '.join(str(entry.get('id')) for entry in entries)}"}
    return {"status": "attested", "continuation_uid": entries[-1].get("continuation_uid"),
            "broadcast": "unsent" if outcome["detail"] else "emitted", "broadcast_detail": outcome["detail"]}


def attest_reads(root: Path, slug: str, generation=None, activation_run=None) -> Packet:
    """`--attest`: record the reads, write the broadcast, then push it with no lock held (f015389f50fe). The reads are
    complete once the broadcast is durably written; a send that fails stays NOT SENT and pending."""
    packet = _attest_locked(root, slug, generation, activation_run)
    if packet.broadcast == "unsent":
        written = find_broadcast(root, packet.continuation_uid) or {}
        outcome = send_pending(root, packet.agent, packet.generation, packet.activation_run)
        if outcome is None and _confirmed_on_origin(root, str(written.get("id"))):
            outcome = {"detail": ""}  # another run delivered it and cleared the record
        if outcome:
            packet.broadcast_detail = outcome["detail"]
            if not outcome["detail"]:
                packet.broadcast = "emitted"
    return packet


def _attest_locked(root: Path, slug: str, generation=None, activation_run=None) -> Packet:
    """Record the reads, then and only then write the broadcast.

    Refuses when there is no continuation journal to attest against — an
    attestation with no continuation behind it is just a broadcast license.
    """
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]

    prepared_git = git_state(root)
    # C3 AC3: attest performs NO second consuming drain. What the continue run drained is in
    # its spool and is printed from there; what arrived since is counted read-only.
    arrivals = arrivals_since(root, slug)
    # C3 AC2: the position is rebuilt from the same functions the continue run uses, and
    # OUTSIDE the lifecycle-locked section, so the lock retirement waits on is not lengthened.
    rebuilt = rebuild_position(root, slug, identity, generation)
    lifecycle = targets.lifecycle_lock(root, slug)
    lifecycle.__enter__()
    lock = None
    try:
        identity = read_live_generation(root, slug, generation, activation['path'])
        lock = acquire_lock(root, slug, generation, activation=activation)
        if not journal_path(root, slug, generation, activation).is_file():
            raise ContinueRefusal('no pending continuation to attest; run the target continuation first')
        snapshot = read_snapshot(root, slug, identity)
        attempt = read_attempt_record(root, slug, identity)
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
            root, slug, identity, packet.identity, view_rebuild=journal.get("view_rebuild")
        )
        # f01592f200c8 AC12: attest exactly what continue offered. A pending journal from before
        # offerings were recorded has none, and one is never inferred; any difference in mode,
        # ordered paths, flags or the view's digest refuses BEFORE anything is written.
        offered = journal.get("offering")
        if not isinstance(offered, dict):
            raise ContinueRefusal(
                "this pending continuation records no offering (it was written before offerings were "
                "journaled); re-run the continuation, which records what it offers, then attest")
        changes = offering_changes(offered, offering(root, packet.read_list))
        if changes:
            raise ContinueRefusal(
                "the read list changed since the continuation offered it ({}); re-run the continuation, "
                "then attest".format("; ".join(changes)))
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)

        write_attestation(root, slug, identity, packet.read_list, packet.continuation_uid)
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)
        packet.reads_outstanding = reads_outstanding(root, slug, packet.read_list, identity, packet.continuation_uid)
        packet.events = attest_events(root, activation, arrivals, journal,
                                      slug=slug, generation=generation)
        # The ids the report accounts for stay off the packet (4,079 of them in a fresh clone
        # would bloat it again) and on the object, for the clear after print.
        accounted = packet.events.pop("accounted", [])
        named = packet.events.pop("named", {})
        (packet.working_position, packet.recent_commits, packet.git["commits"],
         packet.snapshot_state, packet.pointers) = rebuilt
        if packet.reads_outstanding:
            packet.status = "attest-refused-drift"
            packet.broadcast = "held"
            return packet

        try:
            read_pending(root, activation)  # an unreadable record: emit nothing, and keep the journal for a re-run
            state, detail = emit_broadcast(root, slug, packet, attempt)
        except PendingUnreadable as exc:
            state, detail = "unsent", str(exc)
            packet.broadcast_detail = detail
        packet.broadcast = state
        written = None
        if state == "unsent" and not packet.broadcast_detail:  # a detail already set is the unreadable record
            written = find_broadcast(root, packet.continuation_uid)
        if written is not None:
            # The durable record, under the lock and before the journal goes: which event, for which compaction.
            remember_pending(root, activation, [{"id": written.get("id"), "continuation_uid": packet.continuation_uid,
                                                 "snapshot": _snapshot_mark(snapshot), "kind": "attest"}])
            packet.broadcast_detail = detail
        if state == "emitted" or written is not None:
            # Claim the snapshot so a later resume cannot inherit this
            # compaction's evidence and re-announce a compaction that already
            # happened. Stamped only after the broadcast actually lands.
            if state == "emitted":
                mark_snapshot_consumed(root, slug, packet.continuation_uid, identity)
            packet.status = "attested"
            # C3 AC3: the journal and the spool are cleared by main, only AFTER this
            # attest's report is printed: a render that fails leaves both for the next
            # attest, which prints the same events and then clears them. Every line the
            # report ACCOUNTED for is cleared, printed or named: clearing only the printed
            # would leave named history to drip into every later report (bounded amendment).
            # A NAMED line is moved, not dropped, so the --print-drained command the report
            # printed still prints it after the clear (sa.skeptic 231, ruling 1).
            packet.named_to_move = dict(named)
            packet.accounted_to_clear = list(accounted)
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
    result: dict[str, Any] = {"status": "unavailable", "outcome": "unavailable", "why": None,
                              "run": None}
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
        work = module.current_pipeline_work(root, slug, generation,
                                            born=born_row(root, slug, generation))
    except Exception as exc:  # noqa: BLE001 — a degraded section, never a failed recovery
        result["why"] = f"pipeline scan failed: {exc}"[:300]
        return result
    # C3 AC5: `read` only for a CURRENT run (resolved means current, nothing else); a run
    # that names this agent but failed a bound is history, which is not a position.
    result["run"] = work
    if work.get("resolved"):
        result.update(status="read", outcome="current")
    else:
        result.update(status="read-empty",
                      outcome="history" if work.get("history") else "none",
                      why=work.get("note"))
    return result


def pipeline_sentence(work: dict) -> str:
    """ONE rendering of a pipeline claim, for the fresh position and for the precompact
    snapshot's pipeline_work alike (C3 AC5), so neither prints a raw dict."""
    work = work or {}
    born = work.get("born_at") or {}
    born_note = (" (born_at unknown)" if born and not born.get("known") else
                 " (the born stamp is date-only, read as the start of its UTC day)"
                 if born.get("date_only") else "")
    if work.get("resolved"):
        return (f"{work.get('run_folder')} step={work.get('current_step')} "
                f"(last acted {work.get('last_actor_event_ts')}; current){born_note}")
    history = work.get("history")
    if history:
        return (f"no current pipeline; history: {history.get('run_folder')} last acted "
                f"{history.get('last_actor_event_ts')}, {history.get('age_hours')} h ago — "
                f"{history.get('bound')}{born_note}")
    return f"none found — {work.get('note')}"


def recent_decisions(root: Path, slug: str, identity: dict) -> dict:
    """What this agent said on the bus recently — its own emissions, not its inbox.

    DELIBERATELY READS ALREADY-SEEN HISTORY. The spec's Implementation
    Contract item 3: a drained inbox is not an idle agent, and the message
    cursor is not the boundary of what is worth recovering. An agent that
    drained everything before compacting has a cursor that says nothing and a
    history that says everything. Reading only the unseen tail would return
    cleanly and look like an answer, which is the case most likely to be got
    wrong.

    WHAT IS ADMITTED (C3 AC4): what the agent SAID or DECIDED, never its own row
    gestures, which would crowd the capped list. The messaging types are
    tropo-check-events.py's MESSAGING_TYPES, imported; a judgment is
    work_activity.is_judgment (a ruling, a decision, or a row change carrying one);
    a close is tropo.task.closed, spec B's frozen type name. A judgment's text is its
    call and reason (or a ruling's words) through work_activity.judgements; every other
    item's text comes through check-events' shared body fields, so no close-specific key
    is read. The work reference comes from event_types.references(), each with the join
    kind that made it: an addressing subject is never shown as what an item was ABOUT.
    """
    result: dict[str, Any] = {
        "status": "unavailable",
        "outcome": None,
        "why": None,
        "items": [],
        "unreadable_streams": [],
        "work_reference": {
            "available": True,
            "why": "each item's references come from event_types.references(), with the "
                   "join kind that made each one (work-reference, legacy-key, or an "
                   "addressed-subject that is never what the item was about)",
        },
    }
    party = identity.get("party_uid")
    streams = root / "vault" / "events" / "streams"
    if not streams.is_dir():
        result.update(outcome="absent",
                      why="no vault/events/streams/ — no bus history on this machine")
        return result
    if not party:
        result.update(outcome="unresolved",
                      why="party uid unresolved; cannot tell this agent's emissions from anyone's")
        return result
    try:
        messaging = check_events_module(root).MESSAGING_TYPES
        from lib import event_types, work_activity  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001 — a degraded section, never a failed recovery
        result.update(outcome="unavailable",
                      why=f"the decision readers could not be loaded ({type(exc).__name__}: {exc})"[:300])
        return result
    rows: list = []
    try:
        for stream in sorted(streams.glob("*.jsonl")):
            try:
                lines = stream.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as exc:
                result["unreadable_streams"].append(
                    {"stream": stream.relative_to(root).as_posix(),
                     "error": f"{type(exc).__name__}: {exc}"[:200]})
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
                if not isinstance(event, dict):
                    continue
                origin = str(event.get("source_uid") or "")
                source = str(event.get("source") or "")
                if origin != party and f"/agents/{slug.lower()}" != source.lower():
                    continue
                stamp = str(event.get("time") or "")
                if not stamp:
                    continue
                item = decision_item(root, event, messaging, work_activity, event_types)
                if item is not None:
                    rows.append({"id": event.get("id", ""), "at": stamp, **item})
    except OSError as exc:
        result.update(outcome="unreadable", why=f"stream read failed: {exc}"[:200])
        return result
    rows.sort(key=lambda r: r.get("at") or "", reverse=True)
    items = rows[:RECENT_DECISION_CAP]
    result["items"] = items
    unreadable = ", ".join(s["stream"] for s in result["unreadable_streams"])
    if items and not any(str(item.get("text") or "").strip() for item in items):
        result.update(status="unavailable", outcome="empty-text",
                      why=f"{len(items)} item(s) found, and every one's text is empty in every "
                          f"shared field")
    elif items:
        result.update(status="read", outcome="found",
                      why=(f"stream(s) that could not be read: {unreadable}" if unreadable else None))
    elif unreadable:
        result.update(status="unavailable", outcome="unreadable",
                      why=f"no decisions read, and stream(s) could not be read: {unreadable}")
    else:
        result.update(status="read-empty", outcome="none",
                      why="no messages, judgments or closes by this party in the scanned stream tails")
    return result


#: spec B's frozen close type (f0153c38450b), consumed by name only.
TASK_CLOSED = "tropo.task.closed"


def decision_item(root: Path, event: dict, messaging, work_activity, event_types) -> Optional[dict]:
    """One admitted emission, with its text and its references, or None when not admitted."""
    event_type = event.get("type", "")
    judgment = work_activity.is_judgment(event)
    if not (event_type in messaging or judgment or event_type == TASK_CLOSED):
        return None
    item: dict[str, Any] = {"type": event_type,
                            "kind": "judgment" if judgment else "close" if event_type == TASK_CLOSED
                            else "message"}
    if judgment:
        found = work_activity.judgements([event])
        found = found[0] if found else {}
        if found.get("words") is not None:
            item["words"] = found.get("words")
            item["text"] = str(found.get("words") or "")
        else:
            item.update(call=found.get("call"), reason=found.get("reason"),
                        made_by=found.get("made_by"))
            item["text"] = " — because ".join(
                str(part) for part in (found.get("call"), found.get("reason")) if part)
    else:
        item["text"] = event_text(root, event.get("data"))
    item["references"] = [{"uid": uid, "join": join}
                          for uid, join in event_types.references(event).items()]
    return item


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
        tools_dir = str(Path(root) / "vault" / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        from lib import list_rows, operation_handles  # noqa: PLC0415
        # C3 AC1: ONE cap, boot's own, imported by name (a read of that module, not an edit).
        from lib.orient_boot_current import WORKING_POSITION_CAP  # noqa: PLC0415
        # f0155821f22d: the rows this generation and its predecessor wrote come first, so a long list's cap cannot cut them.
        result = list_rows.open_position(Path(root), slug, cap=WORKING_POSITION_CAP,
                                         recent_since=list_rows.recent_window_start(Path(root), slug))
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

    # THE ADAPTER (C3 AC1): the rows are open_position's, the reader boot uses, with no
    # private finished set here (list_rows.FINISHED_STATUSES decides) and boot's cap, so
    # the same list read by boot and by recovery gives the same rows in the same order,
    # each joined live with its basis_state, provenance, item_note, item_evidence and
    # item_handle. A row with no `item_status` is open, as open_position says.
    items = [with_handle_state(Path(root), row, operation_handles)
             for row in result.get("rows") or []]
    cut = int(result.get("omitted") or 0)
    recent = {k: result[k] for k in ("recent_since", "recent_count", "recent_ids") if k in result}
    return {
        "status": "read" if items else "read-empty",
        "outcome": "found",
        "uid": result.get("uid"),
        "items": items,
        "open_count": result.get("open_count", len(items)),
        "cap": WORKING_POSITION_CAP,
        "cut": cut,
        **recent,
        "why": "" if items else
               f"{slug}'s working list {result.get('uid')} has no open row — the finished "
               f"ones are still there.",
    }


def with_handle_state(root: Path, row: dict, operation_handles) -> dict:
    """A position row plus where its operation stands (C3 AC8): a row naming an item_handle
    carries the handle's state and sentence; a waiting row naming none says so; any other
    row gains nothing."""
    entry = dict(row)
    handle = str(row.get("item_handle") or "").strip()
    if handle:
        state = operation_handles.read(root, handle)
        entry["handle_state"] = state
        entry["handle_sentence"] = operation_handles.sentence(state)
    elif str(row.get("item_status") or "") == "waiting":
        entry["handle_sentence"] = operation_handles.NO_HANDLE
    return entry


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

def recovery_pointers(slug: str, generation: str, activation: dict) -> dict:
    """The pointers a recovery prints, built by one function for continue and attest."""
    return {
        "retirement_playbook": RETIREMENT_PLAYBOOK,
        "retirement_rule": RETIREMENT_RULE,
        "event_mechanics": EVENT_MECHANICS_POINTER,
        "attest_command": (
            f"python3 vault/tools/tropo-compact-continue.py "
            f"--agent {slug} --generation {generation} --activation-run {shlex.quote(activation['path'])} --attest"
        ),
    }


# --------------------------------------------------------------------------- #
# The check-in (f0153bb9806c, layer 1; Mike's idea of 24 October 2026)            #
# --------------------------------------------------------------------------- #

def _checkin_lib(root: Path):
    tools_dir = str(Path(root) / "vault" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from lib import compaction_checkin  # noqa: PLC0415
    return compaction_checkin


def _open_requests_sent(root: Path, party_uid: str, root_uid: str) -> list:
    """This agent's own reply_required requests with no terminal reply yet: the other half of "open conversations". The same
    scanner check-events uses for its sent view, so the two cannot disagree about whether a thread is closed."""
    module = check_events_module(root)
    return list(module.scan_unanswered_rr(party_uid, root_uid, vault_root=Path(root), sent=True) or [])


def build_checkin(*args, **kwargs) -> dict:
    """The check-in for this continuation (see `_build_checkin`), and it NEVER raises: a recovery may not fail to boot, so damage
    anywhere in the packet it reads (a nested field of the wrong type, a count that is not a number) becomes an `unavailable` result
    that says what happened, not a traceback (second review, finding 5)."""
    try:
        return _build_checkin(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "why": f"the check-in could not be built ({type(exc).__name__}: {exc})"[:300]}


def _build_checkin(root: Path, slug: str, generation: str, packet: "Packet", activation: dict,
                   next_actions=None, *, now=None, at_send: bool = False) -> dict:
    """The check-in for this continuation: who it goes to, the draft, the rule and the command that sends it.

    A part it cannot read is named in `unavailable` and the draft is still made.
    `state` is `send-after-attest` until the reads are attested, because telling the crew you are back before you have re-read your
    state is the false signal the attest broadcast was moved to avoid (f015fcaf29b9 item 3)."""
    try:
        ck = _checkin_lib(root)
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "why": f"lib/compaction_checkin.py could not be loaded ({type(exc).__name__}: {exc})"[:300]}
    unavailable = []
    identity = packet.identity or {}
    directory = ck.crew_directory(root)
    events_ = packet.events or {}
    owed = [{"from": d.get("from"), "from_uid": d.get("from_uid")} for d in (events_.get("debt_senders") or events_.get("debts") or [])]
    sent_open = []
    try:
        for request in _open_requests_sent(root, identity.get("party_uid") or "", identity.get("agent_root_uid") or ""):
            sent_open.append({"subject": request.get("subject") or (request.get("event") or {}).get("subject")})
    except Exception as exc:  # noqa: BLE001
        unavailable.append(f"my own open requests could not be read ({type(exc).__name__}: {exc})"[:200])
    people = ck.counterparts(owed, sent_open, directory, own_uid=str(identity.get("party_uid") or ""), roots=ck.crew_roots(root))
    # The wait is 30 minutes from the SEND. A report printed earlier carries no time; the message that goes out carries the time it
    # was sent plus the wait (a reviewer's finding: the continue, the attest and the message each had a different deadline).
    until = ck.deadline(now) if at_send else None
    todo = (packet.working_position or {}).get("working_todo") or {}
    items = todo.get("items") or []
    draft = ck.draft(slug, generation, next_actions, people, until)
    run = shlex.quote(str((activation or {}).get("path") or ""))
    return {
        "status": "drafted",
        "state": "ready" if not packet.reads_outstanding else "send-after-attest",
        "continuation_uid": packet.continuation_uid,
        "until": until,
        "wait_minutes": ck.WAIT_MINUTES,
        "to": people,
        "draft": draft,
        "candidates": ck.next_action_candidates(items, recent_ids=todo.get("recent_ids")),
        "rule": ck.rule_lines(until),
        "send_command": (f"python3 vault/tools/tropo-compact-continue.py --agent {slug} --generation {generation} "
                         f"--activation-run {run} --check-in --next \"<action 1>\" --next \"<action 2>\" --send"),
        "unavailable": unavailable,
    }


def checkin_sent_to(root: Path, continuation_uid: str) -> tuple:
    """`(sent, why)`: {subject: event id} this continuation's check-in is already written for (`*` for the broadcast), read from the event
    union by the payload's own `check_in_for` field. Not `continuation_uid`: that key is the attest broadcast's dedupe, and a check-in
    must neither satisfy it nor spoil it. FAILS CLOSED: if the union cannot be read, `why` says so and the caller sends nothing,
    because "I cannot see what was sent" must never read as "nothing was sent" (it posted duplicates when it did)."""
    sent = {}
    try:
        from lib import event_identity  # noqa: PLC0415
        events = event_identity.load_event_union(Path(root))
    except Exception as exc:  # noqa: BLE001
        return {}, f"the event union could not be read ({type(exc).__name__}: {exc})"[:240]
    for event in events:
        data = event.get("data") if isinstance(event, dict) else None
        if isinstance(data, dict) and data.get("check_in_for") == continuation_uid:
            key = "*" if event.get("type") == "tropo.broadcast.crew" else str(event.get("subject") or "")
            sent.setdefault(key, str(event.get("id") or ""))
    return sent, ""


def _emit(root: Path, slug: str, *, event_type: str, lifecycle: str, subject, payload: dict) -> tuple:
    """`(written, event_id, detail)`: one check-in event, written and not pushed."""
    tool = _tool(root, "tropo-emit-event.py")
    if not tool.is_file():
        return False, "", f"{tool} not found"
    args = [sys.executable, tool, "--type", event_type, "--source", f"/agents/{slug}", "--as", slug,
            "--lifecycle", lifecycle, "--data", json.dumps(payload)]
    if subject:
        args += ["--subject", subject]
    written, event_id, detail = _write_event(
        root, args, lambda: checkin_sent_to(root, payload["check_in_for"])[0].get(subject or "*", ""))
    return written, event_id, "" if written else detail[:300]


def send_checkin(root: Path, slug: str, generation: str, checkin: dict, activation: Optional[dict] = None) -> dict:
    """One direct message to each counterpart with a party uid, then one ordinary crew broadcast. `reply_required` is false:
    answers are wanted, none is owed. Written once per continuation, under the recovery lock when the run is named; pushed after,
    with no lock held. A re-run pushes what is written and writes nothing twice. Each failure is reported, never fatal."""
    uid = checkin["continuation_uid"]
    lock = acquire_lock(root, slug, generation, activation=activation) if activation else None
    try:
        already, why = checkin_sent_to(root, uid)
        if why:
            return {"status": "refused-bus-unreadable", "continuation_uid": uid, "results": [], "why": why,
                    "commit_command": None}
        try:
            if activation:
                read_pending(root, activation)  # write nothing that could not then be recorded as owed
        except PendingUnreadable as exc:
            return {"status": "refused-pending-unreadable", "continuation_uid": uid, "results": [], "why": str(exc),
                    "commit_command": None}
        draft = checkin["draft"]
        results = []
        common = {"headline": draft["headline"], "body": draft["body"], "reply_required": False, "check_in_for": uid}
        sender = f"{slug}-{generation.lower()}"

        def one(name, key, **emit):
            if key in already:
                results.append({"to": name, "state": "already-sent", "id": already[key]})
                return
            written, event_id, detail = _emit(root, slug, **emit)
            results.append({"to": name, "state": "sent" if written else "failed", "id": event_id, "detail": detail})

        for person in checkin["to"]:
            if not person.get("uid"):
                results.append({"to": person["name"], "state": "not-sent", "why": "no party uid known; the broadcast covers them"})
                continue
            one(person["name"], person["uid"], event_type="tropo.message.sent", lifecycle="evergreen",
                subject=person["uid"], payload={**common, "from": sender, "to": person["name"]})
        one("crew", "*", event_type="tropo.broadcast.crew", lifecycle="ephemeral", subject=None,
            payload={**common, "category": "crew-state", "t": "check-in", "agent": slug, "gen": generation,
                     "observed_at": _now()})
        owed = [{"id": item["id"], "continuation_uid": uid, "snapshot": checkin.get("snapshot"),
                 "kind": "crew" if item["to"] == "crew" else "message"}
                for item in results if item.get("id") and _not_on_origin(root, item["id"])]
        if activation and owed:
            remember_pending(root, activation, owed)  # under the lock, before any network work
    finally:
        if lock is not None:
            release_lock(lock)
    command = _push_checkin(root, slug, generation, results, owed, activation)
    states = {item["state"] for item in results}
    status = ("sent-with-failures" if "failed" in states else
              "written-not-sent" if "written-not-sent" in states else
              "sent" if "sent" in states else "already-sent")
    return {"status": status, "continuation_uid": uid, "results": results, "commit_command": command}


def _push_checkin(root: Path, slug: str, generation: str, results: list, entries: list,
                  activation: Optional[dict]) -> Optional[str]:
    """Push what this check-in wrote, now or on an earlier try, along with anything else this run still owes. Marks each
    result that did not get to origin, and returns the command that sends those, or None when nothing is owed."""
    from lib import delivery  # noqa: PLC0415
    mine = {entry["id"] for entry in entries}
    try:
        also = [e for e in read_pending(root, activation) if e.get("id") not in mine] if activation else []
    except PendingUnreadable as exc:  # it stays as it is; this check-in's own events still go
        print(f"NOTE: {exc}", file=sys.stderr)
        also = []
    owed = _deliver_entries(root, slug, entries + also)  # event id -> (why, unsent commit, file)
    pushed = (mine | {e["id"] for e in also}) - set(owed)
    if activation and pushed:
        try:
            _confirm_pending(root, slug, generation, activation, pushed)
        except Exception as exc:  # noqa: BLE001 - the events are sent; a later run clears the record
            print(f"NOTE: sent, but the pending record was not cleared ({type(exc).__name__}: {exc})", file=sys.stderr)
    owed = {event_id: value for event_id, value in owed.items() if event_id in mine}
    for item in results:
        if item.get("id") in owed:
            item["state"] = "written-not-sent"
            item["detail"] = f"NOT SENT: {owed[item['id']][0]}. Written ({item['id']}); do not send it again."
        elif item.get("id") in pushed:
            item["state"] = "sent"
    if not owed:
        return None
    streams = " ".join(sorted({stream for _why, _sha, stream in owed.values()}))
    lead = delivery.hand_lead("; ".join(why for why, _sha, _stream in owed.values()))
    if any(sha for _why, sha, _stream in owed.values()):
        return f"{lead}{delivery.send_advice(root)}  # sends {streams}"
    return f'{lead}python3 vault/tools/tropo-commit.py --push -m "{slug}: send the check-in" -- {streams}'


def checkin_mode(root: Path, slug: str, generation, activation_run, next_actions: list, send: bool, as_json: bool) -> int:
    """`--check-in [--next ...] [--send]`: the draft from the last recovery packet, or the send. A light mode: it drains nothing and
    writes nothing but the events a `--send` emits. It reads the packet the last continue or attest saved, because attest clears the
    journal. Without `--send` it only prints."""
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]
    saved_path = Path(root) / str(activation.get("path") or "") / "continuation" / RECOVERY_PACKET_NAME
    try:
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"REFUSED: there is no recovery packet at {saved_path}; run tropo-compact-continue.py --agent {slug} first, then --attest",
              file=sys.stderr)
        return 2
    # Every field is checked for its TYPE: a saved packet that is `null`, a list, or carries "reads_outstanding": "two" is a damaged
    # file, said as a sentence, never a traceback (a reviewer's finding, 24 Oct 2026).
    try:
        if not isinstance(saved, dict):
            raise TypeError("the packet is not an object")
        parts = {k: ({} if saved.get(k) is None else saved.get(k)) for k in ("identity", "events", "working_position")}
        if not all(isinstance(v, dict) for v in parts.values()):
            raise TypeError("identity, events or working_position is not an object")
        packet = Packet(agent=slug, generation=generation, continuation_uid=str(saved.get("continuation_uid") or ""),
                        identity=parts["identity"], events=parts["events"], working_position=parts["working_position"],
                        reads_outstanding=int(saved.get("reads_outstanding") or 0))
    except (TypeError, ValueError, OverflowError) as exc:
        print(f"REFUSED: the saved recovery packet at {saved_path} is damaged ({type(exc).__name__}: {exc}); run "
              f"tropo-compact-continue.py --agent {slug} again, then --attest", file=sys.stderr)
        return 2
    checkin = build_checkin(root, slug, generation, packet, activation, next_actions, at_send=send)
    if send:
        # The packet is the one the LAST recovery saved. If a compaction was captured since, this send would post "back after a
        # compaction" under the old, already-attested continuation (and report `already-sent` for it): recover again first.
        snapshot = saved_path.with_name("precompact-snapshot.json")
        try:
            newer = snapshot.is_file() and snapshot.stat().st_mtime > saved_path.stat().st_mtime
        except OSError:
            newer = False
        if newer:
            print("REFUSED: a compaction was captured after your last recovery (the snapshot is newer than the saved packet). Run "
                  f"tropo-compact-continue.py --agent {slug} again, then --attest, then check in.", file=sys.stderr)
            return 2
        if checkin.get("status") != "drafted":
            print(f"REFUSED: the check-in could not be drafted: {checkin.get('why')}", file=sys.stderr)
            return 2
        if packet.reads_outstanding:
            print("REFUSED: attest first. The crew must not be told you are back before you have re-read your state "
                  f"({packet.reads_outstanding} read(s) outstanding): "
                  f"{(saved.get('pointers') if isinstance(saved.get('pointers'), dict) else {}).get('attest_command', '--attest')}",
                  file=sys.stderr)
            return 2
        if not checkin["draft"]["actions_stated"]:
            print('REFUSED: state your next actions with --next "..." (once per action). The machine drafts the frame; '
                  "the actions are your judgment, and the message is only worth sending if they are yours.", file=sys.stderr)
            return 2
        announced = saved.get("snapshot") if isinstance(saved.get("snapshot"), dict) else {}
        checkin["snapshot"] = _snapshot_mark(announced)  # which compaction this check-in belongs to
        outcome = send_checkin(root, slug, generation, checkin, activation)
        outcome["draft"] = checkin["draft"]
        outcome["unavailable"] = checkin.get("unavailable") or []
        if outcome["status"] == "refused-bus-unreadable":
            print(f"REFUSED: nothing was sent. {outcome['why']}. Sending without knowing what already went out could post the check-in twice.",
                  file=sys.stderr)
            return 2
        if outcome["status"] == "refused-pending-unreadable":
            print(f"REFUSED: {outcome['why']}", file=sys.stderr)
            return 2
        if as_json:
            print(json.dumps(outcome, indent=2, sort_keys=True))
        else:
            print(f"Check-in {outcome['status']}:")
            for item in outcome["results"]:
                print(f"  {item['to']}: {item['state']}" + (f" ({item.get('why') or item.get('detail')})" if item.get("why") or item.get("detail") else ""))
            for note in outcome["unavailable"]:
                print(f"  NOT KNOWN: {note} (so a counterpart may be missing above)")
            if outcome.get("commit_command"):
                print(f"Push it (an event not pushed was not sent):\n  {outcome['commit_command']}")
        return {"sent-with-failures": 1, "written-not-sent": EMIT_WRITTEN_NOT_SENT}.get(outcome["status"], 0)
    if as_json:
        print(json.dumps({"status": "drafted", "continuation_uid": packet.continuation_uid, "checkin": checkin}, indent=2, sort_keys=True))
    else:
        print("\n".join(render_checkin(checkin)))
    return 0


def render_checkin(checkin: dict) -> list:
    """The block the report prints, and `--check-in` prints alone."""
    if not checkin:
        return []
    if checkin.get("status") != "drafted":
        return ["CHECK-IN — tell the crew you are back before you act: UNAVAILABLE — " + str(checkin.get("why"))]
    names = ", ".join(f"{p['name']} (direct)" if p.get("uid") else f"{p['name']} (no party uid: via the broadcast)"
                      for p in checkin.get("to") or [])
    lines = ["CHECK-IN — tell the crew you are back, and what you are about to do, before you act "
             "(Mike's idea, 24 Oct 2026; you correct the actions and send):"]
    if checkin.get("state") == "send-after-attest":
        lines.append("  (send it after --attest: the crew must not be told you are back before you have re-read your state)")
    lines.append(f"  to:          {names + ', and ' if names else ''}one ordinary crew broadcast; nobody owes a reply")
    lines.append(f"  draft:       {checkin['draft']['body']}")
    for candidate in checkin.get("candidates") or []:
        lines.append(f"  start from:  {candidate}")
    lines.append(f"  send:        {checkin.get('send_command')}")
    for note in checkin.get("unavailable") or []:
        lines.append(f"  UNAVAILABLE: {note}")
    lines += [f"  {line}" for line in checkin.get("rule") or []]
    return lines


def print_drained(drained: list, stream, bounded: dict | None = None) -> None:
    """What a drain consumed, by the print rule, on the given stream: used on every exit path
    after the drain, so a message is never consumed without being accounted for (C3 AC3):
    `drained` is what the rule prints in full, `bounded` names the rest."""
    withheld = sum(g["count"] for g in (bounded or {}).get("withheld") or [])
    print(f"DRAINED ({len(drained) + withheld} event(s) consumed from the bus; "
          f"{len(drained)} shown in full, {withheld} named, so none is lost):", file=stream)
    for event in drained:
        print(f"  - {event.get('time')} from {event.get('from')} [{event.get('type')}] "
              f"{event.get('id')}", file=stream)
        for line in str(event.get("text") or "(no text in any shared body field)").splitlines() or [""]:
            print(f"      {line}", file=stream)
    for line in withheld_lines(bounded) if bounded else []:
        print(line, file=stream)


def continue_session(root: Path, slug: str, generation=None, activation_run=None) -> Packet:
    slug = slug.strip().lower()
    identity = read_live_generation(root, slug, generation, activation_run)
    generation = str(identity["gen"]).strip()
    activation = identity["activation_run"]

    # f015389f50fe: retry a send this run still owes BEFORE anything is read, so a fast-forward it needs changes
    # nothing the report has already offered. What was owed BEFORE the retry still says which compaction is announced.
    try:
        announced = read_pending(root, activation)
    except PendingUnreadable:
        announced = []  # the retry below says so; a recovery may not fail on it
    retried = send_pending(root, slug, generation, activation)

    prepared_git = git_state(root)
    prepared_events = drain_events(root, slug, local_only=prepared_git['fetch_status'] != 'fetched')
    # C3 AC3: from here on the drain has CONSUMED messages, so every exit shows them. The
    # protection opens at once and the spool is written first, before any other step, so an
    # interruption anywhere after the drain finds every consumed message durable in the spool.
    # It opened after the print rule until metis-g149's 1054: a KeyboardInterrupt at
    # bound_drained marked a message consumed and neither printed nor spooled it (sa.skeptic
    # 238's window; argus-a204's 1915). A refusal carries what was drained to main, which
    # prints it in the mode's shape; any other error prints it to stderr before it propagates
    # (a corrupt pending.json raises past main's handler).
    summary = prepared_events[0]
    spool = bounded = None
    try:
        spool, unlocked = append_spool(root, activation, prepared_events[1])
        if unlocked:  # sa.skeptic 231, ruling 2: appended all the same, and said on every exit
            print(f"SPOOL APPENDED WITHOUT {SPOOL_LOCK_NAME}: {spool.relative_to(root).as_posix()} "
                  f"({unlocked}); a clear rewriting the spool at that moment could drop these "
                  f"lines, and this run's report prints or names every one of them", file=sys.stderr)
        # The print rule decides what every exit below shows: this generation's drained events
        # in full up to the cap, history and overflow named (the bounded amendment of AC3).
        bounded = _drain_bound(summary, root, slug, generation, activation)
        summary.update(drained_events=bounded["printed"], drained_withheld=bounded["withheld"],
                       drained_born_known=bounded["born_known"], drained_born=bounded["born_text"])
        packet = _continue_after_drain(root, slug, generation, identity, activation,
                                       prepared_git, prepared_events, spool, unlocked, announced)
        if retried:
            packet.broadcast_detail = retried["detail"] or f"an earlier send is on origin now ({', '.join(retried['ids'])})"
        return packet
    except (ContinueRefusal, targets.TargetError) as exc:
        bounded = bounded or _drain_bound(summary, root, slug, generation, activation)
        exc.drained_events = bounded["printed"]
        exc.drained_bounded = bounded
        raise
    except BaseException:
        _print_on_escape(bounded, spool, prepared_events, root, slug, generation, activation)
        raise


def _drain_bound(summary: dict, root: Path, slug: str, generation: str, activation: dict) -> dict:
    """The print rule over what this run's drain consumed (bounded amendment of AC3)."""
    return bound_drained(summary.get("drained_events") or [], born_row(root, slug, generation),
                         spool_path(root, activation).relative_to(root).as_posix(),
                         drained_command(slug, generation, activation))


def _print_on_escape(bounded, spool, prepared_events: tuple, root: Path, slug: str,
                     generation: str, activation: dict) -> None:
    """What an error escaping continue_session prints of the drain, wherever after it it
    struck. The consumed messages reach the spool first: an append the error interrupted is
    tried once more (append_spool skips an id already there). Then the print rule, computed
    here if the error came before it; if it cannot be computed, one line says where the
    events are and that the next attest prints them. Never raises a second error of its own."""
    rel = spool_path(root, activation).relative_to(root).as_posix()
    if spool is None:
        try:
            append_spool(root, activation, prepared_events[1])
        except Exception as exc:  # noqa: BLE001 - the original error still propagates
            print(f"SPOOL NOT WRITTEN: {rel} ({type(exc).__name__}: {exc})", file=sys.stderr)
    if bounded is None:
        try:
            bounded = _drain_bound(prepared_events[0], root, slug, generation, activation)
        except Exception:  # noqa: BLE001
            bounded = None
    if bounded is not None:
        print_drained(bounded["printed"], sys.stderr, bounded)
        return
    count = len(prepared_events[0].get("drained_events") or [])
    print(f"DRAINED BEFORE THE ERROR: {count} event(s) the drain consumed are in {rel}; the "
          f"next attest prints them", file=sys.stderr)


def _continue_after_drain(root: Path, slug: str, generation: str, identity: dict,
                          activation: dict, prepared_git: dict, prepared_events: tuple,
                          spool: Path, spool_unlocked: str = "", announced: Optional[list] = None) -> Packet:
    lifecycle = targets.lifecycle_lock(root, slug)
    lifecycle.__enter__()
    lock = None
    try:
        identity = read_live_generation(root, slug, generation, activation['path'])
        lock = acquire_lock(root, slug, generation, activation=activation)
        snapshot = read_snapshot(root, slug, identity)
        resumed = journal_path(root, slug, generation, activation).is_file()
        journal = load_or_open_journal(root, slug, generation, activation["run_uid"], activation)
        # f015389f50fe: a broadcast written and unsent when this run began already announces its compaction. The SAME
        # compaction, seen again after a restart, keeps that uid and so writes no second one; a NEWER one gets its own.
        mark = _snapshot_mark(snapshot)
        entries = sorted(announced or [], key=lambda e: e.get("kind") == "attest")  # the attest's own mark wins
        owed = {e.get("continuation_uid"): e.get("snapshot") for e in entries}
        if not resumed:
            same = [uid for uid, at in owed.items() if at == mark]
            if same:
                journal["continuation_uid"] = same[-1]
        elif mark and owed.get(journal["continuation_uid"], mark) != mark:
            journal["continuation_uid"] = secrets.token_hex(16)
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
            "why": "it is what --attest resumes: this continuation's uid and phases",
            "lineage": "untouched",
        }, {
            "path": spool.relative_to(root).as_posix(),
            "what": "the drained-events spool for this continuation",
            "why": "the durable copy --attest prints: every event a continue run drained, "
                   "appended before any step that can refuse, so a crash or a refusal "
                   "after the drain cannot hide a message already marked seen",
            "lineage": "untouched",
            "lock": f"not held: {spool_unlocked}" if spool_unlocked else "held",
        }]
        packet.git = prepared_git
        journal["phases"].append("git")
        save_journal(root, slug, generation, journal, activation)

        summary, _raw = prepared_events
        # The spool (written before the locks) replaces the journal's events_raw, which
        # nothing read. The journal keeps the counts and debts attest reports beside it.
        journal["events_summary"] = {k: summary.get(k) for k in (
            "state", "drain_status", "error", "new_events", "unanswered_reply_required", "debts", "debt_senders")}
        journal["phases"].append("events")
        save_journal(root, slug, generation, journal, activation)
        packet.events = summary

        packet.recent_commits, packet.git["commits"] = read_commits(root, slug, generation)
        packet.identity = identity_card(root, slug, identity)
        # AC1: "what was I doing", from the Studio's own records. Derived AFTER
        # the identity card because it needs the resolved party uid, and
        # deliberately NOT from the events cursor (AC2, case one).
        packet.working_position = working_position(
            root, slug, packet.identity, generation)
        # f01592f200c8 AC12: when the fast path declares the boot view, rebuild it for this
        # generation and run (operation continue: no birth, no new run) before deriving the list.
        if view_declared(root, slug, packet.identity)[0]:
            rebuilt_view = rebuild_view(root, slug, generation, activation.get("path"))
            journal["view_rebuild"] = rebuilt_view
            packet.wrote.append({
                "path": VIEW_REL.format(slug=slug),
                "what": "the boot view, rebuilt with operation continue, and its delivery record",
                "why": "the fast path declares the view; continuation offers what boot offers",
                "lineage": "untouched",
                "result": rebuilt_view,
            })
        else:
            journal.pop("view_rebuild", None)
        packet.read_list, packet.not_to_read = derive_read_list(
            root, slug, identity, packet.identity, view_rebuild=journal.get("view_rebuild")
        )
        # AC12: the offering is journaled, and attest compares what it re-derives against it.
        journal["offering"] = offering(root, packet.read_list)
        save_journal(root, slug, generation, journal, activation)
        packet.reads_outstanding = reads_outstanding(root, slug, packet.read_list, identity, packet.continuation_uid)
        packet.refresh = refresh_state(root, slug, identity, packet.continuation_uid)
        packet.pointers = recovery_pointers(slug, generation, activation)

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


# --------------------------------------------------------------------------- #
# Rendering (C3). Every source prints each of its outcomes in its OWN fixed words, so a     #
# reader who masks the variable parts (uids, paths, numbers, times, the reasons) still     #
# tells "could not read" from "nothing there" (f0156ff72bc9, studio memory f015fd3a22e7).  #
# --------------------------------------------------------------------------- #

def _indented(text: str, prefix: str) -> list:
    return [f"{prefix}{line}" for line in (str(text).splitlines() or [""])]


def render_events(events: dict) -> list:
    """The Events section: the continue drain's outcome, or attest's spool and arrivals, then
    every drained event in full, then the debts, labelled as debts."""
    lines = []
    status = events.get("drain_status")
    drained = events.get("drained_events") or []
    unanswered = events.get("unanswered_reply_required", 0)
    if status == "not-drained-at-attest":
        spool, arrivals = events.get("spool") or {}, events.get("arrivals") or {}
        lines.append("Events:        attest drains nothing; it prints the continue runs' spool")
        outcome = spool.get("outcome")
        if outcome == "events":
            lines.append(f"  spool:       {events.get('new_events', len(drained))} event(s) the continue "
                         f"drain consumed: {len(drained)} shown below, newest first"
                         + (", the rest named" if events.get("drained_withheld") else "")
                         + f" ({spool.get('path')})")
        elif outcome == "none":
            lines.append(f"  spool:       present and empty — {spool.get('why')}")
        elif outcome == "drain-failed":
            lines.append(f"  spool:       EMPTY BECAUSE THE DRAIN FAILED, not zero — {spool.get('why')}")
        elif outcome == "absent":
            lines.append(f"  spool:       NEVER WRITTEN — {spool.get('why')}")
        else:
            lines.append(f"  spool:       MALFORMED, not empty — {spool.get('why')}")
        # Named on every spool outcome but the one whose own line says it: a torn line left by a
        # crash makes an empty spool read malformed, and that must not hide that the bus was not
        # read (sa.skeptic 231, edges/malformed-spool-masks-failed-drain).
        if spool.get("drain_failed") and outcome != "drain-failed":
            which = "a LATER" if outcome == "events" else "the last"
            lines.append(f"  drain:       {which} continue drain failed — {spool.get('drain_failed')}")
        for bad in (spool.get("bad_lines") or []) if outcome == "events" else []:
            lines.append(f"  unreadable:  {bad} — kept in the spool, never printed, never cleared")
        state = arrivals.get("outcome")
        if state == "counted":
            lines.append(f"  since:       {arrivals.get('new')} new, {arrivals.get('unanswered')} "
                         f"reply_required unanswered — read them: {arrivals.get('command')}")
        elif state == "quiet":
            lines.append("  since:       quiet — nothing has arrived since the continue drain")
        elif state == "absent":
            lines.append(f"  since:       NOT KNOWN, the counter is missing — {arrivals.get('why')}")
        else:
            lines.append(f"  since:       COUNT FAILED, arrivals unknown — {arrivals.get('why')}")
        lines.append(f"  unanswered:  {unanswered} reply_required ({events.get('unanswered_source')})")
    elif status == "ok":
        total = events.get("new_events", len(drained))
        lines.append(f"Events:        {events.get('state', '?')} | "
                     + ((f"{total} new: {len(drained)} shown below, newest first"
                         + (", the rest named" if events.get("drained_withheld") else ""))
                        if total else "none new")
                     + f" | {unanswered} unanswered reply_required")
    elif status == "unavailable":
        lines.append(f"Events:        NOT DRAINED, the drain tool is missing — {events.get('error')}")
    elif status == "failed":
        lines.append(f"Events:        DRAIN FAILED, not zero — {events.get('error')}")
    elif status == "unparseable":
        lines.append(f"Events:        DRAIN OUTPUT UNPARSEABLE, not zero — {events.get('error')}")
    else:
        lines.append(f"Events:        drain status {status!r} — {events.get('error')}")
    if events.get("state") == "local-only":
        lines.append("               fetch failed: remote debt is NOT known to be zero")
    for event in drained:
        lines.append(f"  - {event.get('time')} from {event.get('from')} [{event.get('type')}] "
                     f"{event.get('id')}")
        lines += _indented(event.get("text") or "(no text in any shared body field)", "      ")
    if "drained_withheld" in events:
        lines += withheld_lines({"printed": drained, "withheld": events.get("drained_withheld"),
                                 "born_known": events.get("drained_born_known", True),
                                 "born_text": events.get("drained_born")})
    for debt in (events.get("debts") or [])[:5]:
        lines.append(f"  debt (a reply you still owe): {debt.get('id')} {debt.get('from')}: "
                     f"{debt.get('headline')}")
    return lines


def render_commits(commits: list, outcome: dict) -> list:
    state = (outcome or {}).get("state") or ("found" if commits else "none")
    lines = ["Recent work:"]
    if state == "found":
        for commit in commits:
            lines.append(f"                 {commit.get('sha')} [{commit.get('ownership')}] "
                         f"{commit.get('author') or '?'}: {commit.get('subject')}")
        if (outcome or {}).get("why"):
            lines.append(f"                 ({outcome['why']})")
    elif state == "none":
        lines.append(f"  commits:     none yet — {outcome.get('why')}")
    elif state == "absent":
        lines.append(f"  commits:     NOT A GIT WORK TREE — {outcome.get('why')}")
    else:
        lines.append(f"  commits:     GIT LOG FAILED, not empty — {outcome.get('why')}")
    return lines


def render_todo(todo: dict) -> list:
    """The working to-do, FIRST and never elided: the only source written BY the agent ABOUT
    its own next move. From the top of the list down, each row with what open_position joined
    to it, and the cap stated with what it cut."""
    items = todo.get("items") or []
    outcome = todo.get("outcome")
    if todo.get("status", "").startswith("read") and not items:
        return [f"  working to-do: your list is present and has NO OPEN ROW — "
                f"{todo.get('why')}"]
    if todo.get("status", "").startswith("read"):
        order = "from the top in the list's own order (item_rank)"
        if todo.get("recent_ids"):
            # f0155821f22d: this generation's and its predecessor's rows lead, newest first; the rest follow in rank order.
            order = (f"the {len(todo['recent_ids'])} row(s) written since {todo.get('recent_since')} first, newest first "
                     f"(this generation and its predecessor), then the list's own order (item_rank)")
            if int(todo.get("recent_count") or 0) > len(todo["recent_ids"]):
                order += (f"; {int(todo['recent_count']) - len(todo['recent_ids'])} MORE row(s) written since that time are cut by the cap, "
                          f"so read the whole list")
        lines = [f"  working to-do: {len(items)} open row(s), {order} "
                 f"— YOUR OWN WORDS about your next move; cap {todo.get('cap')} "
                 f"(boot's WORKING_POSITION_CAP), {todo.get('cut', 0)} of "
                 f"{todo.get('open_count')} open row(s) cut"]
        for item in items:
            rec = f" [{item['item_record']}]" if item.get("item_record") else ""
            text = str(item.get("item_text") or "")
            lines.append(f"                 {item.get('item_id')}{rec} "
                         f"[{item.get('item_status') or 'open'}] "
                         f"{text[:300]}{'…' if len(text) > 300 else ''}")
            provenance = item.get("provenance") or {}
            lines.append(f"                   basis {item.get('basis_state')}; provenance "
                         f"{provenance.get('state') if isinstance(provenance, dict) else provenance}")
            if item.get("item_note"):
                lines.append(f"                   note: {item['item_note']}")
            if item.get("item_evidence"):
                lines.append(f"                   evidence: {item['item_evidence']}")
            if item.get("item_handle"):
                lines.append(f"                   handle {item['item_handle']}: "
                             f"{item.get('handle_sentence')}")
            elif item.get("handle_sentence"):
                lines.append(f"                   {item['handle_sentence']}")
        return lines
    if outcome == "absent":
        return [f"  working to-do: NO WORKING LIST — {todo.get('why')}"]
    if outcome == "unreadable":
        return [f"  working to-do: YOUR LIST IS UNREADABLE — {todo.get('why')}"]
    return [f"  working to-do: UNAVAILABLE — {todo.get('why')}"]


def render_pipeline(pipeline: dict) -> str:
    if pipeline.get("outcome") == "unavailable" or pipeline.get("status") == "unavailable":
        return f"UNAVAILABLE, the scan did not run — {pipeline.get('why')}"
    return pipeline_sentence(pipeline.get("run") or {})


def render_decisions(decisions: dict) -> list:
    outcome = decisions.get("outcome")
    items = decisions.get("items") or []
    if outcome == "found":
        lines = [f"  you last said or decided ({len(items)} on the bus, already-seen history "
                 f"included deliberately):"]
        for item in items[:5]:
            refs = item.get("references") or []
            about = [f"{r['uid']} ({r['join']})" for r in refs if r.get("join") != "addressed-subject"]
            addressed = [r["uid"] for r in refs if r.get("join") == "addressed-subject"]
            text = str(item.get("text") or "")
            lines.append(f"                 {item.get('at')} [{item.get('kind')}: {item.get('type')}] "
                         f"{text[:240]}{'…' if len(text) > 240 else ''}"
                         + (f" — about {', '.join(about)}" if about else "")
                         + (f" — addressed to {', '.join(addressed)}" if addressed else ""))
        if decisions.get("why"):
            lines.append(f"                 (not read: {decisions['why']})")
        return lines
    words = {"none": "nothing — no message, judgment or close by you in the scanned stream tails",
             "absent": "NO BUS HISTORY on this machine",
             "unreadable": "STREAMS UNREADABLE, not silent",
             "empty-text": "WORDS UNAVAILABLE, the items carry no text",
             "unresolved": "WHOSE EMISSIONS IS UNKNOWN"}.get(outcome, "UNAVAILABLE")
    return [f"  you last said: {words} — {decisions.get('why')}"]


def render_read_list(packet: Packet) -> list:
    lines = ["READ LIST — these specific files, in order (then attest):"]
    for item in packet.read_list:
        state = item.get("state") or ("present" if item.get("present", True) else "absent")
        label = {"present": "read", "absent": "unavailable", "unreadable": "UNREADABLE"}.get(state, state)
        if state == "present" and item.get("role") == "trail":
            label = "shown"
        elif state == "present" and item.get("optional"):
            label = "optional"
        lines.append(f"  {label}:    {item['path']}")
        lines.append(f"           ({item['why']})")
        if item.get("role") == "trail":
            lines += render_trail(item)
    for item in packet.not_to_read:
        lines.append(f"  NOT read: {item['path']} — {item['why']}")
    return lines


def render_trail(trail: dict) -> list:
    born = trail.get("born_at") or {}
    born_note = ("born_at unknown" if born and not born.get("known") else
                 f"born_at {born.get('at')}, date-only, read as the start of that UTC day"
                 if born.get("date_only") else f"born_at {born.get('at')}")
    outcome = trail.get("outcome")
    lines = []
    if outcome == "found":
        lines.append(f"           this generation's lines ({len(trail.get('lines') or [])}"
                     + (f"; {trail['omitted']} earlier not shown" if trail.get("omitted") else "")
                     + f"; by generation field, else since {born_note}):")
        for line in trail.get("lines") or []:
            lines.append(f"             {line.get('at')} {str(line.get('text'))[:200]}")
    elif outcome == "none":
        lines.append(f"           no line of this generation yet (none since {born_note})")
    elif outcome == "unreadable":
        lines.append(f"           the trail EXISTS and could not be read — {trail.get('error')}")
    elif outcome == "absent":
        lines.append("           no session trail at this path")
    if trail.get("unplaced"):
        lines.append(f"           lines this trail CANNOT PLACE against born_at ({born_note}); "
                     f"shown, not merged:")
        for line in trail["unplaced"]:
            lines.append(f"             {line.get('at')} {str(line.get('text'))[:200]}")
    return lines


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
            lines.append(f"  pipeline:      {pipeline_sentence(pipeline)}")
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
    ]
    lines += render_events(packet.events or {})
    lines.append("")
    lines += render_commits(packet.recent_commits, git.get("commits") or {})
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
        # C3 AC1: the rows come from the top of the list, in `item_rank` order (the list's
        # own order, not a timestamp), each with what open_position joined to it; the
        # preview used to slice the tail (items[-6:]).
        lines += render_todo(todo)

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
        lines.append(f"  pipeline:      {render_pipeline(pipeline)}")
        lines += render_decisions(decisions)
        for gap in position.get("unavailable") or []:
            lines.append(f"  UNAVAILABLE:   {gap.get('source')} — {gap.get('why')}")
        lines.append("")
    if packet.wrote:
        lines.append("THIS RUN WROTE (a read-shaped command that leaves a record says so):")
        for written in packet.wrote:
            lines.append(f"  {written.get('path')} — {written.get('what')}")
            lines.append(f"           ({written.get('why')}; lineage {written.get('lineage')})")
        lines.append("")
    lines += render_read_list(packet)
    lines.append("")
    if packet.reads_outstanding:
        lines.append(
            f"NOT re-anchored: {packet.reads_outstanding} read(s) outstanding."
        )
        for item in packet.read_list:
            if item.get("outstanding"):
                lines.append(f"  outstanding: {item['path']} ({item['outstanding']})")
        lines.append(
            "  The crew is NOT told you are re-anchored until they are done."
        )
    elif packet.refresh.get("status") != "absent":
        lines.append("Reads attested for these bytes (broadcast dedupe owns re-emits).")
    else:
        lines.append("No attestation on record — run --attest after the reads.")
    lines.append(f"Attest:        {packet.pointers.get('attest_command', '--attest')}")
    lines.append(f"Broadcast:     {packet.broadcast}")
    if packet.broadcast_detail:
        lines.append(f"               {packet.broadcast_detail}")
    lines.append(f"Refresh:       {packet.refresh.get('status', 'absent')}")
    if packet.checkin:
        lines.append("")
        lines += render_checkin(packet.checkin)
        lines.append("")
    lines.append(f"Retirement:    {packet.pointers.get('retirement_rule') or RETIREMENT_RULE}")
    lines.append(f"Events how-to: {packet.pointers.get('event_mechanics', '')}")
    lines.append("=" * 72)
    return "\n".join(lines)


def probe_recovery_readers(args, parser) -> int:
    """`--probe-recovery-readers --agent <owner> [--json]`: exercise C of the post-upgrade
    machinery acceptance battery (f015528c8005) as one read-only command, the adapter of dev-spec
    f0152d36c336 (Implementation Contract, "Exercise C's adapter"; absorbs task f015300b1d4e).

    It calls the two recovery readers exactly as the battery's exercise C does and prints ONE
    JSON object on stdout, with or without --json (it has no other form):
      * working_position: working_todo(root, owner)'s dict, unchanged;
      * bound_drained: the print rule run on the battery's synthetic fixture (one history event
        one second before a fixed birth time, then DRAINED_PRINT_CAP + 1 current events), as
        `printed` (a count), `cap` and the `withheld` counts by class.

    IT RETURNS BEFORE EVERY OTHER PATH IN main: no continuation, fetch, drain, session bind,
    attest or snapshot, and no lineage, spool, journal or packet read or write. Its only writes
    are the tool_run begin and end lines every wrapped call makes (events capsule Rule 16,
    lib/tool_log.OBSERVATIONAL_PATHS), which go wherever TROPO_TELEMETRY_ROOT sends them.

    Exit 0 when both readers returned, status `read`. Exit 1 when either raised: both are still
    called, the one that raised is named under `raised` with its key null, status
    `reader-raised`, never a quiet success. Exit 2, status `refused`, when --agent is missing or
    blank, when any other flag of main's is given beside this one (a probe that also ran another
    path is the defect this adapter exists to avoid), or when the root is not a Studio.
    """
    from datetime import datetime, timedelta, timezone

    def refuse(reason: str) -> int:
        print(json.dumps({"probe": "recovery-readers", "status": "refused", "reason": reason},
                         indent=2, sort_keys=True))
        return 2

    owner = args.agent or ""
    if not owner.strip():
        return refuse("--agent is required: the probe owner whose working list is read (the "
                      "tool never infers an agent slug)")
    # Every other flag main's parser defines, from the parser itself, so a flag added later is
    # refused here without an edit: --generation and --activation-run select a continuation
    # this probe never runs, and silently ignoring them would read as honouring them.
    own = {"probe_recovery_readers", "agent", "json", "studio"}
    beside = sorted("--" + dest.replace("_", "-") for dest, value in vars(args).items()
                    if dest not in own and value != parser.get_default(dest))
    if beside:
        return refuse(f"--probe-recovery-readers runs alone and reads only; also given: "
                      f"{', '.join(beside)}. Run that as its own command.")
    try:
        root = resolve_studio_root(args.studio)
    except ContinueRefusal as exc:
        return refuse(str(exc))

    # The battery's synthetic fixture for the print rule, exactly as exercise C builds it.
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    form = "%Y-%m-%dT%H:%M:%SZ"
    events = [{"id": "history", "time": (when - timedelta(seconds=1)).strftime(form)}]
    events += [{"id": "current-" + str(i), "time": (when + timedelta(seconds=i)).strftime(form)}
               for i in range(DRAINED_PRINT_CAP + 1)]
    fixture_born = {"known": True, "born_at": when, "born_at_text": when.strftime(form)}

    document = {"probe": "recovery-readers", "agent": owner, "working_position": None,
                "bound_drained": None,
                "scope": "reader mechanics only; no actual continuation, identity rebind or drain"}
    raised = {}
    try:
        document["working_position"] = working_todo(root, owner)
    except Exception as exc:  # noqa: BLE001 -- named in `raised`, and the exit is 1
        raised["working_todo"] = f"{type(exc).__name__}: {exc}"
    try:
        bounded = bound_drained(events, fixture_born, "synthetic-no-spool-written",
                                "synthetic-no-command-run")
        document["bound_drained"] = {
            "printed": len(bounded["printed"]), "cap": DRAINED_PRINT_CAP,
            "withheld": {part["class"]: part["count"] for part in bounded["withheld"]}}
    except Exception as exc:  # noqa: BLE001 -- named in `raised`, and the exit is 1
        raised["bound_drained"] = f"{type(exc).__name__}: {exc}"
    document["raised"] = raised
    document["status"] = "reader-raised" if raised else "read"
    print(json.dumps(document, indent=2, sort_keys=True))
    return 1 if raised else 0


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
    parser.add_argument(
        "--check-in",
        action="store_true",
        help=("the post-compaction check-in (f0153bb9806c): print the draft from the last recovery packet. With --next once per "
              "action it carries your actions; with --send it also posts it (one direct message to each counterpart, one crew "
              "broadcast, reply_required false), only after --attest, and only once per continuation."),
    )
    parser.add_argument("--next", action="append", default=[], help="a next action for --check-in (repeat for each)")
    parser.add_argument("--send", action="store_true", help="with --check-in: post the check-in")
    parser.add_argument(
        "--print-drained",
        choices=("history", "overflow"),
        help=("print, whole, one class of drained events the report named instead of printing "
              "(history: before born_at; overflow: over the cap). A pure read of the spool and "
              "of the withheld file an attested attest moves named lines into; with --json, "
              "one JSON document."),
    )
    parser.add_argument(
        "--probe-recovery-readers",
        action="store_true",
        help=("read only, with --agent: print working_todo's dict for that owner unchanged and "
              "the print rule's counts on the post-upgrade battery's synthetic fixture, as one "
              "JSON object, and exit. Never continues, fetches, drains, binds, attests or "
              "snapshots; refused beside any other flag (dev-spec f0152d36c336, exercise C)."),
    )
    args = parser.parse_args(argv)

    # Exercise C's adapter returns before every other path below (dev-spec f0152d36c336).
    if args.probe_recovery_readers:
        return probe_recovery_readers(args, parser)

    if args.print_trigger:
        print(TRIGGER_LINE)
        return 0
    if not args.agent:
        parser.error("--agent is required (the tool never infers an agent slug)")

    try:
        root = resolve_studio_root(args.studio)
        if args.print_drained:
            return print_withheld(root, args.agent, args.generation, args.activation_run,
                                  args.print_drained, as_json=args.json)
        if args.check_in:
            return checkin_mode(root, args.agent, args.generation, args.activation_run, args.next, args.send, args.json)
        if args.send or args.next:
            parser.error("--send and --next belong to --check-in")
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
        retried = retry_attest(root, args.agent, args.generation, args.activation_run) if args.attest else None
        if retried is not None:
            if args.json:
                print(json.dumps(retried, indent=2, sort_keys=True))
            else:
                print(f"Status:        {retried['status']} (reads completed earlier)")
                print(f"Broadcast:     {retried['broadcast']}")
                if retried["broadcast_detail"]:
                    print(f"               {retried['broadcast_detail']}")
            return EMIT_WRITTEN_NOT_SENT if retried["broadcast"] == "unsent" else 0
        packet = (
            attest_reads(root, args.agent, args.generation, args.activation_run)
            if args.attest
            else continue_session(root, args.agent, args.generation, args.activation_run)
        )
    except (ContinueRefusal, targets.TargetError) as exc:
        # C3 AC3: a refusal AFTER the drain shows what the drain consumed, in the mode's own
        # shape: with --json stdout stays ONE document (callers parse it whole) and the
        # refusal carries drained_events; without it, the events and then REFUSED go to
        # stderr. A refusal before the drain carries none and prints exactly as before.
        drained = getattr(exc, "drained_events", None)
        bounded = getattr(exc, "drained_bounded", None) or {}
        if args.json:
            refusal = {"status": "refused", "reason": str(exc)}
            if drained is not None:
                refusal["drained_events"] = drained
                refusal["drained_withheld"] = bounded.get("withheld") or []
                # Whether born_at bounded the view, in the packet's own keys: without them an
                # empty drained_withheld reads alike with born_at read and born_at unknown.
                refusal["drained_born_known"] = bounded.get("born_known")
                refusal["drained_born"] = bounded.get("born_text")
            print(json.dumps(refusal, indent=2))
        else:
            if drained is not None:
                print_drained(drained, sys.stderr, bounded)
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
    # The check-in (f0153bb9806c) is built HERE, after the gesture let go of the lifecycle lock: it scans the whole event union (about
    # 0.6 s on this Studio's real data) and the position is deliberately rebuilt outside that lock too.
    try:
        if getattr(packet, "identity", None) and not packet.checkin:
            packet.checkin = build_checkin(root, packet.agent, packet.generation, packet, packet.activation_run)
    except Exception as exc:  # noqa: BLE001 - a recovery may not fail to boot; the report names what is missing
        packet.checkin = {"status": "unavailable", "why": f"{type(exc).__name__}: {exc}"[:240]}
    failures = save_recovery_packet(root, packet)
    if failures:
        packet.wrote = list(getattr(packet, "wrote", None) or []) + failures

    if args.json:
        print(json.dumps(packet.to_dict(), indent=2, sort_keys=True))
    else:
        print(render_human(packet))
    if getattr(packet, "accounted_to_clear", None) is not None:
        clear_after_print(root, packet)  # attested, and only now that it has been printed
    # f015389f50fe: a broadcast written and not on origin ends 13, as the emit command and the check-in do.
    return EMIT_WRITTEN_NOT_SENT if packet.broadcast == "unsent" else 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
