#!/usr/bin/env python3
"""---
uid: f0155e41422e
name: tropo-sync
type: tool
title: tropo-sync — fetch, fast-forward only, read the bus, run the refreshes
description: One portable command for the wake discipline in every harness. Fetches origin, fast-forwards this checkout when it can and never merges, rebases or stashes, says what the bus holds for the agent (from origin when the tree is behind), then runs the registered after-integrate refreshes.
status: active
owner: talos
domain: Fetch origin, fast-forward only, report the bus for the agent, run the after-integrate refreshes.
trigger_description: Reach for this whenever this checkout must be current with origin and your bus read, in any harness - at boot (through tropo-boot-run.py sync), on every wake, before a drain. It never merges, rebases or stashes; behind and not integrated, it says so and shows what origin holds for you.
spawnable_by: [all-executives]
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-sync.py --as <slug> [--drain] [--no-refresh] [--origin-bus] [--json]
script_path: vault/tools/tropo-sync.py
input:
  type: object
  properties:
    as: {type: string}
    root: {type: string}
    drain: {type: boolean}
    no-refresh: {type: boolean}
    origin-bus: {type: boolean}
    json: {type: boolean}
output:
  type: object
  properties:
    outcome: {type: string, enum: [current, fast-forwarded, behind-not-integrated, fetch-failed, not-on-main, not-a-checkout, unknown]}
    exit: {type: integer}
    overlapping_paths: {type: array, items: {type: string}}
    origin_bus_for_agent: {type: [integer, 'null']}
    detail: {type: string}
destructive: false
governance_category: update
created: '2026-10-03'
created_by: talos-t103
modified: '2026-10-04'
modified_by: talos-t105
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [f015e595b56b, f01592f200c8, d2bb4dda]
belt: true
belt_moment: talk to the crew
---

## 1. Intent
Bring this checkout to origin/main without ever touching a local edit, and say what the bus holds
for the agent. Use it at boot (tropo-boot-run.py sync journals it), on every wake and before a
drain. Do not use it to publish: it pushes nothing.

## 2. Invocation Protocol
python3 vault/tools/tropo-sync.py --as <slug>. Add --drain for a real drain, --origin-bus to list
what origin holds without integrating, --json for the result as data. From Python, run_sync().

## 3. Input / Output
Input is the flags above. Output is the hook's lines (ff-pull, bus, the refresh); with --json those
go to stderr and stdout carries one object: outcome, exit, ahead, behind, overlapping_paths,
origin_bus_for_agent, detail.

## 4. Governance
The writes to the checkout are git merge --ff-only, which git refuses atomically when it would
overwrite anything, and one more: when that refuses ONLY over uncommitted files whose bytes
already equal origin's (git's own comparison, so a filter-normalised file counts), exactly those
paths are staged for ONE retry and nothing of ours stays staged either way (f015b5c18eb4). A
file that differs is never staged. --drain advances the agent's receipts as tropo-check-events does. The origin
view reads git objects through git archive into a temporary folder and writes nothing here. Beside
that, this tool is wrapped in the tool-call log (dev-spec f0159d2e3913): each call appends its own
entry under `.tropo-studio/tool-log/` (or under `$TROPO_TELEMETRY_ROOT/tool-log/` when that is set),
a tracked file in this tree, and the first call in a checkout that has no machine id writes it
(`.tropo-studio/event-writer-instance.json`). Those two, tool_log's own observational paths, are the
only other writes.

## 5. Verification
Exit 0 means fetched and current or fast-forwarded. The result's outcome names the state; a
behind-not-integrated result names the overlapping paths and origin's count for the agent.

## 6. Failure Modes
| Outcome | Meaning | What to do |
|---|---|---|
| fetch-failed | origin unreachable | the bus line is a local view; retry |
| not-on-main | a side branch is checked out | return to main or sync elsewhere |
| behind-not-integrated | unpushed commits or an overlapping local edit | resolve the named paths, then sync again |
| not-a-checkout | a plain Studio, no git | nothing to fetch; the local files are the state |
| unknown | the run stopped before deciding | read its one-line reason |

---

tropo-sync: fetch, integrate by fast-forward only, read the bus, run the refreshes.

ONE PORTABLE COMMAND for what the wake discipline (d2bb4dda) asks of every agent in
every harness: fetch origin, bring this checkout to it WITHOUT ever merging,
rebasing, stashing or touching a local edit, say what the bus holds for you, then
run the registered after-integrate refreshes. Until this tool existed the only
implementation was `.claude/hooks/ff-pull-origin.sh`, a Claude Code SessionStart
hook, so a Codex or ZCode session did it from memory and every "refresh after
integrate" feature (the human work view first) was Claude-only
(f015e595b56b, A201's C5 gate finding).

    python3 vault/tools/tropo-sync.py --as <slug>              the sequence
    python3 vault/tools/tropo-sync.py --as <slug> --drain      ... with a real drain
    python3 vault/tools/tropo-sync.py --as <slug> --origin-bus list what origin holds

THE TRAP THIS CLOSES. A fetch moves `origin/main`; it does not move this checkout.
When the checkout cannot be fast-forwarded (it has unpushed commits, or a modified
file that origin also changed) the local event streams stay old, and the local drain
reports a QUIET bus while origin holds your messages. That happened on 2026-09-30:
a successful fetch, then `tropo-check-events.py`, an empty inbox, and a repair
instruction addressed to Talos sat on origin for hours. So when the tree is behind
and not integrated this tool does NOT print the local view as if it were current: it
builds the union of origin's events and runs the SAME functions the real drain runs
(`_query_new_events`, `scan_unanswered_rr`) over it, so its numbers cannot disagree
with a drain of an integrated tree. It reads git objects through `git archive` and
writes nothing into this tree but the call's own tool-log entry and, in a checkout with no machine
id yet, that id file (see Governance).

OUTPUT. The three line families the hook printed, byte for byte, because the C5
work-view suite asserts on them: `ff-pull: ...`, then `bus: ...`, then the refresh. Three `ff-pull:`
lines are new and only add to those: `fast-forwarded N commit(s) over K uncommitted file(s) already
equal to origin: <paths>` on the retry's success; after a refusal, `these paths differ from origin:
<paths>`, or, when every path was equal when checked and the retry was still refused, `these paths
were equal to origin when checked, but the retry was refused (changed meanwhile?): <paths>`.

EXIT. 0 = the fetch worked and the tree is current or was fast-forwarded; the `bus:`
line says what it holds, or says it could not look (no agent named is a sentence, not
a failure). 1 = anything else, SAID: fetch failed, not on main, or behind origin and
not integrated (where the bus line is the origin view, labelled STALE LOCAL VIEW).
A hook wraps this and exits 0 regardless; an agent or a script can tell the difference.

WARN-SAFE. Nothing here raises past `main`. A step that cannot run prints one line
saying why. Local edits are never written: the only mutation is `git merge --ff-only`,
which git itself refuses atomically when it would overwrite anything (plus, when every blocking
file already equals origin's, the staging of exactly those files for one retry, undone on a
refusal: f015b5c18eb4), and the call's own
tool-log entry (and, once, the machine id file), which are written before `main` runs (so the
log entry can be the modified file that blocks the fast-forward when the same log file also
changed upstream).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

TOOLS = Path(__file__).resolve().parent
# The bus readers load tropo-check-events.py, which imports `lib`: put this copy's own tools folder on
# the path whether this file runs as a script or is imported (tropo-boot-run sync, a test's driver),
# so the result never depends on the caller's PYTHONPATH.
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
REMOTE = "origin"
BRANCH = "main"

# the event sources load_event_union reads (lib/event_identity: LEGACY_EVENTS_REL, STREAMS_REL)
EVENT_SOURCES = ("vault/events/00-events.jsonl", "vault/events/streams")


# ---------------------------------------------------------------------------
# git, with the environment scrubbed: a stray GIT_DIR from a caller would aim every
# command below at the wrong repository (the shared-checkout incident, 2026-09-03)
# ---------------------------------------------------------------------------


def _clean_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(root: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(root), env=_clean_env(), capture_output=True,
        text=True, timeout=timeout,
    )


# ---------------------------------------------------------------------------
# step 1 and 2: fetch, then integrate by fast-forward only
# ---------------------------------------------------------------------------

WORK_UNKNOWN, WORK_READY, WORK_BEHIND = 0, 1, 2

# The result AS DATA (f01592f200c8 step 4): what `tropo-boot-run.py sync` journals and the boot
# view's Operations section reads. Set where step_integrate decides, never parsed back out of
# the printed lines, which stay the hook's, byte for byte. NOT_A_CHECKOUT is a plain Studio
# (a real shape); UNKNOWN is a run that stopped before deciding.
OUTCOME_CURRENT = "current"
OUTCOME_FAST_FORWARDED = "fast-forwarded"
OUTCOME_BEHIND = "behind-not-integrated"
OUTCOME_FETCH_FAILED = "fetch-failed"
OUTCOME_NOT_ON_MAIN = "not-on-main"
OUTCOME_NOT_A_CHECKOUT = "not-a-checkout"
OUTCOME_UNKNOWN = "unknown"


@dataclass
class State:
    root: Path
    fetched: bool = True          # False only when a fetch was attempted and failed
    work_ready: int = WORK_UNKNOWN  # 1 = current or fast-forwarded, 2 = behind and NOT integrated
    behind: int = 0
    ahead: int = 0
    lines: List[str] = field(default_factory=list)
    outcome: str = OUTCOME_UNKNOWN
    overlapping_paths: List[str] = field(default_factory=list)
    bus_for_agent: Optional[int] = None   # new for the agent, per origin, before any drain
    bus_note: str = ""                    # why bus_for_agent is None, when it is

    def say(self, line: str) -> None:
        self.lines.append(line)
        print(line)

    def result(self, exit_code: int) -> dict:
        return {
            "outcome": self.outcome,
            "exit": exit_code,
            "behind": self.behind,
            "ahead": self.ahead,
            "overlapping_paths": list(self.overlapping_paths),
            "origin_bus_for_agent": self.bus_for_agent,
            "detail": " | ".join(ln for ln in self.lines if ln.startswith("ff-pull:"))
            + ("; bus: %s" % self.bus_note if self.bus_note else ""),
        }


def step_integrate(root: Path) -> State:
    """Fetch and fast-forward. The strings are the hook's, verbatim."""
    st = State(root=root)
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree")
    except (OSError, subprocess.SubprocessError):
        st.outcome = OUTCOME_NOT_A_CHECKOUT
        st.say("ff-pull: not a git checkout")
        return st
    if inside.returncode != 0:
        st.outcome = OUTCOME_NOT_A_CHECKOUT
        st.say("ff-pull: not a git checkout")
        return st
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != BRANCH:
        st.outcome = OUTCOME_NOT_ON_MAIN
        st.say("ff-pull: on %s, not main; left alone" % branch)
        return st
    try:
        fetch = _git(root, "fetch", "-q", REMOTE, BRANCH)
    except (OSError, subprocess.SubprocessError):
        fetch = None
    if fetch is None or fetch.returncode != 0:
        st.fetched = False
        st.outcome = OUTCOME_FETCH_FAILED
        st.say("ff-pull: fetch failed (offline?); tree left as is")
        return st
    st.behind = _count(root, "HEAD..%s/%s" % (REMOTE, BRANCH))
    st.ahead = _count(root, "%s/%s..HEAD" % (REMOTE, BRANCH))
    if st.behind == 0:
        st.work_ready = WORK_READY
        st.outcome = OUTCOME_CURRENT
        st.say("ff-pull: current at %s (ahead %d, unpushed)" % (_short_head(root), st.ahead))
        return st
    st.work_ready = WORK_BEHIND
    st.outcome = OUTCOME_BEHIND
    if st.ahead != 0:
        # f01594d2970e (argus A220): this cue read "Run: git pull --rebase && git push" for every checkout, and on 28 Nov 2026 it was
        # the only signal for a month that Mike's folder sat 93 commits behind: two crew commits from 24 Oct made every session refuse.
        # A rebase is right for ONE agent's own clone and wrong for a folder other agents' records live in, which this line cannot tell
        # apart, so it says both. The counts and the opening are the old line's, unchanged.
        st.say(
            "ff-pull: NOT fast-forwarded: %d unpushed local commit(s) and origin moved %d. "
            "In your own clone, when every unpushed commit is yours: git pull --rebase && git push. "
            "In a folder other agents share (the primary argo-os): do not rebase or push over their records; carry what is not on origin, "
            "keep a backup branch, tell any agent working there, then bring it to origin (\"sync argo\", studio memory f0152e1c50f1)."
            % (st.ahead, st.behind)
        )
        return st
    # Behind and nothing ahead. Git's own refusal is the guard: it leaves the tree
    # untouched when a fast-forward would overwrite a modified or untracked file.
    merged = _git(root, "merge", "-q", "--ff-only", "%s/%s" % (REMOTE, BRANCH))
    if merged.returncode == 0:
        st.work_ready = WORK_READY
        st.outcome = OUTCOME_FAST_FORWARDED
        st.say("ff-pull: fast-forwarded %d commit(s) to %s" % (st.behind, _short_head(root)))
        return st
    st.overlapping_paths = _overlapping_paths(root)
    # f015b5c18eb4 (argus-a208): git refuses over an uncommitted file whose bytes ALREADY equal what origin
    # now holds (written here, then published from another clone, or rendered the same on both). When
    # every blocking path is such a file, stage exactly those paths and retry ONCE: git writes nothing to
    # a path whose index entry already equals the target, so the retry cannot change them. Any path that
    # differs, or a refused retry, leaves today's message below, plus the paths that differ.
    equal, differ = _split_by_origin_equality(root, st.overlapping_paths)
    retried = None
    if st.overlapping_paths and not differ:
        retried = _fast_forward_over_equal(root, equal)
        if retried.returncode == 0:
            st.overlapping_paths = []
            st.work_ready = WORK_READY
            st.outcome = OUTCOME_FAST_FORWARDED
            st.say("ff-pull: fast-forwarded %d commit(s) over %d uncommitted file(s) already equal to origin: %s"
                   % (st.behind, len(equal), ", ".join(equal)))
            return st
        merged = retried            # the refusal worth quoting is the retry's
    st.say(
        "ff-pull: NOT fast-forwarded (a locally modified tracked file is also changed upstream). "
        "Run: git status. In your own clone: git stash && git pull --ff-only && git stash pop. "
        "In a folder other agents share (the primary argo-os): never stash or reset; carry what is not on origin, keep a backup branch, "
        "tell any agent working there, then bring it to origin (\"sync argo\", studio memory f0152e1c50f1)."
    )
    reason = (merged.stderr or merged.stdout).strip().splitlines()
    if reason:
        st.say("ff-pull: git said: %s" % reason[0][:200])
    if differ:
        st.say("ff-pull: these paths differ from origin: %s" % ", ".join(differ))
    elif retried is not None:
        st.say("ff-pull: these paths were equal to origin when checked, but the retry was refused "
               "(changed meanwhile?): %s" % ", ".join(equal))
    return st


