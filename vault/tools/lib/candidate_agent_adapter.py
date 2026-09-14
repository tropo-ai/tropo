#!/usr/bin/env python3
"""F1 §5 — the bounded agent-execution adapter for the candidate rehearsal.

The contract sentence this file answers is short: "`candidate_agent_adapter.py`
exposes `start(request) -> handle`, `wait(handle, deadline) -> result`, and
`cancel(handle) -> result`." Everything else here exists because the same
paragraph puts hard limits on what those three calls may do.

WHAT THIS MODULE IS NOT ALLOWED TO DO
-------------------------------------
The A176 arrival script is the disqualified precedent, and it is disqualified
for four separate reasons, each of which is closed here by construction rather
than by care:

  a baked-in host path     It named one machine's install location. Here the
                           executable comes from the request's explicit
                           configuration or from PATH, and when neither
                           resolves the adapter REFUSES with a named status
                           instead of guessing. There is no fallback path
                           literal in this file, so there is nothing to guess
                           with.

  approval bypass          It passed the auto-approve and ignore-user-config
                           flags. §5 requires "explicitly configured
                           workspace-write/approval policy and never bypasses
                           approvals". The argv builders take no free-form
                           arguments from the caller, every flag they emit is
                           a literal in this file, and `_guard_argv` refuses
                           any option token that is not in ALLOWED_FLAGS. The
                           bypass options are not in the allowlist and are not
                           spelled anywhere in this module; a source-level test
                           greps for them.

  a default provider       It hardcoded a model name. Here `model` is a
                           required request field with no default, and there is
                           no provider or model string in this file at all.

  session identity by luck It took the session on faith. Here the session id is
                           read out of the JSONL event stream the process
                           actually produced, and the result records WHICH
                           event and key it came from, so the first real host
                           run documents the true event name instead of this
                           module asserting one it cannot verify.

THE TWO ARGV SHAPES
-------------------
Taken from Argus's read-only preflight receipts (A178,
`agents/argus/.tropo-capsule/workspace/a178/f1/mac-adapter-preflight/`), not
from memory of the tool. The important asymmetry, which the receipts make
explicit and which a careless implementation would get wrong: the resume
subcommand's option list is NOT the start option list. `--cd` and `--sandbox`
are not among resume's options, so on a resume the working directory is set on
the subprocess itself and the sandbox policy is whatever the resumed session
already carries. Copying start's flags after `resume` would fail on the host,
and the only way to find that out is to read resume's own help, which is what
the receipts are.

EPHEMERAL IS A ONE-WAY DOOR
---------------------------
An ephemeral run does not persist a session, so no later stage can resume it.
This module therefore never *offers* a resumable reference for one:
`AgentResult.session_reference()` refuses on an ephemeral result. That is the
difference between "we did not resume it" and "we could not have", and only the
second is honest evidence.

A reference also has to survive a file, because `--retry` replays a resume-stage
request. It is RE-DERIVED from the origin run's recorded `agent-result.json`,
never re-asserted out of the request dict: the id, role, stage, status,
ephemerality and adapter kind all come from the evidence the observing run left
behind, and the request file's only useful contribution is the path to it. A
request file that re-stated those fields was a way to declare an ephemeral
session resumable, or to spend another role's session with a falsified origin.

THE BOUND IS JUDGED AGAINST THE EXIT, AND THE REQUEST'S TIMEOUT IS THE CEILING
------------------------------------------------------------------------------
`wait()` compares the child's own exit instant with the bound. A run is late
because IT ran past its bound, not because the orchestrator was slow to ask, and
not because a poll happened to be early: a stage that exited in 30ms passes
however late the first look is, and a stage that exited past its bound is a
timeout however promptly it was read. The lateness of the LOOK is still recorded
(`exit_observed_after_bound`) because it is a fact about the evidence, and it
decides nothing. In the other direction the `deadline` argument can only SHORTEN
the bound the request declared: a caller passing a later epoch gets the
request's own timeout, or `timeout_seconds` would be a suggestion and §6's
"timeout ignored" counterexample would be reachable by passing a bigger number.
A non-finite deadline or cancellation grace is not a bound at all; the first
falls back to the request's, the second is refused.

FAKE ADAPTERS CANNOT LAUNDER INTO AGENT-MODE EVIDENCE
-----------------------------------------------------
§5: "Fake adapters exercise orchestration tests but can never emit qualifying
agent-mode evidence." So `adapter_kind` is a field on the result type, a real
adapter is sealed to this module, and an `AgentResult` claiming the real kind
can only be constructed from inside a sealed real adapter's own result gate.

ADMISSION TO THE SEAL IS BY OBJECT, NEVER BY ANY STRING. A name is caller-chosen
data and so is `__module__`: a class defined anywhere and spelled
`CodexAgentAdapter` satisfied a by-name seal, and then a class carrying
`__module__ = "lib.candidate_agent_adapter"` satisfied a by-module one, each in
one added line. A real adapter is therefore admitted only by presenting
`_ADAPTER_SEAL_TOKEN` -- a module-private object, passed as a class keyword,
that no caller outside this file holds. `_SEALED_REAL_ADAPTERS` holds CLASSES
and is compared by identity; the result gate compares the constructing class by
identity and consults no recorded name at all; and a class that acquires
`is_real = True` after its definition body ran -- the one moment
`__init_subclass__` cannot see -- is refused when it tries to build a result
rather than quietly producing one. Handles carry the adapter OBJECT for the same
reason: `adapter_class`/`adapter_module` are strings on a mutable dataclass.

Continuity is sealed the same way. A fake's result mints a session reference
like any other, so the reference carries the kind of adapter that observed the
session and the real adapter refuses to resume one a fake produced. Otherwise a
fake boot followed by a real bus stage recorded `minted-from-result` continuity
-- this module's label for "witnessed by this process" -- for a session no agent
ever created.

`evidence_is_qualifying` is the single predicate a downstream evidence writer
consults at this layer, and `qualification_gaps` names why it said no. It is a
FLOOR, not the whole gate: it asks whether this one run really executed and
really succeeded, while §5's per-stage validation ("the checker validates every
required stage") belongs to the step-12 checker, which has the stage contract
this module does not.

CANCELLING A FINISHED RUN: STATUS PRESERVED, QUALIFICATION LOST
---------------------------------------------------------------
§5's sentence is unconditional: cancellation "never returns PASS". Two defects
sit on either side of it. Overwriting a terminal result destroys real evidence
by hygiene -- the `finally: cancel(handle)` an orchestrator will write turned a
finished qualifying run into a non-pass and an ACTION REQUIRED into a generic
cancellation with no named next action. Letting a cancelled run keep qualifying
lets an orchestrator bug become a release claim.

The settled reading (Talos T69) takes both: the recorded STATUS is preserved,
because the run really did reach it and the cancel did not produce it, and the
result says so with `cancel_applied: False` beside `cancel_requested_at`. The
EVIDENCE is not preserved as qualifying: any `cancel_requested_at` raises the
`cancel-requested-on-this-run` gap, so the preserved pass stops being usable as
agent-mode evidence. Fail-closed on purpose -- a false negative costs a rerun, a
false positive is unrecoverable -- and an orchestrator that cancels what it
already waited to completion is told, rather than charged nothing.

THE EXIT TIME IS OBSERVED, NEVER INFERRED
-----------------------------------------
`start()` arms a daemon thread that does nothing but block in `process.wait()`
and stamp the epoch the child actually exited at. Every bound judgement is made
against that instant. Inference from a poll answers a different question -- when
the orchestrator next looked -- and §5 drains three identities serially, so
looking late is the normal case: a run that exited at 2.0s against a 0.5s bound
and one that exited at 0.03s both get their first look seconds later, and a poll
cannot tell them apart. It reported the first as a clean pass.

WHAT REACHES DISK
-----------------
An in-memory field cannot be read by a checker that arrives later, so every
terminal transition also writes `agent-result.json` into the orchestrator-owned
output directory, carrying the adapter kind, class, module and the rest of the
result. A `FakeAdapter` additionally stamps its own marker file and a stderr
notice into the artifacts it authors, so an evidence directory produced by a
fake is distinguishable from a real one by reading the bytes alone -- which is
what a checker actually does.

WHAT THIS MODULE CANNOT OBSERVE, AND THEREFORE DOES NOT CLAIM
-------------------------------------------------------------
The sandbox policy is emitted as a flag on a start, so the result records it as
observed-in-argv. The approval policy is NOT an option on the host's exec
interface at all; what this adapter can guarantee is that it emits no option
that bypasses approvals, which is a statement about this module and not about
the host's effective configuration. The result therefore carries an explicit
enforcement annotation per policy instead of presenting both as observed fact,
and a resumed invocation restates neither policy (resume has no such options),
which the annotation also says. The first authorized host run must record the
host's EFFECTIVE approval and sandbox settings -- including on a resumed
session, where neither is restated on the command line -- as evidence beside
these results.

This module runs no test clock, backdates nothing, and holds no knowledge of
receipts, runs or the vault. It starts a process, watches it against a real
deadline, kills its process group when told to, and reports what it observed.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# Versions. Every artifact this module writes names the schema it was written
# against, because §6's trigger keys reuse on "candidate digest, scenario
# version and effective required return coverage" -- a result whose shape
# cannot be identified cannot be re-checked by a later checker.
# --------------------------------------------------------------------------

REQUEST_SCHEMA_VERSION = "candidate-agent-request/1"
RESULT_SCHEMA_VERSION = "candidate-agent-result/1"
ACTION_REQUIRED_SCHEMA_VERSION = "candidate-agent-action-required/1"

#: The executable is looked up by NAME on PATH when the request does not
#: configure one explicitly. A name is portable; a path is one host's opinion.
EXECUTABLE_NAME = "codex"

#: Explicit configuration for the binary, for hosts where the CLI is installed
#: but not on PATH — the normal case on a Mac running Codex desktop, which
#: keeps its CLI inside its own plugin directory. Named per adapter rather than
#: generically: this studio drives Claude and Codex primarily and Cursor and
#: zcode besides, so a second adapter gets `TROPO_<NAME>_EXECUTABLE` of its own
#: instead of fighting this one over a shared variable.
ENV_EXECUTABLE = "TROPO_CODEX_EXECUTABLE"

#: THE ONLY VARIABLES AN AGENT PROCESS INHERITS (talos-t77, 2026-09-13;
#: f015c4d91b04, the first real run's second finding). The operator's shell is
#: not the candidate's world. Launched from a Claude Code session, every agent
#: inherited that session's TROPO_BOOT_READ_* (naming the operator's own Studio
#: as the observed root) and a dozen CLAUDE* variables, one of them a messaging
#: token, and the box's own lifecycle tools refused "unsupported or mismatched
#: observed session/root" for a reason no customer's agents have. An allowlist,
#: not a denylist: the next harness brings variables nobody has named yet. What
#: stays is what the agent host itself needs to run: identity and home, PATH,
#: locale, temp, proxies and certificates. Host CODEX_* session and
#: configuration variables are excluded; the adapter prepares its own home.
#: No provider's variable is named here, because §5 forbids this
#: module naming a provider: a host that authenticates by a key in the
#: environment (rather than its own login, as on Mike's Mac) does not get it
#: through, and that gap is disclosed on f015c4d91b04 rather than closed by a
#: default. The verifier's box-rooted interpreter
#: (`candidate_scenario.candidate_bus_view`) starts from the same function, so the
#: two launches cannot drift apart.
AGENT_ENV_ALLOWLIST = (
    "HOME", "USER", "LOGNAME", "SHELL", "PATH", "TMPDIR", "TERM", "TZ",
    "LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES",
    "SSL_CERT_FILE", "SSL_CERT_DIR",
    "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "ALL_PROXY",
    "https_proxy", "http_proxy", "no_proxy", "all_proxy",
)
AGENT_ENV_PREFIXES = ()


def agent_environment(source=None):
    """The environment an agent process, or the box-rooted verifier, starts with:
    `source` (default `os.environ`) reduced to AGENT_ENV_ALLOWLIST and AGENT_ENV_PREFIXES."""
    source = os.environ if source is None else source
    return {name: value for name, value in source.items()
            if name in AGENT_ENV_ALLOWLIST or name.startswith(AGENT_ENV_PREFIXES)}


def codex_run_home(request):
    """Stable across this fixture's serialized turns and next-day resumes.

    Never inside the Studio or evidence. The fixture inode prevents a new box
    at a reused pathname from spending an older run's sessions. This private
    runtime directory persists for resume; it is not a publishable artifact.
    """
    fixture = Path(request.fixture_root).resolve()
    stamp = fixture.stat()
    key = hashlib.sha256(
        f"{fixture}:{stamp.st_dev}:{stamp.st_ino}".encode()
    ).hexdigest()
    directory = Path(tempfile.gettempdir()).resolve() / f"tropo-f1-codex-{os.getuid()}-{key}"
    protected = [fixture, Path(request.output_dir).resolve(),
                 Path(request.prompt_path).resolve().parent]
    for path in (fixture, *fixture.parents, directory, *directory.parents):
        if (path / "STUDIO.md").is_file():
            protected.append(path)
    if any(directory == root or root in directory.parents for root in protected):
        raise AdapterRefusal(REASON_EXECUTION_REFUSED,
                             "the private agent home must be outside every Studio and evidence tree; "
                             "select an external temporary directory before retrying")
    return directory


def prepare_codex_environment(request):
    """Prepare only explicit settings and an existing-login file reference.

    CODEX_HOME and cli_auth_credentials_store=file are supported by the host
    CLI. A symlink shares its existing auth location without reading, copying,
    printing or publishing credentials. Normal CLI token refresh may update
    that login. Keyring-only hosts must first prepare a file-based CLI login;
    no credential variables or user config are copied as a fallback.
    """
    directory = codex_run_home(request)
    directory.mkdir(mode=0o700, parents=False, exist_ok=True)
    metadata = directory.lstat()
    if directory.is_symlink() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise AdapterRefusal(REASON_EXECUTION_REFUSED, "private agent home must be owned by this user with mode 0700")
    source = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser().resolve() / "auth.json"
    target = directory / "auth.json"
    if target.is_symlink():
        if target.resolve() != source.resolve():
            raise AdapterRefusal(REASON_EXECUTION_REFUSED, "private agent home refers to a different login; restore the original login location before retrying")
    elif target.exists():
        # The CLI may atomically replace the link during token refresh. Keep
        # that private login usable on subsequent turns without reading it.
        auth_metadata = target.lstat()
        if not target.is_file() or auth_metadata.st_uid != os.getuid() or auth_metadata.st_mode & 0o077:
            raise AdapterRefusal(REASON_EXECUTION_REFUSED, "private agent login must be a user-owned private file")
    elif source.is_file():
        target.symlink_to(source)
    settings = {
        "model": request.model,
        "model_reasoning_effort": "medium",
        "sandbox_mode": request.sandbox_policy,
        "approval_policy": "on-request",
        "cli_auth_credentials_store": "file",
    }
    # Replace, never follow an existing config symlink into the operator home.
    fd, temporary = tempfile.mkstemp(prefix=".config-", dir=directory)
    with os.fdopen(fd, "w") as stream:
        stream.write("".join(f"{key} = {json.dumps(value)}\n" for key, value in settings.items()))
        stream.write("[features]\napps = false\nplugins = false\nhooks = false\n"
                     "remote_plugin = false\nskill_mcp_dependency_install = false\n")
    os.replace(temporary, directory / "config.toml")
    environment = agent_environment()
    environment["CODEX_HOME"] = str(directory)
    return environment


# --------------------------------------------------------------------------
# Vocabularies. Each is closed, and closed is the point: a caller that can
# extend a vocabulary can defeat every check written against it.
# --------------------------------------------------------------------------

#: §5's five lifecycle stages plus the successor boot that follows retirement.
#: The rehearsal orchestrator (step 11) stages its work in these words.
STAGES = (
    "boot",
    "bus",
    "late-reply",
    "fresh-context-return",
    "retirement",
    "successor",
)

#: §5: "fresh-return and successor requests MUST omit the session reference and
#: invoke a fresh process/context." These two stages exist precisely to prove
#: that state was RECOVERED rather than retained, so a resumed process would
#: not fail the test -- it would silently answer a different question.
FRESH_PROCESS_STAGES = ("fresh-context-return", "successor")

#: The only sandbox policies this adapter will name on a command line. The
#: host's third option grants full access; it is not in this tuple and so
#: cannot be requested, which is what "never bypasses approvals" means when
#: written as code rather than as a promise.
SANDBOX_POLICIES = ("workspace-write", "read-only")

#: Approval policy is a single explicit value rather than a default, so that
#: every request states it and every result records it. Adding a second member
#: would require emitting an option the allowlist below refuses.
#:
#: READ THIS VALUE AS A STANCE, NOT AS AN OBSERVATION. "never-bypass" states
#: what this adapter does: it emits no option that bypasses approvals, and the
#: options that would are absent from ALLOWED_FLAGS and from this file. The
#: host's exec interface has no approval-setting option for this adapter to
#: pass, and the private run configuration explicitly requests normal approval
#: handling; the host's EFFECTIVE approval behaviour is not something
#: this module observes. Every result says which of the two it is recording via
#: the enforcement annotations below.
APPROVAL_POLICIES = ("never-bypass",)

#: How a recorded policy was actually applied, so a reader can tell a flag on a
#: real command line from a declared stance from an inherited session setting.
ENFORCEMENT_ARGV = "observed-in-argv"
ENFORCEMENT_DECLARED = "declared-not-emitted"
ENFORCEMENT_INHERITED = "inherited-from-resumed-session"
ENFORCEMENT_NONE = "no-process-launched"
ENFORCEMENTS = (
    ENFORCEMENT_ARGV,
    ENFORCEMENT_DECLARED,
    ENFORCEMENT_INHERITED,
    ENFORCEMENT_NONE,
)

#: Terminal and non-terminal statuses. `completed` is the ONLY status that can
#: read as a pass, and `cancel()` cannot construct it.
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_TIMEOUT = "timeout"
STATUS_CANCELLED = "cancelled"
STATUS_ACTION_REQUIRED = "action-required"
STATUSES = (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_TIMEOUT,
    STATUS_CANCELLED,
    STATUS_ACTION_REQUIRED,
)

#: The named, actionable states §5 requires instead of a guess. Each one tells a
#: human exactly what to fix, and each is written to disk with the request that
#: hit it and the command that resumes it.
REASON_ADAPTER_MISSING = "adapter-missing"
REASON_ADAPTER_NOT_EXECUTABLE = "adapter-not-executable"
#: The file is there and the executable bit is set, and the kernel still refuses
#: to run it: a wrapper with a bad interpreter line, a text file someone chmod
#: +x'd, a binary for the wrong architecture. `os.access(X_OK)` cannot tell any
#: of those apart from a working CLI -- only `execve` can -- so the discovery
#: arrives as an OSError out of `Popen`, which is a stack trace rather than the
#: named actionable state §5 requires. Same human, same fix, so it is the same
#: kind of answer.
REASON_ADAPTER_NOT_RUNNABLE = "adapter-not-runnable"
REASON_EXECUTION_REFUSED = "agent-execution-refused"
ACTION_REQUIRED_REASONS = (
    REASON_ADAPTER_MISSING,
    REASON_ADAPTER_NOT_EXECUTABLE,
    REASON_ADAPTER_NOT_RUNNABLE,
    REASON_EXECUTION_REFUSED,
)

ADAPTER_KIND_REAL = "real"
ADAPTER_KIND_FAKE = "fake"
ADAPTER_KINDS = (ADAPTER_KIND_REAL, ADAPTER_KIND_FAKE)

#: Where a session reference came from. In-process hand-off from the result that
#: observed the session is the strong form; a reference rebuilt out of a request
#: file the adapter wrote is only as good as that file, and says so.
SESSION_PROVENANCE_MINTED = "minted-from-result"
SESSION_PROVENANCE_REBUILT = "rebuilt-from-request-file"
SESSION_PROVENANCES = (SESSION_PROVENANCE_MINTED, SESSION_PROVENANCE_REBUILT)

#: Every option token either argv builder may emit. The builders take no
#: caller-supplied argument list, so this set is exhaustive by construction;
#: `_guard_argv` then re-checks it at emit time, which turns "we were careful"
#: into "it cannot happen". A bare "-" is the host's stdin-prompt marker, not
#: an option, and is allowed through as itself.
ALLOWED_FLAGS = frozenset({
    "--json",
    "--model",
    "--cd",
    "--sandbox",
    "--skip-git-repo-check",
    "--ephemeral",
    "-o",
})

STDIN_PROMPT_MARKER = "-"

#: The filename the agent's final message is written to inside the
#: orchestrator-owned output directory.
FINAL_OUTPUT_NAME = "last-message.txt"
JSONL_NAME = "events.jsonl"
STDERR_NAME = "stderr.log"
REQUEST_FILE_NAME = "agent-request.json"
ACTION_REQUIRED_FILE_NAME = "action-required.json"

#: The result, on disk, beside the raw output it describes. Without it the only
#: record of WHICH adapter produced an evidence directory lives in the memory of
#: the process that produced it, and a checker reading the directory afterwards
#: has nothing to tell a fake's artifacts from a real run's.
RESULT_FILE_NAME = "agent-result.json"

#: A fake adapter's self-declaration, written where a reader looks first.
FAKE_MARKER_FILE_NAME = "fake-adapter.json"

#: ...and again in the stream a reader tails when something looks wrong.
FAKE_STDERR_NOTICE = (
    "fake-adapter: no process was started and no provider was contacted; the "
    "files in this directory are scripted orchestration fixtures, never "
    "qualifying agent-mode evidence\n"
)

#: Named reasons `evidence_is_qualifying` says no, so a refusal can be explained
#: rather than merely suffered.
QUALIFICATION_GAP_NOT_REAL = "adapter-kind-not-real"
QUALIFICATION_GAP_NOT_PASS = "run-did-not-pass"
QUALIFICATION_GAP_NO_EVENTS = "no-events-published"
QUALIFICATION_GAP_NO_SESSION_ID = "no-session-id-published"
QUALIFICATION_GAP_NO_FINAL_OUTPUT = "final-output-missing"
#: A stage is not over while something it started is still writing. A pass whose
#: process group still holds a live member means the next stage -- and the
#: independent verifier's hash of the extraction -- races a worker that is still
#: mutating the candidate bytes.
QUALIFICATION_GAP_SURVIVORS = "process-survived-the-stage"
#: A cancel was requested on this run, whatever the recorded status says.
#: `cancel()` preserves a terminal result rather than overwriting it -- an
#: orchestrator's `finally: cancel(handle)` must not destroy a completed run's
#: evidence or an ACTION REQUIRED's named next action -- but preserving the
#: STATUS is not the same as letting the run keep QUALIFYING. An orchestrator
#: that cancels something it has already waited to completion has a bug, and the
#: fail-closed direction is the cheap one: a false negative here costs a rerun,
#: a false positive is a release claim nobody can take back.
QUALIFICATION_GAP_CANCEL_REQUESTED = "cancel-requested-on-this-run"
#: THE ADAPTER NEVER LOOKED. A liveness answer is only as good as the instants it
#: was sampled at, and a run whose child was never observed alive by any census
#: AND whose inherited-descriptor sentinel could not answer has no observation
#: behind "nothing survived" at all. Saying nothing survived there is a claim
#: about a window nobody watched, so the result says so instead and the floor
#: refuses it.
QUALIFICATION_GAP_LIVENESS_UNOBSERVED = "liveness-window-unobserved"
#: THE READER'S OWN GAPS. These three are raised by `load_result` from the
#: EVIDENCE DIRECTORY rather than from the result record, so they exist only for
#: a reader that has the directory in front of it. A result file alone, with no
#: stream and no final message beside it, is an assertion about a run nothing
#: else in the directory corroborates.
QUALIFICATION_GAP_EVENTS_UNCORROBORATED = "events-stream-uncorroborated"
QUALIFICATION_GAP_SESSION_UNCORROBORATED = "session-id-uncorroborated"
QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED = "final-output-uncorroborated"
QUALIFICATION_GAPS = (
    QUALIFICATION_GAP_NOT_REAL,
    QUALIFICATION_GAP_NOT_PASS,
    QUALIFICATION_GAP_NO_EVENTS,
    QUALIFICATION_GAP_NO_SESSION_ID,
    QUALIFICATION_GAP_NO_FINAL_OUTPUT,
    QUALIFICATION_GAP_SURVIVORS,
    QUALIFICATION_GAP_CANCEL_REQUESTED,
    QUALIFICATION_GAP_LIVENESS_UNOBSERVED,
    QUALIFICATION_GAP_EVENTS_UNCORROBORATED,
    QUALIFICATION_GAP_SESSION_UNCORROBORATED,
    QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED,
)

#: WHAT THE LIVENESS ANSWER ON A RESULT COVERS. "Nothing is still running" is
#: only as true as the set of processes that was looked at, and a result that
#: does not say which set it looked at cannot be argued with. Two scopes: the
#: child's process GROUP plus every live DESCENDANT of the child pid (a worker
#: that called `setsid()` leaves the group and stays a descendant, so neither
#: reader alone is enough), or nothing at all, for a result whose adapter
#: launched no process.
#:
#: THE PPID WALK CANNOT SURVIVE THE CHILD. When a process exits, the kernel
#: reparents its children to init AT EXIT, not at reap -- verified on this
#: builder: a grandchild is already `ppid 1` while its parent is still an
#: unreaped zombie. So a worker the run detached in the moments before the
#: child's exit is unattributable to that run forever afterwards, however
#: promptly or often the census runs. That is why there is a third reader here
#: that does not depend on attribution at all: `start()` hands the child one
#: extra inherited file descriptor and keeps the other end, and every process
#: that inherited the run's descriptors holds it open until it exits. A write
#: into it after the child is gone either raises EPIPE -- nothing this run
#: started is alive -- or succeeds, which PROVES a survivor exists even when no
#: pid can be named for it.
LIVENESS_SCOPE_GROUP_AND_DESCENDANTS = "process-group+descendants"
LIVENESS_SCOPE_NONE = "no-process-launched"
#: Neither reader could answer: no census ever saw the child alive and the
#: inherited-descriptor sentinel was unavailable. The result names the window
#: rather than asserting that nothing survived it.
LIVENESS_SCOPE_UNOBSERVED = "process-group+descendants-unobserved"
LIVENESS_SCOPES = (
    LIVENESS_SCOPE_GROUP_AND_DESCENDANTS,
    LIVENESS_SCOPE_NONE,
    LIVENESS_SCOPE_UNOBSERVED,
)

#: Keys a session identifier has plausibly been published under in the JSONL
#: stream. This is a PROBE, not a claim: the adapter records which key and
#: which event it actually matched (`session_id_source`) so the first authorized
#: host run produces the true event name as evidence instead of this module
#: asserting one it has never seen. §5 requires the id come from the stream --
#: never from the host's "most recent session" shortcut, which this module does
#: not know how to spell.
SESSION_ID_KEYS = (
    "session_id",
    "sessionId",
    "thread_id",
    "threadId",
    "conversation_id",
    "conversationId",
    "rollout_id",
)

#: The bare `id` spelling, accepted ONLY on an event whose own type names a
#: session/thread/conversation. `{"type": "session.created", "id": "..."}` is a
#: plausible host spelling and the probe used to miss it, which cost a genuinely
#: successful run its qualification for a reason that was this module's guess
#: rather than the host's behaviour. Accepting `id` on any event at all would
#: match message ids, call ids and item ids, so the event type carries the
#: restriction.
BARE_ID_KEYS = ("id",)
BARE_ID_EVENT_MARKERS = ("session", "thread", "conversation", "rollout")

#: How many events the key census describes when the probe finds no id. Enough
#: to name the stream's real shape for the first authorized host run; bounded so
#: a long transcript cannot turn a result file into a copy of itself.
SESSION_CENSUS_EVENT_LIMIT = 5
SESSION_CENSUS_KEY_LIMIT = 60

#: One level of nesting is scanned under these wrappers. Deeper scanning would
#: start matching ids that belong to something other than the session.
SESSION_ID_CONTAINERS = (
    "msg",
    "event",
    "session",
    "thread",
    "conversation",
    "payload",
    "data",
    "item",
)

#: An upper sanity bound on a declared stage timeout. §6 forbids "unbounded
#: polling"; `float("inf")` and `float("nan")` are both numbers, both pass a
#: `> 0` check, and both make `time.time() >= deadline` false forever, so the
#: request layer refuses anything that is not a finite number inside this bound.
MAX_TIMEOUT_SECONDS = 86_400.0

#: How long a terminated process group is given to exit on its own before the
#: adapter escalates. §5: "escalates to kill after a short grace".
DEFAULT_CANCEL_GRACE_SECONDS = 5.0

#: The ceiling on that grace. §5 says "a short grace" and §6 forbids "unbounded
#: polling", and `cancel(handle, grace_seconds=float("inf"))` is exactly the
#: unbounded poll both sentences rule out: `time.time() < inf` is never false,
#: so a child that ignores SIGTERM is never escalated to and the call never
#: returns. `nan` is the same hole spelled differently -- every comparison with
#: it is False -- and a negative grace is not a grace at all. A non-finite or
#: negative value is REFUSED (it is a caller's bug and silently rewriting it
#: hides that); a finite but absurd one is clamped to this.
MAX_CANCEL_GRACE_SECONDS = 60.0

#: Bounded wait after the escalation. Nothing here polls without a bound; §6
#: forbids "unbounded polling and no silent judgment-step stall".
KILL_REAP_SECONDS = 5.0

_POLL_INTERVAL_SECONDS = 0.02

#: ONE `ps` PER POLL TICK. This used to run on a 250ms cadence of its own,
#: twelve times slower than the poll, on the reasoning that a process-table read
#: is not free. What that bought was a 250ms window per tick in which a run
#: could fork a worker, detach it and exit with no census in between -- and the
#: census is the ONLY instrument that can attribute a descendant to this run,
#: because the kernel reparents it the moment the child exits. `wait()` already
#: sleeps for the poll, so the read costs latency the loop was spending anyway.
_DESCENDANT_CENSUS_INTERVAL_SECONDS = 0.0

#: One byte into the liveness sentinel. The value is irrelevant -- the question
#: is whether the write raises EPIPE (every holder has exited) or succeeds (a
#: process this run started still holds the descriptor).
_SENTINEL_PROBE_BYTE = b"\0"

#: How long `wait()` gives the exit watcher to stamp an exit that may have
#: landed just before a bound fell. Short, and only ever paid once, on the path
#: that is about to declare a timeout.
_EXIT_STAMP_GRACE_SECONDS = 0.05

#: Where a previous attempt's artifacts are moved when a rerun lands on an
#: output directory that is already occupied. §6 requires a stronger attempt be
#: "retained alongside the earlier attempt, never suppressed as a duplicate",
#: and `--retry` replays into exactly the directory the first attempt used: the
#: adapter used to UNLINK the previous result, blocker and final message, so the
#: failed attempt whose rerun is the reason a human is reading the directory was
#: the one thing the directory no longer held.
ATTEMPT_DIR_PREFIX = "attempt-"
ATTEMPT_MANIFEST_NAME = "attempt.json"
ATTEMPT_SCHEMA_VERSION = "candidate-agent-attempt/1"


class AdapterRefusal(Exception):
    """A request, a session reference, or an argv this adapter will not build.

    Every refusal carries a `reason` code from a closed vocabulary so the
    orchestrator can branch on the cause rather than on message text.
    """

    def __init__(self, reason: str, message: str):
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def _iso(epoch: float) -> str:
    """Real UTC wall clock, milliseconds, Z-suffixed. There is no test clock."""
    return (
        datetime.fromtimestamp(epoch, timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _resolved(path: Path) -> Path:
    """The real path, symlinks followed, `..` collapsed, existence not required.

    Every boundary check below compares RESOLVED paths, because the kernel
    resolves and a lexical comparison does not: `<artifacts>/../box/candidate`
    and a symlink pointing into the box both pass `relative_to` while landing
    adapter bytes inside the fixture the run is hashing.
    """
    return Path(os.path.realpath(str(path)))


def _is_within(child: Path, parent: Path) -> bool:
    try:
        _resolved(child).relative_to(_resolved(parent))
        return True
    except ValueError:
        return False


def _require_absolute(value: str, label: str, reason: str) -> Path:
    if not isinstance(value, str) or not value:
        raise AdapterRefusal(reason, f"{label} must be a non-empty path")
    path = Path(value)
    if not path.is_absolute():
        raise AdapterRefusal(
            reason,
            f"{label} must be absolute; the orchestrator owns these paths and a "
            f"relative one resolves against whoever happens to be running "
            f"({value!r})",
        )
    return path


def _require_argv_safe(value: str, label: str, reason: str) -> str:
    """A value that becomes an argv element may never look like an option.

    Without this, a caller who controls the model name or a session id controls
    the command line, and every flag guarantee in this file becomes advisory.
    """
    if not isinstance(value, str) or not value.strip():
        raise AdapterRefusal(reason, f"{label} must be a non-empty string")
    if value != value.strip():
        raise AdapterRefusal(reason, f"{label} must not carry surrounding space")
    if value.startswith("-"):
        raise AdapterRefusal(
            reason,
            f"{label} must not begin with '-'; a value that can look like an "
            f"option is a value that can become one ({value!r})",
        )
    if any(ch.isspace() for ch in value):
        raise AdapterRefusal(reason, f"{label} must not contain whitespace ({value!r})")
    return value


def _guard_argv(argv: Sequence[str]) -> Tuple[str, ...]:
    """Refuse any option token outside ALLOWED_FLAGS.

    The builders below are the only callers, and they emit literals, so in
    normal operation this never fires. It exists for the edit that has not
    happened yet: adding a bypass option to a builder does not silently start
    working, it raises here until someone also widens the allowlist in the same
    diff, where a reviewer and a source-level test are both looking.
    """
    checked: List[str] = []
    for token in argv:
        if not isinstance(token, str):
            raise AdapterRefusal("argv-not-string", f"argv element is not a string: {token!r}")
        if token.startswith("-") and token != STDIN_PROMPT_MARKER:
            if token not in ALLOWED_FLAGS:
                raise AdapterRefusal(
                    "flag-not-allowed",
                    f"this adapter does not emit {token!r}; ALLOWED_FLAGS is the "
                    f"whole set of options it may name",
                )
        checked.append(token)
    return tuple(checked)


def _bounded_grace(grace_seconds: Any) -> float:
    """A cancellation grace that is a real number of seconds, or a refusal.

    `inf` and `nan` both survive an ordinary `> 0` guard, and both turn
    `_terminate_group`'s escalation wait into the unbounded poll §6 forbids --
    with `inf` the loop never reaches the SIGKILL, so a child that ignores
    SIGTERM is never stopped and `cancel()` never returns. They are refused
    rather than silently rewritten, because a caller passing one has a bug and
    quietly running something else hides it. A finite but absurd grace is a
    different thing -- an intent this module can honour as far as its own
    ceiling -- so it is clamped and the call proceeds.
    """
    if isinstance(grace_seconds, bool) or not isinstance(grace_seconds, (int, float)):
        raise AdapterRefusal(
            "cancel-grace-invalid",
            f"grace_seconds must be a number of seconds, got {grace_seconds!r}",
        )
    value = float(grace_seconds)
    if not math.isfinite(value):
        raise AdapterRefusal(
            "cancel-grace-invalid",
            f"grace_seconds must be finite, got {grace_seconds!r}; a non-finite "
            f"grace is an escalation that never arrives",
        )
    if value < 0:
        raise AdapterRefusal(
            "cancel-grace-invalid",
            f"grace_seconds must not be negative, got {grace_seconds!r}",
        )
    return min(value, MAX_CANCEL_GRACE_SECONDS)


def _bounded_deadline(deadline: Any, bound: float) -> float:
    """The earlier of the caller's deadline and the request's own bound.

    The request's `timeout_seconds` is the ceiling: a caller passing a later
    epoch gets the request's bound, or `timeout_seconds` would be a suggestion.
    A non-finite deadline is not a deadline -- `time.time() >= nan` is false
    forever and `>= inf` never arrives -- so it falls back to the bound instead
    of turning `wait()` into the unbounded poll §6 rules out.
    """
    if deadline is None:
        return bound
    try:
        value = float(deadline)
    except (TypeError, ValueError):
        return bound
    if not math.isfinite(value):
        return bound
    return min(value, bound)


def _pid_state(pid: int) -> str:
    """Process state letter, or "" when the pid is gone.

    `ps` rather than /proc so the same check is true on the verification host.
    A zombie ("Z") is NOT running: it is a dead process that has not been
    reaped, and a liveness assertion that counts it as alive would fail for the
    wrong reason.
    """
    try:
        proc = subprocess.run(
            ["ps", "-p", str(pid), "-o", "state="],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip()


def process_is_running(pid: Optional[int]) -> bool:
    """True only when `pid` names a process that still executes."""
    if pid is None:
        return False
    state = _pid_state(pid)
    return bool(state) and not state.startswith("Z")


def process_table() -> Tuple[Tuple[int, int, int, str], ...]:
    """One snapshot of the live process table as (pid, ppid, pgid, state) rows.

    `ps` with one `-o` per column, which is the spelling both this Linux builder
    and the macOS verification host accept; BSD `ps` would swallow a
    comma-joined format as a single header. One call answers both liveness
    questions below, so the group reader and the descendant reader describe the
    SAME instant rather than two moments a fork apart.
    """
    try:
        proc = subprocess.run(
            ["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid=", "-o", "state="],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    rows: List[Tuple[int, int, int, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
            pgid = int(parts[2])
        except ValueError:
            continue
        rows.append((pid, ppid, pgid, parts[3]))
    return tuple(rows)


def group_members_running(pgid: Optional[int]) -> Tuple[int, ...]:
    """Every pid still executing in process group `pgid`, zombies excluded.

    §5 makes the GROUP the unit of cancellation, so the group has to be the unit
    of the liveness answer too. Reporting only the direct child's pid cannot
    describe the case cancellation exists for: a launcher-shaped child that
    forks a worker and exits, leaving the worker running against the fixture
    while the direct pid is long gone.
    """
    if pgid is None:
        return ()
    alive = [
        pid
        #: A zombie is a dead process awaiting a reaper, not a survivor.
        for pid, _ppid, member_pgid, state in process_table()
        if member_pgid == pgid and not state.startswith("Z")
    ]
    return tuple(sorted(alive))


def descendants_running(pid: Optional[int], rows: Optional[Sequence] = None) -> Tuple[int, ...]:
    """Every live process descended from `pid`, transitively, zombies excluded.

    THE GROUP IS NOT THE WHOLE STAGE. `setsid()` moves a process into a brand
    new session and therefore a brand new process group, so a worker that calls
    it is invisible to `group_members_running` and unreachable by the `killpg`
    cancellation sends -- while it keeps writing inside the fixture the next
    stage runs in and the independent verifier hashes. An agent CLI that
    daemonises a helper does exactly this, and the result would have said
    nothing was running.

    Walking the ppid chain finds it while its parent is alive, which is why
    `cancel()` takes this census BEFORE it signals: once the parent dies the
    escapee is reparented to init and no walk can attribute it to this run.
    """
    if pid is None:
        return ()
    table = tuple(rows) if rows is not None else process_table()
    children: Dict[int, List[int]] = {}
    state_by_pid: Dict[int, str] = {}
    for row_pid, row_ppid, _pgid, state in table:
        children.setdefault(row_ppid, []).append(row_pid)
        state_by_pid[row_pid] = state
    found: List[int] = []
    seen = {pid}
    frontier = list(children.get(pid, ()))
    while frontier:
        current = frontier.pop()
        if current in seen:
            continue
        seen.add(current)
        if not state_by_pid.get(current, "").startswith("Z"):
            found.append(current)
        frontier.extend(children.get(current, ()))
    return tuple(sorted(found))


# --------------------------------------------------------------------------
# The versioned request
# --------------------------------------------------------------------------


#: The one object that makes a `SessionReference` real. It is module-private and
#: is passed only by `AgentResult.session_reference()`, so the type is not a
#: relabelled string: the refusals guarding that method -- ephemeral, no id
#: observed, run did not complete -- are the ONLY door, and a caller who knows
#: the id of an ephemeral or failed session still cannot build a reference to it.
_SESSION_MINT_TOKEN = object()


@dataclass(frozen=True)
class SessionReference:
    """A session an earlier stage really produced, safe to resume.

    Not a bare string, and not merely a named tuple around one either: a bare
    string can be invented, and so could an instance of a public dataclass whose
    only validation was the shape of that string. The ONLY way to obtain one of
    these is `AgentResult.session_reference()`, which holds the mint token and
    refuses for an ephemeral run, an absent id, or a run that did not complete.

    Carrying the originating role, stage and status also makes "each role gets
    its own session handle" checkable at the far end: `AgentRequest` refuses a
    reference whose origin role is not the requesting role, and the result
    records the reference it spent.
    """

    session_id: str
    origin_role: str
    origin_stage: str
    origin_status: str = STATUS_COMPLETED
    origin_ephemeral: bool = False
    #: In-process hand-off, or re-derived from the ORIGIN RESULT the adapter
    #: wrote. A reader of the result learns which, because they are not equally
    #: good evidence: the first was witnessed by this process, the second was
    #: read back out of the evidence the observing run left on disk.
    origin_provenance: str = SESSION_PROVENANCE_MINTED
    #: Which KIND of adapter produced the session. A fake adapter mints a
    #: reference like any other result -- that is what makes its orchestration
    #: tests useful -- and without this field the real adapter would spend it and
    #: record `minted-from-result` continuity for a session no agent ever
    #: created. §5: a fake "can never emit qualifying agent-mode evidence", and
    #: laundering it through the next stage's provenance is emitting it.
    origin_adapter_kind: str = ADAPTER_KIND_REAL
    #: The `agent-result.json` the origin run wrote, when this reference was
    #: re-derived from disk. It is the evidence the rebuild was checked against,
    #: recorded so a reader can check it again.
    origin_result_path: Optional[str] = None
    #: WHAT ACTUALLY CORROBORATED THE ORIGIN, as a closed list of check names.
    #: A result file is a self-description: it names its own output directory,
    #: so binding the path to that directory is satisfied by any file a caller
    #: writes anywhere it can write. Continuity minted from one of those spends
    #: a session no process ever created. So a rebuilt reference must be
    #: corroborated by the OTHER artifacts the observing run left in the same
    #: directory -- the event stream that really carries the id, the request
    #: file that really names the role and stage -- and it records which of
    #: those checks were run so a reader is not left to assume.
    origin_corroboration: Tuple[str, ...] = ()
    #: Positional-by-name on purpose: `mint_token=` at the call site reads as
    #: what it is, and its absence is the refusal below.
    mint_token: Any = None

    def __post_init__(self) -> None:
        _require_argv_safe(self.session_id, "session_id", "session-reference-invalid")
        if len(self.session_id) > 200:
            raise AdapterRefusal(
                "session-reference-invalid", "session_id is implausibly long"
            )
        _require_argv_safe(self.origin_role, "origin_role", "session-reference-invalid")
        if self.origin_stage not in STAGES:
            raise AdapterRefusal(
                "session-reference-invalid",
                f"origin_stage {self.origin_stage!r} is not one of {STAGES}",
            )
        if self.origin_status != STATUS_COMPLETED or self.origin_ephemeral:
            raise AdapterRefusal(
                "session-reference-invalid",
                f"a reference may only describe a completed non-ephemeral run; "
                f"this one claims status {self.origin_status!r} and ephemeral="
                f"{self.origin_ephemeral!r}",
            )
        if self.origin_provenance not in SESSION_PROVENANCES:
            raise AdapterRefusal(
                "session-reference-invalid",
                f"origin_provenance {self.origin_provenance!r} is not one of "
                f"{SESSION_PROVENANCES}",
            )
        if self.origin_adapter_kind not in ADAPTER_KINDS:
            raise AdapterRefusal(
                "session-reference-invalid",
                f"origin_adapter_kind {self.origin_adapter_kind!r} is not one of "
                f"{ADAPTER_KINDS}",
            )
        #: Checked last, so a malformed VALUE is reported as malformed rather
        #: than as unminted; provenance is the question that survives valid data.
        if self.mint_token is not _SESSION_MINT_TOKEN:
            raise AdapterRefusal(
                "session-reference-unminted",
                f"a session reference is minted by AgentResult.session_reference() "
                f"and by nothing else; constructing one directly would let a "
                f"caller resume {self.session_id!r} whatever the adapter observed "
                f"about that session",
            )

    def to_json_dict(self) -> Dict[str, Any]:
        """Serialisable form; the mint token is an in-process identity, not data.

        Every field here except `origin_result_path` is a CLAIM about a run.
        `from_json_dict` therefore re-reads them from that path rather than
        believing them -- see `_reference_from_result_file` -- so what is written
        here is a record for a reader, not an input the adapter trusts.
        """
        return {
            "session_id": self.session_id,
            "origin_role": self.origin_role,
            "origin_stage": self.origin_stage,
            "origin_status": self.origin_status,
            "origin_ephemeral": self.origin_ephemeral,
            "origin_provenance": self.origin_provenance,
            "origin_adapter_kind": self.origin_adapter_kind,
            "origin_result_path": self.origin_result_path,
            "origin_corroboration": list(self.origin_corroboration),
        }


#: The corroboration labels. Closed, because a reader branches on them.
CORROBORATION_MINTED_IN_PROCESS = "minted-in-process"
CORROBORATION_EVENTS_SESSION_ID = "events.jsonl:session-id"
CORROBORATION_REQUEST_ROLE_STAGE = "agent-request.json:role+stage"
CORROBORATION_EVENTS_COUNT = "events.jsonl:event-count"
CORROBORATION_FINAL_OUTPUT_BYTES = "last-message.txt:bytes"
CORROBORATION_FINAL_OUTPUT_MTIME = "last-message.txt:modified-at"


def _mint_session_reference(
    session_id: str,
    origin_role: str,
    origin_stage: str,
    origin_status: str,
    origin_ephemeral: bool,
    origin_provenance: str,
    origin_adapter_kind: str = ADAPTER_KIND_REAL,
    origin_result_path: Optional[str] = None,
    origin_corroboration: Tuple[str, ...] = (),
) -> SessionReference:
    """The only place the mint token is spent. Two callers, both in this file.

    Both callers derive every argument from a run this module OBSERVED: one from
    the in-memory result of the run it just watched, the other from that run's
    `agent-result.json` on disk. Neither takes an origin claim from a caller.
    """
    return SessionReference(
        session_id=session_id,
        origin_role=origin_role,
        origin_stage=origin_stage,
        origin_status=origin_status,
        origin_ephemeral=origin_ephemeral,
        origin_provenance=origin_provenance,
        origin_adapter_kind=origin_adapter_kind,
        origin_result_path=origin_result_path,
        origin_corroboration=tuple(origin_corroboration),
        mint_token=_SESSION_MINT_TOKEN,
    )


def _reference_from_result_file(
    origin_result_path: str, claimed_session_id: Optional[str] = None
) -> SessionReference:
    """Re-derive a session reference from the ORIGIN RUN'S recorded result.

    `--retry` has to be able to replay a resume-stage request, so a reference
    must survive a round trip through a file. What it must NOT survive is being
    re-asserted: rebuilding one out of the same dict the caller controls spent
    the mint token on caller data, and every refusal on
    `AgentResult.session_reference()` -- ephemeral, no id, did not complete --
    became a suggestion. A request file could name an ephemeral session as
    completed and resumable, or name another role's real session with its own
    role in the origin field, and the RESULT then recorded that falsehood as the
    continuity a checker reads.

    So the request file's reference is reduced to one useful thing, a path to
    the origin's `agent-result.json`, and every field of the rebuilt reference
    is read from that file: the id, the role, the stage, the status, the
    ephemerality and the adapter kind all come from the run that was observed.
    The claims beside the path are cross-checked, never trusted.
    """
    path = Path(origin_result_path)
    try:
        payload = load_result(str(path))
    except AdapterRefusal as refusal:
        #: A result this adapter cannot read is a result it cannot bind a
        #: session to, and the caller's question is "may I resume this?", not
        #: "what is wrong with that file?". The underlying reason travels in the
        #: message -- a `candidate-agent-result/0` file is refused by the schema
        #: gate below and arrives here -- so the diagnosis is not lost, but the
        #: request-level answer is one named code an orchestrator can branch on.
        raise AdapterRefusal(
            "session-origin-unreadable",
            f"the origin result naming this session cannot be read: "
            f"{origin_result_path} ({refusal.reason}: {refusal.message})",
        )
    except (OSError, ValueError) as error:
        raise AdapterRefusal(
            "session-origin-unreadable",
            f"the origin result naming this session cannot be read: "
            f"{origin_result_path} ({error})",
        )

    #: THE PATH IS BOUND TO THE ORIGIN'S OWN RECORDED OUTPUT DIRECTORY. Without
    #: this, `origin_result_path` is only "some file that parses as a result":
    #: a copy of a real run's `agent-result.json` placed anywhere the caller can
    #: write -- including a directory the candidate agent itself owns -- reads
    #: exactly like the original, and the reference minted from it spends a
    #: session the copy merely describes. Requiring the path to BE the file the
    #: observing run wrote into the directory it recorded means the evidence and
    #: its location have to agree.
    recorded_output_dir = payload.get("output_dir")
    if not recorded_output_dir:
        raise AdapterRefusal(
            "session-origin-path-mismatch",
            f"{origin_result_path} records no output_dir, so there is nothing to "
            f"bind this path to; a result that cannot say where it was written "
            f"cannot prove this is where it was written",
        )
    expected = _resolved(Path(str(recorded_output_dir)) / RESULT_FILE_NAME)
    if _resolved(path) != expected:
        raise AdapterRefusal(
            "session-origin-path-mismatch",
            f"origin_result_path {origin_result_path} is not the "
            f"{RESULT_FILE_NAME} of the run it claims: that run recorded its "
            f"output directory as {recorded_output_dir}, so its result is "
            f"{expected}",
        )

    session_id = payload.get("session_id")
    if not session_id:
        raise AdapterRefusal(
            "session-id-absent",
            f"{origin_result_path} records no session identifier, so there is no "
            f"session for a later stage to resume",
        )
    if bool(payload.get("ephemeral")):
        raise AdapterRefusal(
            "ephemeral-cannot-resume",
            f"{origin_result_path} records an ephemeral run: it persisted no "
            f"session, so no request file can make it resumable",
        )
    if payload.get("status") != STATUS_COMPLETED or not payload.get("resumable"):
        raise AdapterRefusal(
            "session-not-resumable",
            f"{origin_result_path} records status {payload.get('status')!r} with "
            f"resumable={payload.get('resumable')!r}; only a completed run offers "
            f"a session a later stage may continue",
        )
    if claimed_session_id is not None and claimed_session_id != session_id:
        raise AdapterRefusal(
            "session-origin-mismatch",
            f"the request file names session {claimed_session_id!r} but "
            f"{origin_result_path} recorded {session_id!r}",
        )

    #: CORROBORATE, DO NOT SELF-DESCRIBE. Everything checked above is read out
    #: of ONE file, and that file names its own directory as `output_dir`: the
    #: path binding is satisfied by any result a caller hand-writes anywhere it
    #: can write, because the claim and the thing it is checked against are the
    #: same bytes. A session origin nobody ever ran then minted `real`
    #: continuity for a sealed adapter run -- `exec resume <an id no process
    #: ever published>` on the command line, `minted-from-result` provenance in
    #: the evidence.
    #:
    #: A run this adapter actually performed leaves three artifacts side by
    #: side, and only the first is the caller's to forge cheaply. The event
    #: stream has to READ BACK to the same session id through the same
    #: `scan_session_id` the observing run used, and the request file beside it
    #: has to name the same role and stage. Forging those is no longer editing
    #: one JSON object; it is fabricating the whole directory a run produces --
    #: which is the point at which the lie is a checker's problem rather than
    #: this door's.
    corroboration = _corroborate_origin_directory(
        Path(str(recorded_output_dir)),
        session_id=str(session_id),
        role=payload.get("role") or "",
        stage=payload.get("stage") or "",
        origin_result_path=origin_result_path,
    )

    return _mint_session_reference(
        session_id=session_id,
        origin_role=payload.get("role") or "",
        origin_stage=payload.get("stage") or "",
        origin_status=payload.get("status") or "",
        origin_ephemeral=False,
        origin_provenance=SESSION_PROVENANCE_REBUILT,
        origin_adapter_kind=payload.get("adapter_kind") or ADAPTER_KIND_FAKE,
        origin_result_path=str(path),
        origin_corroboration=corroboration,
    )


def _corroborate_origin_directory(
    output_dir: Path,
    session_id: str,
    role: str,
    stage: str,
    origin_result_path: str,
) -> Tuple[str, ...]:
    """The origin's siblings agree with it, or `session-origin-uncorroborated`.

    Two checks, both against artifacts the OBSERVING RUN wrote and neither
    derived from the result file making the claim:

      `events.jsonl`        must exist and `scan_session_id()` must read it to
                            the same id the result recorded. This is the same
                            function the observing run used, so a stream that
                            satisfies it is a stream that would have produced
                            that id.

      `agent-request.json`  must exist and name the same role and stage. A
                            resume spends one identity's session, and §5's "each
                            role gets its own session handle" is only checkable
                            if the origin's own request agrees about whose run
                            it was.

    Refused rather than gapped: this is the door onto a COMMAND LINE. By the
    time a gap could be read the id is already an argv element on a real agent
    invocation.
    """
    checks: List[str] = []
    events_path = output_dir / JSONL_NAME
    scanned, _source, _count = scan_session_id(events_path)
    if scanned is None:
        raise AdapterRefusal(
            "session-origin-uncorroborated",
            f"{origin_result_path} claims session {session_id!r}, and the "
            f"{JSONL_NAME} the observing run would have written beside it "
            f"({events_path}) publishes no session id at all; a result file is "
            f"a self-description, and nothing else in that directory says a run "
            f"happened",
        )
    if scanned != session_id:
        raise AdapterRefusal(
            "session-origin-uncorroborated",
            f"{origin_result_path} claims session {session_id!r} but the event "
            f"stream beside it ({events_path}) reads to {scanned!r}",
        )
    checks.append(CORROBORATION_EVENTS_SESSION_ID)

    request_path = output_dir / REQUEST_FILE_NAME
    try:
        recorded_request = json.loads(request_path.read_text())
    except (OSError, ValueError) as error:
        raise AdapterRefusal(
            "session-origin-uncorroborated",
            f"the {REQUEST_FILE_NAME} the observing run would have written beside "
            f"{origin_result_path} cannot be read ({request_path}: {error}); the "
            f"origin's own request is what says whose run it was",
        )
    if not isinstance(recorded_request, dict):
        raise AdapterRefusal(
            "session-origin-uncorroborated",
            f"{request_path} does not hold a request object",
        )
    if recorded_request.get("role") != role or recorded_request.get("stage") != stage:
        raise AdapterRefusal(
            "session-origin-uncorroborated",
            f"{origin_result_path} records role {role!r} stage {stage!r}, and the "
            f"request the observing run wrote beside it ({request_path}) records "
            f"role {recorded_request.get('role')!r} stage "
            f"{recorded_request.get('stage')!r}",
        )
    checks.append(CORROBORATION_REQUEST_ROLE_STAGE)
    return tuple(checks)


@dataclass(frozen=True)
class AgentRequest:
    """Everything one staged agent invocation needs, and nothing it may infer.

    §5 enumerates the fields: "role/agent slug, stage, absolute fixture root,
    prompt path, model, output directory, timeout, and optional session
    reference". `sandbox_policy` and `approval_policy` are the explicit
    configuration the same paragraph demands; `executable` is the explicit
    configuration that keeps a host path out of this module; `ephemeral` exists
    because the host's non-persisting mode changes what the result may promise.

    None of the required fields has a default. A default is a way to not decide,
    and the whole point of this record is that every one of these was decided.
    """

    role: str
    stage: str
    fixture_root: str
    prompt_path: str
    model: str
    output_dir: str
    timeout_seconds: float
    sandbox_policy: str
    approval_policy: str
    session_reference: Optional[SessionReference] = None
    ephemeral: bool = False
    executable: Optional[str] = None
    schema_version: str = REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != REQUEST_SCHEMA_VERSION:
            raise AdapterRefusal(
                "request-schema-version",
                f"this adapter builds {REQUEST_SCHEMA_VERSION}, not "
                f"{self.schema_version!r}",
            )

        _require_argv_safe(self.role, "role", "role-invalid")

        if self.stage not in STAGES:
            raise AdapterRefusal(
                "stage-unknown", f"stage {self.stage!r} is not one of {STAGES}"
            )

        fixture_root = _require_absolute(
            self.fixture_root, "fixture_root", "fixture-root-invalid"
        )
        if not fixture_root.is_dir():
            raise AdapterRefusal(
                "fixture-root-invalid",
                f"fixture_root is not an existing directory: {self.fixture_root}",
            )

        prompt_path = _require_absolute(self.prompt_path, "prompt_path", "prompt-invalid")
        if not prompt_path.is_file():
            raise AdapterRefusal(
                "prompt-invalid", f"prompt_path is not an existing file: {self.prompt_path}"
            )

        output_dir = _require_absolute(self.output_dir, "output_dir", "output-dir-invalid")

        #: Normalise BEFORE the boundary checks and keep the normalised form on
        #: the record. The process resolves `..` and symlinks when it opens
        #: these paths, so a check against the spelling rather than the
        #: destination is a check of the caller's punctuation: `<artifacts>/../
        #: box/candidate/evidence` and a symlink into the box both used to pass
        #: the fixture-boundary guard and then write adapter output into the
        #: bytes under test -- inside a workspace-write tree the candidate agent
        #: can itself rewrite, which turns the recorded resume command into a
        #: path out of candidate bytes.
        fixture_root = _resolved(fixture_root)
        prompt_path = _resolved(prompt_path)
        output_dir = _resolved(output_dir)
        object.__setattr__(self, "fixture_root", str(fixture_root))
        object.__setattr__(self, "prompt_path", str(prompt_path))
        object.__setattr__(self, "output_dir", str(output_dir))

        #: §5: "Input/output paths are orchestrator-owned, outside the pristine
        #: extraction." The adapter cannot see the pristine copy, but it can
        #: refuse to put its own bytes inside the tree the agent is working in
        #: -- which is the mechanism by which evidence would have contaminated
        #: the hashed artifact.
        if _is_within(output_dir, fixture_root):
            raise AdapterRefusal(
                "output-inside-fixture",
                f"output_dir {self.output_dir} is inside fixture_root "
                f"{self.fixture_root}; adapter output must not land in the bytes "
                f"under test",
            )
        if _is_within(fixture_root, output_dir):
            raise AdapterRefusal(
                "output-inside-fixture",
                f"fixture_root {self.fixture_root} is inside output_dir "
                f"{self.output_dir}",
            )
        if _is_within(prompt_path, fixture_root):
            raise AdapterRefusal(
                "prompt-inside-fixture",
                f"prompt_path {self.prompt_path} is inside fixture_root "
                f"{self.fixture_root}; the prompt is orchestrator-owned input",
            )

        #: §5: the model is "explicitly configured and recorded". There is no
        #: default to fall back to, here or anywhere in this module.
        _require_argv_safe(self.model, "model", "model-not-configured")

        if not isinstance(self.timeout_seconds, (int, float)) or isinstance(
            self.timeout_seconds, bool
        ):
            raise AdapterRefusal("timeout-invalid", "timeout_seconds must be a number")
        #: `inf` and `nan` are numbers and both survive a `> 0` test -- `nan`
        #: because every comparison with it is False. Either one turns the
        #: adapter's own bound into no bound at all: `time.time() >= deadline` is
        #: never true, so `wait()` polls until something outside this process
        #: kills it. §6: "No unbounded polling and no silent judgment-step
        #: stall." A declared stage bound is a finite number of seconds.
        if not math.isfinite(float(self.timeout_seconds)):
            raise AdapterRefusal(
                "timeout-invalid",
                f"timeout_seconds must be a finite number of seconds, got "
                f"{self.timeout_seconds!r}; a non-finite bound is not a bound",
            )
        if self.timeout_seconds <= 0:
            raise AdapterRefusal(
                "timeout-invalid",
                f"timeout_seconds must be positive, got {self.timeout_seconds!r}",
            )
        if self.timeout_seconds > MAX_TIMEOUT_SECONDS:
            raise AdapterRefusal(
                "timeout-invalid",
                f"timeout_seconds {self.timeout_seconds!r} exceeds the sanity "
                f"bound of {MAX_TIMEOUT_SECONDS} seconds; a stage that needs "
                f"longer than that needs a decision, not a longer poll",
            )

        if self.sandbox_policy not in SANDBOX_POLICIES:
            raise AdapterRefusal(
                "sandbox-policy-invalid",
                f"sandbox_policy must be one of {SANDBOX_POLICIES}, got "
                f"{self.sandbox_policy!r}",
            )
        if self.approval_policy not in APPROVAL_POLICIES:
            raise AdapterRefusal(
                "approval-policy-invalid",
                f"approval_policy must be one of {APPROVAL_POLICIES}, got "
                f"{self.approval_policy!r}",
            )

        if self.session_reference is not None:
            if not isinstance(self.session_reference, SessionReference):
                raise AdapterRefusal(
                    "session-reference-type",
                    "session_reference must be a SessionReference obtained from a "
                    "completed run's result, not a bare identifier",
                )
            if self.stage in FRESH_PROCESS_STAGES:
                raise AdapterRefusal(
                    "fresh-process-stage-carries-session",
                    f"stage {self.stage!r} must invoke a fresh process and omit the "
                    f"session reference; recovering state is the behaviour under "
                    f"test and a resumed context would answer a different question",
                )
            if self.ephemeral:
                raise AdapterRefusal(
                    "ephemeral-cannot-resume",
                    "an ephemeral invocation persists no session, so it can neither "
                    "resume one nor be resumed",
                )
            #: §5: "Each role gets its own session handle." Two identities
            #: sharing one session is the exact condition that sentence exists
            #: to prevent, and it is invisible at the far end unless the request
            #: refuses it here: the argv would simply carry the other role's id.
            if self.session_reference.origin_role != self.role:
                raise AdapterRefusal(
                    "session-reference-role-mismatch",
                    f"role {self.role!r} may not spend a session minted by role "
                    f"{self.session_reference.origin_role!r}; each role gets its "
                    f"own session handle",
                )
            #: AND THE EVIDENCE IT WAS DERIVED FROM MUST BE OUTSIDE THE BYTES
            #: UNDER TEST. §5 puts the candidate agent in `fixture_root` under
            #: workspace-write, so a result file in there is a file the
            #: candidate can author: it would be writing the continuity a later
            #: stage resumes and a checker reads. Orchestrator-owned output
            #: directories are already refused inside the fixture, so a
            #: conforming origin can never be in there -- this refuses the
            #: hand-written request file that points at one anyway.
            origin_result_path = self.session_reference.origin_result_path
            if origin_result_path and _is_within(
                Path(origin_result_path), Path(self.fixture_root)
            ):
                raise AdapterRefusal(
                    "session-origin-inside-fixture",
                    f"the origin result {origin_result_path} lies inside "
                    f"fixture_root {self.fixture_root}; continuity may not be "
                    f"read from bytes the candidate under test can write",
                )

        if self.executable is not None:
            if not isinstance(self.executable, str) or not self.executable.strip():
                raise AdapterRefusal(
                    "executable-invalid", "executable must be a non-empty string or None"
                )
            if self.executable.startswith("-"):
                raise AdapterRefusal(
                    "executable-invalid", "executable must not begin with '-'"
                )

    # -- serialisation -----------------------------------------------------

    @property
    def needs_fresh_process(self) -> bool:
        return self.stage in FRESH_PROCESS_STAGES

    def to_json_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        if self.session_reference is not None:
            #: Not `asdict`: the mint token is an in-process identity and has no
            #: serialised form, which is the point of it.
            data["session_reference"] = self.session_reference.to_json_dict()
        return data

    @classmethod
    def from_json_dict(cls, data: Dict[str, Any]) -> "AgentRequest":
        payload = dict(data)
        ref = payload.get("session_reference")
        if isinstance(ref, dict):
            #: `--retry` has to be able to replay a resume-stage request, so a
            #: reference has to survive a file. It is RE-DERIVED from the origin
            #: run's own result rather than re-asserted out of this dict: a
            #: request file is caller-writable, and minting from it spent the
            #: token on whatever it said. The only field taken from here is the
            #: path to that origin result; everything else is read from the
            #: evidence at that path, and the claims beside it are cross-checked.
            origin_result_path = ref.get("origin_result_path")
            if not origin_result_path:
                raise AdapterRefusal(
                    "session-origin-unnamed",
                    "a session reference in a request file must name the "
                    "origin run's "
                    f"{RESULT_FILE_NAME} in origin_result_path; without it the "
                    "reference is only the caller's word for what that session "
                    "was, and an ephemeral or another role's session cannot be "
                    "told from a resumable one",
                )
            payload["session_reference"] = _reference_from_result_file(
                str(origin_result_path),
                claimed_session_id=ref.get("session_id"),
            )
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        unknown = set(payload) - known
        if unknown:
            raise AdapterRefusal(
                "request-schema-version",
                f"request file carries fields this adapter does not know: "
                f"{sorted(unknown)}",
            )
        return cls(**payload)


# --------------------------------------------------------------------------
# The result type, and the seal that keeps `real` honest
# --------------------------------------------------------------------------

#: The object a class must present to be admitted as a real adapter. Module
#: private and never serialised, exactly like `_SESSION_MINT_TOKEN`: a class
#: keyword whose VALUE is an object no caller outside this file holds.
#:
#: The rule it replaces was `cls.__module__ != __name__`, and the reason it had
#: to go is that `__module__` is caller-chosen data. A class body may assign it,
#: `type()` may pass it in a namespace dict, and either one turned "sealed into
#: this module" into "spells this module's name".
_ADAPTER_SEAL_TOKEN = object()

#: Filled at class-definition time by `AgentAdapter.__init_subclass__` for the
#: real adapters defined in THIS module, and holding CLASS OBJECTS rather than
#: their names. Nothing else can add to it, because `__init_subclass__` refuses
#: any class that claims realness without the seal token above -- and because
#: membership is tested by identity, a class defined elsewhere and named after
#: the sealed one is a different object and stays outside.
_SEALED_REAL_ADAPTERS: set = set()

#: Open only inside a sealed real adapter's own result construction, and holding
#: the constructing CLASS, not its name. An `AgentResult` claiming the real kind
#: outside this gate is refused, so a fake cannot mint one by passing the right
#: strings -- including the sealed class's own qualname, which is data any caller
#: can spell.
_REAL_RESULT_GATE: List[type] = []


@dataclass(frozen=True)
class AgentResult:
    """What the adapter observed. §5 names the required fields.

    `adapter_kind` is the field a downstream evidence writer reads before it is
    allowed to summarise anything as agent-mode PASS, which is why it is
    defended in `__post_init__` rather than trusted.
    """

    schema_version: str
    request_schema_version: str
    adapter_kind: str
    adapter_class: str
    #: The class's defining module, so `CodexAgentAdapter` in this file and a
    #: same-named class defined in a test or a caller are distinguishable in the
    #: evidence, not only in memory.
    adapter_module: str
    role: str
    stage: str
    status: str
    invocation: str
    model: str
    sandbox_policy: str
    approval_policy: str
    argv: Tuple[str, ...]
    cwd: str
    executable: Optional[str]
    exit_code: Optional[int]
    session_id: Optional[str]
    session_id_source: Optional[str]
    resumable: bool
    ephemeral: bool
    event_count: int
    jsonl_path: str
    stderr_path: str
    final_output_path: str
    request_file_path: str
    started_at: str
    ended_at: str
    elapsed_seconds: float
    pid: Optional[int] = None
    pgid: Optional[int] = None
    #: The orchestrator-owned directory this run wrote into. Recorded because a
    #: later request's `origin_result_path` is bound to it: a result is only
    #: this run's evidence at the place this run wrote it, and a copy of the
    #: file somewhere the caller can write is not the same artifact.
    output_dir: Optional[str] = None
    #: Directories holding earlier attempts that were rotated aside when this
    #: run reused their output directory, so a rerun's evidence names the
    #: attempts it did not destroy instead of quietly replacing them.
    prior_attempts: Tuple[str, ...] = ()
    escalated_to_kill: Optional[bool] = None
    child_still_running: bool = False
    #: Every pid still executing in the child's process group when the adapter
    #: stopped looking. `child_still_running` above answers the same question as
    #: a boolean; this says who.
    surviving_group_pids: Tuple[int, ...] = ()
    #: Every live DESCENDANT of the child pid at the same moment. A worker that
    #: called `setsid()` is in no group this adapter signals and is still this
    #: run's work; the group reader alone reports it as nothing.
    descendants_alive: Tuple[int, ...] = ()
    #: Which processes the two answers above actually covered. A liveness claim
    #: is only as strong as its scope, and a result that does not name the scope
    #: is asserting one the reader has to guess.
    liveness_scope: str = LIVENESS_SCOPE_NONE
    #: Did any census actually OBSERVE the child executing? "Nothing survived"
    #: rests on having looked while there was something to look at; a run whose
    #: child was gone before the first `ps` snapshot was never sampled at all,
    #: and a result that does not distinguish "I looked and saw nothing" from "I
    #: never looked" is asserting the first while meaning the second.
    child_observed_alive: Optional[bool] = None
    #: Every descendant pid ANY census ever saw, alive or since exited. The
    #: `descendants_alive` field above is the answer at one instant;
    #: this is what the run was ever seen to have started, which is the set the
    #: cancel path hunts by pid.
    descendants_observed: Tuple[int, ...] = ()
    #: THE READER THE PPID WALK CANNOT BE. The kernel reparents a child's
    #: children to init at the moment the child EXITS -- not at reap -- so a
    #: worker detached in the last milliseconds of the run is unattributable to
    #: it forever after, however fast the census. `start()` therefore hands the
    #: child one extra inherited descriptor and keeps the other end: every
    #: process that inherited this run's descriptors holds it open until it
    #: exits. True means a write into it succeeded after the child was gone --
    #: something this run started is still alive, even where no pid can be named
    #: for it. False means EPIPE: every holder has exited. None means the
    #: sentinel could not be created or has already answered.
    inherited_fd_survivor: Optional[bool] = None
    #: The bound this run was judged against, so "did it finish in time" is
    #: answerable from the result rather than only from the request file.
    timeout_seconds: Optional[float] = None
    #: Set once a `wait()` has OBSERVED this process still running past its
    #: bound, and it is one-way: a run seen to outlive its deadline cannot later
    #: read as `completed`, whatever a second `wait()` sees it do afterwards.
    deadline_exceeded_at: Optional[str] = None
    #: True when the exit was first seen after the bound had passed. The run is
    #: not recorded as timed out for that -- nothing observed it running late,
    #: and a stage drained serially behind two other identities is asked about
    #: late as a matter of course -- but "the pass was observed after its bound"
    #: is a fact about the evidence, so it is written down rather than lost.
    exit_observed_after_bound: bool = False
    #: Every key the first few events actually carried, recorded ONLY when the
    #: session-id probe found nothing. Without it a refusal for
    #: `no-session-id-published` cannot be told apart from this module having
    #: probed the wrong spelling, and the first authorized host run is the
    #: expensive place to discover which one it was.
    event_key_census: Tuple[str, ...] = ()
    #: The final message as it stood when this result was written, so a checker
    #: can bind the bytes to this run's own interval rather than accept any file
    #: left at that path by an earlier attempt in the same directory.
    final_output_bytes: Optional[int] = None
    final_output_modified_at: Optional[str] = None
    #: The reference this invocation actually spent, so continuity between two
    #: stages can be checked from the result alone rather than from the request
    #: file a checker does not read.
    resumed_session_id: Optional[str] = None
    resumed_origin_role: Optional[str] = None
    resumed_origin_stage: Optional[str] = None
    resumed_origin_provenance: Optional[str] = None
    #: Which kind of adapter produced the session this run continued. A real
    #: run that resumed a fake's session is not agent-mode continuity, and
    #: `minted-from-result` provenance alone cannot say so.
    resumed_origin_adapter_kind: Optional[str] = None
    #: WHICH CHECKS STOOD BEHIND THE SESSION THIS RUN CONTINUED. A rebuilt
    #: reference is corroborated against the origin directory's own event stream
    #: and request file; an in-process one is the observing run's result object.
    #: Recorded on the result so a checker reading the directory afterwards
    #: learns what the continuity rested on instead of taking `resumed_*` on
    #: trust.
    resumed_origin_corroboration: Tuple[str, ...] = ()
    #: What a `cancel()` did to this run, recorded even when the cancel arrived
    #: after the run was already terminal and the recorded outcome was
    #: preserved. Otherwise an evidence directory shows a clean pass and says
    #: nothing about the group having been signalled.
    cancel_requested_at: Optional[str] = None
    #: Whether the cancel produced THIS result or arrived after the run was
    #: already terminal. False is the shape §5's sentence is really about: the
    #: recorded outcome is preserved, and the reader is told the outcome was not
    #: what the cancel did.
    cancel_applied: Optional[bool] = None
    cancel_escalated_to_kill: Optional[bool] = None
    cancel_surviving_group_pids: Tuple[int, ...] = ()
    #: Escapees the cancel had to kill BY PID because they were outside the
    #: process group it signalled. Recorded so "the stage was stopped" names the
    #: processes that had to be hunted rather than implying the group signal was
    #: the whole of it.
    cancel_killed_pids: Tuple[int, ...] = ()
    #: How each recorded policy was actually applied. See APPROVAL_POLICIES:
    #: the sandbox is a flag on a start command line, the approval policy is
    #: this adapter's declared stance, and a resume restates neither.
    approval_policy_enforcement: str = ENFORCEMENT_DECLARED
    sandbox_policy_enforcement: str = ENFORCEMENT_DECLARED
    action_required: Optional[Dict[str, Any]] = None

    #: Computed on serialisation, not stored; `from_json_dict` drops them again.
    #: `corroborated` is the reader's own addition -- `load_result` derives it
    #: from the EVIDENCE DIRECTORY, which the result object has never seen -- so
    #: it is dropped here for the same reason: it is an answer, not a field.
    DERIVED_JSON_KEYS = (
        "is_pass",
        "evidence_is_qualifying",
        "qualification_gaps",
        "corroborated",
    )

    def __post_init__(self) -> None:
        if self.adapter_kind not in ADAPTER_KINDS:
            raise AdapterRefusal(
                "adapter-kind-invalid",
                f"adapter_kind must be one of {ADAPTER_KINDS}, got "
                f"{self.adapter_kind!r}",
            )
        if self.status not in STATUSES:
            raise AdapterRefusal(
                "status-invalid", f"status must be one of {STATUSES}, got {self.status!r}"
            )
        for label, value in (
            ("approval_policy_enforcement", self.approval_policy_enforcement),
            ("sandbox_policy_enforcement", self.sandbox_policy_enforcement),
        ):
            if value not in ENFORCEMENTS:
                raise AdapterRefusal(
                    "enforcement-invalid",
                    f"{label} must be one of {ENFORCEMENTS}, got {value!r}",
                )
        if self.liveness_scope not in LIVENESS_SCOPES:
            raise AdapterRefusal(
                "liveness-scope-invalid",
                f"liveness_scope must be one of {LIVENESS_SCOPES}, got "
                f"{self.liveness_scope!r}",
            )
        if self.adapter_kind == ADAPTER_KIND_REAL:
            #: IDENTITY IS THE WHOLE CHECK. The producing class is compared
            #: against the seal by object identity, and the result's own
            #: `adapter_class`/`adapter_module` strings take no part in it: they
            #: are a record for a reader, and a check that consulted them would
            #: be a check of caller-chosen data wearing an identity check's
            #: clothes. Admission to `_SEALED_REAL_ADAPTERS` needs the module's
            #: seal token, so the only classes here are this file's own.
            producer = _REAL_RESULT_GATE[-1] if _REAL_RESULT_GATE else None
            sealed = producer is not None and any(
                producer is sealed_class for sealed_class in _SEALED_REAL_ADAPTERS
            )
            if not sealed:
                raise AdapterRefusal(
                    "adapter-kind-forged",
                    f"a result may only claim adapter_kind={ADAPTER_KIND_REAL!r} when "
                    f"a sealed real adapter class constructs it; "
                    f"{self.adapter_module}.{self.adapter_class} did not",
                )

    @property
    def is_pass(self) -> bool:
        """The single reading of "this run succeeded".

        Cancellation and timeout are never a pass, and neither is a completed
        process that exited nonzero. Derived through the same helper the
        record-level floor uses, so an object and its own artifact cannot come
        to different answers about the same run.
        """
        return _is_pass_record({"status": self.status, "exit_code": self.exit_code})

    def session_reference(self) -> SessionReference:
        """The reference a later staged call may resume, or a refusal saying why not.

        §5's ephemeral sentence lives here. An ephemeral invocation persisted no
        session, so there is nothing to resume -- and an adapter that handed back
        an id anyway would be promising resumability it cannot deliver.
        """
        #: Three different reasons a reference cannot be handed out, and they
        #: are checked in this order because an orchestrator branches on the
        #: code: "we ran it ephemerally" is a decision it made, "no id appeared"
        #: is evidence about the host's event stream, and "the run did not
        #: complete" is evidence about the run. Collapsing them would report the
        #: first cause for all three.
        if self.ephemeral:
            raise AdapterRefusal(
                "ephemeral-cannot-resume",
                f"the {self.stage!r} run for role {self.role!r} was ephemeral: it "
                f"persisted no session file, so no later stage can resume it",
            )
        if not self.session_id:
            raise AdapterRefusal(
                "session-id-absent",
                f"no session identifier appeared in the JSONL stream for the "
                f"{self.stage!r} run of role {self.role!r}; {self.jsonl_path} is the "
                f"evidence",
            )
        if not self.resumable:
            raise AdapterRefusal(
                "session-not-resumable",
                f"the {self.stage!r} run for role {self.role!r} ended "
                f"{self.status!r}; only a completed run offers a session a later "
                f"stage may continue",
            )
        return _mint_session_reference(
            session_id=self.session_id,
            origin_role=self.role,
            origin_stage=self.stage,
            origin_status=self.status,
            origin_ephemeral=self.ephemeral,
            origin_provenance=SESSION_PROVENANCE_MINTED,
            #: A fake adapter mints references too -- its orchestration tests
            #: need them -- so the reference carries the kind of adapter that
            #: observed the session. The real adapter refuses to spend a fake's
            #: reference; without this field it could not tell.
            origin_adapter_kind=self.adapter_kind,
            #: Where this same reference can be re-derived from after the
            #: process holding it is gone, which is what `--retry` does. The
            #: run's OWN recorded output directory, because that is the binding
            #: `_reference_from_result_file` re-checks: the reference points at
            #: the result where the run said it wrote it, never at a copy.
            origin_result_path=str(
                Path(self.output_dir or Path(self.request_file_path).parent)
                / RESULT_FILE_NAME
            ),
            #: The in-process hand-off needs no directory corroboration and
            #: could not honestly claim any: this reference is the run's own
            #: result object, observed by this process, not a file read back.
            #: It says which of the two it is rather than leaving the field
            #: empty and indistinguishable from an unchecked rebuild.
            origin_corroboration=(CORROBORATION_MINTED_IN_PROCESS,),
        )

    def to_json_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["argv"] = list(self.argv)
        data["surviving_group_pids"] = list(self.surviving_group_pids)
        data["descendants_alive"] = list(self.descendants_alive)
        data["descendants_observed"] = list(self.descendants_observed)
        data["cancel_surviving_group_pids"] = list(self.cancel_surviving_group_pids)
        data["cancel_killed_pids"] = list(self.cancel_killed_pids)
        data["prior_attempts"] = list(self.prior_attempts)
        data["event_key_census"] = list(self.event_key_census)
        data["resumed_origin_corroboration"] = list(self.resumed_origin_corroboration)
        data["is_pass"] = self.is_pass
        #: The §5 question, answered in the artifact itself rather than only in
        #: the memory of whoever happened to call the predicate.
        data["evidence_is_qualifying"] = evidence_is_qualifying(self)
        data["qualification_gaps"] = list(qualification_gaps(self))
        return data

    @classmethod
    def from_json_dict(cls, data: Dict[str, Any]) -> "AgentResult":
        """Read back a result file, derived fields dropped rather than trusted."""
        payload = {k: v for k, v in data.items() if k not in cls.DERIVED_JSON_KEYS}
        for key in (
            "argv",
            "surviving_group_pids",
            "descendants_alive",
            "descendants_observed",
            "cancel_surviving_group_pids",
            "cancel_killed_pids",
            "prior_attempts",
            "event_key_census",
            "resumed_origin_corroboration",
        ):
            if isinstance(payload.get(key), list):
                payload[key] = tuple(payload[key])
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        unknown = set(payload) - known
        if unknown:
            raise AdapterRefusal(
                "result-schema-version",
                f"result file carries fields this adapter does not know: "
                f"{sorted(unknown)}",
            )
        return cls(**payload)


def qualification_gaps(result: AgentResult) -> Tuple[str, ...]:
    """Every reason this result is not qualifying agent-mode evidence.

    A predicate that only says no is a predicate whose no cannot be argued with,
    and §5's fail-closed direction is not a licence to refuse silently. Each gap
    is a closed-vocabulary name a reader can act on.

    TWO OF THESE GAPS ARE STRICTER THAN §5's OWN SENTENCE, ON PURPOSE.
    §5 says the result contains the actual session ID "when available", and it
    does not name a final-output file at all. This floor refuses without either.
    That is the ADAPTER floor's choice -- a run that published no id and left no
    final message is not a session the next stage can continue or the verifier
    can read -- and it is deliberately fail-closed, but it means a genuinely
    successful host run can be refused here for a spelling this module guessed
    wrong. So the refusal is made diagnosable rather than final:
    `event_key_census` on the result names the keys the stream really carried
    whenever the id probe missed, and the step-12 checker, which owns the stage
    contract, makes the final per-stage call with that evidence in front of it.
    """
    return qualification_gaps_from_record(asdict(result))


def _is_pass_record(record: Dict[str, Any]) -> bool:
    """"This run succeeded", from recorded fields. One definition, two callers."""
    return record.get("status") == STATUS_COMPLETED and record.get("exit_code") == 0


def qualification_gaps_from_record(record: Dict[str, Any]) -> Tuple[str, ...]:
    """The same verdict, derived from RECORDED FIELDS and nothing else.

    THIS IS THE WHOLE POINT OF THE SPLIT. The floor used to `stat()` the final
    output every time it was asked, so the answer depended on when it was asked:
    a run whose final message was deleted, or written afterwards by a later
    attempt into the same directory, changed verdict without its evidence
    changing at all -- and a checker reading the artifact a week later got a
    different answer from the adapter that produced it. The filesystem is
    sampled ONCE, at result construction (`_final_output_facts`), and recorded
    as `final_output_bytes`/`final_output_modified_at`; from there on the
    question is pure.

    Taking a mapping rather than an `AgentResult` is what lets `load_result`
    re-derive the verdict from a REAL run's own `agent-result.json` without
    constructing a sealed real result -- which it must never do, because only a
    sealed adapter may build one. A reader gets the verdict; a file still cannot
    become a result object that claims the real kind.
    """
    gaps: List[str] = []
    if record.get("adapter_kind") != ADAPTER_KIND_REAL:
        gaps.append(QUALIFICATION_GAP_NOT_REAL)
    if not _is_pass_record(record):
        gaps.append(QUALIFICATION_GAP_NOT_PASS)
    #: A process that exits 0 having published nothing -- a no-op, a config
    #: short-circuit, a stub on PATH -- is not an agent session that happened to
    #: be quiet. The mirror case (nonzero exit, no events, no id) is already
    #: ACTION REQUIRED; treating the zero-exit twin as qualifying was an
    #: asymmetry, not a decision.
    if int(record.get("event_count") or 0) <= 0:
        gaps.append(QUALIFICATION_GAP_NO_EVENTS)
    if not record.get("ephemeral") and not record.get("session_id"):
        gaps.append(QUALIFICATION_GAP_NO_SESSION_ID)
    #: The stat taken when the result was built, not another one taken now.
    if record.get("final_output_bytes") is None or not record.get(
        "final_output_modified_at"
    ):
        gaps.append(QUALIFICATION_GAP_NO_FINAL_OUTPUT)
    #: A stage that reported completion while a member of its own process group
    #: -- or any live descendant of its child, group or no group -- is still
    #: executing has not finished: the worker keeps writing inside the fixture
    #: the next stage runs in and the verifier hashes. The direct child exiting
    #: 0 is not the same event as the work stopping.
    #: ...and the third reader, which needs no pid at all: a write into the
    #: inherited-descriptor sentinel that did NOT raise EPIPE after the child
    #: was gone proves a process this run started is still holding the run's
    #: descriptors open. That is the daemonised-helper shape -- fork, `setsid`,
    #: parent exits -- and it is the one case the two pid readers above provably
    #: cannot see, because the kernel reparents the worker at the instant of the
    #: child's exit.
    if (
        record.get("child_still_running")
        or record.get("surviving_group_pids")
        or record.get("descendants_alive")
        or record.get("inherited_fd_survivor") is True
    ):
        gaps.append(QUALIFICATION_GAP_SURVIVORS)
    #: NOBODY LOOKED. Neither reader could answer, so "nothing survived" would
    #: be a statement about a window that was never sampled. Fail-closed, like
    #: every other gap here.
    if record.get("liveness_scope") == LIVENESS_SCOPE_UNOBSERVED:
        gaps.append(QUALIFICATION_GAP_LIVENESS_UNOBSERVED)
    #: A cancel was requested on this run. The recorded status is preserved --
    #: see `cancel()` -- but preserved is not qualifying: fail-closed, because a
    #: false negative costs a rerun and a false positive is a release claim.
    if record.get("cancel_requested_at"):
        gaps.append(QUALIFICATION_GAP_CANCEL_REQUESTED)
    return tuple(gaps)


def evidence_is_qualifying_record(record: Dict[str, Any]) -> bool:
    """`evidence_is_qualifying` for a result read back off disk as data."""
    return not qualification_gaps_from_record(record)


def evidence_is_qualifying(result: AgentResult) -> bool:
    """Whether a downstream evidence writer may treat this as agent-mode evidence.

    §5: a fake adapter "can never emit qualifying agent-mode evidence". One
    predicate, so there is one place for every reader to agree.

    This is the FLOOR and not the whole gate: it asks whether a real adapter
    really executed a run that really succeeded and really produced output.
    §5's "after the checker validates every required stage" is the step-12
    checker's question, and it owns the stage contract this module has never
    seen. `qualification_gaps` names every reason this returned False.
    """
    return not qualification_gaps(result)


# --------------------------------------------------------------------------
# Handles
# --------------------------------------------------------------------------


@dataclass
class AgentHandle:
    """One role's one invocation.

    §5: "Each role gets its own session handle." So the handle carries the
    request that produced it and nothing is shared between roles -- no module
    state, no most-recent-session shortcut, no reuse of one process for two
    identities.
    """

    request: AgentRequest
    argv: Tuple[str, ...]
    invocation: str
    cwd: str
    executable: Optional[str]
    jsonl_path: str
    stderr_path: str
    final_output_path: str
    request_file_path: str
    started_epoch: float
    started_at: str
    #: Recorded for the evidence, and NOT how ownership is decided: both are
    #: caller-visible strings on a mutable dataclass, so a handle could be
    #: relabelled with the real adapter's names and handed to it. `adapter`
    #: below is the object that started this run, and identity is the check.
    adapter_class: str
    adapter_module: str
    adapter: Optional["AgentAdapter"] = field(default=None, repr=False, compare=False)
    pid: Optional[int] = None
    pgid: Optional[int] = None
    process: Optional[subprocess.Popen] = field(default=None, repr=False, compare=False)
    terminal_result: Optional[AgentResult] = field(default=None, repr=False, compare=False)
    #: Epoch at which a wait OBSERVED this process still running past its bound.
    #: Written once, never cleared: the run's own history is what makes a later
    #: exit LATE, and a status that can be re-read as `completed` by asking
    #: again is not a bound.
    deadline_exceeded_at: Optional[float] = field(default=None, repr=False, compare=False)
    #: The weaker sibling: the process had already exited when the first wait
    #: looked, and that look happened after the bound. The run is not late --
    #: nothing saw it running late -- but the observation was.
    exit_observed_after_bound: bool = field(default=False, repr=False, compare=False)
    #: WHEN THE CHILD ITSELF EXITED, and with what, stamped by the watcher
    #: thread `start()` arms -- a thread that does nothing but block in
    #: `process.wait()`. Before this existed the only exit time the adapter had
    #: was the moment a `wait()` got round to polling, so "did this run finish
    #: inside its bound?" was answered with a fact about the ORCHESTRATOR's
    #: schedule. §5 drains three identities serially: a stage that exited at
    #: 2.0s against a 0.5s bound and was first looked at at 4s presented the
    #: same evidence as one that exited at 0.03s, and the adapter had nothing
    #: with which to tell them apart. Written by the watcher, read by `wait()`;
    #: `exit_code` is stamped first so a reader that gates on `exit_epoch`
    #: (every reader here does) never sees a time without its code.
    exit_code: Optional[int] = field(default=None, repr=False, compare=False)
    exit_epoch: Optional[float] = field(default=None, repr=False, compare=False)
    watcher: Optional[Any] = field(default=None, repr=False, compare=False)
    #: Earlier attempts rotated aside when this run took over their output
    #: directory, carried onto every result this handle produces.
    prior_attempts: Tuple[str, ...] = field(default=(), repr=False, compare=False)
    #: Descendants seen while the child was still alive. Taken before any
    #: signal, because a worker that outlives its parent is reparented to init
    #: and no ppid walk can attribute it to this run afterwards.
    known_descendants: Tuple[int, ...] = field(
        default=(), repr=False, compare=False
    )
    #: THE TERMINAL TRANSITION IS ONE CRITICAL SECTION. `wait()` and `cancel()`
    #: are called from different threads by any orchestrator that wants to cut a
    #: stage short -- this module arms its own background thread and documents
    #: no single-thread rule -- and both end in the same four steps: read
    #: `terminal_result`, build a result, store it, write `agent-result.json`.
    #: Interleaved, those four steps produced a run whose cancel returned
    #: `cancelled` and whose evidence directory then said `completed`,
    #: `is_pass`, no cancel field anywhere: a QUALIFYING PASS for a run an
    #: orchestrator had already cancelled. Every terminal transition below takes
    #: this lock, so the stored result and the file on disk are always the same
    #: decision. Re-entrant because `_amend`/`_record` are called from inside it.
    lock: Any = field(default_factory=threading.RLock, repr=False, compare=False)
    #: True once any census has seen the child pid executing. See
    #: `AgentResult.child_observed_alive`: it separates "looked and saw nothing"
    #: from "never looked".
    child_observed_alive: bool = field(default=False, repr=False, compare=False)
    #: How many process-table censuses this run was actually sampled by.
    census_count: int = field(default=0, repr=False, compare=False)
    #: The WRITE end of the liveness sentinel; the child holds the read end and
    #: so does every descendant that inherited it. `None` once the sentinel has
    #: been closed or could never be created. See `AgentResult.inherited_fd_survivor`.
    sentinel_fd: Optional[int] = field(default=None, repr=False, compare=False)

    @property
    def deadline_from_request(self) -> float:
        return self.started_epoch + float(self.request.timeout_seconds)

    def note_descendants(self, pids: Sequence[int]) -> Tuple[int, ...]:
        """Remember every descendant this run has ever been seen to have."""
        merged = set(self.known_descendants) | {int(pid) for pid in pids}
        self.known_descendants = tuple(sorted(merged))
        return self.known_descendants

    def close_sentinel(self) -> None:
        """Release the sentinel descriptor once it has said what it can."""
        fd, self.sentinel_fd = self.sentinel_fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:  # pragma: no cover - already closed
                pass


# --------------------------------------------------------------------------
# Adapters
# --------------------------------------------------------------------------


class AgentAdapter:
    """The three-call contract, and the seal on what may call itself real."""

    #: Overridden to True by the one sealed real adapter in this module. A
    #: class defined anywhere else that carries True is refused at definition
    #: time -- the type boundary the fake cannot cross.
    is_real: bool = False

    def __init_subclass__(cls, seal: Any = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.is_real is True:
            #: ADMISSION IS BY OBJECT, NEVER BY NAME. This gate used to read
            #: `cls.__module__ != __name__`, which is a string comparison
            #: against a value a class body may simply set: one added line,
            #: `__module__ = "lib.candidate_agent_adapter"`, admitted a class
            #: defined in any file on the machine, and it then minted qualifying
            #: `real` agent-mode evidence with no process and no provider behind
            #: it. `_ADAPTER_SEAL_TOKEN` is module-private and passed as a class
            #: keyword by the one real adapter below, so admission needs an
            #: OBJECT no outside caller holds rather than a name it can type.
            if seal is not _ADAPTER_SEAL_TOKEN:
                raise AdapterRefusal(
                    "adapter-realness-forged",
                    f"{cls.__module__}.{cls.__qualname__} declares is_real=True "
                    f"without the module-private seal; only an adapter sealed "
                    f"into {__name__} may claim to execute real agent sessions, "
                    f"and no name or module string can stand in for the seal",
                )
            #: The CLASS, not its name: two classes can share a qualname, and
            #: only one of them is this file's.
            _SEALED_REAL_ADAPTERS.add(cls)
        elif seal is _ADAPTER_SEAL_TOKEN:
            raise AdapterRefusal(
                "adapter-realness-forged",
                f"{cls.__module__}.{cls.__qualname__} passes the real-adapter "
                f"seal without declaring is_real; the seal is not a decoration",
            )

    # -- the contract ------------------------------------------------------

    def start(self, request: AgentRequest) -> AgentHandle:  # pragma: no cover - abstract
        raise NotImplementedError

    def wait(
        self, handle: AgentHandle, deadline: Optional[float] = None
    ) -> AgentResult:  # pragma: no cover - abstract
        raise NotImplementedError

    def cancel(
        self,
        handle: AgentHandle,
        grace_seconds: float = DEFAULT_CANCEL_GRACE_SECONDS,
    ) -> AgentResult:  # pragma: no cover - abstract
        raise NotImplementedError

    # -- result construction ----------------------------------------------

    def _result(self, request: Optional[AgentRequest] = None, **fields: Any) -> AgentResult:
        cls = type(self)
        sealed = any(cls is sealed_class for sealed_class in _SEALED_REAL_ADAPTERS)

        #: `__init_subclass__` sees the class body and nothing after it, so a
        #: class that acquires `is_real = True` on the next line is invisible to
        #: it. That case is caught here instead of quietly producing a fake
        #: result, because a class asserting realness it does not have is a
        #: defect a caller must be told about, not routed around.
        if cls.is_real is True and not sealed:
            raise AdapterRefusal(
                "adapter-realness-forged",
                f"{cls.__module__}.{cls.__qualname__} declares is_real=True but is "
                f"not one of the adapters sealed into {__name__}; realness is the "
                f"class's identity, not its name or its attributes",
            )

        kind = ADAPTER_KIND_REAL if sealed else ADAPTER_KIND_FAKE
        fields.setdefault("approval_policy_enforcement", self._approval_enforcement(kind, fields))
        fields.setdefault("sandbox_policy_enforcement", self._sandbox_enforcement(kind, fields))
        fields.setdefault("liveness_scope", self._liveness_scope(kind, fields))
        if request is not None:
            fields.setdefault("timeout_seconds", float(request.timeout_seconds))
            #: The directory this run owns, recorded on the result so a later
            #: request's `origin_result_path` can be bound to it.
            fields.setdefault("output_dir", request.output_dir)
        if request is not None and request.session_reference is not None:
            reference = request.session_reference
            fields.setdefault("resumed_session_id", reference.session_id)
            fields.setdefault("resumed_origin_role", reference.origin_role)
            fields.setdefault("resumed_origin_stage", reference.origin_stage)
            fields.setdefault("resumed_origin_provenance", reference.origin_provenance)
            fields.setdefault(
                "resumed_origin_adapter_kind", reference.origin_adapter_kind
            )
            #: WHAT STOOD BEHIND THE CONTINUITY, on the result a checker reads.
            #: `resumed_origin_provenance` says where the reference came from;
            #: this says what was checked before it was handed over, which is
            #: the difference between a session corroborated by the origin
            #: directory's own stream and request file and one taken on the word
            #: of a single self-describing JSON object.
            fields.setdefault(
                "resumed_origin_corroboration",
                tuple(reference.origin_corroboration),
            )

        common = dict(
            schema_version=RESULT_SCHEMA_VERSION,
            request_schema_version=REQUEST_SCHEMA_VERSION,
            adapter_kind=kind,
            adapter_class=cls.__qualname__,
            adapter_module=cls.__module__,
        )
        if kind == ADAPTER_KIND_REAL:
            #: The gate carries the constructing CLASS. `AgentResult` compares it
            #: by identity, so spelling the sealed adapter's name does not open it.
            _REAL_RESULT_GATE.append(cls)
            try:
                return AgentResult(**common, **fields)
            finally:
                _REAL_RESULT_GATE.pop()
        return AgentResult(**common, **fields)

    def _amend(self, result: AgentResult, **fields: Any) -> AgentResult:
        """Add observations to a result this adapter already built.

        Used for exactly one thing: recording on a preserved terminal result
        what a later `cancel()` did. It rebuilds through the same gate the
        original construction went through -- `AgentResult.__post_init__` checks
        the producing class by identity, and a replace() re-runs it -- so an
        amendment is not a second, softer door into the real kind.
        """
        cls = type(self)
        if result.adapter_kind == ADAPTER_KIND_REAL:
            _REAL_RESULT_GATE.append(cls)
            try:
                return replace(result, **fields)
            finally:
                _REAL_RESULT_GATE.pop()
        return replace(result, **fields)

    @staticmethod
    def _approval_enforcement(kind: str, fields: Dict[str, Any]) -> str:
        """Approvals are never an option on the host's exec interface.

        So the honest recording is "this adapter emitted no option that bypasses
        approvals" -- a statement about this module -- and never "the host was
        observed running under this approval policy", which nothing here can see.
        """
        if kind != ADAPTER_KIND_REAL or not fields.get("argv"):
            return ENFORCEMENT_NONE
        return ENFORCEMENT_DECLARED

    @staticmethod
    def _sandbox_enforcement(kind: str, fields: Dict[str, Any]) -> str:
        """The sandbox IS a start option, and is absent from resume's option list."""
        argv = tuple(fields.get("argv") or ())
        if kind != ADAPTER_KIND_REAL or not argv:
            return ENFORCEMENT_NONE
        return ENFORCEMENT_ARGV if "--sandbox" in argv else ENFORCEMENT_INHERITED

    @staticmethod
    def _liveness_scope(kind: str, fields: Dict[str, Any]) -> str:
        """Which processes this result's liveness fields were derived from.

        A run that launched nothing -- every fake result, and a real one blocked
        before `Popen` -- looked at no processes at all, and saying
        `process-group+descendants` there would claim a search that never ran.
        """
        if kind != ADAPTER_KIND_REAL or not fields.get("argv"):
            return LIVENESS_SCOPE_NONE
        return LIVENESS_SCOPE_GROUP_AND_DESCENDANTS

    def _require_own_handle(self, handle: AgentHandle) -> None:
        """Refuse a handle this adapter did not start.

        Otherwise the real adapter's `cancel()` accepts a handle the FAKE
        adapter created -- there is no process on it, so nothing fails -- and
        stamps `adapter_kind: real` on a result for a run the real adapter never
        performed. The status is `cancelled` and so cannot qualify, but the
        label is still a lie, and §5's sentence is about what a fake's work can
        ever be labelled, not only about what can pass.

        The check is the ADAPTER OBJECT, by identity. It used to compare the
        `adapter_class`/`adapter_module` strings carried on `AgentHandle` --
        which is a mutable dataclass, so two assignments relabelled a fake's
        handle as the real adapter's and the real adapter then reported on a run
        it never performed. Identity also refuses a second INSTANCE of the same
        class, which matters for the fake: its scripted exit code and events
        live on the instance, so another instance reporting on this run would
        describe a run that did not happen.
        """
        cls = type(self)
        if handle.adapter is not self:
            raise AdapterRefusal(
                "handle-adapter-mismatch",
                f"this handle was started by "
                f"{handle.adapter_module}.{handle.adapter_class}; "
                f"{cls.__module__}.{cls.__qualname__} may not report on its run",
            )

    @staticmethod
    def _final_output_facts(final_output_path: str) -> Dict[str, Any]:
        """Size and mtime of the final message as this result was written.

        The qualification floor only asks whether the file EXISTS, and existence
        alone cannot distinguish this run's output from a previous attempt's in
        the same orchestrator-owned directory. `start()` deletes the stale copy;
        these two fields let a checker bind the bytes it hashes to this run's own
        interval instead of taking the deletion on trust.
        """
        try:
            stat = Path(final_output_path).stat()
        except OSError:
            return {"final_output_bytes": None, "final_output_modified_at": None}
        return {
            "final_output_bytes": stat.st_size,
            "final_output_modified_at": _iso(stat.st_mtime),
        }

    # -- attempts on disk ---------------------------------------------------

    #: Everything an attempt authors in its own output directory. A rerun into
    #: the same directory would overwrite or shadow each of these.
    ATTEMPT_ARTIFACT_NAMES = (
        REQUEST_FILE_NAME,
        RESULT_FILE_NAME,
        JSONL_NAME,
        STDERR_NAME,
        FINAL_OUTPUT_NAME,
        ACTION_REQUIRED_FILE_NAME,
        FAKE_MARKER_FILE_NAME,
    )

    @staticmethod
    def _attempt_index(path: Path) -> int:
        try:
            return int(path.name[len(ATTEMPT_DIR_PREFIX):])
        except ValueError:
            return 0

    def _existing_attempts(self, output_dir: Path) -> Tuple[str, ...]:
        try:
            found = [
                child
                for child in output_dir.iterdir()
                if child.is_dir() and child.name.startswith(ATTEMPT_DIR_PREFIX)
            ]
        except OSError:
            return ()
        return tuple(str(child) for child in sorted(found, key=self._attempt_index))

    def _rotate_prior_attempt(self, output_dir: Path) -> Tuple[str, ...]:
        """Move a previous attempt's artifacts into `attempt-<n>/` and name them.

        THE RERUN IS THE ANTICIPATED FLOW, NOT AN EDGE CASE. ACTION REQUIRED ->
        fix the host -> `--retry <the same agent-request.json>` replays into
        exactly this directory, and §6 requires a stronger attempt be "retained
        alongside the earlier attempt, never suppressed as a duplicate". What
        the adapter did instead was `unlink` the previous result, blocker and
        final message on the way in: the failed attempt whose rerun is the
        entire reason a human is reading this directory was the one thing the
        directory no longer contained, and the timed-out run's partial JSONL was
        truncated to zero by the next `open(..., "wb")`.

        Moving rather than deleting keeps both attempts readable, and moving the
        whole set (request, result, raw streams, blocker, marker) keeps each
        attempt self-describing. The manifest beside them records where they
        were written, because the paths INSIDE a rotated result name this
        directory as it stood during that attempt -- that is what the run
        recorded and it is not rewritten here; the bytes are in the attempt
        directory and the manifest says so.
        """
        occupied = [
            name
            for name in self.ATTEMPT_ARTIFACT_NAMES
            if (output_dir / name).exists()
        ]
        if not occupied:
            return self._existing_attempts(output_dir)

        index = 1
        while (output_dir / f"{ATTEMPT_DIR_PREFIX}{index}").exists():
            index += 1
        attempt_dir = output_dir / f"{ATTEMPT_DIR_PREFIX}{index}"
        attempt_dir.mkdir(parents=True)
        for name in occupied:
            os.replace(str(output_dir / name), str(attempt_dir / name))
        (attempt_dir / ATTEMPT_MANIFEST_NAME).write_text(
            json.dumps(
                {
                    "schema_version": ATTEMPT_SCHEMA_VERSION,
                    "attempt_index": index,
                    "rotated_at": _iso(time.time()),
                    "original_output_dir": str(output_dir),
                    "files": sorted(occupied),
                    "note": (
                        "a later attempt reused this output directory; these are "
                        "the earlier attempt's own artifacts, moved here intact. "
                        "Paths recorded inside them name the output directory as "
                        "it stood during that attempt -- the bytes are here."
                    ),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        return self._existing_attempts(output_dir)

    # -- evidence on disk ---------------------------------------------------

    def _record(self, result: AgentResult, output_dir: str) -> AgentResult:
        """Write the result beside the raw output it describes.

        Every §5 reader downstream of this module arrives after the process that
        held the result object is gone. Without this file, an evidence directory
        produced by a fake and one produced by a real run contain the same four
        orchestrator-named filenames and nothing that says which is which.
        """
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / RESULT_FILE_NAME).write_text(
            json.dumps(result.to_json_dict(), indent=2, sort_keys=True) + "\n"
        )
        return result

    # -- the one critical section -------------------------------------------

    def _commit_terminal(self, handle: AgentHandle, build, memoise: bool = True):
        """Read, build, store and record a terminal result -- atomically.

        THE FOUR STEPS ARE ONE DECISION. `wait()` and `cancel()` run on
        different threads whenever an orchestrator cuts a stage short, and each
        of them used to read `handle.terminal_result`, build a result, store it
        and write `agent-result.json` with nothing serialising the sequence. The
        interleaving that costs a release claim is short: `cancel()` reads
        `terminal_result` as None, builds and records `cancelled`; `_finish`,
        already past its own read, then stores and records `completed` over it.
        The call that returned `cancelled` left a qualifying PASS on disk with
        no cancel field anywhere in it.

        Under this lock the loser of the race sees the winner's result and
        YIELDS to it rather than replacing it: the run reached one outcome, and
        whichever call observed it first is the one that wrote it down. What the
        loser must never do is overwrite -- `cancel()` amends a preserved result
        with what the cancel observed (see its own body), and the qualification
        floor then refuses any result carrying `cancel_requested_at`, so neither
        order can produce a cancelled run that still qualifies.

        `memoise=False` is the timeout path: a timed-out run is still
        cancellable, so its result is written but not stored as terminal.
        """
        with handle.lock:
            existing = handle.terminal_result
            if existing is not None:
                return existing
            result = build()
            if memoise:
                handle.terminal_result = result
            return self._record(result, handle.request.output_dir)

    # -- the liveness sentinel ----------------------------------------------

    @staticmethod
    def _inherited_fd_survivor(handle: AgentHandle) -> Optional[bool]:
        """Is any process that inherited this run's descriptors still alive?

        The ppid walk cannot answer this once the child is gone -- the kernel
        reparents its children to init at the moment it exits, not when it is
        reaped, so a helper detached in the run's last milliseconds belongs to
        init before any census can attribute it. This reader does not attribute
        anything. `start()` gave the child one extra inherited descriptor and
        kept the other end; every descendant that inherited it holds it open
        until it exits. A write into it either raises EPIPE, which is proof that
        every holder is gone, or succeeds, which is proof one is not.

        It cannot name the survivor -- there is no pid in an EPIPE -- and that
        is the honest shape of the answer: the result records that something
        this run started outlived it, and `liveness_scope` says which readers
        were behind that.

        `None` when there is no sentinel to ask, which the result records as
        "this reader did not run" rather than as a clean answer.
        """
        fd = handle.sentinel_fd
        if fd is None:
            return None
        try:
            os.write(fd, _SENTINEL_PROBE_BYTE)
        except BrokenPipeError:
            #: Every holder has exited. Nothing left to ask, so the descriptor
            #: goes back rather than being carried for the life of the handle.
            handle.close_sentinel()
            return False
        except OSError:  # pragma: no cover - the descriptor is unusable
            handle.close_sentinel()
            return None
        return True


# --------------------------------------------------------------------------
# Argv construction -- the part Argus's receipts pin down
# --------------------------------------------------------------------------


def resolve_executable(request: AgentRequest) -> str:
    """Explicit configuration first, then PATH. Never a guess.

    §5: "resolved from explicit configuration or PATH, never a baked-in Mac
    path". There is no third branch and no literal to fall back to; when
    neither resolves, the caller gets a named ACTION REQUIRED state rather than
    a command line built around a hope.

    THE SECOND CONFIGURATION SOURCE, AND WHY IT IS NOT A GUESS (talos-t71,
    2026-09-12, Mike-directed). On Mike's Mac the Codex CLI IS installed and
    working -- `codex-cli 0.153.4`, the exact build A178's preflight receipted
    -- but it ships inside Codex desktop's own plugin directory and is never
    linked onto PATH. So bare-name resolution succeeds inside Codex desktop's
    process environment, where A178 measured it, and fails from every other
    shell on the same machine. Both halves of that were live in the survey and
    neither reader had it whole.

    The cure is NOT to widen the search: "this adapter refuses to guess an
    install location" is a deliberate choice and it stands, because a guessed
    path is how a rehearsal ends up driving some other build than the one the
    operator meant. `TROPO_CODEX_EXECUTABLE` is explicit configuration in the
    §5 sense -- a human names the binary once -- and it sits between the
    request and PATH so a per-request value still wins.

    IT NEVER FALLS THROUGH. A variable that is set but wrong REFUSES; it does
    not quietly try PATH next. Silent fallback is how a misconfigured operator
    gets a run against an unintended binary and a green receipt for it, which
    is this studio's most expensive defect family wearing a config hat.
    """
    if request.executable:
        candidate = Path(request.executable)
        if candidate.is_absolute() or os.sep in request.executable:
            if not candidate.exists():
                raise AdapterRefusal(
                    REASON_ADAPTER_MISSING,
                    f"configured executable does not exist: {request.executable}",
                )
            if not os.access(str(candidate), os.X_OK):
                raise AdapterRefusal(
                    REASON_ADAPTER_NOT_EXECUTABLE,
                    f"configured executable is not executable by this user: "
                    f"{request.executable}",
                )
            return str(candidate.resolve())
        found = shutil.which(request.executable)
        if not found:
            raise AdapterRefusal(
                REASON_ADAPTER_MISSING,
                f"configured executable {request.executable!r} is not on PATH",
            )
        return found

    configured = (os.environ.get(ENV_EXECUTABLE) or "").strip()
    if configured:
        candidate = Path(configured)
        if not candidate.is_absolute():
            raise AdapterRefusal(
                REASON_ADAPTER_MISSING,
                f"{ENV_EXECUTABLE} is set to {configured!r}, which is not an "
                f"absolute path. Set it to the full path of the agent binary, "
                f"or unset it to fall back to {EXECUTABLE_NAME!r} on PATH.",
            )
        if not candidate.exists():
            raise AdapterRefusal(
                REASON_ADAPTER_MISSING,
                f"{ENV_EXECUTABLE} is set to {configured!r} and no file is "
                f"there. Nothing was run. Fix the value or unset it; this "
                f"adapter will not silently fall back to PATH when you have "
                f"told it which binary to use.",
            )
        if not os.access(str(candidate), os.X_OK):
            raise AdapterRefusal(
                REASON_ADAPTER_NOT_EXECUTABLE,
                f"{ENV_EXECUTABLE} names {configured}, which exists but is not "
                f"executable by this user.",
            )
        return str(candidate.resolve())

    found = shutil.which(EXECUTABLE_NAME)
    if not found:
        raise AdapterRefusal(
            REASON_ADAPTER_MISSING,
            f"no executable configured and {EXECUTABLE_NAME!r} is not on PATH. "
            f"This adapter refuses to guess an install location. Two ways "
            f"forward: name the binary for every run by exporting "
            f"{ENV_EXECUTABLE}=/full/path/to/{EXECUTABLE_NAME}, or set "
            f"`executable` on the individual AgentRequest. To find it on a Mac "
            f"where Codex desktop is installed but its CLI is not on PATH, the "
            f"binary is usually at "
            f"~/.codex/plugins/.plugin-appserver/{EXECUTABLE_NAME} — confirm "
            f"with `<that path> --version` before exporting it.",
        )
    if not os.access(found, os.X_OK):
        raise AdapterRefusal(
            REASON_ADAPTER_NOT_EXECUTABLE,
            f"{found} is on PATH but is not executable by this user",
        )
    return found


def build_start_argv(request: AgentRequest, executable: str, final_output_path: str) -> Tuple[str, ...]:
    """A fresh non-interactive run, prompt on stdin.

    Shape from the A178 `codex exec --help` receipt. `--cd` sets the agent's
    working root and `--sandbox` its policy, both of which ARE start options.
    """
    argv: List[str] = [
        executable,
        "exec",
        "--json",
        "--model",
        request.model,
        "--cd",
        request.fixture_root,
        "--sandbox",
        request.sandbox_policy,
        "--skip-git-repo-check",
    ]
    if request.ephemeral:
        argv.append("--ephemeral")
    argv.extend(["-o", final_output_path, STDIN_PROMPT_MARKER])
    return _guard_argv(argv)


def build_resume_argv(request: AgentRequest, executable: str, final_output_path: str) -> Tuple[str, ...]:
    """Continue a persisted session by its recorded id.

    Shape from the A178 `codex exec resume --help` receipt, and the asymmetry
    matters: resume's option list does NOT include `--cd` or `--sandbox`, so the
    working directory is set on the subprocess instead and the sandbox policy is
    the one the resumed session already carries. The session id is a positional
    argument BEFORE the stdin-prompt marker. The host's "resume whatever was
    most recent" shortcut is never used -- §5 requires the recorded per-role id.
    """
    if request.session_reference is None:
        raise AdapterRefusal(
            "resume-without-session",
            f"a resume invocation needs the session reference produced by an "
            f"earlier stage of role {request.role!r}",
        )
    argv: List[str] = [
        executable,
        "exec",
        "resume",
        "--json",
        "--model",
        request.model,
        "--skip-git-repo-check",
        "-o",
        final_output_path,
        request.session_reference.session_id,
        STDIN_PROMPT_MARKER,
    ]
    return _guard_argv(argv)


def build_argv(request: AgentRequest, executable: str, final_output_path: str) -> Tuple[str, ...]:
    """Pick the shape the stage requires. Fresh-process stages never resume."""
    if request.session_reference is not None and not request.needs_fresh_process:
        return build_resume_argv(request, executable, final_output_path)
    return build_start_argv(request, executable, final_output_path)


def invocation_kind(request: AgentRequest) -> str:
    if request.session_reference is not None and not request.needs_fresh_process:
        return "resume"
    return "start"


# --------------------------------------------------------------------------
# JSONL reading
# --------------------------------------------------------------------------


def _iter_events(jsonl_path: Path) -> Iterable[Dict[str, Any]]:
    """Parse what is on disk, including a stream cut off mid-line.

    A cancelled or timed-out run leaves a partial file, and §5 requires the
    partial output be retained and readable -- so an unparseable trailing line
    is expected, not an error.
    """
    try:
        text = jsonl_path.read_text(errors="replace")
    except OSError:
        return []
    events: List[Dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def _event_type(event: Dict[str, Any]) -> str:
    for key in ("type", "kind"):
        value = event.get(key)
        if isinstance(value, str):
            return value
    inner = event.get("msg")
    if isinstance(inner, dict):
        value = inner.get("type")
        if isinstance(value, str):
            return value
    return "<untyped>"


def _plausible_session_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value.strip() == value
        and 0 < len(value) <= 200
        and not value.startswith("-")
        and not any(ch.isspace() for ch in value)
    )


def scan_session_id(jsonl_path: Path) -> Tuple[Optional[str], Optional[str], int]:
    """(session_id, where it came from, event count), read out of the stream.

    The "where" is the point. This module has never seen the host's real event
    names, so it probes a closed set of key spellings and RECORDS the one that
    matched -- `<event-type>.<key>` or `<event-type>.<container>.<key>` -- which
    turns the first authorized host run into the evidence that settles the true
    name, instead of a claim this machine cannot make.
    """
    events = list(_iter_events(jsonl_path))
    for event in events:
        etype = _event_type(event)
        #: The bare `id` spelling is accepted only where the event's own type
        #: says the event is about a session, so `{"type": "session.created",
        #: "id": ...}` is read and a message or tool-call id is not.
        keys = SESSION_ID_KEYS + (BARE_ID_KEYS if _names_a_session(etype) else ())
        for key in keys:
            if key in event and _plausible_session_id(event[key]):
                return event[key], f"{etype}.{key}", len(events)
        for container in SESSION_ID_CONTAINERS:
            nested = event.get(container)
            if not isinstance(nested, dict):
                continue
            nested_keys = SESSION_ID_KEYS + (
                BARE_ID_KEYS
                if (_names_a_session(etype) or _names_a_session(container))
                else ()
            )
            for key in nested_keys:
                if key in nested and _plausible_session_id(nested[key]):
                    return nested[key], f"{etype}.{container}.{key}", len(events)
    return None, None, len(events)


def _names_a_session(label: str) -> bool:
    """Does this event type (or container name) say it is about a session?"""
    lowered = label.lower()
    return any(marker in lowered for marker in BARE_ID_EVENT_MARKERS)


def scan_event_key_census(
    jsonl_path: Path, limit: int = SESSION_CENSUS_EVENT_LIMIT
) -> Tuple[str, ...]:
    """What the first few events ACTUALLY carried, as `<type>:<key>` names.

    This exists because of one asymmetry in the evidence: when the id probe
    finds nothing, the result says `no-session-id-published`, and that sentence
    is true of a host that publishes no id AND of this module having probed the
    wrong spelling. Those need different fixes and the first authorized host run
    is an expensive place to learn which one it was. So a miss records the
    stream's real key names beside the refusal, and Argus reads what the host
    published rather than re-running to find out.

    Values are never recorded -- only key names -- because a transcript's values
    are the agent's own words and this is a diagnostic, not a copy of the run.
    """
    census: List[str] = []
    for event in list(_iter_events(jsonl_path))[: max(0, int(limit))]:
        etype = _event_type(event)
        for key, value in event.items():
            if len(census) >= SESSION_CENSUS_KEY_LIMIT:
                return tuple(census)
            entry = f"{etype}:{key}"
            if entry not in census:
                census.append(entry)
            if isinstance(value, dict):
                for nested_key in value:
                    if len(census) >= SESSION_CENSUS_KEY_LIMIT:
                        return tuple(census)
                    nested_entry = f"{etype}:{key}.{nested_key}"
                    if nested_entry not in census:
                        census.append(nested_entry)
    return tuple(census)


def observe_stream(
    jsonl_path: Path,
) -> Tuple[Optional[str], Optional[str], int, Tuple[str, ...]]:
    """(session id, where it came from, event count, key census on a miss).

    One call for every result builder in this module, so a refusal is
    diagnosable from every terminal state and not only from the happy one.
    """
    session_id, source, count = scan_session_id(jsonl_path)
    census = () if session_id else scan_event_key_census(jsonl_path)
    return session_id, source, count, census


# --------------------------------------------------------------------------
# The real adapter
# --------------------------------------------------------------------------


class CodexAgentAdapter(AgentAdapter, seal=_ADAPTER_SEAL_TOKEN):
    """Runs the configured non-interactive agent CLI as a real child process.

    Sealed to this module (see `AgentAdapter.__init_subclass__`), so this is the
    only class whose results can ever read as qualifying agent-mode evidence.
    """

    is_real = True

    # -- start -------------------------------------------------------------

    def start(self, request: AgentRequest) -> AgentHandle:
        if not isinstance(request, AgentRequest):
            raise AdapterRefusal("request-type", "start() takes an AgentRequest")

        #: §5: a fake "can never emit qualifying agent-mode evidence". A fake's
        #: result mints a session reference like any other, and a real stage
        #: spending it would record `minted-from-result` continuity -- this
        #: module's label for "witnessed by this process" -- for a session no
        #: agent ever created. Refused here rather than annotated later, because
        #: the resumed id would already be on the command line by then.
        reference = request.session_reference
        if (
            reference is not None
            and reference.origin_adapter_kind != ADAPTER_KIND_REAL
            and not request.needs_fresh_process
        ):
            raise AdapterRefusal(
                "session-origin-not-real",
                f"the session offered for role {request.role!r} was produced by a "
                f"{reference.origin_adapter_kind!r} adapter; a real agent run may "
                f"not continue a session no agent created",
            )

        output_dir = Path(request.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        #: A PREVIOUS ATTEMPT IS MOVED ASIDE, NEVER OVERWRITTEN. The blocker,
        #: result, partial stream and final message of the attempt that made
        #: someone rerun this request are the evidence they are rerunning it
        #: about; the adapter used to unlink them on the way in. Rotation
        #: happens before the first byte of this attempt is written, so nothing
        #: here can half-replace a previous attempt's directory.
        prior_attempts = self._rotate_prior_attempt(output_dir)
        jsonl_path = output_dir / JSONL_NAME
        stderr_path = output_dir / STDERR_NAME
        final_output_path = output_dir / FINAL_OUTPUT_NAME
        request_file_path = output_dir / REQUEST_FILE_NAME
        request_file_path.write_text(
            json.dumps(request.to_json_dict(), indent=2, sort_keys=True) + "\n"
        )

        started_epoch = time.time()

        try:
            executable = resolve_executable(request)
            environment = prepare_codex_environment(request)
        except (AdapterRefusal, OSError) as refusal:
            if isinstance(refusal, OSError):
                refusal = AdapterRefusal(REASON_EXECUTION_REFUSED,
                                         "cannot prepare private agent configuration: "
                                         f"{refusal.strerror or type(refusal).__name__}; "
                                         "check temporary-directory permissions before retrying")
            if refusal.reason in ACTION_REQUIRED_REASONS:
                return self._action_required_handle(
                    request=request,
                    reason=refusal.reason,
                    summary=refusal.message,
                    started_epoch=started_epoch,
                    jsonl_path=jsonl_path,
                    stderr_path=stderr_path,
                    final_output_path=final_output_path,
                    request_file_path=request_file_path,
                    argv=(),
                    executable=None,
                    prior_attempts=prior_attempts,
                )
            raise

        argv = build_argv(request, executable, str(final_output_path))
        invocation = invocation_kind(request)

        #: The working directory is set on the process for BOTH shapes. On a
        #: start it agrees with `--cd`; on a resume it is the only statement of
        #: the working root, because resume has no `--cd` option.
        cwd = request.fixture_root

        jsonl_handle = open(jsonl_path, "wb")
        stderr_handle = open(stderr_path, "wb")
        prompt_handle = open(request.prompt_path, "rb")
        #: THE LIVENESS SENTINEL. One pipe: the child inherits the READ end and
        #: this process keeps the WRITE end. Nothing is ever read from it and
        #: the child is never told it exists -- it is a descriptor, not an
        #: interface -- but every process the run forks inherits it, and it
        #: closes only when that process exits. After the child is gone, a
        #: one-byte write into it raises EPIPE if every holder has exited and
        #: succeeds if one has not.
        #:
        #: This is the only reader that can see a detached helper: `setsid()`
        #: puts it outside the process group and the kernel reparents it to init
        #: at the child's exit, so neither pid reader can attribute it however
        #: often they run. If the pipe cannot be made, the run proceeds without
        #: it and the result records `inherited_fd_survivor: None` rather than a
        #: liveness answer this process did not obtain.
        sentinel_read: Optional[int] = None
        sentinel_write: Optional[int] = None
        try:
            sentinel_read, sentinel_write = os.pipe()
        except OSError:  # pragma: no cover - the process is out of descriptors
            sentinel_read = sentinel_write = None
        try:
            process = subprocess.Popen(
                list(argv),
                cwd=cwd,
                stdin=prompt_handle,
                stdout=jsonl_handle,
                stderr=stderr_handle,
                #: Its own session, therefore its own process group, therefore
                #: `cancel()` can signal the whole tree rather than one pid that
                #: may already have forked.
                start_new_session=True,
                #: The allowlisted environment only (f015c4d91b04): the
                #: operator's harness identity never reaches the candidate's agents.
                env=environment,
                #: The sentinel's read end, at its own number, and nothing else.
                #: `pass_fds` implies `close_fds`, so this is the ONLY descriptor
                #: above stderr the child receives.
                pass_fds=() if sentinel_read is None else (sentinel_read,),
            )
        except OSError as error:
            #: THE FILE IS THERE, THE EXECUTE BIT IS SET, AND THE KERNEL STILL
            #: SAYS NO. `resolve_executable` can only ask `os.access(X_OK)`,
            #: which is true of a shell wrapper with a broken interpreter line,
            #: a text file someone chmod +x'd, and a binary for another
            #: architecture -- all of which reach `execve` and fail there. That
            #: arrived as a raw OSError out of `start()`: a stack trace in the
            #: orchestrator instead of §5's "missing adapter/auth/permission
            #: returns ACTION REQUIRED with a precise request file and resume
            #: command". It is the same human doing the same fix as a missing
            #: CLI, so it is the same kind of answer, carrying the errno and the
            #: path that actually failed.
            #:
            #: No process was launched, so there is nothing for the sentinel to
            #: watch and it is released here rather than carried on a handle
            #: whose result already says `no-process-launched`.
            if sentinel_write is not None:
                try:
                    os.close(sentinel_write)
                except OSError:  # pragma: no cover
                    pass
                sentinel_write = None
            return self._action_required_handle(
                request=request,
                reason=REASON_ADAPTER_NOT_RUNNABLE,
                summary=(
                    f"{executable} exists and is marked executable, but the "
                    f"kernel refused to run it: {error.strerror or error} "
                    f"(errno {error.errno}). Check that this is the agent CLI "
                    f"for this machine and that its interpreter is installed, "
                    f"then resume."
                ),
                started_epoch=started_epoch,
                jsonl_path=jsonl_path,
                stderr_path=stderr_path,
                final_output_path=final_output_path,
                request_file_path=request_file_path,
                argv=argv,
                executable=executable,
                prior_attempts=prior_attempts,
                errno_code=error.errno,
            )
        finally:
            #: Our copies close immediately; the child holds its own. Every
            #: later read opens the path fresh, so partial output is readable
            #: while the child is still writing.
            jsonl_handle.close()
            stderr_handle.close()
            prompt_handle.close()
            #: AND THIS PROCESS DROPS THE SENTINEL'S READ END. It must: while
            #: this process holds a reader, the write end can never raise EPIPE
            #: and the sentinel would report a survivor for every run forever.
            #: Dropped on the ACTION REQUIRED path too, where nothing was
            #: launched and there is nothing to watch.
            if sentinel_read is not None:
                try:
                    os.close(sentinel_read)
                except OSError:  # pragma: no cover
                    pass
                sentinel_read = None

        try:
            pgid = os.getpgid(process.pid)
        except (OSError, ProcessLookupError):
            pgid = process.pid

        handle = AgentHandle(
            request=request,
            argv=argv,
            invocation=invocation,
            cwd=cwd,
            executable=executable,
            jsonl_path=str(jsonl_path),
            stderr_path=str(stderr_path),
            final_output_path=str(final_output_path),
            request_file_path=str(request_file_path),
            started_epoch=started_epoch,
            started_at=_iso(started_epoch),
            adapter_class=type(self).__qualname__,
            adapter_module=type(self).__module__,
            adapter=self,
            pid=process.pid,
            pgid=pgid,
            process=process,
            prior_attempts=prior_attempts,
            sentinel_fd=sentinel_write,
        )
        self._arm_exit_watcher(handle)
        return handle

    @staticmethod
    def _arm_exit_watcher(handle: AgentHandle) -> None:
        """Block a daemon thread in `process.wait()` so the EXIT TIME is observed.

        §5's bound is a statement about the run, and the only honest way to know
        when a run ended is to be waiting when it does. Polling from `wait()`
        answers a different question -- when the orchestrator next looked --
        which is a fact about the caller's schedule: three identities drained
        serially means a stage that exited at 2.0s against a 0.5s bound and one
        that exited at 0.03s both first get looked at seconds later, and
        `poll()` cannot tell them apart. This thread can: it is parked in
        `waitpid` at the moment the child exits and stamps the epoch it saw.

        Daemon, so it can never hold the interpreter open; and `Popen.wait()` is
        safe to call from several threads (it holds the waitpid lock and
        notices when another thread reaped), which is why `_finish` and
        `_group_settled` may still call it. `exit_code` is stamped BEFORE
        `exit_epoch` because every reader gates on the epoch.
        """
        process = handle.process
        if process is None:
            return

        def _watch() -> None:
            try:
                code = process.wait()
            except (OSError, ValueError):  # pragma: no cover - reaped elsewhere
                code = process.returncode
            handle.exit_code = code
            handle.exit_epoch = time.time()

        thread = threading.Thread(
            target=_watch, name=f"f1-exit-watcher-{process.pid}", daemon=True
        )
        handle.watcher = thread
        thread.start()

    # -- wait --------------------------------------------------------------

    def wait(self, handle: AgentHandle, deadline: Optional[float] = None) -> AgentResult:
        """Watch until the process exits or `deadline` (absolute epoch) passes.

        §5: "`wait` past the deadline yields `timeout` with partial raw paths
        present and readable." A timeout does NOT kill the child here: killing
        lives in `cancel()`, which is one place rather than two, and the
        orchestrator that sees a timeout is the thing that decides whether to
        cancel it or let it finish. The handle stays cancellable either way.

        `deadline` is a real wall-clock epoch, and it can only SHORTEN the
        stage's bound. The request's own `timeout_seconds` is the ceiling: a
        caller passing a later epoch gets the request's bound, because a stage
        that declared 0.5 seconds and then waited 30 did not run under the
        bound it declared, and §6's counterexample row is "timeout ignored".
        When `deadline` is omitted the request's bound is the whole answer, so
        there is no path through this function that polls without one.

        THE BOUND IS JUDGED AGAINST THE CHILD'S OWN EXIT TIME, WHICH IS OBSERVED.
        A watcher thread armed in `start()` is parked in `process.wait()` and
        stamps `exit_epoch` at the moment the child exits, so this function
        compares two facts about the RUN -- when it ended, when its bound fell
        -- and never a fact about the caller. The three readings that follow are
        the whole of it:

          exited at or before the bound   `completed` (or `failed`), however
                                          late the first look was. §5 drains
                                          three identities serially, so being
                                          asked late is the normal case: a 30ms
                                          stage first looked at at 4s passed.

          exited after the bound          `timeout`, carrying the late exit code
                                          as evidence. Nothing is killed -- the
                                          child is already gone -- and the
                                          partial output stays readable. This is
                                          the reading that inference got wrong:
                                          polling first reported a 2.0s run
                                          against a 0.5s bound as a clean pass
                                          because the poll was the only clock.

          still running at the bound      `timeout`, and it is one-way: a run
                                          SEEN running past its bound can never
                                          read as completed afterwards.

        `exit_observed_after_bound` still records the weaker fact -- that the
        LOOK was late -- because it is a fact about the evidence a reader should
        not have to infer, but it decides nothing.
        """
        self._require_own_handle(handle)
        #: Read under the lock: a `cancel()` on another thread may be in the
        #: middle of storing one, and half of a terminal transition is not an
        #: answer.
        with handle.lock:
            if handle.terminal_result is not None:
                return handle.terminal_result
        if handle.process is None:
            raise AdapterRefusal(
                "handle-has-no-process", "this handle never started a process"
            )

        #: The request's bound is a ceiling, not a default: an explicit deadline
        #: can bring the bound forward (an orchestrator cutting a stage short)
        #: and cannot push it back (a stage quietly outliving the timeout it
        #: declared). A non-finite deadline is no deadline and falls back to it.
        bound = handle.deadline_from_request
        deadline = _bounded_deadline(deadline, bound)

        #: A descendant census while the child is ALIVE is the only way a
        #: completed run can report a worker that left the process group: once
        #: the child exits, everything under it is reparented to init and the
        #: ppid walk in `_finish` has nothing to attribute. Taken ON EVERY POLL
        #: TICK, not on a slower cadence of its own: the interval between two
        #: censuses is exactly the window in which a run can fork a helper,
        #: detach it and exit unseen, and this loop is already paying the
        #: latency of a sleep on every pass.
        next_census = 0.0
        while True:
            exit_epoch = handle.exit_epoch
            if exit_epoch is not None:
                #: NO CENSUS HERE, AND DELIBERATELY NOT. A census taken the
                #: moment the poll sees `exit_epoch` can never attribute a
                #: descendant to this run, because the kernel reparents a dying
                #: process's children to init AT EXIT and not at reap -- so by
                #: the time this branch runs the walk from the child's pid is
                #: already empty (measured, not assumed: the round-5 fixer's
                #: scratchpad/f1/fix5/reparent_probe.py). The two readers that
                #: DO work are the per-tick census further down, which runs
                #: while the child is still alive, and the inherited-descriptor
                #: sentinel (`_inherited_fd_survivor`), which names no pid but
                #: proves a holder outlived the child; do not re-add a census
                #: at this point, it is an instrument that cannot see.
                if exit_epoch > deadline:
                    #: It ran past its bound. That the adapter learned it from a
                    #: watcher rather than from a poll is the point: the run is
                    #: late, not the look.
                    if handle.deadline_exceeded_at is None:
                        handle.deadline_exceeded_at = deadline
                    return self._timeout_result(handle)
                if time.time() >= deadline:
                    handle.exit_observed_after_bound = True
                return self._finish(handle, handle.exit_code)
            now = time.time()
            if now >= deadline:
                #: One last chance for the watcher to write down an exit that
                #: landed in the moments before this look. The stamp happens on
                #: another thread, so there is a window -- microseconds wide,
                #: but real -- in which the child has exited and the fact has
                #: not been recorded yet, and a run that finished inside its
                #: bound must not be called late because the observation of its
                #: exit was still in flight. Bounded, like everything here: if
                #: the child is genuinely still running this costs one tick.
                if handle.watcher is not None:
                    handle.watcher.join(_EXIT_STAMP_GRACE_SECONDS)
                    if handle.exit_epoch is not None:
                        continue
                #: Observed still running past the bound. One-way from here.
                if handle.deadline_exceeded_at is None:
                    handle.deadline_exceeded_at = deadline
                return self._timeout_result(handle)
            if now >= next_census:
                self._descendants_alive(handle)
                next_census = now + _DESCENDANT_CENSUS_INTERVAL_SECONDS
            time.sleep(_POLL_INTERVAL_SECONDS)

    # -- cancel ------------------------------------------------------------

    def cancel(
        self,
        handle: AgentHandle,
        grace_seconds: float = DEFAULT_CANCEL_GRACE_SECONDS,
    ) -> AgentResult:
        """Terminate the process GROUP, escalate to kill, keep the partial output.

        §5: "Cancellation terminates the child process group, escalates to kill
        after a short grace, retains partial output and yields cancelled; it
        never returns PASS." The last clause is structural here rather than
        careful: the only result this method CONSTRUCTS carries
        `STATUS_CANCELLED`, so no expression that builds a result in this
        function can evaluate to a pass. It may still hand back a terminal
        result it did not build -- see below -- and that is the opposite defect
        being fixed, not this one being weakened: cancelling cannot turn a run
        into a pass, and it cannot turn a pass into anything else either.

        The group, not the pid, because an agent process spawns tool
        subprocesses and signalling only the parent leaves the grandchildren
        running against the fixture after the adapter has reported it stopped.
        And the group UNCONDITIONALLY, even when the direct child has already
        exited: the shape cancellation exists for is a launcher that forks a
        worker and exits, and signalling only while the direct pid is alive left
        that worker writing inside the fixture under a `cancelled` result that
        said nothing was running.

        What it does NOT do is overwrite a terminal result. `wait()` short
        circuits on one; `cancel()` used to construct a new `cancelled` result
        and store it, so the `finally: cancel(handle)` an orchestrator will
        write turned a completed run into a non-pass and, worse, turned an
        ACTION REQUIRED into a generic cancellation with no named next action --
        §6 requires "a bounded actionable status, never silent success or silent
        waiting", and that is the actionable status being erased by hygiene.

        Preserving the status is not preserving the QUALIFICATION. A preserved
        result records `cancel_applied: False` beside `cancel_requested_at`, and
        the floor raises `cancel-requested-on-this-run` for any result carrying
        a cancel: the run keeps the outcome it really reached and stops being
        usable as agent-mode evidence. See the module docstring for why that is
        the fail-closed direction.
        """
        self._require_own_handle(handle)
        #: Before anything is signalled: a grace that is not a finite number of
        #: seconds is refused, so `cancel()` cannot be turned into the unbounded
        #: wait §6 forbids by passing `inf`, and the handle is left exactly as
        #: it was for a caller that passes a real one next.
        grace_seconds = _bounded_grace(grace_seconds)

        #: THE DESCENDANT CENSUS HAPPENS FIRST, WHILE THE PARENT IS STILL ALIVE.
        #: A worker that called `setsid()` is in its own process group and its
        #: own session: `killpg` cannot reach it, and the instant its parent
        #: dies it is reparented to init, after which no ppid walk can attribute
        #: it to this run at all. Take the census now or never have it.
        self._descendants_alive(handle)

        #: Signal first, decide what to return second. A preserved terminal
        #: result still gets the guarantee that nothing from this run survives.
        requested_epoch = time.time()
        escalated = self._terminate_group(handle, grace_seconds)
        #: ...and then hunt whatever the group signal could not reach, by pid.
        killed = self._hunt_escapees(handle, grace_seconds)
        survivors = group_members_running(handle.pgid)
        descendants = self._descendants_alive(handle)
        still_running = (
            bool(survivors) or bool(descendants) or process_is_running(handle.pid)
        )

        #: EVERYTHING FROM HERE IS ONE DECISION, UNDER THE HANDLE'S LOCK. The
        #: signalling above is safe to interleave with a `wait()` on another
        #: thread -- it changes processes, not evidence -- but reading
        #: `terminal_result`, building a result from it, storing it and writing
        #: `agent-result.json` is not: `_finish` used to do the same four steps
        #: with nothing between them, and the interleaving left a qualifying
        #: PASS on disk for a run whose `cancel()` had already returned
        #: `cancelled`. Whichever call takes the lock first decides; the other
        #: sees the decision. See `_commit_terminal`.
        with handle.lock:
            return self._commit_cancel(
                handle,
                requested_epoch=requested_epoch,
                escalated=escalated,
                survivors=survivors,
                descendants=descendants,
                killed=killed,
                still_running=still_running,
            )

    def _commit_cancel(
        self,
        handle: AgentHandle,
        requested_epoch: float,
        escalated: bool,
        survivors: Tuple[int, ...],
        descendants: Tuple[int, ...],
        killed: Tuple[int, ...],
        still_running: bool,
    ) -> AgentResult:
        preserved = handle.terminal_result
        if preserved is not None:
            #: The recorded outcome stands -- a run that already completed did
            #: not stop completing because the orchestrator tidied up after it,
            #: and an ACTION REQUIRED still names the blocker a human must
            #: clear. But a cancel HAPPENED, the group WAS signalled, and an
            #: evidence directory that shows a clean pass and says nothing about
            #: either is silent about the one thing this call did. So the
            #: preserved result is amended with what the cancel observed and
            #: rewritten, leaving `status`, `exit_code` and `is_pass` untouched.
            amended = self._amend(
                preserved,
                cancel_requested_at=_iso(requested_epoch),
                #: FALSE IS THE WHOLE POINT HERE. The status on this result is
                #: the one the run really reached; the cancel did not produce
                #: it and must not be read as having produced it. The
                #: qualification floor takes it from the other side: a
                #: `cancel_requested_at` on any result raises the
                #: `cancel-requested-on-this-run` gap, so a preserved pass stops
                #: qualifying even though it stays a pass. An orchestrator that
                #: cancels a run it already waited to completion has a bug, and
                #: this is where it becomes visible instead of costing nothing.
                cancel_applied=False,
                cancel_escalated_to_kill=escalated,
                cancel_surviving_group_pids=survivors,
                cancel_killed_pids=killed,
            )
            handle.terminal_result = amended
            #: The run is over and its processes have been signalled; there is
            #: nothing further to ask the sentinel, so the descriptor goes back.
            handle.close_sentinel()
            return self._record(amended, handle.request.output_dir)

        exit_code = handle.exit_code
        session_id, session_source, event_count, census = observe_stream(
            Path(handle.jsonl_path)
        )
        ended_epoch = time.time()

        result = self._result(
            request=handle.request,
            role=handle.request.role,
            stage=handle.request.stage,
            status=STATUS_CANCELLED,
            invocation=handle.invocation,
            model=handle.request.model,
            sandbox_policy=handle.request.sandbox_policy,
            approval_policy=handle.request.approval_policy,
            argv=handle.argv,
            cwd=handle.cwd,
            executable=handle.executable,
            exit_code=exit_code,
            session_id=session_id,
            session_id_source=session_source,
            resumable=False,
            ephemeral=handle.request.ephemeral,
            event_count=event_count,
            jsonl_path=handle.jsonl_path,
            stderr_path=handle.stderr_path,
            final_output_path=handle.final_output_path,
            request_file_path=handle.request_file_path,
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - handle.started_epoch, 3),
            pid=handle.pid,
            pgid=handle.pgid,
            escalated_to_kill=escalated,
            prior_attempts=handle.prior_attempts,
            event_key_census=census,
            deadline_exceeded_at=(
                _iso(handle.deadline_exceeded_at)
                if handle.deadline_exceeded_at is not None
                else None
            ),
            cancel_requested_at=_iso(requested_epoch),
            cancel_applied=True,
            cancel_escalated_to_kill=escalated,
            cancel_surviving_group_pids=survivors,
            cancel_killed_pids=killed,
            #: Asked AFTER the group signal, the grace and the escalation, so
            #: the sentinel reports what survived the cancel rather than what
            #: was running when it started.
            **self._liveness_fields(
                handle, survivors, descendants, also_running=still_running
            ),
            **self._final_output_facts(handle.final_output_path),
        )
        handle.terminal_result = result
        handle.close_sentinel()
        return self._record(result, handle.request.output_dir)

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _descendants_alive(handle: AgentHandle) -> Tuple[int, ...]:
        """Live descendants of this run's child, from one process-table snapshot.

        THREE answers out of one `ps`: which processes are descendants of the
        child RIGHT NOW (the walk), which of the ones this run has EVER been
        seen to have are still alive, and whether the CHILD ITSELF was executing
        at this instant. The second matters because the first stops working the
        moment the child dies -- everything below it is reparented to init --
        and cancellation is precisely the moment the child dies. The third is
        what separates "this run was sampled and nothing was found" from "this
        run was never sampled": without it a result asserts the first while
        meaning the second, and `liveness_scope` cannot tell the reader which.

        A pid this run started could in principle be recycled by an unrelated
        process before the stage ends; over the life of one stage that is remote
        enough to accept, and the failure direction is fail-closed (a live pid
        that is not ours reads as a survivor and costs the run its
        qualification, never the reverse).
        """
        table = process_table()
        live = {
            pid for pid, _ppid, _pgid, state in table if not state.startswith("Z")
        }
        handle.census_count += 1
        if handle.pid is not None and handle.pid in live:
            handle.child_observed_alive = True
        handle.note_descendants(descendants_running(handle.pid, rows=table))
        return tuple(
            pid for pid in handle.known_descendants if pid in live
        )

    def _liveness_fields(
        self,
        handle: AgentHandle,
        survivors: Tuple[int, ...],
        descendants: Tuple[int, ...],
        also_running: bool = False,
    ) -> Dict[str, Any]:
        """Every liveness field on a result, from the three readers together.

        The pid readers answer "who", the sentinel answers "whether", and the
        scope says which of them actually ran. A result built here never claims
        `process-group+descendants` unless at least one reader was in a position
        to answer: a run that was never sampled and whose sentinel could not be
        asked says `process-group+descendants-unobserved`, which the
        qualification floor refuses, rather than reporting an empty pid list as
        though it were a finding.
        """
        sentinel = self._inherited_fd_survivor(handle)
        observed = bool(handle.child_observed_alive)
        if sentinel is None and not observed:
            scope = LIVENESS_SCOPE_UNOBSERVED
        else:
            scope = LIVENESS_SCOPE_GROUP_AND_DESCENDANTS
        return {
            "child_still_running": (
                bool(survivors)
                or bool(descendants)
                or bool(also_running)
                or sentinel is True
            ),
            "surviving_group_pids": survivors,
            "descendants_alive": descendants,
            "descendants_observed": tuple(handle.known_descendants),
            "child_observed_alive": observed,
            "inherited_fd_survivor": sentinel,
            "liveness_scope": scope,
        }

    def _hunt_escapees(self, handle: AgentHandle, grace_seconds: float) -> Tuple[int, ...]:
        """TERM then KILL, by pid, whatever the group signal could not reach.

        §5 makes the group the unit of cancellation, and the group is not the
        whole of what a stage starts: one `setsid()` and a worker is outside
        every signal `killpg` can send while still writing inside the fixture
        the next stage runs in and the verifier hashes. The group signal goes
        first because it is the cheap correct answer for everything that stayed
        in the group; this is the sweep behind it, and the pids it had to signal
        are recorded rather than folded into a silent success.
        """
        group = set(group_members_running(handle.pgid))
        escapees = tuple(
            pid
            for pid in handle.known_descendants
            if pid not in group and pid != handle.pid and process_is_running(pid)
        )
        if not escapees:
            return ()
        for pid in escapees:
            self._signal_pid(pid, signal.SIGTERM)
        grace_deadline = time.time() + max(0.0, float(grace_seconds))
        while time.time() < grace_deadline:
            if not any(process_is_running(pid) for pid in escapees):
                return escapees
            time.sleep(_POLL_INTERVAL_SECONDS)
        for pid in escapees:
            if process_is_running(pid):
                self._signal_pid(pid, signal.SIGKILL)
        reap_deadline = time.time() + KILL_REAP_SECONDS
        while time.time() < reap_deadline:
            if not any(process_is_running(pid) for pid in escapees):
                break
            time.sleep(_POLL_INTERVAL_SECONDS)
        return escapees

    @staticmethod
    def _signal_pid(pid: int, sig: int) -> None:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            #: Already gone, or never ours. Nothing to signal, nothing to
            #: report as an adapter fault -- the liveness answer beside this
            #: says whether it is still running, which is the checkable claim.
            pass

    def _terminate_group(self, handle: AgentHandle, grace_seconds: float) -> bool:
        """TERM the group, wait out the grace, then KILL it. Returns escalated?

        The unit is the GROUP throughout, including the settled check. Waiting
        only on the direct child answers a different question than §5 asks: a
        child that forks a worker into its own group and exits is "settled" by
        that reading while the worker runs on.
        """
        if handle.pgid is None:
            return False
        #: Harmless on an empty group -- `killpg` on a group with no members
        #: raises ESRCH, which `_signal_group` treats as nothing to do -- and
        #: necessary on a group whose direct child is gone but whose forked
        #: worker is not.
        self._signal_group(handle.pgid, signal.SIGTERM)

        grace_deadline = time.time() + max(0.0, float(grace_seconds))
        while time.time() < grace_deadline:
            if self._group_settled(handle):
                return False
            time.sleep(_POLL_INTERVAL_SECONDS)

        if self._group_settled(handle):
            return False

        #: The escalation. A child that ignores TERM -- and an agent CLI that
        #: installs its own handler is entitled to -- stops here, along with
        #: every grandchild it left in the group.
        self._signal_group(handle.pgid, signal.SIGKILL)
        reap_deadline = time.time() + KILL_REAP_SECONDS
        while time.time() < reap_deadline:
            if self._group_settled(handle):
                break
            time.sleep(_POLL_INTERVAL_SECONDS)
        self._group_settled(handle)
        return True

    @staticmethod
    def _group_settled(handle: AgentHandle) -> bool:
        """Nothing from this run is executing any more.

        Reaps the direct child on the way past, because an unreaped zombie is a
        member of the group as far as the process table is concerned and would
        read as a survivor forever.
        """
        if handle.process is not None:
            if handle.process.poll() is None:
                return False
            handle.process.wait()
        return not group_members_running(handle.pgid)

    @staticmethod
    def _signal_group(pgid: int, sig: int) -> None:
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            #: Already gone, or never ours. Either way there is nothing to
            #: signal and nothing to report as an adapter fault.
            pass

    def _timeout_result(self, handle: AgentHandle) -> AgentResult:
        """The bound was missed. Nothing is killed here; `cancel()` owns that.

        Two shapes arrive: a child still running past its bound, and a child
        that ran past its bound and has since exited. The second is the one
        inference used to miss entirely, and it is reported on what was
        OBSERVED -- the real exit time, the real exit code, and nothing alive to
        report as running.
        """
        return self._commit_terminal(
            handle, lambda: self._build_timeout_result(handle), memoise=False
        )

    def _build_timeout_result(self, handle: AgentHandle) -> AgentResult:
        #: Measured to the child's own exit when there was one, so
        #: `elapsed_seconds` answers "how long did the run take" rather than
        #: "how long until someone asked".
        ended_epoch = handle.exit_epoch if handle.exit_epoch is not None else time.time()
        survivors = group_members_running(handle.pgid)
        descendants = self._descendants_alive(handle)
        session_id, session_source, event_count, census = observe_stream(
            Path(handle.jsonl_path)
        )
        result = self._result(
            request=handle.request,
            role=handle.request.role,
            stage=handle.request.stage,
            status=STATUS_TIMEOUT,
            invocation=handle.invocation,
            model=handle.request.model,
            sandbox_policy=handle.request.sandbox_policy,
            approval_policy=handle.request.approval_policy,
            argv=handle.argv,
            cwd=handle.cwd,
            executable=handle.executable,
            #: The late exit code when there is one. A timeout used to record
            #: `None` unconditionally, which is right for a run still in flight
            #: and a deletion of evidence for one that finished late.
            exit_code=handle.exit_code,
            session_id=session_id,
            session_id_source=session_source,
            resumable=False,
            ephemeral=handle.request.ephemeral,
            event_count=event_count,
            jsonl_path=handle.jsonl_path,
            stderr_path=handle.stderr_path,
            final_output_path=handle.final_output_path,
            request_file_path=handle.request_file_path,
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - handle.started_epoch, 3),
            pid=handle.pid,
            pgid=handle.pgid,
            escalated_to_kill=None,
            prior_attempts=handle.prior_attempts,
            event_key_census=census,
            deadline_exceeded_at=(
                _iso(handle.deadline_exceeded_at)
                if handle.deadline_exceeded_at is not None
                else None
            ),
            #: OBSERVED, not assumed. A child that outlived its bound and then
            #: exited on its own leaves nothing running, and saying otherwise
            #: would send an orchestrator to kill a process that is not there.
            **self._liveness_fields(
                handle,
                survivors,
                descendants,
                also_running=process_is_running(handle.pid),
            ),
            **self._final_output_facts(handle.final_output_path),
        )
        #: Deliberately NOT memoised on the handle (`_commit_terminal` is called
        #: with `memoise=False`): a timed-out run is still cancellable, and
        #: `cancel()` preserving a stored terminal result would then be unable to
        #: record the kill. The one-way flag on the handle is what keeps the
        #: status honest instead.
        return result

    def _finish(self, handle: AgentHandle, exit_code: Optional[int]) -> AgentResult:
        """The run ended on its own. Terminal, and only if nothing else got there first.

        `_commit_terminal` YIELDS to a result already stored on the handle
        instead of replacing it. That is the fix for the interleaving a
        concurrent `cancel()` produced: this function used to store and record
        unconditionally, so a `cancel()` that had already returned `cancelled`
        was overwritten on disk by a `completed`, `is_pass`,
        `evidence_is_qualifying` result with no cancel field in it at all. The
        two calls now agree, in both orders: either the cancel's result stands
        and this one yields, or this one stands and the cancel AMENDS it with
        `cancel_requested_at` -- which the qualification floor refuses. Neither
        order can leave a qualifying pass behind a cancel.
        """
        return self._commit_terminal(handle, lambda: self._build_finish_result(handle, exit_code))

    def _build_finish_result(
        self, handle: AgentHandle, exit_code: Optional[int]
    ) -> AgentResult:
        assert handle.process is not None
        handle.process.wait()
        if exit_code is None:  # pragma: no cover - the watcher stamps it first
            exit_code = handle.process.returncode
        #: The child's own exit instant, stamped by the watcher thread, so
        #: `ended_at` and `elapsed_seconds` describe the run and not the moment
        #: the orchestrator got round to reading it.
        ended_epoch = handle.exit_epoch if handle.exit_epoch is not None else time.time()
        session_id, session_source, event_count, census = observe_stream(
            Path(handle.jsonl_path)
        )

        #: THE DIRECT CHILD EXITING IS NOT THE WORK STOPPING. `cancel()` learned
        #: to read the group; this path used to assert `child_still_running=False`
        #: without ever asking, so a launcher-shaped agent that forks a worker
        #: into the same group and exits 0 was recorded as a clean qualifying
        #: pass while the worker kept writing inside the fixture the next stage
        #: runs in and the independent verifier hashes. Reaped first (above), so
        #: the direct child's own zombie is not counted as a survivor. The
        #: descendant answer covers the same escape one `setsid()` further out.
        survivors = group_members_running(handle.pgid)
        descendants = self._descendants_alive(handle)

        stderr_text = ""
        try:
            stderr_text = Path(handle.stderr_path).read_text(errors="replace")
        except OSError:
            pass

        status = STATUS_COMPLETED if exit_code == 0 else STATUS_FAILED
        action_required: Optional[Dict[str, Any]] = None

        #: A run whose bound was already spent when a `wait()` looked at it does
        #: not become a completed run by exiting afterwards. §5's bound and §6's
        #: "a reply arriving after the bound ... cannot retroactively flip the
        #: completed report" are the same rule read from two ends. The late exit
        #: code is still recorded -- it is evidence -- but the status stays
        #: `timeout`, so `is_pass` and `evidence_is_qualifying` stay false.
        late = handle.deadline_exceeded_at is not None

        #: §5's "missing adapter/auth/permission returns ACTION REQUIRED". A
        #: process that exits nonzero having published no event and no session
        #: is the observable shape of a CLI that refused before it began --
        #: unauthenticated, unpermitted, or not configured. The adapter states
        #: that observation and asks a human; it does not diagnose the cause it
        #: cannot see, and it does not report it as a plain failed run, because
        #: a failed run is evidence about the candidate and this is not.
        if exit_code != 0 and event_count == 0 and session_id is None:
            action_required = self._write_action_required(
                request=handle.request,
                reason=REASON_EXECUTION_REFUSED,
                summary=(
                    f"{handle.executable} exited {exit_code} without publishing a "
                    f"single event or session id; the run never started. Check "
                    f"authentication and permission for this host and model, then "
                    f"resume."
                ),
                request_file_path=Path(handle.request_file_path),
                output_dir=Path(handle.request.output_dir),
                executable=handle.executable,
                stderr_excerpt=stderr_text[-2000:],
            )
            status = STATUS_ACTION_REQUIRED

        if late:
            #: ACTION REQUIRED is left alone: it names a host blocker a human
            #: must clear, and that remains the useful thing to say about a run
            #: that never started, late or not.
            if status in (STATUS_COMPLETED, STATUS_FAILED):
                status = STATUS_TIMEOUT

        resumable = (
            status == STATUS_COMPLETED
            and not handle.request.ephemeral
            and session_id is not None
        )

        result = self._result(
            request=handle.request,
            role=handle.request.role,
            stage=handle.request.stage,
            status=status,
            invocation=handle.invocation,
            model=handle.request.model,
            sandbox_policy=handle.request.sandbox_policy,
            approval_policy=handle.request.approval_policy,
            argv=handle.argv,
            cwd=handle.cwd,
            executable=handle.executable,
            exit_code=exit_code,
            session_id=session_id,
            session_id_source=session_source,
            resumable=resumable,
            ephemeral=handle.request.ephemeral,
            event_count=event_count,
            jsonl_path=handle.jsonl_path,
            stderr_path=handle.stderr_path,
            final_output_path=handle.final_output_path,
            request_file_path=handle.request_file_path,
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - handle.started_epoch, 3),
            pid=handle.pid,
            pgid=handle.pgid,
            escalated_to_kill=None,
            prior_attempts=handle.prior_attempts,
            event_key_census=census,
            deadline_exceeded_at=(
                _iso(handle.deadline_exceeded_at)
                if handle.deadline_exceeded_at is not None
                else None
            ),
            exit_observed_after_bound=handle.exit_observed_after_bound,
            action_required=action_required,
            **self._liveness_fields(handle, survivors, descendants),
            **self._final_output_facts(handle.final_output_path),
        )
        return result

    # -- ACTION REQUIRED ---------------------------------------------------

    def _action_required_handle(
        self,
        request: AgentRequest,
        reason: str,
        summary: str,
        started_epoch: float,
        jsonl_path: Path,
        stderr_path: Path,
        final_output_path: Path,
        request_file_path: Path,
        argv: Tuple[str, ...],
        executable: Optional[str],
        prior_attempts: Tuple[str, ...] = (),
        errno_code: Optional[int] = None,
    ) -> AgentHandle:
        """A handle whose result is already terminal and already actionable.

        `start()` keeps its signature -- the orchestrator does not learn a second
        control flow for "the host is not ready". It starts, waits, and reads
        `action-required` off the result like any other status.
        """
        action = self._write_action_required(
            request=request,
            reason=reason,
            summary=summary,
            request_file_path=request_file_path,
            output_dir=Path(request.output_dir),
            executable=executable,
            stderr_excerpt="",
            errno_code=errno_code,
        )
        ended_epoch = time.time()
        handle = AgentHandle(
            request=request,
            argv=argv,
            invocation=invocation_kind(request),
            cwd=request.fixture_root,
            executable=executable,
            jsonl_path=str(jsonl_path),
            stderr_path=str(stderr_path),
            final_output_path=str(final_output_path),
            request_file_path=str(request_file_path),
            started_epoch=started_epoch,
            started_at=_iso(started_epoch),
            adapter_class=type(self).__qualname__,
            adapter_module=type(self).__module__,
            adapter=self,
            prior_attempts=prior_attempts,
        )
        handle.terminal_result = self._result(
            request=request,
            role=request.role,
            stage=request.stage,
            status=STATUS_ACTION_REQUIRED,
            invocation=handle.invocation,
            model=request.model,
            sandbox_policy=request.sandbox_policy,
            approval_policy=request.approval_policy,
            argv=argv,
            cwd=handle.cwd,
            executable=executable,
            exit_code=None,
            session_id=None,
            session_id_source=None,
            resumable=False,
            ephemeral=request.ephemeral,
            event_count=0,
            jsonl_path=str(jsonl_path),
            stderr_path=str(stderr_path),
            final_output_path=str(final_output_path),
            request_file_path=str(request_file_path),
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - started_epoch, 3),
            prior_attempts=prior_attempts,
            #: NOTHING RAN, whatever argv was built before the refusal. The
            #: not-runnable path records the command line that failed to exec
            #: because it names the file the kernel rejected -- but a policy is
            #: not enforced by an argv that never reached a process, and a
            #: liveness scope cannot describe a search of nothing.
            approval_policy_enforcement=ENFORCEMENT_NONE,
            sandbox_policy_enforcement=ENFORCEMENT_NONE,
            liveness_scope=LIVENESS_SCOPE_NONE,
            action_required=action,
        )
        self._record(handle.terminal_result, request.output_dir)
        return handle

    def _write_action_required(
        self,
        request: AgentRequest,
        reason: str,
        summary: str,
        request_file_path: Path,
        output_dir: Path,
        executable: Optional[str],
        stderr_excerpt: str,
        errno_code: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Write the precise request file and the command that resumes this exact call.

        §5 requires "a precise request file and resume command". Precise means
        the command names THIS request file, so a human who fixes the host
        re-runs the identical invocation rather than reconstructing it -- and
        `main()` below implements the other end, so the command is real.
        """
        if reason not in ACTION_REQUIRED_REASONS:
            raise AdapterRefusal(
                "action-reason-unknown",
                f"{reason!r} is not one of {ACTION_REQUIRED_REASONS}",
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        if not request_file_path.exists():
            request_file_path.write_text(
                json.dumps(request.to_json_dict(), indent=2, sort_keys=True) + "\n"
            )
        resume_argv = [
            sys.executable,
            "-B",
            str(Path(__file__).resolve()),
            "--retry",
            str(request_file_path),
        ]
        action = {
            "schema_version": ACTION_REQUIRED_SCHEMA_VERSION,
            "status": STATUS_ACTION_REQUIRED,
            "reason": reason,
            "summary": summary,
            "role": request.role,
            "stage": request.stage,
            "model": request.model,
            "sandbox_policy": request.sandbox_policy,
            "approval_policy": request.approval_policy,
            "host": os.uname().nodename if hasattr(os, "uname") else "",
            "executable_configured": request.executable,
            "executable_name_searched": EXECUTABLE_NAME,
            #: What the env branch was told, so a human reading an ACTION
            #: REQUIRED record can see whether the variable was unset or set to
            #: something wrong — two different problems with two different cures.
            "executable_env_var": ENV_EXECUTABLE,
            "executable_env_value": os.environ.get(ENV_EXECUTABLE, ""),
            "executable_resolved": executable,
            #: The kernel's own answer when it refused to run the file, so the
            #: human reading this is told WHY the binary that is present and
            #: executable did not start (ENOEXEC, ENOENT on the interpreter,
            #: EACCES) instead of being handed a path and left to guess.
            "errno": errno_code,
            "path_searched": os.environ.get("PATH", ""),
            "request_file": str(request_file_path),
            "resume_command": resume_argv,
            "resume_command_display": shlex.join(resume_argv),
            "stderr_excerpt": stderr_excerpt,
            "written_at": _iso(time.time()),
        }
        (output_dir / ACTION_REQUIRED_FILE_NAME).write_text(
            json.dumps(action, indent=2, sort_keys=True) + "\n"
        )
        return action


# --------------------------------------------------------------------------
# The fake adapter
# --------------------------------------------------------------------------


class FakeAdapter(AgentAdapter):
    """Satisfies the same three calls, writes the same files, proves nothing.

    §5: fake adapters "exercise orchestration tests but can never emit
    qualifying agent-mode evidence". `is_real` is False at the class level and
    cannot be flipped -- `AgentAdapter.__init_subclass__` refuses a subclass
    outside this module that declares realness, and `_result` derives
    `adapter_kind` from the class rather than from an argument, so no call site
    here has a spelling that produces a real result.

    It writes real files to real orchestrator-owned paths because the
    orchestration tests it exists for read those paths back; what it does not do
    is start a process or contact a provider.

    And it SAYS SO ON DISK. The in-memory gate is strong, but a checker arrives
    after the process that held the result: it reads a directory. A fake that
    wrote the same four orchestrator-named files with caller-supplied content
    left that directory indistinguishable from a real run's, whatever the
    constructor defaults happened to be -- any caller can override those. So the
    fake stamps its kind into `agent-result.json`, into its own marker file, and
    into the stderr log a reader tails, and the step-12 checker can refuse any
    evidence directory whose recorded kind is not `real`.
    """

    is_real = False

    def __init__(
        self,
        events: Optional[Sequence[Dict[str, Any]]] = None,
        final_message: str = "fake adapter scripted output\n",
        exit_code: int = 0,
        session_id: str = "fake-session-0000",
    ) -> None:
        self.events = list(events) if events is not None else [
            {"type": "session.scripted", "session_id": session_id},
            {"type": "agent.scripted", "text": "scripted"},
        ]
        self.final_message = final_message
        self.exit_code = exit_code

    def start(self, request: AgentRequest) -> AgentHandle:
        if not isinstance(request, AgentRequest):
            raise AdapterRefusal("request-type", "start() takes an AgentRequest")
        output_dir = Path(request.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        jsonl_path = output_dir / JSONL_NAME
        stderr_path = output_dir / STDERR_NAME
        final_output_path = output_dir / FINAL_OUTPUT_NAME
        request_file_path = output_dir / REQUEST_FILE_NAME

        #: The same attempt rotation the real adapter does, for the same
        #: reason and so that an orchestration test cannot tell them apart: a
        #: replay into one directory must neither inherit the previous
        #: attempt's blocker, result or final message nor destroy them.
        prior_attempts = self._rotate_prior_attempt(output_dir)

        request_file_path.write_text(
            json.dumps(request.to_json_dict(), indent=2, sort_keys=True) + "\n"
        )
        jsonl_path.write_text(
            "".join(json.dumps(event) + "\n" for event in self.events)
        )
        #: The notice goes where a reader looks when output is surprising, and
        #: it is the adapter's own words rather than the caller's script.
        stderr_path.write_text(FAKE_STDERR_NOTICE)
        final_output_path.write_text(self.final_message)
        (output_dir / FAKE_MARKER_FILE_NAME).write_text(
            json.dumps(
                {
                    "schema_version": RESULT_SCHEMA_VERSION,
                    "adapter_kind": ADAPTER_KIND_FAKE,
                    "adapter_class": type(self).__qualname__,
                    "adapter_module": type(self).__module__,
                    "role": request.role,
                    "stage": request.stage,
                    "process_started": False,
                    "provider_contacted": False,
                    "notice": (
                        "scripted orchestration fixture; never qualifying "
                        "agent-mode evidence under F1 §5"
                    ),
                    "written_at": _iso(time.time()),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )

        started_epoch = time.time()
        return AgentHandle(
            request=request,
            #: No process, so no command line. Recording an argv here would be
            #: the first step toward a fake result that reads like a real one.
            argv=(),
            invocation=invocation_kind(request),
            cwd=request.fixture_root,
            executable=None,
            jsonl_path=str(jsonl_path),
            stderr_path=str(stderr_path),
            final_output_path=str(final_output_path),
            request_file_path=str(request_file_path),
            started_epoch=started_epoch,
            started_at=_iso(started_epoch),
            adapter_class=type(self).__qualname__,
            adapter_module=type(self).__module__,
            adapter=self,
            prior_attempts=prior_attempts,
        )

    def wait(self, handle: AgentHandle, deadline: Optional[float] = None) -> AgentResult:
        self._require_own_handle(handle)
        #: The real adapter's critical section, kept here for the same reason
        #: every other rule is: an orchestration test that drives this adapter
        #: from two threads must not be able to observe a shape the real one
        #: cannot produce.
        return self._commit_terminal(handle, lambda: self._build_wait_result(handle))

    def _build_wait_result(self, handle: AgentHandle) -> AgentResult:
        session_id, session_source, event_count, census = observe_stream(
            Path(handle.jsonl_path)
        )
        ended_epoch = time.time()
        result = self._result(
            request=handle.request,
            role=handle.request.role,
            stage=handle.request.stage,
            status=STATUS_COMPLETED if self.exit_code == 0 else STATUS_FAILED,
            invocation=handle.invocation,
            model=handle.request.model,
            sandbox_policy=handle.request.sandbox_policy,
            approval_policy=handle.request.approval_policy,
            argv=handle.argv,
            cwd=handle.cwd,
            executable=None,
            exit_code=self.exit_code,
            session_id=session_id,
            session_id_source=session_source,
            resumable=self.exit_code == 0
            and not handle.request.ephemeral
            and session_id is not None,
            ephemeral=handle.request.ephemeral,
            event_count=event_count,
            jsonl_path=handle.jsonl_path,
            stderr_path=handle.stderr_path,
            final_output_path=handle.final_output_path,
            request_file_path=handle.request_file_path,
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - handle.started_epoch, 3),
            prior_attempts=handle.prior_attempts,
            event_key_census=census,
            **self._final_output_facts(handle.final_output_path),
        )
        return result

    def cancel(
        self,
        handle: AgentHandle,
        grace_seconds: float = DEFAULT_CANCEL_GRACE_SECONDS,
    ) -> AgentResult:
        self._require_own_handle(handle)
        #: The same bound the real adapter enforces: an orchestration test that
        #: passes a nonsense grace must fail here too, or the fake is a softer
        #: contract than the thing it stands in for.
        grace_seconds = _bounded_grace(grace_seconds)
        #: The real adapter's rule, kept here so the two behave the same where
        #: an orchestration test cannot tell them apart: a cancel does not
        #: rewrite a terminal result it did not produce, and it does not stay
        #: silent about having been called either. The STATUS and exit code the
        #: run really reached are preserved untouched; `cancel_applied: False`
        #: says the cancel did not produce them; and the qualification floor
        #: then refuses the result for carrying `cancel_requested_at` at all --
        #: so a fake orchestration test sees exactly the shape §5's sentence
        #: produces on the real adapter, rather than a softer contract that
        #: would let an orchestrator bug pass here and fail there.
        #:
        #: Under the handle's lock for the same reason `_commit_terminal` is:
        #: read, build, store, record is one decision on either adapter.
        requested_epoch = time.time()
        with handle.lock:
            if handle.terminal_result is not None:
                amended = self._amend(
                    handle.terminal_result,
                    cancel_requested_at=_iso(requested_epoch),
                    cancel_applied=False,
                    cancel_escalated_to_kill=False,
                    cancel_surviving_group_pids=(),
                    cancel_killed_pids=(),
                )
                handle.terminal_result = amended
                return self._record(amended, handle.request.output_dir)
            return self._build_fake_cancel_result(handle, requested_epoch)

    def _build_fake_cancel_result(
        self, handle: AgentHandle, requested_epoch: float
    ) -> AgentResult:
        session_id, session_source, event_count, census = observe_stream(
            Path(handle.jsonl_path)
        )
        ended_epoch = time.time()
        result = self._result(
            request=handle.request,
            role=handle.request.role,
            stage=handle.request.stage,
            status=STATUS_CANCELLED,
            invocation=handle.invocation,
            model=handle.request.model,
            sandbox_policy=handle.request.sandbox_policy,
            approval_policy=handle.request.approval_policy,
            argv=handle.argv,
            cwd=handle.cwd,
            executable=None,
            exit_code=None,
            session_id=session_id,
            session_id_source=session_source,
            resumable=False,
            ephemeral=handle.request.ephemeral,
            event_count=event_count,
            jsonl_path=handle.jsonl_path,
            stderr_path=handle.stderr_path,
            final_output_path=handle.final_output_path,
            request_file_path=handle.request_file_path,
            started_at=handle.started_at,
            ended_at=_iso(ended_epoch),
            elapsed_seconds=round(ended_epoch - handle.started_epoch, 3),
            escalated_to_kill=False,
            child_still_running=False,
            prior_attempts=handle.prior_attempts,
            event_key_census=census,
            cancel_requested_at=_iso(requested_epoch),
            cancel_applied=True,
            cancel_escalated_to_kill=False,
            cancel_surviving_group_pids=(),
            **self._final_output_facts(handle.final_output_path),
        )
        handle.terminal_result = result
        return self._record(result, handle.request.output_dir)


# --------------------------------------------------------------------------
# Module-level contract surface
# --------------------------------------------------------------------------

_DEFAULT_ADAPTER = CodexAgentAdapter()


def start(request: AgentRequest, adapter: Optional[AgentAdapter] = None) -> AgentHandle:
    """§5's `start(request) -> handle`."""
    return (adapter or _DEFAULT_ADAPTER).start(request)


def wait(
    handle: AgentHandle,
    deadline: Optional[float] = None,
    adapter: Optional[AgentAdapter] = None,
) -> AgentResult:
    """§5's `wait(handle, deadline) -> result`. `deadline` is an absolute epoch."""
    return (adapter or _DEFAULT_ADAPTER).wait(handle, deadline)


def cancel(
    handle: AgentHandle,
    grace_seconds: float = DEFAULT_CANCEL_GRACE_SECONDS,
    adapter: Optional[AgentAdapter] = None,
) -> AgentResult:
    """§5's `cancel(handle) -> result`. Always cancelled, never a pass."""
    return (adapter or _DEFAULT_ADAPTER).cancel(handle, grace_seconds)


def load_request(path: str) -> AgentRequest:
    """Read back a request file this adapter wrote."""
    return AgentRequest.from_json_dict(json.loads(Path(path).read_text()))


def load_result(path: str) -> Dict[str, Any]:
    """Read back a result file this adapter wrote, AS DATA.

    The step-12 checker reads an evidence DIRECTORY, not a live process, so this
    is how it learns which adapter produced one -- and `adapter_kind` is a field
    it can refuse on.

    Deliberately a dict rather than an `AgentResult`: only a sealed real adapter
    may construct a result that claims the real kind, and a file is not that
    adapter. A loader that returned a typed `real` result would be a second,
    softer door into the gate -- edit the file, load it, and the object agrees.
    So the artifact stays data; `AgentResult.from_json_dict` is available for a
    caller that wants the type, and it refuses the real claim exactly as the
    adapter's own construction path does.

    THE VERDICT IS RE-DERIVED HERE, NOT READ. `evidence_is_qualifying` and
    `qualification_gaps` in the returned mapping are recomputed from the
    recorded fields, overwriting whatever the file says they were. Two reasons,
    and they point the same way: the file is writable -- by a later tool, by a
    candidate agent inside a workspace-write tree -- so a stored `true` is a
    claim rather than a derivation; and the reader that needs the verdict most
    is the one that cannot build an `AgentResult` for a real run, because only a
    sealed adapter may. This is that reader's door, and it is the same function
    the adapter used when it wrote the file.
    """
    payload = json.loads(Path(path).read_text())
    if not isinstance(payload, dict):
        raise AdapterRefusal(
            "result-schema-version", f"{path} does not hold a result object"
        )
    if payload.get("schema_version") != RESULT_SCHEMA_VERSION:
        raise AdapterRefusal(
            "result-schema-version",
            f"this adapter reads {RESULT_SCHEMA_VERSION}, not "
            f"{payload.get('schema_version')!r}",
        )
    #: ...AND THE DIRECTORY IS PART OF THE DERIVATION. A result file is a
    #: self-description: it names its own `output_dir`, its own event count, its
    #: own final-output size. Read alone, every one of those is the file's word
    #: for itself, and a hand-written object in an empty directory read back as
    #: a qualifying real agent run with no process, no provider and no stream
    #: behind it. The reader has the directory in front of it, so it uses it:
    #: the sibling `events.jsonl` must exist, must hold the number of events the
    #: record claims and must still read to the same session id, and
    #: `last-message.txt` must still be the size and mtime the record stamped.
    #: What it could not check, it says, in `corroborated`.
    corroborated, corroboration_gaps = corroboration_report(
        payload, Path(path).parent
    )
    payload["corroborated"] = list(corroborated)
    payload["qualification_gaps"] = list(qualification_gaps_from_record(payload)) + list(
        corroboration_gaps
    )
    payload["evidence_is_qualifying"] = not payload["qualification_gaps"]
    return payload


def corroboration_report(
    record: Dict[str, Any], directory: Path
) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """(what the directory corroborated, the gaps where it did not).

    THE READER'S HALF OF THE FLOOR. `qualification_gaps_from_record` is a pure
    function of the recorded fields, deliberately -- so the verdict cannot move
    when the directory does. This is the other question, and it is the one a
    forged result cannot survive: do the artifacts the observing run would have
    written beside this file actually agree with it?

    Kept separate for that reason. The record-level verdict is what the adapter
    itself computed and what `to_json_dict` writes into the artifact; these gaps
    exist only for a reader that has the directory, and `load_result` is the
    only caller. Absent siblings are gaps, not refusals: a checker's job is to
    say what is missing, and a raise would leave it unable to read the record it
    is refusing on.
    """
    checked: List[str] = []
    gaps: List[str] = []

    events_path = directory / JSONL_NAME
    if not events_path.is_file():
        gaps.append(QUALIFICATION_GAP_EVENTS_UNCORROBORATED)
    else:
        scanned, _source, counted = scan_session_id(events_path)
        claimed_count = record.get("event_count")
        if isinstance(claimed_count, bool) or not isinstance(claimed_count, int):
            gaps.append(QUALIFICATION_GAP_EVENTS_UNCORROBORATED)
        elif counted != claimed_count:
            #: The stream and the record disagree about the same run. Either the
            #: record was edited or the stream was, and a reader cannot tell
            #: which -- so it refuses the evidence rather than picking one.
            gaps.append(QUALIFICATION_GAP_EVENTS_UNCORROBORATED)
        else:
            checked.append(CORROBORATION_EVENTS_COUNT)
        claimed_session = record.get("session_id")
        if claimed_session:
            if scanned == claimed_session:
                checked.append(CORROBORATION_EVENTS_SESSION_ID)
            else:
                gaps.append(QUALIFICATION_GAP_SESSION_UNCORROBORATED)

    final_path = directory / FINAL_OUTPUT_NAME
    claimed_bytes = record.get("final_output_bytes")
    claimed_mtime = record.get("final_output_modified_at")
    if claimed_bytes is None and not claimed_mtime:
        #: The record itself says there was no final message. There is nothing
        #: for the directory to corroborate, and `run-did-not-publish` is
        #: already a record-level gap.
        pass
    else:
        try:
            stat = final_path.stat()
        except OSError:
            gaps.append(QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED)
        else:
            if stat.st_size == claimed_bytes:
                checked.append(CORROBORATION_FINAL_OUTPUT_BYTES)
            else:
                gaps.append(QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED)
            if _iso(stat.st_mtime) == claimed_mtime:
                checked.append(CORROBORATION_FINAL_OUTPUT_MTIME)
            elif QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED not in gaps:
                gaps.append(QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED)
    return tuple(checked), tuple(gaps)


#: Exit codes for the retry entry point, so a shell caller can branch without
#: parsing the JSON on stdout.
_EXIT_BY_STATUS = {
    STATUS_COMPLETED: 0,
    STATUS_FAILED: 1,
    STATUS_ACTION_REQUIRED: 2,
    STATUS_TIMEOUT: 3,
    STATUS_CANCELLED: 4,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """`--retry <request file>`: the other end of the recorded resume command.

    Without this, the "resume command" in an ACTION REQUIRED file would be a
    decoration. With it, the human who installs or authenticates the CLI pastes
    the line the adapter already wrote and gets the same invocation back.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] != "--retry":
        sys.stderr.write(
            f"usage: {Path(__file__).name} --retry <{REQUEST_FILE_NAME}>\n"
        )
        return 64
    request = load_request(args[1])
    handle = start(request)
    result = wait(handle)
    sys.stdout.write(json.dumps(result.to_json_dict(), indent=2, sort_keys=True) + "\n")
    return _EXIT_BY_STATUS.get(result.status, 1)


if __name__ == "__main__":
    raise SystemExit(main())