def _split_by_origin_equality(root: Path, paths: List[str]) -> Tuple[List[str], List[str]]:
    """(equal, differ): which of `paths` this checkout already holds exactly as origin/main does.
    GIT does the comparing: `hash-object --path` runs the file through the same clean filters an add
    would, so a CRLF working copy of an eol=lf file equals its blob, which raw bytes would not. A path
    that is missing here or upstream, a symlink, a directory, or held with a different mode is `differ`:
    it is left to today's message, never staged."""
    ref = "%s/%s" % (REMOTE, BRANCH)
    equal: List[str] = []
    differ: List[str] = []
    for rel in paths:
        target = root / rel
        listed = _git(root, "ls-tree", "-z", ref, "--", rel)
        head, _, name = (listed.stdout.split("\0")[0] if listed.returncode == 0 else "").partition("\t")
        fields = head.split()
        if (len(fields) != 3 or name != rel or fields[1] != "blob"
                or os.path.islink(target) or not os.path.isfile(target)):
            differ.append(rel)
            continue
        mode, _kind, oid = fields
        held_mode = "100755" if os.stat(target).st_mode & 0o111 else "100644"
        hashed = _git(root, "hash-object", "--path=" + rel, "--", str(target))
        if hashed.returncode == 0 and hashed.stdout.strip() == oid and mode == held_mode:
            equal.append(rel)
        else:
            differ.append(rel)
    return equal, differ


def _fast_forward_over_equal(root: Path, paths: List[str]) -> subprocess.CompletedProcess:
    """Stage exactly `paths` (each equal to origin's), retry the fast-forward ONCE, and leave nothing of
    ours staged: after a success the index already equals HEAD for them, and after a refusal they are
    unstaged again. Only paths that were NOT already staged are unstaged: a neighbour's staged file is
    theirs. Never stages a path git did not name, never stashes."""
    before = set(_git(root, "diff", "--cached", "--name-only", "-z").stdout.split("\0")) - {""}
    ours = [rel for rel in paths if rel not in before]
    staged = _git(root, "--literal-pathspecs", "add", "--", *paths)
    merged = staged if staged.returncode != 0 else _git(
        root, "merge", "-q", "--ff-only", "%s/%s" % (REMOTE, BRANCH))
    if merged.returncode != 0 and ours:
        _git(root, "--literal-pathspecs", "reset", "-q", "--", *ours)
    return merged


def _overlapping_paths(root: Path) -> List[str]:
    """The paths that block the fast-forward, COMPUTED from git rather than read out of its
    refusal message: changed between HEAD and origin/main, and modified or untracked here."""
    upstream = set(_git(root, "diff", "--name-only", "-z", "HEAD", "%s/%s" % (REMOTE, BRANCH))
                   .stdout.split("\0")) - {""}
    entries = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout.split("\0")
    local, i = set(), 0
    while i < len(entries):
        entry = entries[i]
        if len(entry) > 3:
            local.add(entry[3:])
            if entry[0] in "RC":   # a rename's or copy's source path is the next entry
                i += 1
        i += 1
    return sorted(upstream & local)


def _count(root: Path, rng: str) -> int:
    out = _git(root, "rev-list", "--count", rng)
    try:
        return int(out.stdout.strip()) if out.returncode == 0 else 0
    except ValueError:
        return 0


def _short_head(root: Path) -> str:
    return _git(root, "rev-parse", "--short", "HEAD").stdout.strip()


# ---------------------------------------------------------------------------
# step 3: the bus
# ---------------------------------------------------------------------------


def _marker_residents(root: Path) -> Tuple[List[dict], str]:
    """(residents, why-none) from `.tropo/flags/resident.json`. Two shapes: the list `{"residents": [{"agent", "generation", "since"}]}`
    and the legacy single record `{"agent", "generation", "since"}`. The marker is information, never a gate (WAKE-DISCIPLINE): a shared
    tree can hold more than one live agent, which is why it became a list (f015a942a108)."""
    flag = root / ".tropo" / "flags" / "resident.json"
    if not flag.is_file():
        return [], "no resident marker at .tropo/flags/resident.json"
    try:
        data = json.loads(flag.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict) and isinstance(data.get("residents"), list):
        entries = [e for e in data["residents"] if isinstance(e, dict)]
    elif isinstance(data, dict) and data.get("agent"):
        entries = [data]
    else:
        entries = []
    # The agent must LOOK like a slug: this name is printed in a bus line and handed to check-events, so a hostile or torn marker must not
    # be able to forge a line (second review, finding 8).
    residents = [dict(e, agent=e["agent"].strip().lower()) for e in entries
                 if isinstance(e.get("agent"), str) and re.fullmatch(r"[a-z][a-z0-9_.-]*", e["agent"].strip().lower())]
    if not residents:
        return [], "resident marker names no agent"
    return residents, ""


def _is_live(root: Path, resident: dict) -> bool:
    """Is the generation the marker names live: born in the agent's lineage and not retired? A marker naming a retired generation reads
    as free (the 2026-09-20 case: it named A189, retired). Judged on the NAMED generation, never on the file's last line. What cannot be
    checked (no generation named, no lineage, an unreadable one) reads as live, because this answer tells you who else is here and never
    stops anyone."""
    generation = resident.get("generation")
    if not generation:
        return True
    try:
        text = (root / "agents" / str(resident["agent"]) / "lineage.jsonl").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return True
    # tropo-lineage.current()'s own definition: the live generation is the LAST one born, and it is retired only by a later `retired`
    # line for that same generation. So a generation born, retired and born again is live; one a later generation replaced is not
    # current whether or not it was retired; labels compare without case, as the slug does.
    live, parsed = None, False
    for line in text.split("\n"):
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict):
            continue
        parsed = True
        if entry.get("t") == "born":
            live = {"gen": str(entry.get("gen") or ""), "retired": False}
        elif entry.get("t") == "retired" and live and str(entry.get("gen") or "").casefold() == live["gen"].casefold():
            live["retired"] = True
    if not parsed:
        return True
    return bool(live) and not live["retired"] and live["gen"].casefold() == str(generation).casefold()


def _hook_payload() -> dict:
    """The SessionStart hook's own stdin JSON ({session_id, cwd, hook_event_name, source}), or {}. One bounded read: a caller that left
    stdin open, a terminal, an empty pipe or a payload that is not JSON all read as no payload, never as a wait or an error."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        import time
        deadline, raw = time.monotonic() + 0.6, b""
        while time.monotonic() < deadline and len(raw) < (1 << 20):
            ready, _, _ = select.select([sys.stdin], [], [], max(deadline - time.monotonic(), 0))
            if not ready:
                break
            chunk = os.read(sys.stdin.fileno(), 1 << 16)
            if not chunk:
                break                      # end of file
            raw += chunk
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue                   # a payload in pieces: keep reading until it parses or the budget ends
            return data if isinstance(data, dict) else {}
        return {}
    except Exception:  # noqa: BLE001 - the hook must never be the reason a session does not start
        return {}


def _bound_agent(root: Path, payload: dict) -> Tuple[Optional[str], str]:
    session, cwd = payload.get("session_id"), payload.get("cwd")
    if not isinstance(session, str) or not session:
        return None, "no session in the hook payload"
    sys.path.insert(0, str(TOOLS))
    try:
        from lib import boot_reads  # noqa: E402
        # Where the observer wrote this session's journal: the hook's OWN root first (the observer writes under its install tree, and
        # the hook is handed that root), then the observer's root from the environment, then the folder the session is in. Looking
        # only under `cwd` missed the binding whenever the session had changed folder, and printed the marker's agent (second review).
        homes = []
        for candidate in (root, os.environ.get("TROPO_BOOT_READ_ROOT"), cwd):
            if candidate and str(candidate) not in homes:
                homes.append(str(candidate))
        why = "no receipt journal"
        for home in homes:
            agent, why = boot_reads.bound_agent(Path(home), session)
            if agent:
                return agent, ""
        return None, why
    except Exception as exc:  # noqa: BLE001
        return None, "the session binding could not be read (%s)" % type(exc).__name__


def _name_the_line(line: str, who: str) -> str:
    """A bus line that names nobody ("bus: quiet") gets its agent, so one line per resident never reads as the same agent twice."""
    if not line.startswith("bus:") or re.search(r"(?<![\w.-])" + re.escape(who) + r"(?![\w.-])", line):
        return line
    return "bus: quiet for %s" % who if line.strip() == "bus: quiet" else "%s [%s]" % (line, who)


def _agents_for(root: Path, explicit: Optional[str], payload: Optional[dict]) -> Tuple[List[str], str, str]:
    """(agents, why-none, how): whose bus line this is. In order: `--as`; the agent this session is BOUND to; the live residents the
    marker names (one bus line each when nothing binds). The marker used to be the only source, so a session opened on the primary
    printed the number of whichever agent last wrote it, as if it were its own (talos T120 read "14 new for argus", 24 Oct 2026)."""
    if explicit:
        return [explicit], "", "named"
    if payload:
        agent, _why = _bound_agent(root, payload)
        if agent:
            return [agent], "", "session-binding"
    residents, why = _marker_residents(root)
    if not residents:
        return [], why, "resident-marker"
    live = []
    for resident in residents:
        if resident["agent"] not in live and _is_live(root, resident):
            live.append(resident["agent"])
    if not live:
        return [], "every resident the marker names is retired or was never born", "resident-marker"
    return live, "", "resident-marker"


def _load_check_events():
    """The production reader, imported so the stale-bus numbers come from its code."""
    path = TOOLS / "tropo-check-events.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("tropo_check_events_for_sync", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclass
class OriginView:
    new: List[dict]            # addressed to the agent, not yet receipted, per ORIGIN
    only_origin: List[dict]    # of those, the ones this checkout's streams do not hold
    unanswered: int            # reply_required with no terminal reply, per ORIGIN
    local_new: int             # what the local streams say, for the comparison
    local_unanswered: int


def origin_view(root: Path, slug: str) -> OriginView:
    """What the bus holds on origin/main for `slug`, computed by the production
    functions over origin's own event files, written nowhere in this tree."""
    ce = _load_check_events()
    if ce is None:
        raise RuntimeError("no vault/tools/tropo-check-events.py to reuse")
    sys.path.insert(0, str(TOOLS))
    from lib import event_identity  # noqa: E402  (the one union loader)

    try:
        party, agent_root = ce.resolve_identity(slug)
    except SystemExit:
        raise RuntimeError("agent %r does not resolve (see tropo-check-events.py --as %s)" % (slug, slug))
    tmp = Path(tempfile.mkdtemp(prefix="tropo-sync-origin-"))
    try:
        _export_origin_events(root, tmp)
        origin_union = event_identity.load_event_union(tmp)
        local_union = event_identity.load_event_union(root)
        receipts = ce.load_receipt_set(party)
        local_keys = {ce._event_key(e) for e in local_union}

        def _new(union):
            cand = ce._query_new_events(None, party, agent_root, False, event_union=union)
            return [e for e in cand if ce._event_key(e) not in receipts]

        new_origin = _new(origin_union)
        local_new = _new(local_union)
        # `vault_root=root`: terminal replies are judged against body files in THIS tree; a
        # reply whose body file exists only on origin counts as unanswered. That errs toward
        # SHOWING a thread, never hiding one.
        un_origin = ce.scan_unanswered_rr(party, agent_root, event_union=origin_union, vault_root=root)
        un_local = ce.scan_unanswered_rr(party, agent_root, event_union=local_union, vault_root=root)
        only = [e for e in new_origin if ce._event_key(e) not in local_keys]
        return OriginView(new_origin, only, len(un_origin), len(local_new), len(un_local))
    finally:
        shutil.rmtree(str(tmp), ignore_errors=True)


def _export_origin_events(root: Path, dest: Path) -> None:
    """`git archive` of just the event files from origin/main into `dest`."""
    ref = "%s/%s" % (REMOTE, BRANCH)
    present = [p for p in EVENT_SOURCES if _git(root, "cat-file", "-e", "%s:%s" % (ref, p)).returncode == 0]
    if not present:
        return
    archive = subprocess.run(
        ["git", "archive", "--format=tar", ref, "--", *present],
        cwd=str(root), env=_clean_env(), capture_output=True, timeout=300,
    )
    if archive.returncode != 0:
        raise RuntimeError("git archive failed: %s" % archive.stderr.decode("utf-8", "replace")[:200])
    untar = subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, capture_output=True, timeout=300)
    if untar.returncode != 0:
        raise RuntimeError("could not unpack origin's events: %s" % untar.stderr.decode("utf-8", "replace")[:200])


def _describe(event: dict) -> str:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    who = data.get("from") or event.get("source") or "?"
    text = (data.get("headline") or data.get("body") or "").replace("\n", " ")
    rr = " [reply_required]" if data.get("reply_required") else ""
    return "%s  %s  from=%s%s | %s" % (str(event.get("time", ""))[:16], event.get("id", "?"), who, rr, text[:140])


def local_new_count(root: Path, slug: str) -> int:
    """New for `slug` in THIS tree's streams, by the drain's own functions. Called on a
    current tree, where this tree's streams are origin's (st.behind == 0 after a fetch)."""
    ce = _load_check_events()
    if ce is None:
        raise RuntimeError("no vault/tools/tropo-check-events.py to reuse")
    sys.path.insert(0, str(TOOLS))
    from lib import event_identity  # noqa: E402
    try:
        party, agent_root = ce.resolve_identity(slug)
    except SystemExit:
        raise RuntimeError("agent %r does not resolve" % slug)
    receipts = ce.load_receipt_set(party)
    union = event_identity.load_event_union(root)
    cand = ce._query_new_events(None, party, agent_root, False, event_union=union)
    return len([e for e in cand if ce._event_key(e) not in receipts])


def step_bus(st: State, slug: Optional[str], why_no_slug: str, drain: bool, collect: bool = False) -> int:
    """Print the bus line. Returns 0 when it describes a CURRENT view, 1 otherwise.
    `collect` also records st.bus_for_agent, before any drain advances the receipts."""
    if not slug:
        st.bus_note = "no agent named (%s)" % why_no_slug
        print("bus: unknown (%s)" % why_no_slug)
        return 1
    checker = TOOLS / "tropo-check-events.py"
    if st.work_ready == WORK_BEHIND and st.fetched:
        try:
            view = origin_view(st.root, slug)
        except Exception as exc:  # noqa: BLE001  a bus that cannot be read must say so
            st.bus_note = "origin's events could not be read (%s)" % str(exc)[:120]
            print("bus: unknown (origin's events could not be read: %s)" % str(exc)[:160])
            return 1
        st.bus_for_agent = len(view.new)
        print(
            "bus: STALE LOCAL VIEW (%d commit(s) behind origin, not integrated): origin has %d new for %s, "
            "%d reply_required unanswered; your local streams show %d and %d. "
            "Read them without touching your tree: python3 vault/tools/tropo-sync.py --as %s --origin-bus"
            % (st.behind, len(view.new), slug, view.unanswered, view.local_new, view.local_unanswered, slug)
        )
        return 1
    if not checker.is_file():
        st.bus_note = "no check-events tool at vault/tools/"
        print("bus: unknown (no check-events tool at vault/tools/)")
        return 1
    if collect:
        if not st.fetched:
            st.bus_note = "the fetch failed, so origin was not read"
        else:
            try:
                st.bus_for_agent = local_new_count(st.root, slug)
            except Exception as exc:  # noqa: BLE001  an uncounted bus is said, never zero
                st.bus_note = "not counted (%s)" % str(exc)[:120]
    argv = [sys.executable, str(checker), "--as", slug] + ([] if drain else ["--count-only"])
    out = subprocess.run(argv, cwd=str(st.root), capture_output=True, text=True, timeout=300)
    if out.returncode != 0:
        print("bus: unknown (check-events failed for %s)" % slug)
        return 1
    text = out.stdout.rstrip("\n")
    if not drain and not text.startswith("bus:"):
        print("bus: unknown (unexpected check-events output)")
        return 1
    if drain:
        print(text)
    else:
        print(text if st.fetched else "%s (local view; fetch failed)" % text)
    return 0 if st.fetched else 1


def cmd_origin_bus(st: State, slug: Optional[str], why_no_slug: str) -> int:
    if not slug:
        print("origin-bus: unknown (%s)" % why_no_slug)
        return 1
    try:
        view = origin_view(st.root, slug)
    except Exception as exc:  # noqa: BLE001
        print("origin-bus: unknown (%s)" % str(exc)[:200])
        return 1
    print("origin/%s holds %d new message(s) for %s, %d of them not in your local streams "
          "(nothing was written to this tree but this call's own tool-log entry under .tropo-studio/tool-log/ and, "
          "when this checkout has none yet, its machine id file .tropo-studio/event-writer-instance.json):"
          % (BRANCH, len(view.new), slug, len(view.only_origin)))
    for event in sorted(view.only_origin, key=lambda e: str(e.get("time", ""))):
        print("  " + _describe(event))
    if not view.only_origin:
        print("  (none beyond what your local streams already show)")
    print("%d reply_required request(s) unanswered per origin." % view.unanswered)
    return 0


# ---------------------------------------------------------------------------
# step 4: the registered after-integrate refreshes. A refresh joins by one line here.
# ---------------------------------------------------------------------------


def _refresh_work_view(st: State) -> None:
    script = TOOLS / "tropo-render-roadmap.py"
    argv = [sys.executable, str(script), "--studio-root", str(st.root), "--refresh-work-view", "--fetch-succeeded"]
    if st.work_ready == WORK_BEHIND:
        argv.append("--not-integrated")
    argv.append("--detach-refresh")
    try:
        out = subprocess.run(argv, cwd=str(st.root), capture_output=True, text=True, timeout=300)
        ok = out.returncode == 0
        if out.stdout:
            sys.stdout.write(out.stdout)
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        print("work-view: refresh scheduling failed; session continues")


AFTER_INTEGRATE: Tuple[Tuple[str, Callable[[State], None]], ...] = (
    ("work-view", _refresh_work_view),
)


def step_refresh(st: State) -> None:
    if st.work_ready not in (WORK_READY, WORK_BEHIND):
        return  # fetch failed, or not on main: there is nothing fetched to refresh against
    for _name, run in AFTER_INTEGRATE:
        run(st)


# ---------------------------------------------------------------------------


def run_sync(root: Path, slug: Optional[str] = None, drain: bool = False, refresh: bool = True,
             collect: bool = False, payload: Optional[dict] = None) -> Tuple[int, dict]:
    """The sequence, as a function: (exit code, result dict). The printed lines are the
    tool's usual ones. `tropo-boot-run.py sync` calls this and journals the dict
    (f01592f200c8 step 4); it never reads the printed lines back."""
    st = State(root=root)
    try:
        st = step_integrate(root)
        agents, why, _how = _agents_for(root, slug, payload)
        if len(agents) > 1:
            # Nothing binds and the marker holds several live residents: one bus line each, each naming its agent (a quiet bus prints
            # "bus: quiet", which names nobody). Never a drain: a marker names who is here, it does not say who is asking.
            import contextlib
            import io
            for who in agents:
                buffer = io.StringIO()
                with contextlib.redirect_stdout(buffer):
                    step_bus(st, who, why, False, collect=False)
                for line in buffer.getvalue().splitlines():
                    print(_name_the_line(line, who))
            if drain:
                print("bus: drain skipped: the resident marker names several agents (%s); name yours with --as to drain" % ", ".join(agents))
            # step_bus records a count per call; with several agents none of them is THE count, so none is kept
            st.bus_for_agent = None
            st.bus_note = "several residents (%s); no single count" % ", ".join(agents)
        else:
            step_bus(st, agents[0] if agents else None, why, drain, collect=collect)
        if refresh:
            step_refresh(st)
        code = 0 if (st.work_ready == WORK_READY and st.fetched) else 1
    except Exception as exc:  # noqa: BLE001  warn-safe: say why, never raise past the CLI
        line = "sync: stopped (%s: %s); tree left as is" % (type(exc).__name__, str(exc)[:160])
        print(line)
        st.bus_note = st.bus_note or line
        code = 1
    return code, st.result(code)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="tropo-sync: fetch, integrate by fast-forward only, read the bus, "
                                             "run the refreshes.")
    ap.add_argument("--as", dest="slug",
                    help="agent slug (else the agent this session is bound to, else the live residents the marker names)")
    ap.add_argument("--root", help="studio root (default: the tree this tool sits in)")
    ap.add_argument("--drain", action="store_true", help="a real drain (advances receipts), not the one-line count")
    ap.add_argument("--no-refresh", action="store_true", help="skip the after-integrate refreshes")
    ap.add_argument("--origin-bus", action="store_true", help="list what origin holds for the agent, then stop")
    ap.add_argument("--json", action="store_true",
                    help="the result as one JSON object on stdout; the usual lines go to stderr")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else TOOLS.parents[1]
    payload = {} if args.slug else _hook_payload()
    if args.origin_bus:
        try:
            st = _fetch_only(root)
            agents, why, _how = _agents_for(root, args.slug, payload)
            if len(agents) > 1:
                return max(cmd_origin_bus(st, who, "") for who in agents)
            return cmd_origin_bus(st, agents[0] if agents else None, why)
        except Exception as exc:  # noqa: BLE001
            print("sync: stopped (%s: %s); tree left as is" % (type(exc).__name__, str(exc)[:160]))
            return 1
    if not args.json:
        return run_sync(root, args.slug, args.drain, not args.no_refresh, payload=payload)[0]
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):
        code, result = run_sync(root, args.slug, args.drain, not args.no_refresh, collect=True, payload=payload)
    print(json.dumps(result, sort_keys=True))
    return code


def _fetch_only(root: Path) -> State:
    """--origin-bus: fetch so origin/main is current, change nothing else."""
    st = State(root=root)
    try:
        fetch = _git(root, "fetch", "-q", REMOTE, BRANCH)
    except (OSError, subprocess.SubprocessError):
        fetch = None
    if fetch is None or fetch.returncode != 0:
        st.fetched = False
        print("ff-pull: fetch failed (offline?); showing origin as of the last fetch")
    return st


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
