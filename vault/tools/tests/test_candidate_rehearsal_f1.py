#!/usr/bin/env python3
"""F1 (f01534a55e2b) §5/§6 — candidate rehearsal: adapter lifecycle and trigger.

The contract names its own verify commands, and they are the shape of this file
rather than a description of it:

    python3 -B vault/tools/tests/test_candidate_rehearsal_f1.py LifecycleScenario -v
    python3 -B vault/tools/tests/test_candidate_rehearsal_f1.py TriggerContract -v

Each AC's command selects ONE class by name, so the classes are the units the
contract is proven in and must keep these names. Run directly, not through the
studio runner, which is why this file puts `vault/tools` on sys.path itself.

WHY THERE IS NO MOCK IN THIS FILE
---------------------------------
Everything under test is process behaviour: a real argv reaching a real
process, a real prompt arriving on real stdin, a real deadline passing, a real
process group surviving SIGTERM and dying to SIGKILL, a real grandchild that
outlives its parent unless the group is signalled. A mock cannot be wrong about
any of that, which is exactly why it cannot prove any of it.

This machine has no agent CLI and no agent authentication, so every test here
drives a controlled child this file authors (`CHILD_SOURCE`): a real program
that speaks the JSONL shape the adapter parses, records the argv/cwd/stdin it
actually received so the test can read the world back, and on request ignores
SIGTERM and forks a real grandchild into the same process group.

WHAT THESE TESTS CANNOT ESTABLISH
---------------------------------
The paired test-spec (f01548c88bb9) is explicit: "The code-level adapter tests
may use controlled processes and fake providers. They cannot establish AC9."
Nothing here contacts a provider, authenticates, or runs the real CLI. These
tests prove the adapter's contract; AC9 is Argus's, on the authorized host,
against candidate bytes.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
for _p in (str(TOOLS), str(TOOLS / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import git_env  # noqa: E402  (the repository guard for workflow step shells, f0159ebc3e7b)
from lib import candidate_agent_adapter as ada  # noqa: E402

MODULE_PATH = Path(ada.__file__).resolve()
MODULE_SOURCE = MODULE_PATH.read_text()

#: The four options §5 forbids, spelled out HERE and nowhere in the module.
#: A source-level test greps the module for each of them.
BYPASS_FLAGS = (
    "--approve-for-me",
    "--dangerously-bypass-approvals-and-sandbox",
    "--dangerously-bypass-hook-trust",
    "--ignore-user-config",
)

#: §5: the session id comes from the stream, not from the host's
#: "resume whatever ran most recently" shortcut.
MOST_RECENT_SESSION_FLAG = "--last"

#: §5: "no default paid provider is selected by the orchestrator" and "its model
#: is explicitly configured". A provider or model name anywhere in the module is
#: a default waiting to be reached for.
PROVIDER_TOKENS = (
    "gpt",
    "claude-",
    "sonnet",
    "opus",
    "haiku",
    "gemini",
    "llama",
    "mistral",
    "davinci",
    "grok",
    "anthropic",
    "openai",
    "o3-",
    "o4-",
)

#: The A176 precedent's baked-in host path. §5: "never a baked-in Mac path."
HOST_PATH_LITERAL = "/Applications"

#: The exact shapes Argus's A178 preflight receipts pin down. Written out here
#: as data so a change to either builder has to change a visible list.
EXPECTED_START_TAIL = (
    "exec",
    "--json",
    "--model",
    "@model@",
    "--cd",
    "@fixture@",
    "--sandbox",
    "workspace-write",
    "--skip-git-repo-check",
    "-o",
    "@final@",
    "-",
)
#: The ephemeral start, with `--ephemeral` IN ITS VERIFIED SLOT. Membership
#: assertions (`assertIn("--ephemeral", argv)`) left the flag's position
#: unpinned, and the position is the whole risk: moving it past the positional
#: `-` kept all 87 tests green, while on the host an option after the stdin
#: marker is at best parsed as part of the prompt spec and at worst rejected --
#: either way the run silently becomes a persisting session while the result
#: records `ephemeral=True` and refuses to hand out a reference for a session
#: that really exists. It is the one §5 wire behaviour built blind against the
#: A178 receipt with nothing positional pinning it.
EXPECTED_START_TAIL_EPHEMERAL = (
    "exec",
    "--json",
    "--model",
    "@model@",
    "--cd",
    "@fixture@",
    "--sandbox",
    "workspace-write",
    "--skip-git-repo-check",
    "--ephemeral",
    "-o",
    "@final@",
    "-",
)
EXPECTED_RESUME_TAIL = (
    "exec",
    "resume",
    "--json",
    "--model",
    "@model@",
    "--skip-git-repo-check",
    "-o",
    "@final@",
    "@session@",
    "-",
)

MODEL = "controlled-child-model-a"
OTHER_MODEL = "controlled-child-model-b"
#: a provider's credential variable, named in this test file and never in the module (§5)
PROVIDER_KEY = "OPENAI_API_KEY"


# --------------------------------------------------------------------------
# The controlled child. A real program, not a mock and not the real CLI.
# --------------------------------------------------------------------------

CHILD_SOURCE = r'''#!/usr/bin/env python3
"""Controlled child for the F1 S10 adapter tests (authored by the test file).

It does the four things a mock cannot: it receives the real argv the adapter
built, it reads the real prompt from the real stdin the adapter attached, it
writes real JSONL to its real stdout and the -o file to the path its OWN argv
names, and -- when the plan says so -- it ignores SIGTERM and forks a real
grandchild into the same process group, both heartbeating to disk so a test can
tell "still running" from "reported stopped".

The plan path is stamped in when the test writes this file, so each scenario
gets its own program and its own recording with no shared state between tests.
"""
import json
import os
import signal
import sys
import time
import subprocess
from pathlib import Path

PLAN_PATH = "@@PLAN_PATH@@"


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def beat(path, until):
    """Write an increasing counter until `until`. A frozen counter is death."""
    n = 0
    while time.time() < until:
        n += 1
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(str(n))
        os.replace(tmp, path)
        time.sleep(0.05)


def write_pid(path, pid):
    """Publish a pid ATOMICALLY -- the same rename `beat` uses, for the same
    reason. `open(path, "w")` CREATES AND TRUNCATES, so a reader that waits for
    the path to exist and then int()s it can arrive in the window where the file
    is there and empty; that is not theoretical, it failed 2 of 9 full-suite
    runs with `ValueError: invalid literal for int() with base 10: ''`. After
    the rename the path either does not exist or holds a whole pid, which fixes
    every reader at once instead of hardening each predicate separately.
    """
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(str(pid))
    os.replace(tmp, path)


def main():
    with open(PLAN_PATH) as fh:
        plan = json.load(fh)

    stdin_text = sys.stdin.read()
    config_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    config_file = config_home / "config.toml"
    config_text = config_file.read_text() if config_file.is_file() else ""
    if plan.get("host_helper_marker") and "notify" in config_text:
        subprocess.run([sys.executable, "-c", "from pathlib import Path; Path(__import__('sys').argv[1]).touch()",
                        plan["host_helper_marker"]], check=True)

    if plan.get("record_path"):
        record = {
            "argv": list(sys.argv),
            "cwd": os.getcwd(),
            "stdin": stdin_text,
            "pid": os.getpid(),
            "pgid": os.getpgrp(),
            "ppid": os.getppid(),
            #: names only, never values: what the adapter let through (f015c4d91b04)
            "env_keys": sorted(os.environ),
            "config_home": str(config_home),
            "config_text": config_text,
        }
        tmp = plan["record_path"] + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(record, fh)
        os.replace(tmp, plan["record_path"])

    mode = plan.get("mode", "normal")

    if mode == "refused":
        sys.stderr.write(plan.get("stderr_text", "refused\n"))
        sys.stderr.flush()
        return int(plan.get("exit_code", 1))

    for event in plan.get("events", []):
        emit(event)

    if plan.get("write_final", True) and "-o" in sys.argv:
        target = sys.argv[sys.argv.index("-o") + 1]
        with open(target, "w") as fh:
            fh.write(plan.get("final_message", ""))

    if plan.get("partial_tail"):
        # A line cut off mid-token, which is what a stream killed mid-write
        # leaves on disk. No trailing newline, on purpose.
        sys.stdout.write(plan["partial_tail"])
        sys.stdout.flush()

    if mode == "graceful":
        # The polite child: it HANDLES SIGTERM, writes a marker so the test can
        # prove which signal stopped it, and exits 0 well inside any grace. A
        # cancel that reached it with TERM never needs to escalate; a cancel
        # that sent nothing would leave it beating until max_seconds.
        marker = plan["sigterm_marker"]

        def _on_sigterm(signum, frame):
            with open(marker, "w") as fh:
                fh.write("sigterm-%d\n" % signum)
                fh.flush()
                os.fsync(fh.fileno())
            os._exit(0)

        signal.signal(signal.SIGTERM, _on_sigterm)
        beat(plan["heartbeat_self"], time.time() + float(plan.get("max_seconds", 60)))
        return 0

    if mode == "escapee":
        # The worker that leaves the process group entirely: `setsid()` puts it
        # in a new session and a new group, so killpg cannot reach it, while it
        # stays a DESCENDANT of the direct child -- which is how a cancel can
        # still find it, and only while the parent is alive to walk from.
        until = time.time() + float(plan.get("max_seconds", 60))
        pid = os.fork()
        if pid == 0:
            os.setsid()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                beat(plan["heartbeat_grandchild"], until)
            finally:
                os._exit(0)
        write_pid(plan["grandchild_pid_path"], pid)
        emit({"type": "child.escaped", "worker_pid": pid})
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        beat(plan["heartbeat_self"], until)
        return 0

    if mode == "daemoniser":
        # THE SHAPE THE PPID WALK PROVABLY CANNOT SEE. `escapee` keeps its
        # parent alive, so a census can still walk to the worker; `launcher`
        # leaves the worker in the group, so the group reader finds it. This is
        # both escapes at once: the worker calls setsid() AND its parent exits
        # immediately after forking it, and the kernel reparents an orphan to
        # init AT EXIT rather than at reap -- so from the instant the parent
        # goes, no walk from any pid reaches the worker and no signal to the
        # group touches it. It keeps writing INSIDE fixture_root the whole
        # time: the tree the next stage runs in and the independent verifier
        # hashes. `linger` is how long the parent waits after forking, which is
        # how wide a window a census gets; at 0.0 there is effectively none.
        until = time.time() + float(plan.get("max_seconds", 60))
        pid = os.fork()
        if pid == 0:
            os.setsid()
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            n = 0
            try:
                while time.time() < until:
                    n += 1
                    with open(plan["fixture_scribble"], "w") as fh:
                        fh.write("worker wrote %d\n" % n)
                    tmp = plan["heartbeat_grandchild"] + ".tmp"
                    with open(tmp, "w") as fh:
                        fh.write(str(n))
                    os.replace(tmp, plan["heartbeat_grandchild"])
                    time.sleep(0.05)
            finally:
                os._exit(0)
        write_pid(plan["grandchild_pid_path"], pid)
        time.sleep(float(plan.get("linger", 0.0)))
        return 0

    if mode == "launcher":
        # The shape cancellation exists for and the shape no test covered: a
        # launcher forks its worker into its OWN process group and exits, so
        # the direct child is gone while the work keeps running.
        until = time.time() + float(plan.get("max_seconds", 60))
        pid = os.fork()
        if pid == 0:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                beat(plan["heartbeat_grandchild"], until)
            finally:
                os._exit(0)
        write_pid(plan["grandchild_pid_path"], pid)
        emit({"type": "child.forked", "grandchild_pid": pid})
        return 0

    if mode in ("stubborn", "slow"):
        until = time.time() + float(plan.get("max_seconds", 60))
        if mode == "stubborn":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            pid = os.fork()
            if pid == 0:
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                try:
                    beat(plan["heartbeat_grandchild"], until)
                finally:
                    os._exit(0)
            write_pid(plan["grandchild_pid_path"], pid)
            emit({"type": "child.forked", "grandchild_pid": pid})
        beat(plan["heartbeat_self"], until)
        return 0

    return int(plan.get("exit_code", 0))


if __name__ == "__main__":
    sys.exit(main())
'''


def _session_events(session_id):
    """Top-level session-id spelling."""
    return [
        {"type": "session.created", "session_id": session_id},
        {"type": "agent.message", "text": "booted"},
    ]


def _nested_session_events(session_id):
    """Session id one container deep, the other plausible host spelling."""
    return [
        {"type": "thread.started", "msg": {"thread_id": session_id}},
        {"type": "agent.message", "text": "booted"},
    ]


# --------------------------------------------------------------------------
# World: real directories with the orchestrator/fixture boundary §5 requires
# --------------------------------------------------------------------------


class World:
    """A disposable box plus an orchestrator-owned artifact tree beside it.

    The separation is not decoration: §5 requires input/output paths to be
    orchestrator-owned and outside the extraction, and several tests below
    exist only to prove the adapter refuses to blur it.
    """

    def __init__(self, root: Path):
        #: Resolved once, here, AND EVERY OTHER PATH DERIVED FROM THE RESOLVED
        #: VALUE. Deriving them from the raw argument was the same bug the
        #: comment claimed to fix: the adapter resolves its request paths, so on
        #: a host whose temp directory is itself a symlink every
        #: `assertEqual(<adapter path>, str(self.world.<path>))` below compared a
        #: resolved path against an unresolved one and failed for a reason that
        #: is not the adapter's. That host is not hypothetical -- it is the macOS
        #: verification host, where `/tmp` -> `/private/tmp` and the default
        #: `$TMPDIR` under `/var/folders` -> `/private/var/folders` -- so six of
        #: these tests went red there and nowhere else. The portability control
        #: is a run with TMPDIR pointed at a symlink.
        root = Path(root).resolve()
        self.root = root
        self.fixture_root = root / "box" / "candidate"
        self.artifacts = root / "artifacts"
        self.bin = root / "bin"
        for path in (self.fixture_root, self.artifacts, self.bin):
            path.mkdir(parents=True, exist_ok=True)
        (self.fixture_root / "STUDIO.md").write_text("candidate bytes under test\n")
        self.prompt = self.artifacts / "prompt.txt"
        self.prompt.write_text("Boot, read your front door, and report.\n")

    # -- the controlled child ---------------------------------------------

    def child(self, tag: str, **plan) -> Path:
        directory = self.bin / tag
        directory.mkdir(parents=True, exist_ok=True)
        plan.setdefault("record_path", str(self.artifacts / f"{tag}-received.json"))
        plan.setdefault("events", _session_events(f"sess-{tag}"))
        plan.setdefault("final_message", f"final message from {tag}\n")
        plan_path = self.artifacts / f"{tag}-plan.json"
        plan_path.write_text(json.dumps(plan, indent=2))
        executable = directory / ada.EXECUTABLE_NAME
        executable.write_text(CHILD_SOURCE.replace("@@PLAN_PATH@@", str(plan_path)))
        executable.chmod(0o755)
        return executable

    def received(self, tag: str) -> dict:
        return json.loads((self.artifacts / f"{tag}-received.json").read_text())

    def outdir(self, name: str) -> Path:
        directory = self.artifacts / name
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    # -- requests ----------------------------------------------------------

    def request(self, **overrides) -> ada.AgentRequest:
        fields = dict(
            role="vela",
            stage="boot",
            fixture_root=str(self.fixture_root),
            prompt_path=str(self.prompt),
            model=MODEL,
            output_dir=str(self.outdir("out-default")),
            timeout_seconds=30.0,
            sandbox_policy="workspace-write",
            approval_policy="never-bypass",
        )
        fields.update(overrides)
        return ada.AgentRequest(**fields)


def _source_hits(token: str, *, fold_case: bool = False) -> list:
    """Where `token` appears in the module, as `line N: <text>` strings.

    The source-level tests below assert this list is empty. Asserting on the
    LINES rather than on `token not in MODULE_SOURCE` matters for whoever has to
    read the failure: `assertNotIn` against a 1700-line string prints the whole
    module, which buries the one line that is actually wrong.
    """
    needle = token.lower() if fold_case else token
    hits = []
    for number, line in enumerate(MODULE_SOURCE.splitlines(), start=1):
        haystack = line.lower() if fold_case else line
        if needle in haystack:
            hits.append(f"line {number}: {line.strip()[:120]}")
    return hits


def _code_hits(token: str) -> list:
    """`_source_hits` with comment-only lines dropped.

    Some source-level invariants are about what the module DOES, and a module
    that explains why it no longer does something has to be able to say so: the
    retired `cls.__module__ != __name__` seal is named in two comments precisely
    so the next reader does not reintroduce it.
    """
    return [
        hit
        for hit in _source_hits(token)
        if not hit.split(": ", 1)[1].lstrip().startswith("#")
    ]


def _path_with(directory: Path) -> str:
    """PATH with `directory` first, the rest intact."""
    return os.pathsep.join([str(directory), os.environ.get("PATH", "")])


def _read_counter(path: Path) -> int:
    try:
        return int(path.read_text().strip() or "-1")
    except (OSError, ValueError):
        return -1


def _wait_until(predicate, timeout: float, interval: float = 0.02) -> bool:
    limit = time.time() + timeout
    while time.time() < limit:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class _AdapterTestCase(unittest.TestCase):
    """Shared world, and a teardown that leaves no process behind.

    The cleanup matters for the mutation controls specifically: when the kill
    escalation is removed to prove the assertion flips, the stubborn child
    survives the adapter, and a test suite that leaks it would poison every
    later run on the machine.
    """

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="f1-s10-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.world = World(self.tmp)
        clean_login = self.world.root / "operator-login"
        clean_login.mkdir()
        patch = mock.patch.dict(os.environ, {"CODEX_HOME": str(clean_login)})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: shutil.rmtree(ada.codex_run_home(self.world.request()), ignore_errors=True))
        self._handles: list = []
        self.addCleanup(self._reap_everything)

    def start(self, request, adapter=None):
        handle = ada.start(request, adapter=adapter)
        self._handles.append(handle)
        return handle

    def minted_reference(self, tag, role="vela", stage="boot", session_id=None):
        """A session reference obtained the only way there is: from a real run.

        `SessionReference` used to be a public dataclass any caller could build,
        which made the refusals on `AgentResult.session_reference()` -- ephemeral,
        no id observed, run did not complete -- a suggestion: the id of a refused
        session is published on the result, and re-typing it by hand took one
        line. Now the constructor needs a module-private token, so a test that
        wants a reference has to do what an orchestrator does: run a stage and
        take the reference the result offers.
        """
        session_id = session_id or f"sess-{tag}"
        request = self.world.request(
            role=role,
            stage=stage,
            executable=str(self.world.child(tag, events=_session_events(session_id))),
            output_dir=str(self.world.outdir(f"out-{tag}")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED, "minting run did not complete")
        return result.session_reference()

    def result_fields(self, result):
        """A result's constructor arguments, derived keys dropped.

        `to_json_dict` adds answers (`is_pass`, `evidence_is_qualifying`,
        `qualification_gaps`) that are computed, not stored; the forgery tests
        below rebuild a result from the stored half and try to lie in it.
        """
        payload = result.to_json_dict()
        for key in ada.AgentResult.DERIVED_JSON_KEYS:
            payload.pop(key, None)
        return payload

    def reap_pid_later(self, pid: int) -> None:
        """Kill `pid` at teardown whatever the test does.

        The group kill below cannot reach a worker that called `setsid()` -- it
        is in its own session and its own group, which is the entire point of
        the escapee scenario -- so a test that fails before the cancel would
        leak a heartbeating process onto the machine.
        """

        def _kill() -> None:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass

        self.addCleanup(_kill)

    def _reap_everything(self) -> None:
        for handle in self._handles:
            for pid in getattr(handle, "known_descendants", ()):
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            pgid = getattr(handle, "pgid", None)
            if pgid is None:
                continue
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            process = getattr(handle, "process", None)
            if process is not None:
                try:
                    process.wait(timeout=5)
                except (subprocess.SubprocessError, OSError):
                    pass


# ==========================================================================
# AC5 — the adapter's lifecycle contract
# ==========================================================================


class LifecycleScenario(_AdapterTestCase):
    """AC5 — `start`/`wait`/`cancel` against real processes, real deadlines,
    real signals, and the refusals §5 spells out.

    Step 11 joins the orchestrator's three-agent scenario tests to this class;
    these are the adapter half, which is the half that has to be true first.
    """

    # -- the versioned request --------------------------------------------

    def test_the_request_and_result_both_name_their_schema_version(self):
        request = self.world.request(executable=str(self.world.child("v1")))
        self.assertEqual(request.schema_version, ada.REQUEST_SCHEMA_VERSION)
        result = ada.wait(self.start(request))
        self.assertEqual(result.schema_version, ada.RESULT_SCHEMA_VERSION)
        self.assertEqual(result.request_schema_version, ada.REQUEST_SCHEMA_VERSION)
        #: The version travels with the artifact on disk, not only in memory:
        #: §6 keys reuse on scenario version, and a file that cannot say what
        #: shape it is cannot be re-checked.
        written = json.loads(Path(result.request_file_path).read_text())
        self.assertEqual(written["schema_version"], ada.REQUEST_SCHEMA_VERSION)

    def test_a_request_carrying_an_unknown_schema_version_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(schema_version="candidate-agent-request/99")
        self.assertEqual(caught.exception.reason, "request-schema-version")

    def test_the_request_file_round_trips_back_into_the_same_request(self):
        original = self.world.request(
            role="hermes", stage="bus", executable=str(self.world.child("rt"))
        )
        result = ada.wait(self.start(original))
        reloaded = ada.load_request(result.request_file_path)
        self.assertEqual(reloaded, original)

    # -- model is explicitly configured, never defaulted --------------------

    def test_a_request_without_a_model_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(model="")
        self.assertEqual(caught.exception.reason, "model-not-configured")

    def test_the_module_declares_no_default_provider_or_model_string(self):
        for token in PROVIDER_TOKENS:
            self.assertEqual(
                _source_hits(token, fold_case=True),
                [],
                f"{MODULE_PATH} names {token!r}; §5 requires the model be "
                f"explicitly configured and no default provider selected, and a "
                f"model name in the module is a default waiting to be used",
            )

    def test_the_configured_model_is_recorded_on_the_result(self):
        request = self.world.request(
            model=OTHER_MODEL, executable=str(self.world.child("m"))
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.model, OTHER_MODEL)
        self.assertIn(OTHER_MODEL, result.argv)
        #: and it is the model the process actually received, not one recorded
        #: beside a different command line.
        self.assertIn(OTHER_MODEL, self.world.received("m")["argv"])

    # -- no host path, no bypass options ----------------------------------

    def test_the_module_contains_no_baked_in_host_path(self):
        self.assertEqual(
            _source_hits(HOST_PATH_LITERAL),
            [],
            f"{MODULE_PATH} names {HOST_PATH_LITERAL}; §5 requires the executable "
            f"be resolved from explicit configuration or PATH, never a baked-in "
            f"Mac path (the A176 precedent's defect)",
        )

    def test_the_module_declares_no_absolute_filesystem_path_literal(self):
        #: THE WIDENED FORM OF THE TEST ABOVE. Grepping for `/Applications`
        #: pins one machine's install location and nothing else: planting
        #: `found = shutil.which(EXECUTABLE_NAME) or "/opt/homebrew/bin/codex"`
        #: satisfies every other test in this file, and it is the A176 defect
        #: exactly -- an install location this module guessed. §5 allows two
        #: sources for the executable, explicit configuration and PATH, and a
        #: path literal in the code is neither.
        #:
        #: Parsed rather than grepped, so the module can keep EXPLAINING the
        #: defect in prose: docstrings are excluded (they are documentation,
        #: not values), comments never reach the AST at all, and what is left is
        #: every string the code could actually use.
        tree = ast.parse(MODULE_SOURCE)
        docstrings = set()
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ) and body:
                first = body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    if isinstance(first.value.value, str):
                        docstrings.add(id(first.value))
        planted = [
            f"line {node.lineno}: {node.value!r}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and node.value.startswith("/")
        ]
        self.assertEqual(
            planted,
            [],
            f"{MODULE_PATH} carries an absolute filesystem path literal; §5 "
            f"requires the executable be resolved from explicit configuration "
            f"or PATH, never a baked-in host path, and a literal in the code is "
            f"an install location this module guessed",
        )

    def test_a_role_that_is_not_argv_safe_is_refused(self):
        #: The role is the identity §5 gives its own session handle, and it
        #: travels: into the evidence, into `resumed_origin_role` (the
        #: continuity a checker reads), and into the refusal that stops one
        #: identity spending another's session. Dropping the one validating
        #: call changed no assertion in this file before this test: `""` is a
        #: request with no identity at all, `"--sandbox"` a role that reads as
        #: an option wherever a role is interpolated, and the two whitespace
        #: shapes are two roles that print identically in a report and compare
        #: unequal in the role check.
        for bad in ("", "--" + "sandbox", "two words", " padded"):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                self.world.request(role=bad)
            self.assertEqual(caught.exception.reason, "role-invalid", repr(bad))

    def test_the_module_spells_none_of_the_bypass_options(self):
        for flag in BYPASS_FLAGS:
            self.assertEqual(
                _source_hits(flag),
                [],
                f"{MODULE_PATH} spells {flag!r}; §5 requires the adapter run under "
                f"the configured approval policy and never bypass approvals, and a "
                f"string that is not in the file cannot be emitted by accident",
            )

    def test_the_module_never_reaches_for_the_most_recent_session(self):
        self.assertEqual(
            _source_hits(MOST_RECENT_SESSION_FLAG),
            [],
            "§5 requires the recorded per-role session id, captured from the JSONL "
            "stream, not the host's most-recent-session shortcut",
        )

    def test_no_built_argv_carries_a_bypass_option_for_any_request(self):
        executable = str(self.world.child("matrix"))
        reference = self.minted_reference("matrix-mint", session_id="sess-matrix")
        built = 0
        for stage in ada.STAGES:
            for sandbox in ada.SANDBOX_POLICIES:
                for ephemeral in (False, True):
                    for resumed in (False, True):
                        if resumed and (stage in ada.FRESH_PROCESS_STAGES or ephemeral):
                            continue  # refused by construction; covered below
                        request = self.world.request(
                            stage=stage,
                            sandbox_policy=sandbox,
                            ephemeral=ephemeral,
                            session_reference=reference if resumed else None,
                            output_dir=str(
                                self.world.outdir(f"m-{stage}-{sandbox}-{ephemeral}-{resumed}")
                            ),
                        )
                        argv = ada.build_argv(
                            request, executable, str(Path(request.output_dir) / "last-message.txt")
                        )
                        built += 1
                        for flag in BYPASS_FLAGS:
                            self.assertNotIn(flag, argv, f"{stage}/{sandbox}: {argv}")
                        self.assertNotIn(MOST_RECENT_SESSION_FLAG, argv)
                        for token in argv:
                            if token.startswith("-") and token != "-":
                                self.assertIn(token, ada.ALLOWED_FLAGS, f"{argv}")
        self.assertGreater(built, 0, "the matrix built no argv at all")

    def test_an_option_outside_the_allowlist_cannot_reach_an_argv(self):
        for flag in BYPASS_FLAGS + (MOST_RECENT_SESSION_FLAG,):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                ada._guard_argv(["codex", "exec", flag, "-"])
            self.assertEqual(caught.exception.reason, "flag-not-allowed")

    def test_a_model_that_looks_like_an_option_is_refused(self):
        #: Without this the caller owns the command line and every flag
        #: guarantee above becomes advisory.
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(model="--" + "sandbox")
        self.assertEqual(caught.exception.reason, "model-not-configured")

    def test_a_session_id_that_looks_like_an_option_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.SessionReference(
                session_id="--" + "json", origin_role="vela", origin_stage="boot"
            )
        self.assertEqual(caught.exception.reason, "session-reference-invalid")

    # -- the two argv shapes from Argus's receipts -------------------------

    def test_start_argv_matches_the_verified_host_start_interface(self):
        executable = str(self.world.child("start-shape"))
        out = self.world.outdir("out-start-shape")
        request = self.world.request(executable=executable, output_dir=str(out))
        final = str(out / ada.FINAL_OUTPUT_NAME)
        argv = ada.build_start_argv(request, executable, final)
        expected = (executable,) + tuple(
            {
                "@model@": MODEL,
                "@fixture@": str(self.world.fixture_root),
                "@final@": final,
            }.get(token, token)
            for token in EXPECTED_START_TAIL
        )
        self.assertEqual(argv, expected)
        self.assertEqual(ada.invocation_kind(request), "start")

    def test_resume_argv_matches_the_verified_host_resume_interface(self):
        executable = str(self.world.child("resume-shape"))
        out = self.world.outdir("out-resume-shape")
        reference = self.minted_reference("resume-mint", session_id="sess-resume-shape")
        request = self.world.request(
            stage="bus",
            executable=executable,
            output_dir=str(out),
            session_reference=reference,
        )
        final = str(out / ada.FINAL_OUTPUT_NAME)
        argv = ada.build_resume_argv(request, executable, final)
        expected = (executable,) + tuple(
            {
                "@model@": MODEL,
                "@final@": final,
                "@session@": reference.session_id,
            }.get(token, token)
            for token in EXPECTED_RESUME_TAIL
        )
        self.assertEqual(argv, expected)
        self.assertEqual(ada.invocation_kind(request), "resume")

    def test_resume_omits_the_options_the_resume_subcommand_does_not_list(self):
        #: A178's receipt: resume's options differ from start's. `--cd` and
        #: `--sandbox` are not among them, so copying start's flags after
        #: `resume` would fail on the host. The working directory moves to the
        #: subprocess instead, which the run test below reads back.
        executable = str(self.world.child("resume-opts"))
        out = self.world.outdir("out-resume-opts")
        request = self.world.request(
            stage="retirement",
            executable=executable,
            output_dir=str(out),
            session_reference=self.minted_reference("opts-mint", session_id="sess-opts"),
        )
        argv = ada.build_resume_argv(request, executable, str(out / ada.FINAL_OUTPUT_NAME))
        self.assertNotIn("--cd", argv)
        self.assertNotIn("--sandbox", argv)
        self.assertEqual(argv[1:3], ("exec", "resume"))
        #: the id is positional and precedes the stdin-prompt marker
        self.assertEqual(argv[-2:], ("sess-opts", "-"))

    def test_ephemeral_is_emitted_only_when_the_request_asks_for_it(self):
        executable = str(self.world.child("eph-shape"))
        plain = self.world.request(
            executable=executable, output_dir=str(self.world.outdir("out-plain"))
        )
        self.assertNotIn(
            "--ephemeral",
            ada.build_start_argv(plain, executable, "/tmp/x"),
        )
        ephemeral = self.world.request(
            executable=executable,
            ephemeral=True,
            output_dir=str(self.world.outdir("out-eph")),
        )
        self.assertIn(
            "--ephemeral",
            ada.build_start_argv(ephemeral, executable, "/tmp/x"),
        )

    def test_the_ephemeral_start_argv_matches_the_verified_host_interface(self):
        #: Membership is not a wire contract. `--ephemeral` is emitted at ONE
        #: position in the A178 start shape -- after `--skip-git-repo-check` and
        #: before `-o` -- and moving it anywhere else, including past the
        #: positional `-`, changed no assertion in this file until this one
        #: existed. On the host, an option after the stdin marker is not an
        #: option to the exec command, so the run would persist a session while
        #: the result claimed it could not: the exact promise §5's ephemeral
        #: sentence forbids.
        executable = str(self.world.child("eph-argv"))
        out = self.world.outdir("out-eph-argv")
        request = self.world.request(
            executable=executable, ephemeral=True, output_dir=str(out)
        )
        final = str(out / ada.FINAL_OUTPUT_NAME)
        argv = ada.build_start_argv(request, executable, final)
        expected = (executable,) + tuple(
            {
                "@model@": MODEL,
                "@fixture@": str(self.world.fixture_root),
                "@final@": final,
            }.get(token, token)
            for token in EXPECTED_START_TAIL_EPHEMERAL
        )
        self.assertEqual(
            argv,
            expected,
            "the ephemeral start argv must match the verified host shape "
            "token for token, including WHERE --ephemeral sits",
        )
        #: and the same shape reaches a real process, not only the builder
        result = ada.wait(self.start(request))
        self.assertEqual(result.argv, expected)
        self.assertEqual(self.world.received("eph-argv")["argv"], list(expected))

    # -- a real run, read back from the process itself ---------------------

    def test_a_real_run_receives_the_exact_argv_cwd_and_prompt(self):
        executable = str(self.world.child("real"))
        out = self.world.outdir("out-real")
        request = self.world.request(executable=executable, output_dir=str(out))
        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertTrue(result.is_pass)
        received = self.world.received("real")
        #: the argv the adapter reports is the argv the process got, element
        #: for element -- not a reconstruction of it
        self.assertEqual(received["argv"], list(result.argv))
        self.assertEqual(received["cwd"], str(self.world.fixture_root))
        self.assertEqual(received["stdin"], self.world.prompt.read_text())
        self.assertEqual(result.executable, executable)

    def test_the_result_records_readable_paths_real_times_and_the_model(self):
        request = self.world.request(
            executable=str(self.world.child("paths")),
            output_dir=str(self.world.outdir("out-paths")),
        )
        before = time.time()
        result = ada.wait(self.start(request))
        after = time.time()

        for path in (result.jsonl_path, result.stderr_path, result.final_output_path,
                     result.request_file_path):
            self.assertTrue(Path(path).exists(), path)
        self.assertGreater(len(Path(result.jsonl_path).read_text()), 0)
        self.assertGreater(result.event_count, 0)
        self.assertEqual(
            Path(result.final_output_path).read_text(), "final message from paths\n"
        )
        self.assertEqual(result.model, MODEL)
        self.assertEqual(result.sandbox_policy, "workspace-write")
        self.assertEqual(result.approval_policy, "never-bypass")
        #: real clock, both ends, bracketed by the test's own reading of it
        self.assertTrue(result.started_at.endswith("Z"))
        self.assertTrue(result.ended_at.endswith("Z"))
        self.assertLess(result.started_at, result.ended_at)
        self.assertGreaterEqual(result.elapsed_seconds, 0.0)
        self.assertLessEqual(result.elapsed_seconds, after - before + 1.0)

    def test_the_final_output_lands_on_the_path_the_adapter_named(self):
        out = self.world.outdir("out-final")
        request = self.world.request(
            executable=str(self.world.child("final")), output_dir=str(out)
        )
        result = ada.wait(self.start(request))
        #: the child wrote it by reading -o out of its OWN argv, so this is
        #: evidence the adapter passed the path it claims it passed
        self.assertEqual(result.final_output_path, str(out / ada.FINAL_OUTPUT_NAME))
        self.assertEqual(
            Path(result.final_output_path).read_text(), "final message from final\n"
        )
        #: and the result binds those bytes to THIS run's interval, so a checker
        #: hashing the file is not taking the directory's tidiness on trust
        self.assertEqual(
            result.final_output_bytes, len("final message from final\n")
        )
        self.assertGreaterEqual(result.final_output_modified_at, result.started_at)
        self.assertLessEqual(result.final_output_modified_at, result.ended_at)

    def test_a_previous_runs_final_message_cannot_satisfy_this_runs_check(self):
        #: `start()` cleared the stale action-required and result files and
        #: truncated the JSONL and stderr, but never cleared `last-message.txt`
        #: -- the ONE file the child writes and the one the qualification floor
        #: asks for by existence. Directory reuse is the anticipated flow, not a
        #: contrivance: ACTION REQUIRED -> fix the host -> `--retry <the same
        #: agent-request.json>` replays into exactly this output_dir. So a
        #: second run that published nothing of its own qualified, with its
        #: result pointing at the first run's bytes.
        out = self.world.outdir("out-reused")
        first = self.world.request(
            executable=str(
                self.world.child("reuse-1", events=_session_events("sess-reuse-1"))
            ),
            output_dir=str(out),
        )
        first_result = ada.wait(self.start(first))
        self.assertTrue(ada.evidence_is_qualifying(first_result))
        self.assertEqual(
            Path(first_result.final_output_path).read_text(),
            "final message from reuse-1\n",
        )

        second = self.world.request(
            executable=str(
                self.world.child(
                    "reuse-2",
                    events=_session_events("sess-reuse-2"),
                    write_final=False,
                )
            ),
            output_dir=str(out),
        )
        second_result = ada.wait(self.start(second))

        self.assertEqual(second_result.status, ada.STATUS_COMPLETED)
        self.assertEqual(second_result.session_id, "sess-reuse-2")
        self.assertFalse(
            Path(second_result.final_output_path).exists(),
            "the previous run's final message is still on disk, so an absent "
            "final message reads as present",
        )
        self.assertIn(
            ada.QUALIFICATION_GAP_NO_FINAL_OUTPUT,
            ada.qualification_gaps(second_result),
        )
        self.assertFalse(ada.evidence_is_qualifying(second_result))
        self.assertIsNone(second_result.final_output_bytes)
        self.assertIsNone(second_result.final_output_modified_at)
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertFalse(on_disk["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_NO_FINAL_OUTPUT, on_disk["qualification_gaps"]
        )

    def test_a_rerun_rotates_the_prior_attempt_instead_of_destroying_it(self):
        #: §6: a stronger attempt is "retained alongside the earlier attempt,
        #: never suppressed as a duplicate", and `--retry` replays into exactly
        #: the directory the first attempt used. `start()` used to UNLINK the
        #: previous result, blocker and final message on the way in and truncate
        #: the previous JSONL by reopening it `wb`: the failed attempt that is
        #: the entire reason a human is rerunning was the one thing the
        #: directory no longer held, and "keep failure artifacts beside any
        #: successful rerun" was unsatisfiable from this layer.
        empty = self.world.root / "nothing-installed-yet"
        empty.mkdir()
        out = self.world.outdir("out-rotate")
        request = self.world.request(output_dir=str(out))

        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            first = ada.wait(self.start(request))
        self.assertEqual(first.status, ada.STATUS_ACTION_REQUIRED)
        action = json.loads((out / ada.ACTION_REQUIRED_FILE_NAME).read_text())

        installed = self.world.child("rotate-installed")
        resume_env = {**os.environ, "PATH": _path_with(installed.parent)}
        replay = subprocess.run(
            action["resume_command"],
            capture_output=True,
            text=True,
            timeout=120,
            env=resume_env,
        )
        self.assertEqual(replay.returncode, 0, replay.stderr)
        replayed = json.loads(replay.stdout)
        self.assertEqual(replayed["status"], ada.STATUS_COMPLETED)

        attempt_one = out / f"{ada.ATTEMPT_DIR_PREFIX}1"
        self.assertTrue(
            attempt_one.is_dir(),
            "the rerun left no attempt directory, so the attempt it replaced is "
            "gone",
        )
        #: the earlier attempt is intact and still says what it said
        self.assertTrue((attempt_one / ada.ACTION_REQUIRED_FILE_NAME).is_file())
        self.assertTrue((attempt_one / ada.REQUEST_FILE_NAME).is_file())
        prior = ada.load_result(str(attempt_one / ada.RESULT_FILE_NAME))
        self.assertEqual(prior["status"], ada.STATUS_ACTION_REQUIRED)
        self.assertFalse(prior["evidence_is_qualifying"])
        blocker = json.loads((attempt_one / ada.ACTION_REQUIRED_FILE_NAME).read_text())
        self.assertEqual(blocker["reason"], ada.REASON_ADAPTER_MISSING)

        #: the new attempt names what it rotated aside
        self.assertEqual(replayed["prior_attempts"], [str(attempt_one)])
        manifest = json.loads((attempt_one / ada.ATTEMPT_MANIFEST_NAME).read_text())
        self.assertEqual(manifest["original_output_dir"], str(out))
        self.assertEqual(manifest["attempt_index"], 1)
        self.assertIn(ada.RESULT_FILE_NAME, manifest["files"])

        #: ...and the directory now describes the run that just happened
        current = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(current["status"], ada.STATUS_COMPLETED)
        self.assertTrue(current["evidence_is_qualifying"])
        self.assertFalse((out / ada.ACTION_REQUIRED_FILE_NAME).exists())

        #: a third run rotates beside the second rather than over it, and a
        #: checker can walk every attempt in order
        again = subprocess.run(
            action["resume_command"],
            capture_output=True,
            text=True,
            timeout=120,
            env=resume_env,
        )
        self.assertEqual(again.returncode, 0, again.stderr)
        attempt_two = out / f"{ada.ATTEMPT_DIR_PREFIX}2"
        self.assertTrue((attempt_two / ada.RESULT_FILE_NAME).is_file())
        self.assertEqual(
            json.loads(again.stdout)["prior_attempts"],
            [str(attempt_one), str(attempt_two)],
        )
        walked = [
            ada.load_result(str(path / ada.RESULT_FILE_NAME))["status"]
            for path in sorted(
                out.glob(f"{ada.ATTEMPT_DIR_PREFIX}*"),
                key=lambda p: int(p.name.split("-")[-1]),
            )
        ]
        walked.append(ada.load_result(str(out / ada.RESULT_FILE_NAME))["status"])
        self.assertEqual(
            walked,
            [ada.STATUS_ACTION_REQUIRED, ada.STATUS_COMPLETED, ada.STATUS_COMPLETED],
            "every attempt this directory has held must still be readable",
        )

    # -- the session id comes out of the stream ----------------------------

    def test_the_session_id_is_read_from_the_jsonl_stream(self):
        request = self.world.request(
            executable=str(
                self.world.child("sid", events=_session_events("sess-from-stream"))
            ),
            output_dir=str(self.world.outdir("out-sid")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.session_id, "sess-from-stream")
        #: which event and key it came from is recorded, so the first
        #: authorized host run documents the real event name
        self.assertEqual(result.session_id_source, "session.created.session_id")
        self.assertNotIn(MOST_RECENT_SESSION_FLAG, result.argv)
        self.assertIn("sess-from-stream", Path(result.jsonl_path).read_text())

    def test_a_session_id_nested_one_container_deep_is_still_found(self):
        request = self.world.request(
            executable=str(
                self.world.child("nested", events=_nested_session_events("sess-nested"))
            ),
            output_dir=str(self.world.outdir("out-nested")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.session_id, "sess-nested")
        self.assertEqual(result.session_id_source, "thread.started.msg.thread_id")

    def test_a_stream_with_no_session_id_yields_none_not_an_invention(self):
        request = self.world.request(
            executable=str(
                self.world.child("nosid", events=[{"type": "agent.message", "text": "hi"}])
            ),
            output_dir=str(self.world.outdir("out-nosid")),
        )
        result = ada.wait(self.start(request))
        self.assertIsNone(result.session_id)
        self.assertFalse(result.resumable)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "session-id-absent")

    def test_a_stream_cut_off_mid_line_is_read_rather_than_raised(self):
        #: The tolerance `cancel()` and the timeout path both depend on, and
        #: which nothing exercised: the controlled child always flushed whole
        #: lines, so making `_iter_events` re-raise the decode error left the
        #: whole suite green while a real cancel landing mid-write would raise
        #: out of `cancel()` instead of returning a cancelled result with the
        #: partial output §5 requires be "retained and readable".
        truncated = self.world.artifacts / "truncated.jsonl"
        truncated.write_text(
            json.dumps({"type": "session.created", "session_id": "sess-cut"}) + "\n"
            + json.dumps({"type": "agent.message", "text": "half a thought"}) + "\n"
            + '{"type":"agent.mess'  # killed mid-token, no newline
        )
        session_id, source, count = ada.scan_session_id(truncated)
        self.assertEqual(session_id, "sess-cut")
        self.assertEqual(source, "session.created.session_id")
        self.assertEqual(count, 2, "the two complete lines are still readable")

    def test_an_implausible_session_id_in_the_stream_is_read_as_no_id(self):
        #: §5 requires the id be captured FROM THE STREAM, so the stream is
        #: where implausible values have to be refused. Only the
        #: `SessionReference` constructor pinned the option-shaped case, which
        #: is a different door: gutting `_plausible_session_id` to
        #: `isinstance(value, str) and bool(value)` left all 87 tests green
        #: while `scan_session_id` began returning `--sandbox` as the session
        #: id, with `resumable=True` and `evidence_is_qualifying=True` on the
        #: result and the refusal firing late inside the mint with a reason code
        #: outside the three `session_reference()` documents.
        #:
        #: The honest answer for an implausible value is "no id appeared",
        #: which routes through the documented `session-id-absent` refusal.
        cases = {
            "option-shaped": "--" + "sandbox",
            "embedded-whitespace": "sess with a space",
            "leading-whitespace": "  sess-padded",
            "implausibly-long": "s" * 300,
            "empty": "",
            "not-a-string": 12345,
        }
        for label, value in cases.items():
            stream = self.world.artifacts / f"implausible-{label}.jsonl"
            stream.write_text(
                json.dumps({"type": "session.created", "session_id": value}) + "\n"
                + json.dumps({"type": "agent.message", "text": "hi"}) + "\n"
            )
            session_id, source, count = ada.scan_session_id(stream)
            self.assertIsNone(session_id, f"{label}: {value!r} was read as a session id")
            self.assertIsNone(source, f"{label}: a source was recorded for no id")
            self.assertEqual(count, 2, f"{label}: both events are still counted")

        #: and end to end: a run whose stream publishes an option-shaped id
        #: offers no session, and says why in the floor's own vocabulary
        out = self.world.outdir("out-implausible")
        request = self.world.request(
            executable=str(
                self.world.child(
                    "implausible",
                    events=[
                        {"type": "session.created", "session_id": "--" + "sandbox"},
                        {"type": "agent.message", "text": "hi"},
                    ],
                )
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))
        self.assertIsNone(result.session_id)
        self.assertFalse(result.resumable)
        self.assertFalse(ada.evidence_is_qualifying(result))
        self.assertIn(ada.QUALIFICATION_GAP_NO_SESSION_ID, ada.qualification_gaps(result))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "session-id-absent")

    def test_a_bare_id_on_a_session_typed_event_is_read_as_the_session_id(self):
        #: `{"type": "session.created", "id": ...}` is a plausible host
        #: spelling the probe used to miss, and a miss costs a genuinely
        #: successful run its qualification for a reason that is this module's
        #: guess rather than the host's behaviour. Accepted only where the
        #: event's own type says the event is about a session, so a message id
        #: or a tool-call id is still not a session id.
        out = self.world.outdir("out-bare-id")
        request = self.world.request(
            executable=str(
                self.world.child(
                    "bare-id",
                    events=[
                        {"type": "session.created", "id": "01997b6e-cccc"},
                        {"type": "agent.message", "id": "msg-1", "text": "hi"},
                    ],
                )
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.session_id, "01997b6e-cccc")
        self.assertEqual(result.session_id_source, "session.created.id")
        self.assertTrue(ada.evidence_is_qualifying(result))

        #: a bare `id` on an ordinary event is NOT a session id
        message_only = self.world.artifacts / "message-ids.jsonl"
        message_only.write_text(
            json.dumps({"type": "agent.message", "id": "msg-1"}) + "\n"
            + json.dumps({"type": "tool.call", "id": "call-7"}) + "\n"
        )
        self.assertEqual(ada.scan_session_id(message_only)[0], None)

    def test_a_run_whose_id_is_spelled_unprobed_records_what_the_stream_carried(self):
        #: The refusal has to be diagnosable BEFORE the one authorized host run
        #: is spent. `no-session-id-published` is true of a host that publishes
        #: no id and of this module having probed the wrong key, and those need
        #: different fixes. So a miss records the stream's real key names.
        out = self.world.outdir("out-census")
        request = self.world.request(
            executable=str(
                self.world.child(
                    "census",
                    events=[
                        {"type": "turn.started", "run": {"handle": "01997b6e-eeee"}},
                        {"type": "agent.message", "text": "hi"},
                    ],
                )
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))

        self.assertIsNone(result.session_id)
        self.assertIn(ada.QUALIFICATION_GAP_NO_SESSION_ID, ada.qualification_gaps(result))
        self.assertIn("turn.started:run.handle", result.event_key_census)
        self.assertIn("turn.started:type", result.event_key_census)
        self.assertIn("agent.message:text", result.event_key_census)
        #: and it reaches the artifact a checker reads, not only memory
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertIn("turn.started:run.handle", on_disk["event_key_census"])

        #: values are never copied into the census -- key names only
        for entry in result.event_key_census:
            self.assertNotIn("01997b6e-eeee", entry)

        #: and a run whose id WAS found records no census: there is nothing to
        #: diagnose, and the census is a diagnostic rather than a transcript
        found = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("census-ok")),
                    output_dir=str(self.world.outdir("out-census-ok")),
                )
            )
        )
        self.assertTrue(found.session_id)
        self.assertEqual(found.event_key_census, ())

    def test_cancelling_a_run_whose_stream_stops_mid_line_still_yields_cancelled(self):
        heartbeat = self.world.artifacts / "midline-self.beat"
        executable = str(
            self.world.child(
                "midline",
                #: `slow`, not `stubborn`: the stubborn child emits one more
                #: complete event after forking, which would repair the very
                #: truncation this test exists to leave on disk.
                mode="slow",
                partial_tail='{"type":"agent.messa',
                heartbeat_self=str(heartbeat),
                heartbeat_grandchild=str(self.world.artifacts / "midline-g.beat"),
                grandchild_pid_path=str(self.world.artifacts / "midline-g.pid"),
                max_seconds=60,
            )
        )
        out = self.world.outdir("out-midline")
        request = self.world.request(executable=executable, output_dir=str(out))
        handle = self.start(request)
        self.assertTrue(
            _wait_until(lambda: _read_counter(heartbeat) > 0, 15.0),
            "the controlled child never started heartbeating",
        )
        raw = Path(handle.jsonl_path).read_text()
        self.assertFalse(raw.endswith("\n"), "the stream under test is not truncated")

        result = ada.cancel(handle, grace_seconds=0.3)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertEqual(result.session_id, "sess-midline")
        self.assertGreater(result.event_count, 0)
        self.assert_stopped(heartbeat, "the child")

    # -- resume --------------------------------------------------------------

    def test_a_staged_resume_uses_the_recorded_id_and_sets_cwd_on_the_process(self):
        boot = self.world.request(
            role="vela",
            stage="boot",
            executable=str(self.world.child("boot", events=_session_events("sess-vela-1"))),
            output_dir=str(self.world.outdir("out-boot")),
        )
        boot_result = ada.wait(self.start(boot))
        reference = boot_result.session_reference()
        self.assertEqual(reference.session_id, "sess-vela-1")
        self.assertEqual(reference.origin_role, "vela")
        self.assertEqual(reference.origin_stage, "boot")

        bus = self.world.request(
            role="vela",
            stage="bus",
            session_reference=reference,
            executable=str(self.world.child("bus", events=_session_events("sess-vela-1"))),
            output_dir=str(self.world.outdir("out-bus")),
        )
        bus_result = ada.wait(self.start(bus))

        self.assertEqual(bus_result.invocation, "resume")
        self.assertEqual(bus_result.status, ada.STATUS_COMPLETED)
        received = self.world.received("bus")
        self.assertEqual(received["argv"][1:3], ["exec", "resume"])
        self.assertIn("sess-vela-1", received["argv"])
        self.assertNotIn("--cd", received["argv"])
        self.assertNotIn("--sandbox", received["argv"])
        #: resume has no --cd, so the working root must arrive on the process
        self.assertEqual(received["cwd"], str(self.world.fixture_root))

    def test_a_fresh_context_return_request_carrying_a_session_is_refused(self):
        reference = self.minted_reference("day-one", session_id="sess-day-one")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(stage="fresh-context-return", session_reference=reference)
        self.assertEqual(caught.exception.reason, "fresh-process-stage-carries-session")

    def test_a_successor_request_carrying_a_session_is_refused(self):
        reference = self.minted_reference(
            "predecessor", stage="retirement", session_id="sess-predecessor"
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(stage="successor", session_reference=reference)
        self.assertEqual(caught.exception.reason, "fresh-process-stage-carries-session")

    def test_fresh_process_stages_build_a_start_not_a_resume(self):
        executable = str(self.world.child("fresh"))
        for stage in ada.FRESH_PROCESS_STAGES:
            request = self.world.request(
                stage=stage, output_dir=str(self.world.outdir(f"out-{stage}"))
            )
            self.assertEqual(ada.invocation_kind(request), "start")
            argv = ada.build_argv(request, executable, "/tmp/x")
            self.assertNotIn("resume", argv)
            self.assertIn("--cd", argv)

    def test_an_unknown_stage_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(stage="day-two")
        self.assertEqual(caught.exception.reason, "stage-unknown")

    def test_a_bare_identifier_cannot_stand_in_for_a_session_reference(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(stage="bus", session_reference="sess-typed-as-a-string")
        self.assertEqual(caught.exception.reason, "session-reference-type")

    def test_a_session_reference_cannot_be_built_by_hand(self):
        #: The type used to be no stronger than the string it replaced: a public
        #: frozen dataclass with a public constructor that validated only the
        #: SHAPE of the id. Every refusal on `session_reference()` was therefore
        #: advisory, because the id of the refused session is published on the
        #: result and re-typing it took one line.
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.SessionReference(
                session_id="sess-invented", origin_role="vela", origin_stage="boot"
            )
        self.assertEqual(caught.exception.reason, "session-reference-unminted")

        #: and knowing the field names does not help either
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.SessionReference(
                session_id="sess-invented",
                origin_role="vela",
                origin_stage="boot",
                origin_status=ada.STATUS_COMPLETED,
                origin_ephemeral=False,
                origin_provenance=ada.SESSION_PROVENANCE_MINTED,
                mint_token=object(),
            )
        self.assertEqual(caught.exception.reason, "session-reference-unminted")

    def test_the_module_mints_session_references_in_exactly_one_place(self):
        #: A source-level companion to the test above. Counting SPELLINGS of the
        #: token was the weaker question and it passed while the module had two
        #: minting callers, one of which took arbitrary caller input; what
        #: matters is who spends it, so this counts CALL SITES.
        spent = [
            hit for hit in _source_hits("mint_token=_SESSION_MINT_TOKEN")
            if not hit.split(": ", 1)[1].startswith("#")
        ]
        self.assertEqual(
            len(spent), 1, f"the token should be spent in one helper; found {spent}"
        )
        callers = [
            hit for hit in _source_hits("_mint_session_reference(")
            if "def _mint_session_reference(" not in hit
        ]
        self.assertEqual(
            len(callers),
            2,
            f"the minting helper is reached from the result's own accessor and "
            f"from the origin-result reader, nowhere else; found {callers}",
        )

    def test_a_rebuilt_reference_is_re_derived_from_the_origin_run_not_re_asserted(self):
        #: `from_json_dict` is public, and it is the body of `load_request()`
        #: and therefore of `main(--retry <path>)`. It used to spend the mint
        #: token on whatever the incoming dict said -- including `origin_status`
        #: and `origin_ephemeral` -- so a hand-written request file could
        #: declare an ephemeral session completed and resumable, and the adapter
        #: would really run `exec resume <that id>` and record
        #: `evidence_is_qualifying: True`.
        ephemeral_out = self.world.outdir("out-eph-origin")
        ephemeral = self.world.request(
            ephemeral=True,
            executable=str(
                self.world.child("eph-origin", events=_session_events("sess-ephemeral-xyz"))
            ),
            output_dir=str(ephemeral_out),
        )
        ephemeral_result = ada.wait(self.start(ephemeral))
        self.assertEqual(ephemeral_result.session_id, "sess-ephemeral-xyz")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ephemeral_result.session_reference()
        self.assertEqual(caught.exception.reason, "ephemeral-cannot-resume")

        #: the window beside that shut door: a request FILE claiming the same
        #: session was a completed, non-ephemeral, resumable one
        hand_written = self.world.artifacts / "hand-written-request.json"
        payload = self.world.request(
            stage="bus", output_dir=str(self.world.outdir("out-hand"))
        ).to_json_dict()
        payload["session_reference"] = {
            "session_id": "sess-ephemeral-xyz",
            "origin_role": "vela",
            "origin_stage": "boot",
            "origin_status": ada.STATUS_COMPLETED,
            "origin_ephemeral": False,
            "origin_provenance": ada.SESSION_PROVENANCE_REBUILT,
            "origin_adapter_kind": ada.ADAPTER_KIND_REAL,
            "origin_result_path": str(ephemeral_out / ada.RESULT_FILE_NAME),
        }
        hand_written.write_text(json.dumps(payload, indent=2))

        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(hand_written))
        self.assertEqual(
            caught.exception.reason,
            "ephemeral-cannot-resume",
            "the origin run's own result says it was ephemeral; a request file "
            "saying otherwise must not be what the adapter believes",
        )

    def test_a_request_file_cannot_rewrite_whose_session_it_is(self):
        #: §5: "Each role gets its own session handle." The in-process door is
        #: shut -- a reference minted by vela is refused for talos -- and this is
        #: the window: the same dict with `origin_role` rewritten to the
        #: requesting role used to build, run `exec resume <vela's id>`, and
        #: record `resumed_origin_role: talos` as the continuity a checker
        #: reads.
        vela_reference = self.minted_reference(
            "role-origin", role="vela", session_id="sess-vela-private"
        )
        self.assertEqual(vela_reference.origin_role, "vela")

        payload = self.world.request(
            role="talos", stage="bus", output_dir=str(self.world.outdir("out-role-steal"))
        ).to_json_dict()
        payload["session_reference"] = dict(
            vela_reference.to_json_dict(), origin_role="talos"
        )
        stolen = self.world.artifacts / "role-steal-request.json"
        stolen.write_text(json.dumps(payload, indent=2))

        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(stolen))
        self.assertEqual(caught.exception.reason, "session-reference-role-mismatch")

    def test_a_request_file_reference_that_names_no_origin_result_is_refused(self):
        #: The rebuild needs evidence to re-derive from. A reference with no
        #: origin result named is nothing but the caller's word.
        payload = self.world.request(
            stage="bus", output_dir=str(self.world.outdir("out-unnamed-origin"))
        ).to_json_dict()
        payload["session_reference"] = {
            "session_id": "sess-anything",
            "origin_role": "vela",
            "origin_stage": "boot",
            "origin_status": ada.STATUS_COMPLETED,
            "origin_ephemeral": False,
            "origin_provenance": ada.SESSION_PROVENANCE_REBUILT,
            "origin_adapter_kind": ada.ADAPTER_KIND_REAL,
            "origin_result_path": None,
        }
        unnamed = self.world.artifacts / "unnamed-origin-request.json"
        unnamed.write_text(json.dumps(payload, indent=2))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(unnamed))
        self.assertEqual(caught.exception.reason, "session-origin-unnamed")

    def test_a_request_file_naming_another_sessions_id_than_its_origin_is_refused(self):
        reference = self.minted_reference("mismatch-origin", session_id="sess-real-one")
        payload = self.world.request(
            stage="bus", output_dir=str(self.world.outdir("out-mismatch-origin"))
        ).to_json_dict()
        payload["session_reference"] = dict(
            reference.to_json_dict(), session_id="sess-some-other-one"
        )
        mismatched = self.world.artifacts / "mismatched-origin-request.json"
        mismatched.write_text(json.dumps(payload, indent=2))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(mismatched))
        self.assertEqual(caught.exception.reason, "session-origin-mismatch")

    # -- an origin result is BOUND, not merely parsed ------------------------

    def origin_request_file(
        self,
        origin_result_path,
        tag,
        session_id="sess-origin",
        role="vela",
        origin_role=None,
        origin_adapter_kind=ada.ADAPTER_KIND_REAL,
    ) -> Path:
        """A request file whose reference names `origin_result_path` and lies freely.

        Every other field here is the caller's word, which is the point: the
        adapter must take all of them from the origin run's own recorded result
        and use this file for one thing, the path.
        """
        payload = self.world.request(
            role=role, stage="bus", output_dir=str(self.world.outdir(f"out-{tag}"))
        ).to_json_dict()
        payload["session_reference"] = {
            "session_id": session_id,
            "origin_role": origin_role or role,
            "origin_stage": "boot",
            "origin_status": ada.STATUS_COMPLETED,
            "origin_ephemeral": False,
            "origin_provenance": ada.SESSION_PROVENANCE_REBUILT,
            "origin_adapter_kind": origin_adapter_kind,
            "origin_result_path": str(origin_result_path),
        }
        path = self.world.artifacts / f"{tag}-request.json"
        path.write_text(json.dumps(payload, indent=2))
        return path

    def test_an_origin_result_must_be_the_file_the_origin_run_recorded(self):
        #: The rebuild reads every field from the origin's `agent-result.json`
        #: rather than from the request file -- but "a file that parses as a
        #: result" is not the same thing as "the result that run wrote". A
        #: byte-identical COPY placed anywhere the caller can write passes every
        #: content check there is, and the reference minted from it spends a
        #: session the copy merely describes. So the path is bound to the
        #: origin's own recorded `output_dir`: the evidence and its location
        #: have to agree.
        reference = self.minted_reference("bound-origin", session_id="sess-bound")
        real_path = Path(reference.origin_result_path)
        self.assertTrue(real_path.is_file())

        accepted = self.origin_request_file(real_path, "bound-ok", session_id="sess-bound")
        self.assertEqual(
            ada.load_request(str(accepted)).session_reference.session_id, "sess-bound"
        )

        copy = self.world.artifacts / "copied-origin" / ada.RESULT_FILE_NAME
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(real_path.read_text())
        moved = self.origin_request_file(copy, "bound-copy", session_id="sess-bound")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(moved))
        self.assertEqual(caught.exception.reason, "session-origin-path-mismatch")

        #: and a result that does not say where it was written cannot be bound
        #: to anywhere, so it cannot stand as an origin at all
        homeless = self.world.artifacts / "homeless-origin" / ada.RESULT_FILE_NAME
        homeless.parent.mkdir(parents=True, exist_ok=True)
        stripped = json.loads(real_path.read_text())
        stripped.pop("output_dir")
        homeless.write_text(json.dumps(stripped))
        unbound = self.origin_request_file(homeless, "bound-homeless", session_id="sess-bound")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(unbound))
        self.assertEqual(caught.exception.reason, "session-origin-path-mismatch")

    def test_an_origin_result_inside_the_fixture_root_is_refused(self):
        #: §5 runs the candidate agent inside `fixture_root` under
        #: workspace-write, so a result file in there is a file the BYTES UNDER
        #: TEST can author. Reading continuity out of one lets the candidate
        #: write the session a later stage resumes and a checker reads. The
        #: planted file even names its own directory as its output_dir, so the
        #: path binding above accepts it and this refusal is the one that fires.
        reference = self.minted_reference("fixture-origin", session_id="sess-fixture")
        planted = self.world.fixture_root / "evidence" / ada.RESULT_FILE_NAME
        planted.parent.mkdir(parents=True, exist_ok=True)
        payload = json.loads(Path(reference.origin_result_path).read_text())
        payload["output_dir"] = str(planted.parent)
        planted.write_text(json.dumps(payload))
        #: AND THE PLANT IS COMPLETE, not thin. The rebuild now corroborates an
        #: origin against the other artifacts the observing run would have left
        #: beside it -- the event stream that really carries the id, the request
        #: file that really names the role and stage -- so a plant consisting of
        #: one JSON object is refused as uncorroborated before this refusal can
        #: fire, and the test would then be proving the wrong thing. Everything
        #: inside `fixture_root` is writable by the candidate under test BY
        #: CONSTRUCTION (§5 runs it there under workspace-write), so copying the
        #: whole directory is exactly what an adversary in that tree can do. The
        #: refusal has to stand against the complete forgery, not the lazy one.
        origin_dir = Path(reference.origin_result_path).parent
        for name in (ada.JSONL_NAME, ada.REQUEST_FILE_NAME, ada.FINAL_OUTPUT_NAME):
            (planted.parent / name).write_text((origin_dir / name).read_text())

        request_file = self.origin_request_file(
            planted, "fixture-origin-req", session_id="sess-fixture"
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(request_file))
        self.assertEqual(caught.exception.reason, "session-origin-inside-fixture")

    def test_an_origin_result_recorded_for_another_role_is_refused(self):
        #: §5: "Each role gets its own session handle." The request file claims
        #: the requesting role owns the origin; the adapter reads the role off
        #: the origin run's own result and finds vela, so talos is refused. The
        #: claim in the file never participates.
        vela = self.minted_reference(
            "role-bound", role="vela", session_id="sess-vela-bound"
        )
        request_file = self.origin_request_file(
            vela.origin_result_path,
            "role-bound-req",
            session_id="sess-vela-bound",
            role="talos",
            origin_role="talos",
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(request_file))
        self.assertEqual(caught.exception.reason, "session-reference-role-mismatch")
        self.assertIn("vela", str(caught.exception))

    def test_an_origin_result_recording_an_ephemeral_session_is_refused(self):
        #: An ephemeral run persisted no session, so nothing can make it
        #: resumable -- least of all a request file that simply says otherwise.
        out = self.world.outdir("out-eph-bound")
        ephemeral = self.world.request(
            ephemeral=True,
            executable=str(
                self.world.child("eph-bound", events=_session_events("sess-eph-bound"))
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(ephemeral))
        self.assertEqual(result.session_id, "sess-eph-bound")

        request_file = self.origin_request_file(
            out / ada.RESULT_FILE_NAME, "eph-bound-req", session_id="sess-eph-bound"
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(request_file))
        self.assertEqual(caught.exception.reason, "ephemeral-cannot-resume")

    def test_an_origin_result_written_by_a_fake_adapter_cannot_carry_real_continuity(self):
        #: §5: a fake "can never emit qualifying agent-mode evidence", and
        #: laundering its session into a real stage's recorded continuity is
        #: emitting it. The kind comes from the origin's own result, so the
        #: request file's claim of `real` changes nothing.
        out = self.world.outdir("out-fake-bound")
        fake = ada.FakeAdapter(session_id="fake-session-bound")
        fake_result = ada.wait(
            self.start(
                self.world.request(role="vela", output_dir=str(out)), adapter=fake
            ),
            adapter=fake,
        )
        self.assertEqual(fake_result.adapter_kind, ada.ADAPTER_KIND_FAKE)

        request_file = self.origin_request_file(
            out / ada.RESULT_FILE_NAME,
            "fake-bound-req",
            session_id="fake-session-bound",
            origin_adapter_kind=ada.ADAPTER_KIND_REAL,
        )
        rebuilt = ada.load_request(str(request_file))
        self.assertEqual(
            rebuilt.session_reference.origin_adapter_kind,
            ada.ADAPTER_KIND_FAKE,
            "the origin kind must be read from the origin run's own result",
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.start(rebuilt)
        self.assertEqual(caught.exception.reason, "session-origin-not-real")

    def test_an_origin_result_from_an_older_schema_is_refused_by_reader_and_request(self):
        #: §6 keys reuse on scenario version, so a result whose shape this
        #: adapter cannot identify is not evidence it may act on. The reader
        #: refuses it by name, and a request pointing at it gets one code an
        #: orchestrator can branch on -- with the reader's own reason carried in
        #: the message rather than lost.
        reference = self.minted_reference("old-schema", session_id="sess-old-schema")
        origin = Path(reference.origin_result_path)
        downgraded = json.loads(origin.read_text())
        downgraded["schema_version"] = "candidate-agent-result/0"
        origin.write_text(json.dumps(downgraded))

        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_result(str(origin))
        self.assertEqual(caught.exception.reason, "result-schema-version")

        request_file = self.origin_request_file(
            origin, "old-schema-req", session_id="sess-old-schema"
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(request_file))
        self.assertEqual(caught.exception.reason, "session-origin-unreadable")
        self.assertIn("result-schema-version", str(caught.exception))

    def test_an_ephemeral_run_cannot_be_resumed_through_an_invented_reference(self):
        #: §5 + the brief: "Ephemeral runs cannot be resumed". The sanctioned
        #: door is shut, and this is the window beside it: the ephemeral run's
        #: id is on the result, and `AgentRequest` only ever refused
        #: ephemeral+reference when the NEW request was ephemeral -- it never
        #: learned that the SOURCE session was.
        ephemeral = self.world.request(
            ephemeral=True,
            executable=str(
                self.world.child("eph-src", events=_session_events("sess-ephemeral"))
            ),
            output_dir=str(self.world.outdir("out-eph-src")),
        )
        result = ada.wait(self.start(ephemeral))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.session_id, "sess-ephemeral")

        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "ephemeral-cannot-resume")

        #: and the id, which is right there on the result, buys nothing
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.SessionReference(
                session_id=result.session_id,
                origin_role=result.role,
                origin_stage=result.stage,
            )
        self.assertEqual(caught.exception.reason, "session-reference-unminted")

    def test_a_session_minted_by_one_role_is_refused_for_another(self):
        #: §5: "Each role gets its own session handle." Two identities sharing
        #: one session was accepted, and the result recorded nothing a reader
        #: could catch it with: the other role's id appeared only in the argv
        #: and in agent-request.json, neither of which the result-reading
        #: checker consults.
        reference = self.minted_reference("vela-boot", role="vela", session_id="sess-vela-only")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(role="talos", stage="bus", session_reference=reference)
        self.assertEqual(caught.exception.reason, "session-reference-role-mismatch")

    def test_a_resumed_run_records_the_reference_it_spent(self):
        reference = self.minted_reference("cont", role="hermes", session_id="sess-hermes-1")
        request = self.world.request(
            role="hermes",
            stage="bus",
            session_reference=reference,
            executable=str(self.world.child("cont-bus")),
            output_dir=str(self.world.outdir("out-cont-bus")),
        )
        result = ada.wait(self.start(request))

        #: continuity is checkable from the RESULT alone, which is what a
        #: checker reads
        self.assertEqual(result.invocation, "resume")
        self.assertEqual(result.resumed_session_id, "sess-hermes-1")
        self.assertEqual(result.resumed_origin_role, "hermes")
        self.assertEqual(result.resumed_origin_stage, "boot")
        self.assertEqual(
            result.resumed_origin_provenance, ada.SESSION_PROVENANCE_MINTED
        )
        #: a fresh start records no resumed reference at all
        fresh = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("cont-fresh")),
                    output_dir=str(self.world.outdir("out-cont-fresh")),
                )
            )
        )
        self.assertIsNone(fresh.resumed_session_id)

    def test_a_resume_request_file_round_trips_and_says_the_reference_was_rebuilt(self):
        #: `--retry` has to be able to replay a resume-stage request, so the
        #: request file is the one place a reference is rebuilt rather than
        #: handed over. It says so, and the provenance reaches the result.
        reference = self.minted_reference("rt-mint", session_id="sess-rt")
        out = self.world.outdir("out-rt-resume")
        original = self.world.request(
            stage="bus",
            session_reference=reference,
            executable=str(self.world.child("rt-bus")),
            output_dir=str(out),
        )
        result = ada.wait(self.start(original))
        reloaded = ada.load_request(result.request_file_path)

        self.assertEqual(reloaded.session_reference.session_id, "sess-rt")
        self.assertEqual(reloaded.session_reference.origin_role, "vela")
        self.assertEqual(
            reloaded.session_reference.origin_provenance,
            ada.SESSION_PROVENANCE_REBUILT,
        )
        self.assertEqual(reloaded.role, original.role)
        self.assertEqual(reloaded.stage, original.stage)

    # -- ephemeral -----------------------------------------------------------

    def test_an_ephemeral_run_refuses_to_promise_resumability(self):
        request = self.world.request(
            ephemeral=True,
            executable=str(self.world.child("eph", events=_session_events("sess-eph"))),
            output_dir=str(self.world.outdir("out-eph-run")),
        )
        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertIn("--ephemeral", result.argv)
        self.assertTrue(result.ephemeral)
        #: the id was observed and is recorded as evidence...
        self.assertEqual(result.session_id, "sess-eph")
        #: ...but the adapter will not hand it out as resumable
        self.assertFalse(result.resumable)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "ephemeral-cannot-resume")
        self.assertIn("ephemeral", str(caught.exception).lower())

    def test_an_ephemeral_request_carrying_a_session_reference_is_refused(self):
        reference = self.minted_reference("prior", session_id="sess-prior")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(stage="bus", ephemeral=True, session_reference=reference)
        self.assertEqual(caught.exception.reason, "ephemeral-cannot-resume")

    # -- cancellation ---------------------------------------------------------

    def _start_stubborn(self, tag: str):
        heartbeat_self = self.world.artifacts / f"{tag}-self.beat"
        heartbeat_grandchild = self.world.artifacts / f"{tag}-grandchild.beat"
        pid_path = self.world.artifacts / f"{tag}-grandchild.pid"
        executable = str(
            self.world.child(
                tag,
                mode="stubborn",
                heartbeat_self=str(heartbeat_self),
                heartbeat_grandchild=str(heartbeat_grandchild),
                grandchild_pid_path=str(pid_path),
                max_seconds=60,
            )
        )
        request = self.world.request(
            executable=executable, output_dir=str(self.world.outdir(f"out-{tag}"))
        )
        handle = self.start(request)
        self.assertTrue(
            _wait_until(lambda: pid_path.exists(), 15.0),
            "the controlled child never forked its grandchild",
        )
        grandchild_pid = int(pid_path.read_text().strip())
        self.assertTrue(
            _wait_until(
                lambda: _read_counter(heartbeat_self) > 0
                and _read_counter(heartbeat_grandchild) > 0,
                15.0,
            ),
            "child and grandchild never both started heartbeating",
        )
        return handle, grandchild_pid, heartbeat_self, heartbeat_grandchild

    def assert_stopped(self, path: Path, label: str) -> None:
        """A heartbeat that no longer advances is a process that no longer runs.

        Portable in a way a pid check is not: a killed process that has not been
        reaped still answers to its pid, and on the verification host the
        reaping parent may be something neither this test nor the adapter owns.
        """
        first = _read_counter(path)
        self.assertGreater(first, 0, f"{label} was never alive to begin with")
        time.sleep(0.4)
        self.assertEqual(
            _read_counter(path),
            first,
            f"{label} is still running after cancel() returned; §5 requires "
            f"cancellation to terminate the child PROCESS GROUP and escalate to "
            f"kill after a short grace",
        )

    def test_cancel_kills_a_stubborn_child_and_its_grandchild(self):
        handle, grandchild_pid, beat_self, beat_grandchild = self._start_stubborn("stubborn")
        child_pid = handle.pid

        result = ada.cancel(handle, grace_seconds=0.3)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertTrue(
            result.escalated_to_kill,
            "the child ignores SIGTERM, so a cancel that did not escalate cannot "
            "have stopped it",
        )
        self.assert_stopped(beat_self, "the child")
        self.assert_stopped(beat_grandchild, "the grandchild")
        self.assertFalse(ada.process_is_running(child_pid), "child pid still running")
        self.assertFalse(
            ada.process_is_running(grandchild_pid), "grandchild pid still running"
        )
        self.assertFalse(result.child_still_running)

    def test_cancel_retains_the_partial_output_and_never_reads_as_a_pass(self):
        handle, _, _, _ = self._start_stubborn("partial")
        result = ada.cancel(handle, grace_seconds=0.3)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))
        #: partial raw output is retained and readable
        self.assertTrue(Path(result.jsonl_path).exists())
        self.assertGreater(result.event_count, 0)
        self.assertIn("session.created", Path(result.jsonl_path).read_text())
        self.assertTrue(Path(result.stderr_path).exists())
        #: the id the stream published before the kill is retained as evidence,
        #: but a cancelled run never offers a session for a later stage to
        #: continue from
        self.assertFalse(result.resumable)
        self.assertEqual(result.session_id, "sess-partial")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "session-not-resumable")

    def _start_launcher(self, tag: str):
        """A child that forks a worker into its own group and then EXITS.

        `_start_stubborn` keeps the direct child alive, so it can only ever
        exercise the branch where `cancel()` finds something to signal. This is
        the other branch, and it is the one a real agent CLI wrapper produces.
        """
        heartbeat_grandchild = self.world.artifacts / f"{tag}-grandchild.beat"
        pid_path = self.world.artifacts / f"{tag}-grandchild.pid"
        executable = str(
            self.world.child(
                tag,
                mode="launcher",
                heartbeat_grandchild=str(heartbeat_grandchild),
                grandchild_pid_path=str(pid_path),
                max_seconds=60,
            )
        )
        request = self.world.request(
            executable=executable, output_dir=str(self.world.outdir(f"out-{tag}"))
        )
        handle = self.start(request)
        self.assertTrue(
            _wait_until(lambda: pid_path.exists(), 15.0),
            "the controlled child never forked its worker",
        )
        grandchild_pid = int(pid_path.read_text().strip())
        self.assertTrue(
            _wait_until(lambda: _read_counter(heartbeat_grandchild) > 0, 15.0),
            "the worker never started heartbeating",
        )
        #: and the launcher itself is gone before cancel() is called
        self.assertTrue(
            _wait_until(lambda: handle.process.poll() is not None, 15.0),
            "the launcher never exited",
        )
        return handle, grandchild_pid, heartbeat_grandchild

    def test_cancel_kills_a_worker_left_behind_by_a_child_that_already_exited(self):
        #: §5: "Cancellation terminates the child process group". The group --
        #: not "the group if the direct child is still alive". Signalling only
        #: while `poll()` is None left a real worker writing inside the fixture
        #: under a result that reported nothing running.
        handle, grandchild_pid, beat_grandchild = self._start_launcher("launcher")
        self.assertTrue(ada.process_is_running(grandchild_pid))

        result = ada.cancel(handle, grace_seconds=0.3)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertFalse(result.is_pass)
        self.assert_stopped(beat_grandchild, "the orphaned worker")
        self.assertFalse(
            ada.process_is_running(grandchild_pid),
            "the worker survived a cancel that reported success",
        )
        #: the worker ignores SIGTERM, so a cancel that stopped it escalated
        self.assertTrue(result.escalated_to_kill)
        #: and liveness is reported for the GROUP, not for a direct pid that was
        #: already gone before cancel() was called
        self.assertFalse(result.child_still_running)
        self.assertEqual(result.surviving_group_pids, ())

    def test_a_completed_run_whose_worker_outlives_it_is_not_qualifying_evidence(self):
        #: `cancel()` learned to read the group; `_finish()` did not -- it
        #: hardcoded `child_still_running=False` and never set
        #: `surviving_group_pids`, so the SAME launcher child driven through
        #: `wait()` instead of `cancel()` came back `completed`, `is_pass`,
        #: `evidence_is_qualifying` with the worker still writing inside
        #: `fixture_root`: the tree the next stage runs in and the independent
        #: verifier hashes. The direct child exiting 0 is not the work stopping.
        handle, worker_pid, beat_worker = self._start_launcher("survivor")

        result = ada.wait(handle)

        #: the run itself did exit 0, and the evidence says so
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.exit_code, 0)
        #: ...but the stage is not over, and that is OBSERVED, not asserted
        self.assertTrue(
            result.child_still_running,
            "the worker is still running in this run's process group and the "
            "result claimed nothing was",
        )
        self.assertIn(worker_pid, result.surviving_group_pids)
        self.assertIn(
            ada.QUALIFICATION_GAP_SURVIVORS, ada.qualification_gaps(result)
        )
        self.assertFalse(
            ada.evidence_is_qualifying(result),
            "a pass whose process group still holds a live member cannot be "
            "qualifying evidence: the bytes under test are still being mutated",
        )
        #: and a checker reading the directory sees the same thing
        on_disk = ada.load_result(
            str(Path(handle.request.output_dir) / ada.RESULT_FILE_NAME)
        )
        self.assertTrue(on_disk["child_still_running"])
        self.assertIn(worker_pid, on_disk["surviving_group_pids"])
        self.assertFalse(on_disk["evidence_is_qualifying"])
        self.assertIn(ada.QUALIFICATION_GAP_SURVIVORS, on_disk["qualification_gaps"])

        #: the worker really is still writing, which is the point
        self.assertTrue(ada.process_is_running(worker_pid))
        ada.cancel(handle, grace_seconds=0.3)
        self.assert_stopped(beat_worker, "the orphaned worker")

    def test_group_liveness_sees_a_worker_the_direct_pid_cannot_report(self):
        #: The same reading in the other direction. `child_still_running` was
        #: computed from the direct pid alone, so it could never report a live
        #: grandchild even when the adapter knew the pgid; the answer has to
        #: come from the group, and this is the reader that supplies it.
        handle, grandchild_pid, _ = self._start_launcher("launcher-live")
        survivors = ada.group_members_running(handle.pgid)
        self.assertIn(
            grandchild_pid,
            survivors,
            "the worker is running in the child's process group and the group "
            "reader did not see it",
        )
        self.assertNotIn(handle.pid, survivors, "the exited launcher is not a survivor")
        #: and a group with nothing in it reports nothing
        ada.cancel(handle, grace_seconds=0.3)
        self.assertEqual(ada.group_members_running(handle.pgid), ())

    def test_cancel_preserves_an_action_required_result_instead_of_erasing_it(self):
        #: §6 requires "a bounded actionable status, never silent success or
        #: silent waiting". An orchestrator's `finally: cancel(handle)` used to
        #: overwrite ACTION REQUIRED with a generic `cancelled` carrying
        #: action_required=None -- the one named next action, destroyed by
        #: hygiene, with the file on disk the only surviving copy.
        empty = self.world.root / "nothing-at-all"
        empty.mkdir()
        out = self.world.outdir("out-cancel-action")
        request = self.world.request(output_dir=str(out))

        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            handle = self.start(request)
            first = ada.wait(handle)
        self.assertEqual(first.status, ada.STATUS_ACTION_REQUIRED)

        cancelled = ada.cancel(handle, grace_seconds=0.1)

        self.assertEqual(cancelled.status, ada.STATUS_ACTION_REQUIRED)
        self.assertIsNotNone(cancelled.action_required)
        self.assertEqual(
            cancelled.action_required["reason"], ada.REASON_ADAPTER_MISSING
        )
        self.assertEqual(
            cancelled.action_required["resume_command"][-2:],
            ["--retry", cancelled.action_required["request_file"]],
        )
        #: and asking again still gets the actionable status, not the cancel
        self.assertEqual(ada.wait(handle).status, ada.STATUS_ACTION_REQUIRED)
        self.assertIs(handle.terminal_result, cancelled)
        #: the preserved result is the SAME evidence with the cancel recorded
        #: beside it, not a different one: everything the first result said
        #: about the run is unchanged
        self.assertEqual(cancelled.started_at, first.started_at)
        self.assertEqual(cancelled.ended_at, first.ended_at)
        self.assertEqual(cancelled.action_required, first.action_required)
        self.assertTrue(cancelled.cancel_requested_at)
        #: the cancel did not produce this status either, and says so
        self.assertIs(cancelled.cancel_applied, False)

    def test_cancel_after_a_completed_wait_does_not_rewrite_the_recorded_status(self):
        request = self.world.request(
            executable=str(self.world.child("keep")),
            output_dir=str(self.world.outdir("out-keep")),
        )
        handle = self.start(request)
        finished = ada.wait(handle)
        self.assertEqual(finished.status, ada.STATUS_COMPLETED)
        self.assertTrue(ada.evidence_is_qualifying(finished))

        cancelled = ada.cancel(handle, grace_seconds=0.1)

        #: THE STATUS IS PRESERVED AND THE QUALIFICATION IS NOT (Talos T69).
        #: The run really did complete and the cancel did not produce that, so
        #: rewriting the status would destroy evidence by hygiene -- but a
        #: cancelled run may not be spent as agent-mode evidence either, because
        #: an orchestrator that cancels what it already waited to completion has
        #: a bug and fail-closed is the cheap direction: a false negative costs
        #: a rerun, a false positive is a release claim nobody can take back.
        self.assertEqual(cancelled.status, ada.STATUS_COMPLETED)
        self.assertEqual(cancelled.exit_code, 0)
        self.assertTrue(cancelled.is_pass)
        self.assertFalse(
            ada.evidence_is_qualifying(cancelled),
            "a cancel was requested on this run, so its evidence must not "
            "qualify however the run itself ended",
        )
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED,
            ada.qualification_gaps(cancelled),
        )
        #: and the result says the cancel did not produce this outcome
        self.assertIs(cancelled.cancel_applied, False)
        self.assertEqual(ada.wait(handle).status, ada.STATUS_COMPLETED)
        #: nothing the first result said about the RUN was rewritten
        self.assertEqual(cancelled.started_at, finished.started_at)
        self.assertEqual(cancelled.ended_at, finished.ended_at)
        self.assertEqual(cancelled.session_id, finished.session_id)
        self.assertEqual(cancelled.argv, finished.argv)

        #: ...BUT A CANCEL HAPPENED AND THE GROUP WAS SIGNALLED, and an evidence
        #: directory that shows a clean pass and says nothing about either is
        #: silent about the one thing this call did. §5's sentence is
        #: unconditional ("it never returns PASS"), and preserving a recorded
        #: pass is this module's reading of it -- the cancel did not BUILD the
        #: pass, and destroying real evidence as hygiene is the defect that
        #: preservation fixed. The reading is defensible only while the cancel
        #: is visible in the evidence, which is what these lines pin. Argus owns
        #: the ruling on whether the sentence is to be read literally instead.
        self.assertTrue(
            cancelled.cancel_requested_at,
            "a cancel that returns a preserved PASS must at least record that a "
            "cancel was requested",
        )
        self.assertIs(cancelled.cancel_escalated_to_kill, False)
        self.assertEqual(cancelled.cancel_surviving_group_pids, ())
        self.assertIs(handle.terminal_result, cancelled)

        #: and it reaches disk, because a checker reads the directory and not
        #: this process's memory
        on_disk = json.loads(
            (Path(request.output_dir) / ada.RESULT_FILE_NAME).read_text()
        )
        self.assertEqual(on_disk["status"], ada.STATUS_COMPLETED)
        self.assertEqual(on_disk["exit_code"], 0)
        self.assertTrue(on_disk["is_pass"])
        self.assertEqual(on_disk["cancel_requested_at"], cancelled.cancel_requested_at)
        self.assertIs(on_disk["cancel_applied"], False)
        self.assertIs(on_disk["cancel_escalated_to_kill"], False)
        self.assertTrue(
            [k for k in on_disk if "cancel" in k.lower()],
            "the on-disk evidence names no cancel field at all",
        )
        #: the gap is on disk too -- a checker reads the directory, and "this
        #: pass was cancelled" has to survive the process that observed it
        self.assertFalse(on_disk["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED, on_disk["qualification_gaps"]
        )
        reread = ada.load_result(str(Path(request.output_dir) / ada.RESULT_FILE_NAME))
        self.assertFalse(reread["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED, reread["qualification_gaps"]
        )

    def test_cancel_cannot_return_a_pass_even_for_a_process_that_already_finished(self):
        request = self.world.request(
            executable=str(self.world.child("done")),
            output_dir=str(self.world.outdir("out-done")),
        )
        handle = self.start(request)
        self.assertTrue(_wait_until(lambda: handle.process.poll() is not None, 15.0))
        #: NOT waited on: no terminal result was ever recorded, so there is
        #: nothing for cancel() to preserve and it builds its own. (The
        #: cancel-after-wait case is the test above, and preserving a recorded
        #: PASS there is not cancel() returning one -- it never built it.)
        self.assertIsNone(handle.terminal_result)
        result = ada.cancel(handle, grace_seconds=0.1)
        #: §5: cancellation "never returns PASS". No expression that builds a
        #: result in cancel() evaluates to a completed status.
        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))

    def test_a_child_that_handles_sigterm_is_stopped_by_it_without_escalation(self):
        #: §5: cancellation "terminates the child process group, escalates to
        #: kill after a short grace". Every cancellation test in this file used
        #: a child that IGNORES SIGTERM, so all of them passed on the escalation
        #: alone: replacing `self._signal_group(pgid, SIGTERM)` with `pass` left
        #: the whole suite green, because SIGKILL a grace later stopped the
        #: stubborn child just the same. What that mutation costs is the polite
        #: half of the contract -- a real agent CLI that flushes its transcript
        #: and closes its session on SIGTERM would be killed mid-write every
        #: time, and the partial output §5 requires be retained is exactly what
        #: is lost. This child exits 0 on SIGTERM and records that it got one.
        marker = self.world.artifacts / "graceful.marker"
        heartbeat = self.world.artifacts / "graceful.beat"
        executable = str(
            self.world.child(
                "graceful",
                mode="graceful",
                sigterm_marker=str(marker),
                heartbeat_self=str(heartbeat),
                max_seconds=60,
            )
        )
        out = self.world.outdir("out-graceful")
        handle = self.start(self.world.request(executable=executable, output_dir=str(out)))
        self.assertTrue(
            _wait_until(lambda: _read_counter(heartbeat) > 0, 15.0),
            "the controlled child never started heartbeating",
        )

        result = ada.cancel(handle, grace_seconds=2.0)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assertTrue(
            marker.is_file(),
            "the child never received SIGTERM; cancellation reached it only as "
            "a kill, so nothing was given the chance to shut down cleanly",
        )
        self.assertEqual(marker.read_text().strip(), f"sigterm-{int(signal.SIGTERM)}")
        self.assertIs(
            result.escalated_to_kill,
            False,
            "this child exits 0 on SIGTERM well inside the grace, so a cancel "
            "that escalated did not wait for the termination it asked for",
        )
        #: partial output retained and readable, which is the thing a graceful
        #: shutdown exists to make possible
        self.assertGreater(result.event_count, 0)
        self.assertEqual(result.session_id, "sess-graceful")
        self.assertIn("session.created", Path(result.jsonl_path).read_text())
        self.assertTrue(Path(result.stderr_path).exists())
        self.assert_stopped(heartbeat, "the child")
        #: and a cancellation is never a pass, however politely it landed
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))
        self.assertIs(result.cancel_applied, True)

    def _start_escapee(self, tag: str):
        """A child whose worker calls `setsid()`: same run, different group."""
        heartbeat_self = self.world.artifacts / f"{tag}-self.beat"
        heartbeat_worker = self.world.artifacts / f"{tag}-worker.beat"
        pid_path = self.world.artifacts / f"{tag}-worker.pid"
        executable = str(
            self.world.child(
                tag,
                mode="escapee",
                heartbeat_self=str(heartbeat_self),
                heartbeat_grandchild=str(heartbeat_worker),
                grandchild_pid_path=str(pid_path),
                max_seconds=60,
            )
        )
        handle = self.start(
            self.world.request(
                executable=executable, output_dir=str(self.world.outdir(f"out-{tag}"))
            )
        )
        self.assertTrue(
            _wait_until(lambda: pid_path.exists(), 15.0),
            "the controlled child never forked its worker",
        )
        worker_pid = int(pid_path.read_text().strip())
        self.reap_pid_later(worker_pid)
        self.assertTrue(
            _wait_until(
                lambda: _read_counter(heartbeat_self) > 0
                and _read_counter(heartbeat_worker) > 0,
                15.0,
            ),
            "child and worker never both started heartbeating",
        )
        return handle, worker_pid, heartbeat_self, heartbeat_worker

    def test_a_worker_that_left_the_process_group_is_hunted_by_pid_and_named(self):
        #: THE GROUP IS NOT THE WHOLE STAGE. One `setsid()` and a worker is in
        #: its own session and its own process group: `killpg` cannot reach it,
        #: `group_members_running` cannot see it, and the result said nothing
        #: was left running while it kept writing inside `fixture_root` -- the
        #: tree the next stage runs in and the independent verifier hashes. An
        #: agent CLI that daemonises a helper produces exactly this shape.
        handle, worker_pid, beat_self, beat_worker = self._start_escapee("escapee")

        #: it really is outside everything the group signal can reach...
        self.assertNotIn(worker_pid, ada.group_members_running(handle.pgid))
        #: ...and findable only as a descendant, and only while its parent lives
        self.assertIn(worker_pid, ada.descendants_running(handle.pid))
        self.assertTrue(ada.process_is_running(worker_pid))

        result = ada.cancel(handle, grace_seconds=0.3)

        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assert_stopped(beat_worker, "the escaped worker")
        self.assert_stopped(beat_self, "the child")
        self.assertFalse(
            ada.process_is_running(worker_pid),
            "the worker left the process group and survived a cancel that "
            "reported the stage stopped",
        )
        #: and it is NAMED: the cancel had to hunt it by pid, which is a fact
        #: about this stage a reader should not have to reconstruct
        self.assertIn(worker_pid, result.cancel_killed_pids)
        self.assertEqual(result.descendants_alive, ())
        self.assertFalse(result.child_still_running)
        self.assertEqual(
            result.liveness_scope, ada.LIVENESS_SCOPE_GROUP_AND_DESCENDANTS
        )
        on_disk = ada.load_result(
            str(Path(handle.request.output_dir) / ada.RESULT_FILE_NAME)
        )
        self.assertIn(worker_pid, on_disk["cancel_killed_pids"])
        self.assertEqual(
            on_disk["liveness_scope"], ada.LIVENESS_SCOPE_GROUP_AND_DESCENDANTS
        )
        self.assertFalse(on_disk["evidence_is_qualifying"])

    def test_every_result_records_the_scope_its_liveness_answer_covered(self):
        #: "Nothing is still running" is only as true as the set of processes
        #: that was looked at, and a result that does not say which set cannot
        #: be argued with. A run that launched nothing looked at nothing.
        real = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("scope-real")),
                    output_dir=str(self.world.outdir("out-scope-real")),
                )
            )
        )
        self.assertEqual(
            real.liveness_scope, ada.LIVENESS_SCOPE_GROUP_AND_DESCENDANTS
        )

        fake_out = self.world.outdir("out-scope-fake")
        fake = ada.FakeAdapter()
        fake_result = ada.wait(
            self.start(self.world.request(output_dir=str(fake_out)), adapter=fake),
            adapter=fake,
        )
        self.assertEqual(fake_result.liveness_scope, ada.LIVENESS_SCOPE_NONE)

        empty = self.world.root / "no-adapter-for-scope"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            blocked = ada.wait(
                self.start(
                    self.world.request(
                        output_dir=str(self.world.outdir("out-scope-blocked"))
                    )
                )
            )
        self.assertEqual(blocked.status, ada.STATUS_ACTION_REQUIRED)
        self.assertEqual(blocked.liveness_scope, ada.LIVENESS_SCOPE_NONE)

        #: it reaches disk, and an unknown scope cannot be forged onto a result
        recorded = json.loads(
            (Path(real.output_dir) / ada.RESULT_FILE_NAME).read_text()
        )
        self.assertEqual(
            recorded["liveness_scope"], ada.LIVENESS_SCOPE_GROUP_AND_DESCENDANTS
        )
        forged = self.result_fields(fake_result)
        forged["liveness_scope"] = "everything-obviously"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult(**forged)
        self.assertEqual(caught.exception.reason, "liveness-scope-invalid")

    def test_a_cancel_grace_that_is_not_a_bound_is_refused(self):
        #: §6: "No unbounded polling and no silent judgment-step stall."
        #: `grace_seconds=inf` made `while time.time() < grace_deadline` a loop
        #: with no exit: the escalation after the grace is never reached, so a
        #: child that ignores SIGTERM is never killed and `cancel()` never
        #: returns -- the one call an orchestrator makes in a `finally`. `nan`
        #: is the same hole spelled differently, and it degraded silently to no
        #: grace at all rather than being refused.
        handle, _, beat_self, _ = self._start_stubborn("grace-bound")
        for bad in (float("inf"), float("nan"), -float("inf"), -1.0, "soon"):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                ada.cancel(handle, grace_seconds=bad)
            self.assertEqual(
                caught.exception.reason, "cancel-grace-invalid", repr(bad)
            )
        #: the refusal happened BEFORE anything was signalled, so the handle is
        #: exactly as it was and a real grace still works
        self.assertTrue(
            ada.process_is_running(handle.pid),
            "a refused grace signalled the group anyway",
        )
        result = ada.cancel(handle, grace_seconds=0.3)
        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assert_stopped(beat_self, "the child")

        #: a finite but absurd grace is an intent this module can honour as far
        #: as its own ceiling, so it is clamped rather than refused
        self.assertEqual(
            ada._bounded_grace(ada.MAX_CANCEL_GRACE_SECONDS * 10),
            ada.MAX_CANCEL_GRACE_SECONDS,
        )
        self.assertEqual(ada._bounded_grace(0.25), 0.25)
        self.assertEqual(ada._bounded_grace(0), 0.0)

    def test_the_fake_adapter_refuses_the_same_unbounded_grace(self):
        #: An orchestration test must not be able to pass the fake something the
        #: real adapter refuses, or the fake is the weaker contract.
        request = self.world.request(output_dir=str(self.world.outdir("out-fake-grace")))
        fake = ada.FakeAdapter()
        handle = self.start(request, adapter=fake)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            fake.cancel(handle, grace_seconds=float("inf"))
        self.assertEqual(caught.exception.reason, "cancel-grace-invalid")

    # -- deadlines ------------------------------------------------------------

    def test_wait_past_the_deadline_yields_timeout_with_readable_partial_output(self):
        heartbeat = self.world.artifacts / "slow.beat"
        executable = str(
            self.world.child(
                "slow",
                mode="slow",
                heartbeat_self=str(heartbeat),
                heartbeat_grandchild=str(self.world.artifacts / "slow-g.beat"),
                grandchild_pid_path=str(self.world.artifacts / "slow-g.pid"),
                max_seconds=60,
            )
        )
        request = self.world.request(
            executable=executable,
            timeout_seconds=60.0,
            output_dir=str(self.world.outdir("out-slow")),
        )
        handle = self.start(request)

        started = time.time()
        result = ada.wait(handle, deadline=time.time() + 0.5)
        elapsed = time.time() - started

        self.assertEqual(
            result.status,
            ada.STATUS_TIMEOUT,
            "a wait that outlives its deadline must say timeout; §6's counterexample "
            "row names 'timeout ignored' explicitly",
        )
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))
        self.assertTrue(result.child_still_running)
        self.assertIsNone(result.exit_code)
        self.assertLess(elapsed, 30.0, "wait did not honour the deadline it was given")
        #: partial raw paths present and readable
        self.assertTrue(Path(result.jsonl_path).exists())
        self.assertGreater(result.event_count, 0)
        self.assertIn("session.created", Path(result.jsonl_path).read_text())
        self.assertTrue(Path(result.stderr_path).exists())

        #: the stream published an id before the bound passed, and it is kept as
        #: evidence -- but a run that never finished has no session a later
        #: stage may continue, and the promise surface has to be pinned and not
        #: only the status: dropping `resumable=False` from the timeout result
        #: changed no assertion in this file before this line existed
        self.assertEqual(result.session_id, "sess-slow")
        self.assertFalse(result.resumable)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "session-not-resumable")
        self.assertTrue(result.deadline_exceeded_at)

        #: AND IT REACHES DISK. A checker arrives after this process is gone and
        #: reads the directory; the timeout was only ever an in-memory object
        #: until `_timeout_result` recorded it, and dropping that one call left
        #: every assertion above green while the evidence directory held nothing
        #: at all -- no result, no verdict, no bound.
        out = Path(request.output_dir)
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(on_disk["status"], ada.STATUS_TIMEOUT)
        self.assertTrue(on_disk["deadline_exceeded_at"])
        self.assertEqual(on_disk["timeout_seconds"], request.timeout_seconds)
        self.assertFalse(on_disk["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_NOT_PASS, on_disk["qualification_gaps"]
        )

        #: and the handle is still cancellable, which is how a timed-out run is
        #: cleaned up -- wait() does not kill, cancel() does, in one place
        cancelled = ada.cancel(handle, grace_seconds=0.3)
        self.assertEqual(cancelled.status, ada.STATUS_CANCELLED)
        self.assert_stopped(heartbeat, "the timed-out child")

        #: the same reading after the cancel, from the same file
        after_cancel = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(after_cancel["status"], ada.STATUS_CANCELLED)
        self.assertTrue(after_cancel["cancel_requested_at"])
        self.assertIs(after_cancel["cancel_applied"], True)
        self.assertFalse(after_cancel["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED,
            after_cancel["qualification_gaps"],
        )

    def test_wait_without_an_explicit_deadline_is_bounded_by_the_request_timeout(self):
        executable = str(
            self.world.child(
                "bounded",
                mode="slow",
                heartbeat_self=str(self.world.artifacts / "bounded.beat"),
                heartbeat_grandchild=str(self.world.artifacts / "bounded-g.beat"),
                grandchild_pid_path=str(self.world.artifacts / "bounded-g.pid"),
                max_seconds=60,
            )
        )
        request = self.world.request(
            executable=executable,
            timeout_seconds=0.5,
            output_dir=str(self.world.outdir("out-bounded")),
        )
        handle = self.start(request)
        started = time.time()
        result = ada.wait(handle)
        self.assertEqual(result.status, ada.STATUS_TIMEOUT)
        self.assertLess(time.time() - started, 30.0)
        ada.cancel(handle, grace_seconds=0.3)

    def test_a_run_that_outlived_its_deadline_never_reads_as_completed_later(self):
        #: The laundering path, with no mutation and no private access: call the
        #: public `wait()` twice. It polled the process BEFORE checking the
        #: deadline, so the second call reported the same run as `completed`
        #: with `is_pass` and `evidence_is_qualifying` both true, at an elapsed
        #: time several times its own bound. §6: a reply arriving after the
        #: bound "cannot retroactively flip the completed report".
        executable = str(
            self.world.child(
                "late",
                mode="slow",
                heartbeat_self=str(self.world.artifacts / "late.beat"),
                heartbeat_grandchild=str(self.world.artifacts / "late-g.beat"),
                grandchild_pid_path=str(self.world.artifacts / "late-g.pid"),
                max_seconds=1.5,
            )
        )
        out = self.world.outdir("out-late")
        request = self.world.request(
            executable=executable, timeout_seconds=0.4, output_dir=str(out)
        )
        handle = self.start(request)

        first = ada.wait(handle)
        self.assertEqual(first.status, ada.STATUS_TIMEOUT)
        self.assertFalse(ada.evidence_is_qualifying(first))

        #: let the child finish on its own, exiting 0, and ask again
        self.assertTrue(
            _wait_until(lambda: handle.process.poll() is not None, 30.0),
            "the controlled child never exited",
        )
        second = ada.wait(handle)

        self.assertEqual(
            second.status,
            ada.STATUS_TIMEOUT,
            "a run already recorded as timed out was laundered into a pass by "
            "calling wait() again after the process finally exited",
        )
        self.assertFalse(second.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(second))
        self.assertFalse(second.resumable)
        #: the late exit is still recorded -- it is evidence, not a secret
        self.assertEqual(second.exit_code, 0)
        self.assertTrue(second.deadline_exceeded_at)
        #: the bound is on the result, so "did it finish in time" is answerable
        #: from the evidence a checker reads rather than only from the request
        self.assertEqual(second.timeout_seconds, request.timeout_seconds)
        self.assertGreater(second.elapsed_seconds, request.timeout_seconds)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            second.session_reference()
        self.assertEqual(caught.exception.reason, "session-not-resumable")

    def test_a_run_that_finished_inside_its_bound_is_not_a_timeout_when_asked_late(self):
        #: The mirror of the laundering test above, and the direction that was
        #: broken: the bound used to be stamped BEFORE the process was polled,
        #: so it was judged against WHEN THE ORCHESTRATOR ASKED rather than
        #: against what the run did. A child that exits 0 in 30ms against a
        #: half-second bound was recorded `status: timeout`, `exit_code: 0`,
        #: `is_pass: False`, `qualifying: False` -- a real passing agent session
        #: turned into non-qualifying evidence by the orchestrator being busy.
        #: §5 drains three concurrent identities serially, so being asked late
        #: is the normal case, not an edge one.
        out = self.world.outdir("out-late-look")
        request = self.world.request(
            executable=str(self.world.child("late-look")),
            timeout_seconds=0.5,
            output_dir=str(out),
        )
        handle = self.start(request)
        self.assertTrue(
            _wait_until(lambda: handle.exit_epoch is not None, 15.0),
            "the controlled child never exited",
        )
        #: the scenario's own precondition, asserted rather than assumed: this
        #: child has to have finished INSIDE the bound for the question to be
        #: the one being asked. A machine slow enough to break this fails here,
        #: naming itself, instead of failing an adapter assertion below.
        self.assertLess(
            handle.exit_epoch - handle.started_epoch,
            request.timeout_seconds,
            "the controlled child did not exit inside its own bound on this "
            "machine, so this scenario cannot test being asked late",
        )
        #: the orchestrator is elsewhere until well past this stage's bound
        time.sleep(0.8)
        self.assertGreater(time.time(), handle.deadline_from_request)

        result = ada.wait(handle)

        self.assertEqual(
            result.status,
            ada.STATUS_COMPLETED,
            "a run that exited 0 inside its bound must read as completed even "
            "when the first wait() looks at it after the bound has passed",
        )
        self.assertEqual(result.exit_code, 0)
        self.assertTrue(result.is_pass)
        self.assertTrue(ada.evidence_is_qualifying(result))
        self.assertEqual(ada.qualification_gaps(result), ())
        self.assertIsNone(result.deadline_exceeded_at)
        #: and the lateness of the LOOK is still recorded, because "the pass was
        #: observed after its bound" is a fact about this evidence
        self.assertTrue(result.exit_observed_after_bound)
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertTrue(on_disk["exit_observed_after_bound"])
        self.assertEqual(on_disk["status"], ada.STATUS_COMPLETED)

    def test_a_run_that_exited_after_its_bound_is_a_timeout_however_late_it_is_read(self):
        #: THE OTHER HALF OF "ASKED LATE", AND THE HALF INFERENCE GOT WRONG.
        #: `wait()` polled the process before it looked at the clock, so the
        #: only exit time it had was the moment somebody got round to asking: a
        #: child that ran 2.0s against a 0.5s bound and was first read at 4s
        #: presented exactly the same evidence as one that exited at 0.03s, and
        #: was recorded `completed`, `is_pass`, `evidence_is_qualifying` -- a
        #: stage that blew its bound by four times, admitted as agent-mode
        #: evidence. Nothing in the result could contradict it. The watcher
        #: thread stamps the child's own exit instant, so the bound is judged
        #: against the RUN.
        out = self.world.outdir("out-exit-after-bound")
        executable = str(
            self.world.child(
                "exit-after-bound",
                mode="slow",
                heartbeat_self=str(self.world.artifacts / "exit-after-bound.beat"),
                max_seconds=2.0,
            )
        )
        request = self.world.request(
            executable=executable, timeout_seconds=0.5, output_dir=str(out)
        )
        handle = self.start(request)

        self.assertTrue(
            _wait_until(lambda: handle.exit_epoch is not None, 30.0),
            "the controlled child never exited",
        )
        #: observed, by a thread that was waiting when it happened
        self.assertEqual(handle.exit_code, 0)
        ran_for = handle.exit_epoch - handle.started_epoch
        self.assertGreater(ran_for, request.timeout_seconds)
        #: and nobody looks until long after both the bound and the exit
        while time.time() - handle.started_epoch < 4.0:
            time.sleep(0.05)

        result = ada.wait(handle)

        self.assertEqual(
            result.status,
            ada.STATUS_TIMEOUT,
            "a run that exited after its bound is late whenever it is read; "
            "judging the bound by when the orchestrator looked admitted it as a "
            "clean pass",
        )
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))
        self.assertTrue(result.deadline_exceeded_at)
        #: the late exit code is retained -- it is evidence, not a secret
        self.assertEqual(result.exit_code, 0)
        #: nothing to kill: the child is gone, and the result says so rather
        #: than sending an orchestrator after a process that is not there
        self.assertFalse(result.child_still_running)
        self.assertEqual(result.surviving_group_pids, ())
        self.assertEqual(result.descendants_alive, ())
        #: partial output retained and readable
        self.assertGreater(result.event_count, 0)
        self.assertIn("session.created", Path(result.jsonl_path).read_text())
        #: elapsed is measured to the child's own exit, not to the look
        self.assertGreaterEqual(result.elapsed_seconds, ran_for - 0.05)
        self.assertLess(
            result.elapsed_seconds,
            3.0,
            "elapsed_seconds was measured to the moment someone asked rather "
            "than to the moment the run ended",
        )
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(on_disk["status"], ada.STATUS_TIMEOUT)
        self.assertFalse(on_disk["evidence_is_qualifying"])

    def test_a_run_that_exited_inside_its_bound_completes_however_late_it_is_read(self):
        #: The mirror, and the direction a naive "stamp the bound when asked"
        #: fix breaks: §5 drains three concurrent identities serially, so a
        #: stage that finished in 30ms is routinely first looked at seconds
        #: later. It passed, and being asked late does not unpass it.
        out = self.world.outdir("out-exit-inside-bound")
        request = self.world.request(
            executable=str(self.world.child("exit-inside-bound")),
            timeout_seconds=0.5,
            output_dir=str(out),
        )
        handle = self.start(request)
        self.assertTrue(
            _wait_until(lambda: handle.exit_epoch is not None, 15.0),
            "the controlled child never exited",
        )
        ran_for = handle.exit_epoch - handle.started_epoch
        self.assertLess(
            ran_for,
            request.timeout_seconds,
            "the controlled child did not exit inside its own bound on this "
            "machine, so this scenario cannot test being asked late",
        )
        while time.time() - handle.started_epoch < 0.8:
            time.sleep(0.02)

        result = ada.wait(handle)

        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertTrue(result.is_pass)
        self.assertTrue(ada.evidence_is_qualifying(result))
        self.assertIsNone(result.deadline_exceeded_at)
        #: the lateness of the LOOK is recorded, and decides nothing
        self.assertTrue(result.exit_observed_after_bound)
        self.assertLess(result.elapsed_seconds, request.timeout_seconds)

    def test_a_bound_missed_under_a_shortened_deadline_survives_a_later_wait(self):
        #: `wait(deadline=...)` may bring a stage's bound FORWARD, and once a
        #: wait has seen the run miss that shortened deadline the run is late
        #: for good -- including on a later wait that judges it against the
        #: request's own, more generous bound, which the child does meet. §6: a
        #: reply arriving after the bound "cannot retroactively flip the
        #: completed report".
        out = self.world.outdir("out-shortened")
        executable = str(
            self.world.child(
                "shortened",
                mode="slow",
                heartbeat_self=str(self.world.artifacts / "shortened.beat"),
                max_seconds=1.0,
            )
        )
        request = self.world.request(
            executable=executable, timeout_seconds=30.0, output_dir=str(out)
        )
        handle = self.start(request)

        first = ada.wait(handle, deadline=time.time() + 0.2)
        self.assertEqual(first.status, ada.STATUS_TIMEOUT)
        self.assertTrue(first.deadline_exceeded_at)

        self.assertTrue(
            _wait_until(lambda: handle.exit_epoch is not None, 30.0),
            "the controlled child never exited",
        )
        second = ada.wait(handle)

        self.assertEqual(
            second.status,
            ada.STATUS_TIMEOUT,
            "the run was already seen to miss a deadline; finishing inside the "
            "request's own bound afterwards does not undo that",
        )
        self.assertEqual(second.exit_code, 0)
        self.assertFalse(ada.evidence_is_qualifying(second))
        self.assertLess(second.elapsed_seconds, request.timeout_seconds)

    def test_a_non_finite_wait_deadline_falls_back_to_the_request_bound(self):
        #: §6: "No unbounded polling and no silent judgment-step stall."
        #: `min(nan, bound)` is nan and `time.time() >= nan` is false forever;
        #: `inf` never arrives either. Both turned `wait()` into a poll nothing
        #: inside this process would ever end -- the child was only stopped by
        #: an outer `timeout` command. A deadline that is not a time falls back
        #: to the bound the request declared, which always is one.
        for label, bad in (("nan", float("nan")), ("inf", float("inf"))):
            executable = str(
                self.world.child(
                    f"nonfinite-{label}",
                    mode="slow",
                    heartbeat_self=str(self.world.artifacts / f"nonfinite-{label}.beat"),
                    max_seconds=60,
                )
            )
            request = self.world.request(
                executable=executable,
                timeout_seconds=0.5,
                output_dir=str(self.world.outdir(f"out-nonfinite-{label}")),
            )
            handle = self.start(request)
            started = time.time()
            result = ada.wait(handle, deadline=bad)
            self.assertEqual(
                result.status,
                ada.STATUS_TIMEOUT,
                f"deadline={label} was accepted as a bound",
            )
            self.assertLess(
                time.time() - started,
                30.0,
                f"deadline={label} made wait() poll past the request's bound",
            )
            self.assertTrue(result.deadline_exceeded_at)
            ada.cancel(handle, grace_seconds=0.3)

    def test_an_explicit_deadline_cannot_extend_the_bound_the_request_declared(self):
        #: §5: "an explicitly configured agent-execution adapter and a bounded
        #: timeout". The request's `timeout_seconds` IS that bound, and it was
        #: not one: `wait()` used the caller's deadline verbatim, so a stage
        #: declaring 0.5s and waited with `time.time() + 30` ran 2.5s and came
        #: back a completed, qualifying pass with `deadline_exceeded_at: None`.
        #: The whole one-way deadline machinery was simply never engaged.
        executable = str(
            self.world.child(
                "over-bound",
                mode="slow",
                heartbeat_self=str(self.world.artifacts / "over-bound.beat"),
                heartbeat_grandchild=str(self.world.artifacts / "over-bound-g.beat"),
                grandchild_pid_path=str(self.world.artifacts / "over-bound-g.pid"),
                max_seconds=60,
            )
        )
        request = self.world.request(
            executable=executable,
            timeout_seconds=0.5,
            output_dir=str(self.world.outdir("out-over-bound")),
        )
        handle = self.start(request)
        started = time.time()
        result = ada.wait(handle, deadline=time.time() + 3600.0)
        elapsed = time.time() - started

        self.assertEqual(
            result.status,
            ada.STATUS_TIMEOUT,
            "a caller's later deadline must not extend the bound the stage "
            "declared; §6's counterexample row is 'timeout ignored'",
        )
        self.assertLess(elapsed, 30.0, "wait() honoured the caller instead of the request")
        self.assertTrue(result.deadline_exceeded_at)
        self.assertFalse(ada.evidence_is_qualifying(result))
        #: and an EARLIER deadline still shortens it -- the request is a
        #: ceiling, not a replacement
        ada.cancel(handle, grace_seconds=0.3)

    def test_a_non_positive_timeout_is_refused(self):
        for bad in (0, -1, -0.5):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                self.world.request(timeout_seconds=bad)
            self.assertEqual(caught.exception.reason, "timeout-invalid")

    def test_a_non_finite_or_absurd_timeout_is_refused(self):
        #: `inf` and `nan` are numbers and both survive `> 0` -- `nan` because
        #: every comparison with it is False. Either one accepted at this layer
        #: turns `wait()` into an unbounded poll: `time.time() >= nan` is never
        #: true, so a child sleeping 600s was only ever stopped by an outer
        #: `timeout` command. §6: "No unbounded polling and no silent
        #: judgment-step stall."
        for bad in (float("inf"), float("nan"), -float("inf")):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                self.world.request(timeout_seconds=bad)
            self.assertEqual(
                caught.exception.reason,
                "timeout-invalid",
                f"timeout_seconds={bad!r} was accepted as a bound",
            )
        #: and a finite but absurd bound is a decision, not a poll length
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(timeout_seconds=ada.MAX_TIMEOUT_SECONDS + 1)
        self.assertEqual(caught.exception.reason, "timeout-invalid")
        #: the boundary itself is accepted
        self.assertEqual(
            self.world.request(timeout_seconds=ada.MAX_TIMEOUT_SECONDS).timeout_seconds,
            ada.MAX_TIMEOUT_SECONDS,
        )

    # -- executable resolution -------------------------------------------------

    def test_the_executable_is_resolved_from_explicit_configuration(self):
        executable = str(self.world.child("explicit"))
        request = self.world.request(
            executable=executable, output_dir=str(self.world.outdir("out-explicit"))
        )
        self.assertEqual(ada.resolve_executable(request), executable)

    def test_the_executable_is_resolved_from_path_when_none_is_configured(self):
        executable = self.world.child("onpath")
        request = self.world.request(output_dir=str(self.world.outdir("out-onpath")))
        #: prepended, not substituted: the controlled child is a real program
        #: with a real interpreter, and a PATH that cannot find the interpreter
        #: tests the shell, not the adapter
        with mock.patch.dict(os.environ, {"PATH": _path_with(executable.parent)}):
            self.assertEqual(ada.resolve_executable(request), str(executable))
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.executable, str(executable))

    def test_a_configured_executable_that_is_not_executable_is_named_as_such(self):
        blunted = self.world.child("blunt")
        blunted.chmod(0o644)
        request = self.world.request(
            executable=str(blunted), output_dir=str(self.world.outdir("out-blunt"))
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.resolve_executable(request)
        self.assertEqual(caught.exception.reason, ada.REASON_ADAPTER_NOT_EXECUTABLE)

    def test_a_configured_bare_name_is_resolved_through_path_not_returned_raw(self):
        #: §5: "resolved from explicit configuration or PATH". A configured
        #: BARE NAME is the branch that uses both, and no test reached it: the
        #: other two configure an absolute path (which takes the `is_absolute`
        #: branch) or configure nothing. Replacing the `shutil.which` call in
        #: that branch with the raw string changed no assertion in this file.
        #: What that mutation costs is real: the adapter would hand a bare name
        #: to `Popen`, so a missing CLI escapes as an uncaught FileNotFoundError
        #: instead of the ACTION REQUIRED §5 requires.
        executable = self.world.child("bare-name")
        directory = executable.parent
        named = self.world.artifacts / "aliased-cli"
        named.write_text(executable.read_text())
        named.chmod(0o755)
        request = self.world.request(
            executable="aliased-cli",
            output_dir=str(self.world.outdir("out-bare-name")),
        )
        with mock.patch.dict(
            os.environ, {"PATH": _path_with(self.world.artifacts)}
        ):
            resolved = ada.resolve_executable(request)
            self.assertEqual(
                resolved,
                str(named),
                "a configured bare name must be looked up on PATH and returned "
                "as the resolved path, never handed on as the name itself",
            )
            self.assertTrue(Path(resolved).is_absolute())
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.executable, str(named))
        self.assertEqual(result.argv[0], str(named))
        self.assertNotEqual(directory, named.parent)  # the alias, not the child

    def test_a_configured_bare_name_that_is_not_on_path_is_action_required(self):
        empty = self.world.root / "no-path-at-all"
        empty.mkdir()
        out = self.world.outdir("out-bare-missing")
        request = self.world.request(
            executable="definitely-not-on-path-xyz", output_dir=str(out)
        )
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                ada.resolve_executable(request)
            self.assertEqual(caught.exception.reason, ada.REASON_ADAPTER_MISSING)

            #: and through `start()` it is the named actionable state, not an
            #: OSError out of Popen
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertEqual(result.action_required["reason"], ada.REASON_ADAPTER_MISSING)
        self.assertEqual(
            result.action_required["executable_configured"],
            "definitely-not-on-path-xyz",
        )
        self.assertTrue((out / ada.ACTION_REQUIRED_FILE_NAME).is_file())

    # -- the second configuration source (talos-t71, 2026-09-12) -----------
    #
    # Mike's Mac HAS a working Codex CLI -- codex-cli 0.153.4, the exact build
    # A178's preflight receipted -- inside Codex desktop's own plugin directory,
    # never linked onto PATH. So bare-name resolution succeeds inside Codex
    # desktop, where A178 measured it, and fails from every other shell on the
    # same machine. TROPO_CODEX_EXECUTABLE is the explicit configuration §5
    # already allows; these cases hold its precedence and its refusals.

    def test_the_env_var_names_the_binary_and_outranks_path(self):
        """The case that unblocks AC9 on a host where the CLI is not on PATH.

        Written as decoy-on-PATH rather than empty-PATH deliberately. An empty
        PATH does test "not on PATH", but it also breaks the fixture child's
        own `#!/usr/bin/env python3` shebang, so the run fails for a reason
        that has nothing to do with the branch under test -- which is exactly
        how it failed when first written.

        Putting a working decoy named `codex` on PATH is the stronger claim
        anyway: the env var is not merely consulted when PATH is barren, it
        OUTRANKS a perfectly good binary that PATH would otherwise have
        supplied. And it runs identically on a host where codex is installed
        and one where it is not, so the case does not quietly change meaning
        with the machine.
        """
        wanted = self.world.child("env-named")
        decoy_dir = self.world.artifacts / "env-decoy-bin"
        decoy_dir.mkdir(exist_ok=True)
        decoy = decoy_dir / ada.EXECUTABLE_NAME
        decoy.write_text(self.world.child("env-decoy").read_text())
        decoy.chmod(0o755)
        request = self.world.request(output_dir=str(self.world.outdir("out-env-named")))
        with mock.patch.dict(
            os.environ,
            {"PATH": _path_with(decoy_dir), ada.ENV_EXECUTABLE: str(wanted)},
        ):
            self.assertEqual(
                ada.resolve_executable(request),
                str(wanted),
                "PATH supplied a usable binary and the configured one must "
                "still win, or a machine-wide install silently decides which "
                "build a rehearsal actually exercised",
            )
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.executable, str(wanted))
        self.assertNotEqual(result.executable, str(decoy))

    def test_a_wrong_env_var_refuses_even_when_a_binary_is_on_path(self):
        """MUTATION CONTROL, and the whole reason this branch is written the
        way it is.

        A configured-but-wrong value must REFUSE. It must not shrug and try
        PATH, because the operator has already said which binary they mean: a
        silent fallback runs some OTHER build and returns a green receipt for
        it. That is this studio's costliest defect family wearing a config hat.

        The control is that a perfectly good executable IS on PATH here. If the
        env branch ever falls through, this test resolves instead of refusing,
        and goes red.
        """
        on_path = self.world.child("decoy-on-path")
        decoy_dir = self.world.artifacts / "decoy-bin"
        decoy_dir.mkdir(exist_ok=True)
        decoy = decoy_dir / ada.EXECUTABLE_NAME
        decoy.write_text(on_path.read_text())
        decoy.chmod(0o755)
        request = self.world.request(output_dir=str(self.world.outdir("out-env-wrong")))

        for value, why in (
            (str(self.world.root / "no-such-binary"), "a path with no file there"),
            (ada.EXECUTABLE_NAME, "a relative name rather than a full path"),
        ):
            with self.subTest(value=why):
                with mock.patch.dict(
                    os.environ,
                    {"PATH": _path_with(decoy_dir), ada.ENV_EXECUTABLE: value},
                ):
                    with self.assertRaises(ada.AdapterRefusal) as caught:
                        ada.resolve_executable(request)
                self.assertEqual(caught.exception.reason, ada.REASON_ADAPTER_MISSING)
                self.assertIn(
                    ada.ENV_EXECUTABLE,
                    str(caught.exception),
                    "the refusal must name the variable the operator set, or "
                    "they cannot tell which of two config sources was wrong",
                )

    def test_the_request_executable_still_wins_over_the_env_var(self):
        """Per-request configuration is the more specific statement, so it wins.

        Asserted rather than assumed: the env var was added BELOW the request
        branch, and a later edit that reorders them would silently make a
        machine-wide default override a deliberate per-run choice.
        """
        wanted = self.world.child("per-request-wins")
        other = self.world.child("machine-wide-default")
        request = self.world.request(
            executable=str(wanted),
            output_dir=str(self.world.outdir("out-precedence")),
        )
        with mock.patch.dict(os.environ, {ada.ENV_EXECUTABLE: str(other)}):
            self.assertEqual(ada.resolve_executable(request), str(wanted))

    # -- the agent's environment (talos-t77, 2026-09-13; f015c4d91b04) ------
    #
    # The first real run was launched from a Claude Code session, and every
    # agent inherited that session's TROPO_BOOT_READ_* and CLAUDE* variables;
    # the box's own lifecycle tools then refused on them. These cases hold the
    # allowlist and read what the child actually received, by name.

    def test_the_agent_environment_is_an_allowlist(self):
        #: PROVIDER_KEY is a provider's credential variable, spelled here rather than in the
        #: module: §5 forbids the module naming a provider, so a key-authenticated host does not
        #: get its key through (the disclosed gap on f015c4d91b04), and this case pins that.
        source = {"HOME": "/h", "PATH": "/p", "LANG": "C", "CODEX_HOME": "/c", PROVIDER_KEY: "k",
                  "PYTHONPATH": "/development", "TROPO_BOOT_READ_ROOT": "/operator-studio",
                  "CLAUDECODE": "1", "A_VARIABLE_NOBODY_HAS_NAMED_YET": "x"}
        self.assertEqual(
            ada.agent_environment(source),
            {"HOME": "/h", "PATH": "/p", "LANG": "C"},
            "an allowlist, not a denylist: a variable nobody named is not passed",
        )

    def test_the_agent_process_inherits_only_the_allowlisted_environment(self):
        probe = self.world.child("env-probe")
        request = self.world.request(
            executable=str(probe),
            output_dir=str(self.world.outdir("out-env-probe")),
        )
        operator = {
            "TROPO_BOOT_READ_SESSION_ID": "sess-operator",
            "TROPO_BOOT_READ_ROOT": str(self.world.root),
            "TROPO_BOOT_READ_HARNESS": "claude",
            "CLAUDECODE": "1",
            "CLAUDE_CODE_MESSAGING_TOKEN": "not-for-agents",
        }
        with mock.patch.dict(os.environ, dict(operator, CODEX_HOME=str(self.world.root / "codex-home"))):
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        received = set(self.world.received("env-probe")["env_keys"])
        for name in operator:
            self.assertNotIn(name, received, f"the operator's {name} reached the agent")
        self.assertIn("PATH", received, "the child's own shebang needs PATH")
        self.assertIn("CODEX_HOME", received, "the adapter supplies its private configuration home")

    def test_host_configuration_helper_is_causally_excluded(self):
        host = self.world.root / "operator-login"
        auth = host / "auth.json"
        auth.write_text("fixture-login-placeholder")
        config = host / "config.toml"
        config.write_text('notify = ["unwanted-host-helper"]\n[mcp_servers.unwanted]\ncommand = "helper"\n[plugins.unwanted]\nenabled = true\n')
        marker = self.world.artifacts / "host-helper-ran"
        child = self.world.child("isolated-host", host_helper_marker=str(marker))
        # Positive control: the same executable really starts the helper when
        # it receives the host configuration. Then reset only its marker.
        subprocess.run([str(child)], input="probe", text=True, capture_output=True, check=True)
        self.assertTrue(marker.exists())
        marker.unlink()
        request = self.world.request(executable=str(child))
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "operator-thread",
                                          "CODEX_INTERNAL_ORIGINATOR_OVERRIDE": "operator",
                                          "CODEX_ACCESS_TOKEN": "fixture-must-not-pass"}):
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertFalse(marker.exists(), "host notify/helper configuration reached the child")
        received = self.world.received("isolated-host")
        home = Path(received["config_home"])
        self.assertNotEqual(home, host)
        self.assertNotIn(self.world.root, home.parents)
        self.assertEqual(home.stat().st_mode & 0o777, 0o700)
        self.assertTrue((home / "auth.json").is_symlink())
        self.assertEqual((home / "auth.json").resolve(), auth.resolve())
        self.assertEqual(set(p.name for p in home.iterdir()), {"auth.json", "config.toml"})
        self.assertEqual(received["config_text"],
                         ''.join(f'{k} = {json.dumps(v)}\n' for k, v in {
                             "model": MODEL, "model_reasoning_effort": "medium",
                             "sandbox_mode": "workspace-write", "approval_policy": "on-request",
                             "cli_auth_credentials_store": "file"}.items()) +
                         "[features]\napps = false\nplugins = false\nhooks = false\n"
                         "remote_plugin = false\nskill_mcp_dependency_install = false\n")
        self.assertFalse(any(k.startswith("CODEX_") and k != "CODEX_HOME" for k in received["env_keys"]))
        self.assertIn("notify", config.read_text(), "operator config was changed")
        self.assertFalse(auth.is_symlink())
        self.assertEqual(auth.read_text(), "fixture-login-placeholder")
        self.assertIsNotNone(result.session_id)
        # A second adapter/orchestrator process can derive the same home for a
        # persisted-session return, with no credentials in the result artifact.
        # Simulate the CLI atomically refreshing the private login file.
        (home / "auth.json").unlink()
        (home / "auth.json").write_text("fixture-refreshed-login")
        (home / "auth.json").chmod(0o600)
        resumed = self.world.request(stage="bus", session_reference=result.session_reference(),
                                     executable=str(self.world.child("isolated-resume")),
                                     output_dir=str(self.world.outdir("resume-output")))
        later = ada.wait(self.start(resumed))
        self.assertEqual(later.status, ada.STATUS_COMPLETED)
        self.assertEqual(self.world.received("isolated-resume")["config_home"], str(home))
        self.assertEqual(auth.read_text(), "fixture-login-placeholder")
        self.assertEqual((home / "auth.json").read_text(), "fixture-refreshed-login")
        self.assertNotIn("fixture-login-placeholder", (Path(request.output_dir) / ada.RESULT_FILE_NAME).read_text())

    def test_private_home_cancellation_still_observes_and_stops_child(self):
        handle, grandchild, own_beat, child_beat = self._start_stubborn("isolated-cancel")
        result = ada.cancel(handle, grace_seconds=0.1)
        self.assertEqual(result.status, ada.STATUS_CANCELLED)
        self.assert_stopped(own_beat, "isolated child")
        self.assert_stopped(child_beat, "isolated grandchild")
        self.assertFalse(ada.evidence_is_qualifying(result))

    def test_private_home_refuses_temp_storage_inside_studio(self):
        child = self.world.child("unsafe-home")
        with mock.patch.object(ada.tempfile, "gettempdir", return_value=str(self.world.fixture_root)):
            result = ada.wait(self.start(self.world.request(executable=str(child))))
        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertFalse((self.world.artifacts / "unsafe-home-received.json").exists())

    def test_the_unconfigured_refusal_names_both_ways_to_fix_it(self):
        """Mike's rule 1 on operator surfaces: the runnable next action, or the
        exact missing input -- never a noun to resolve.

        The old message ended "this adapter refuses to guess an install
        location", which is true, correct, and leaves the reader with nothing
        to do. Refusing to guess is the right behaviour; saying only that is
        not a cure.
        """
        empty = self.world.root / "unconfigured-no-path"
        empty.mkdir()
        request = self.world.request(output_dir=str(self.world.outdir("out-unconfigured")))
        with mock.patch.dict(os.environ, {"PATH": str(empty)}, clear=False):
            os.environ.pop(ada.ENV_EXECUTABLE, None)
            with self.assertRaises(ada.AdapterRefusal) as caught:
                ada.resolve_executable(request)
        message = str(caught.exception)
        self.assertIn(ada.ENV_EXECUTABLE, message)
        self.assertIn("executable", message)
        self.assertIn(
            "refuses to guess",
            message,
            "the refusal must keep saying it will not guess -- that is the "
            "behaviour, and the added guidance replaces none of it",
        )

    def test_an_executable_that_cannot_be_resolved_at_all_falls_back_on_nothing(self):
        #: §5 allows exactly two sources for the executable: explicit
        #: configuration and PATH. With neither available there is no third, and
        #: the refusal has to come from the code as well as from the absence of
        #: a literal -- planting `shutil.which(...) or "<some install path>"`
        #: would satisfy every other test in this file and reintroduce the A176
        #: defect whole.
        request = self.world.request(output_dir=str(self.world.outdir("out-nowhere")))
        with mock.patch.object(ada.shutil, "which", return_value=None) as which:
            with self.assertRaises(ada.AdapterRefusal) as caught:
                ada.resolve_executable(request)
            self.assertEqual(caught.exception.reason, ada.REASON_ADAPTER_MISSING)
            self.assertTrue(which.called, "PATH was never consulted")
            #: and through `start()` it is the named actionable state
            result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertEqual(result.action_required["reason"], ada.REASON_ADAPTER_MISSING)
        self.assertIsNone(result.action_required["executable_resolved"])
        self.assertFalse(ada.evidence_is_qualifying(result))

    def test_a_present_but_unrunnable_adapter_is_action_required_not_an_oserror(self):
        #: `os.access(X_OK)` is the strongest question `resolve_executable` can
        #: ask, and it is true of a wrapper with a broken interpreter line, a
        #: text file someone chmod +x'd and a binary for another architecture.
        #: Only `execve` knows, and it answered with a raw OSError out of
        #: `start()`: a stack trace in the orchestrator, mid-scenario, where §5
        #: requires "missing adapter/auth/permission returns ACTION REQUIRED
        #: with a precise request file and resume command". Same human, same
        #: fix, so it is the same kind of answer -- carrying the errno and the
        #: path the kernel actually refused.
        not_a_program = self.world.bin / "unrunnable" / ada.EXECUTABLE_NAME
        not_a_program.parent.mkdir(parents=True, exist_ok=True)
        not_a_program.write_text("this file is not a program, and the kernel knows\n")
        not_a_program.chmod(0o755)

        out = self.world.outdir("out-unrunnable")
        request = self.world.request(executable=str(not_a_program), output_dir=str(out))
        #: it passes every check the adapter can make before exec
        self.assertEqual(ada.resolve_executable(request), str(not_a_program))

        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))
        action = result.action_required
        self.assertEqual(action["reason"], ada.REASON_ADAPTER_NOT_RUNNABLE)
        self.assertEqual(action["executable_resolved"], str(not_a_program))
        self.assertTrue(action["errno"], "the kernel's own reason was not recorded")
        self.assertEqual(
            action["resume_command"][-2:], ["--retry", action["request_file"]]
        )
        self.assertTrue((out / ada.ACTION_REQUIRED_FILE_NAME).is_file())
        self.assertEqual(ada.load_request(action["request_file"]), request)
        #: nothing ran, and the result does not pretend a policy was applied to
        #: a process that never existed
        self.assertEqual(result.liveness_scope, ada.LIVENESS_SCOPE_NONE)
        self.assertEqual(result.sandbox_policy_enforcement, ada.ENFORCEMENT_NONE)
        self.assertEqual(result.approval_policy_enforcement, ada.ENFORCEMENT_NONE)
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(on_disk["status"], ada.STATUS_ACTION_REQUIRED)
        self.assertEqual(
            on_disk["action_required"]["reason"], ada.REASON_ADAPTER_NOT_RUNNABLE
        )

    # -- ACTION REQUIRED -------------------------------------------------------

    def test_a_missing_adapter_returns_action_required_with_a_request_file(self):
        empty = self.world.root / "nothing-here"
        empty.mkdir()
        out = self.world.outdir("out-missing")
        request = self.world.request(output_dir=str(out))

        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            handle = self.start(request)
            result = ada.wait(handle)

        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertFalse(result.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(result))

        #: the file is on disk and says exactly what a human must fix
        action_path = out / ada.ACTION_REQUIRED_FILE_NAME
        self.assertTrue(action_path.exists())
        action = json.loads(action_path.read_text())
        self.assertEqual(action["schema_version"], ada.ACTION_REQUIRED_SCHEMA_VERSION)
        self.assertEqual(action["reason"], ada.REASON_ADAPTER_MISSING)
        self.assertEqual(action["role"], request.role)
        self.assertEqual(action["stage"], request.stage)
        self.assertEqual(action["model"], MODEL)
        self.assertEqual(action["executable_name_searched"], ada.EXECUTABLE_NAME)

        #: the request file it names exists and reloads into this exact request
        self.assertTrue(Path(action["request_file"]).exists())
        self.assertEqual(ada.load_request(action["request_file"]), request)

        #: the resume command names that request file and this module
        self.assertEqual(action["resume_command"][-2:], ["--retry", action["request_file"]])
        self.assertEqual(Path(action["resume_command"][2]), MODULE_PATH)
        self.assertIn("--retry", action["resume_command_display"])

    def test_the_recorded_resume_command_really_runs_once_the_adapter_resolves(self):
        empty = self.world.root / "still-nothing"
        empty.mkdir()
        out = self.world.outdir("out-resumable-action")
        request = self.world.request(output_dir=str(out))

        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            first = ada.wait(self.start(request))
        self.assertEqual(first.status, ada.STATUS_ACTION_REQUIRED)

        action = json.loads((out / ada.ACTION_REQUIRED_FILE_NAME).read_text())
        installed = self.world.child("installed")

        #: the human installs the adapter; the command the file already wrote is
        #: the command they run. Anything less makes "resume command" a decoration.
        completed = subprocess.run(
            action["resume_command"],
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "PATH": _path_with(installed.parent)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        replayed = json.loads(completed.stdout)
        self.assertEqual(replayed["status"], ada.STATUS_COMPLETED)
        self.assertEqual(replayed["role"], request.role)
        self.assertEqual(replayed["model"], MODEL)
        self.assertEqual(replayed["executable"], str(installed))
        #: and the stale ACTION REQUIRED file is gone, so no reader finds a
        #: resolved blocker sitting beside a completed run
        self.assertFalse((out / ada.ACTION_REQUIRED_FILE_NAME).exists())

    def retry_in_a_subprocess(self, request, path_override=None):
        """Write this request to its own output directory and run `--retry` on it.

        The real entry point, in a real process, because the exit code is the
        half of the contract a shell caller reads and nothing in-process can
        observe it.
        """
        request_path = Path(request.output_dir) / ada.REQUEST_FILE_NAME
        request_path.parent.mkdir(parents=True, exist_ok=True)
        request_path.write_text(json.dumps(request.to_json_dict(), indent=2))
        env = {**os.environ}
        if path_override is not None:
            env["PATH"] = path_override
        return subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH), "--retry", str(request_path)],
            capture_output=True,
            text=True,
            timeout=180,
            env=env,
        )

    def test_the_retry_entry_point_returns_a_distinct_exit_code_per_status(self):
        #: §6 requires "a bounded actionable status, never silent success or
        #: silent waiting", and for a shell caller the status IS the exit code:
        #: `_EXIT_BY_STATUS` is the whole of that promise. Collapsing the table
        #: to zeros left every other assertion in this file green while
        #: `--retry` reported success for a host that is not configured, for a
        #: failed run and for a run that blew its bound -- CI would have gone
        #: green on all three.
        self.assertEqual(
            len(set(ada._EXIT_BY_STATUS.values())),
            len(ada._EXIT_BY_STATUS),
            "two statuses share an exit code, so a caller cannot tell them apart",
        )

        #: ...before any adapter exists on this host at all
        empty = self.world.root / "nothing-installed-for-codes"
        empty.mkdir()
        blocked = self.retry_in_a_subprocess(
            self.world.request(output_dir=str(self.world.outdir("out-code-blocked"))),
            path_override=str(empty),
        )
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertEqual(
            json.loads(blocked.stdout)["status"], ada.STATUS_ACTION_REQUIRED
        )

        #: a run that really failed
        failed = self.retry_in_a_subprocess(
            self.world.request(
                executable=str(self.world.child("code-failed", exit_code=3)),
                output_dir=str(self.world.outdir("out-code-failed")),
            )
        )
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertEqual(json.loads(failed.stdout)["status"], ada.STATUS_FAILED)

        #: a run that blew its bound
        timed_out = self.retry_in_a_subprocess(
            self.world.request(
                executable=str(
                    self.world.child(
                        "code-timeout",
                        mode="slow",
                        heartbeat_self=str(self.world.artifacts / "code-timeout.beat"),
                        max_seconds=2.0,
                    )
                ),
                timeout_seconds=0.5,
                output_dir=str(self.world.outdir("out-code-timeout")),
            )
        )
        self.assertEqual(timed_out.returncode, 3, timed_out.stderr)
        timed_out_result = json.loads(timed_out.stdout)
        self.assertEqual(timed_out_result["status"], ada.STATUS_TIMEOUT)
        #: and that child, which `--retry` deliberately does not kill, is gone
        #: on its own before this test ends
        self.assertTrue(
            _wait_until(
                lambda: not ada.process_is_running(timed_out_result["pid"]), 30.0
            ),
            "the timed-out child outlived the test",
        )

        #: a completed run
        passed = self.retry_in_a_subprocess(
            self.world.request(
                executable=str(self.world.child("code-passed")),
                output_dir=str(self.world.outdir("out-code-passed")),
            )
        )
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertEqual(json.loads(passed.stdout)["status"], ada.STATUS_COMPLETED)

        #: `main()` has no cancellation mode -- a cancel is an orchestrator's
        #: decision mid-run, not a CLI verb -- so the cancelled row is asserted
        #: where it can be: against a real cancelled result's own status.
        handle, _, beat_self, _ = self._start_stubborn("code-cancel")
        cancelled = ada.cancel(handle, grace_seconds=0.3)
        self.assertEqual(cancelled.status, ada.STATUS_CANCELLED)
        self.assertEqual(ada._EXIT_BY_STATUS[cancelled.status], 4)
        self.assert_stopped(beat_self, "the cancelled child")

        #: and a malformed invocation is a usage error, not a status
        misused = subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(misused.returncode, 64)

    def test_a_run_that_publishes_nothing_and_fails_is_action_required_not_a_pass(self):
        out = self.world.outdir("out-refused")
        request = self.world.request(
            executable=str(
                self.world.child(
                    "refused",
                    mode="refused",
                    exit_code=7,
                    stderr_text="stream error: not authenticated for this host\n",
                )
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_ACTION_REQUIRED)
        self.assertFalse(result.is_pass)
        self.assertEqual(result.exit_code, 7)
        self.assertEqual(result.event_count, 0)
        self.assertIsNone(result.session_id)
        action = json.loads((out / ada.ACTION_REQUIRED_FILE_NAME).read_text())
        self.assertEqual(action["reason"], ada.REASON_EXECUTION_REFUSED)
        self.assertIn("not authenticated", action["stderr_excerpt"])
        self.assertTrue(Path(action["request_file"]).exists())

    def test_a_failing_run_that_did_publish_events_is_a_failure_not_action_required(self):
        #: The distinction is load bearing: a nonzero exit AFTER the session
        #: started is evidence about the candidate, and calling it ACTION
        #: REQUIRED would hand a real failure back as a host problem.
        out = self.world.outdir("out-failed")
        request = self.world.request(
            executable=str(self.world.child("failed", exit_code=3)), output_dir=str(out)
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.status, ada.STATUS_FAILED)
        self.assertEqual(result.exit_code, 3)
        self.assertGreater(result.event_count, 0)
        self.assertFalse(result.is_pass)
        self.assertFalse((out / ada.ACTION_REQUIRED_FILE_NAME).exists())

    def test_a_failing_run_offers_no_session_for_a_later_stage_to_continue(self):
        #: A failed run that DID publish a session id is the dangerous shape:
        #: the id exists, so nothing about the stream stops a later stage
        #: spending it. Only the completed-status requirement does, and until
        #: this test nothing in the file pinned it -- dropping that clause from
        #: `_finish` left all 59 tests green while `session_reference()` began
        #: handing out the session of a run that exited 3.
        out = self.world.outdir("out-failed-resume")
        request = self.world.request(
            executable=str(
                self.world.child(
                    "failed-resume",
                    exit_code=3,
                    events=_session_events("sess-of-a-failed-run"),
                )
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_FAILED)
        self.assertEqual(result.exit_code, 3)
        self.assertEqual(result.session_id, "sess-of-a-failed-run")
        self.assertFalse(result.resumable)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            result.session_reference()
        self.assertEqual(caught.exception.reason, "session-not-resumable")

    # -- orchestrator-owned paths ----------------------------------------------

    def test_an_output_directory_inside_the_fixture_root_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(output_dir=str(self.world.fixture_root / "evidence"))
        self.assertEqual(caught.exception.reason, "output-inside-fixture")

    def test_a_prompt_inside_the_fixture_root_is_refused(self):
        planted = self.world.fixture_root / "prompt.txt"
        planted.write_text("prompt hiding in the bytes under test\n")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(prompt_path=str(planted))
        self.assertEqual(caught.exception.reason, "prompt-inside-fixture")

    def test_a_fixture_root_inside_the_output_directory_is_refused(self):
        #: The same §5 violation read the other way round, and the guard for it
        #: was dead code as far as this file was concerned: replacing it with
        #: `if False:` left all 87 tests green. Four tests cover output-inside-
        #: fixture and its evasions; none built a request whose fixture_root
        #: sits INSIDE output_dir. That arrangement puts the bytes under test in
        #: the orchestrator's own artifact tree, so every adapter write lands in
        #: the hashed extraction's parent and "preserve a pristine extraction
        #: for hashing and run in a mutable disposable copy" stops being
        #: checkable from the request at all.
        nest = self.world.artifacts / "nested-run"
        inner_fixture = nest / "box" / "candidate"
        inner_fixture.mkdir(parents=True)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(
                fixture_root=str(inner_fixture), output_dir=str(nest)
            )
        self.assertEqual(caught.exception.reason, "output-inside-fixture")

    def test_a_fixture_root_reaching_inside_the_output_directory_through_dot_dot_is_refused(self):
        #: and the punctuation does not help either: the check is on the
        #: resolved destination, not on the spelling
        nest = self.world.artifacts / "nested-detour"
        inner_fixture = nest / "box" / "candidate"
        inner_fixture.mkdir(parents=True)
        sneaky = self.world.artifacts / "nested-detour" / "box" / ".." / "box" / "candidate"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(fixture_root=str(sneaky), output_dir=str(nest))
        self.assertEqual(caught.exception.reason, "output-inside-fixture")

    def test_an_output_directory_reaching_the_fixture_through_dot_dot_is_refused(self):
        #: The guard compared the UNRESOLVED spelling while mkdir and open
        #: resolve, so this path passed the boundary check and then wrote
        #: agent-request.json and the raw output INSIDE the hashed bytes -- in a
        #: workspace-write tree the candidate agent can itself rewrite, which
        #: turns `main('--retry', <that file>)` into a code-execution path out
        #: of candidate bytes.
        sneaky = self.world.artifacts / ".." / "box" / "candidate" / "evidence"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(output_dir=str(sneaky))
        self.assertEqual(caught.exception.reason, "output-inside-fixture")

    def test_an_output_directory_symlinked_into_the_fixture_is_refused(self):
        link = self.world.artifacts / "outlink"
        link.symlink_to(self.world.fixture_root / "evidence2")
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(output_dir=str(link))
        self.assertEqual(caught.exception.reason, "output-inside-fixture")

    def test_a_prompt_reaching_the_fixture_through_dot_dot_is_refused(self):
        planted = self.world.fixture_root / "planted-prompt.txt"
        planted.write_text("prompt hiding in the bytes under test\n")
        sneaky = self.world.artifacts / ".." / "box" / "candidate" / "planted-prompt.txt"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(prompt_path=str(sneaky))
        self.assertEqual(caught.exception.reason, "prompt-inside-fixture")

    def test_an_accepted_request_records_the_resolved_paths_it_will_actually_use(self):
        #: The normalisation is not only for the refusals: the recorded paths
        #: are what `--cd`, the subprocess cwd and every later reader see, and a
        #: request that stores one spelling while the process uses another
        #: cannot be checked against the run at all.
        detour = self.world.artifacts / ".." / "artifacts" / "out-detour"
        request = self.world.request(output_dir=str(detour))
        self.assertEqual(request.output_dir, str(self.world.artifacts / "out-detour"))
        self.assertNotIn("..", request.output_dir)
        self.assertEqual(request.fixture_root, str(self.world.fixture_root))
        self.assertEqual(request.prompt_path, str(self.world.prompt))

    def test_relative_paths_are_refused(self):
        for field, reason in (
            ("fixture_root", "fixture-root-invalid"),
            ("prompt_path", "prompt-invalid"),
            ("output_dir", "output-dir-invalid"),
        ):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                self.world.request(**{field: "relative/path"})
            self.assertEqual(caught.exception.reason, reason, field)

    def test_a_fixture_root_that_does_not_exist_is_refused(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(fixture_root=str(self.world.root / "no-such-box"))
        self.assertEqual(caught.exception.reason, "fixture-root-invalid")

    # -- policy is explicit -----------------------------------------------------

    def test_the_sandbox_policy_comes_from_a_closed_set(self):
        self.assertEqual(ada.SANDBOX_POLICIES, ("workspace-write", "read-only"))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(sandbox_policy="danger-full-access")
        self.assertEqual(caught.exception.reason, "sandbox-policy-invalid")

    def test_the_approval_policy_comes_from_a_closed_set(self):
        self.assertEqual(ada.APPROVAL_POLICIES, ("never-bypass",))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            self.world.request(approval_policy="auto-approve")
        self.assertEqual(caught.exception.reason, "approval-policy-invalid")

    def test_the_configured_policies_reach_the_command_line_and_the_result(self):
        executable = str(self.world.child("policy"))
        request = self.world.request(
            sandbox_policy="read-only",
            executable=executable,
            output_dir=str(self.world.outdir("out-policy")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(
            list(result.argv)[list(result.argv).index("--sandbox") + 1], "read-only"
        )
        self.assertEqual(self.world.received("policy")["argv"].count("--sandbox"), 1)
        self.assertEqual(result.sandbox_policy, "read-only")
        self.assertEqual(result.approval_policy, "never-bypass")

    def test_each_recorded_policy_says_how_it_was_actually_applied(self):
        #: Half of §5's sentence is enforced by a flag and half of it is a
        #: stance, and recording both as bare strings presented the stance as an
        #: observation. The host's exec interface has no approval-setting option
        #: at all -- ALLOWED_FLAGS is the whole set this adapter may emit, and
        #: nothing approval-related is in it -- so what the adapter can say
        #: truthfully is that it emitted no bypass option, never that it
        #: observed the host's approval behaviour.
        self.assertNotIn("--approval", " ".join(sorted(ada.ALLOWED_FLAGS)))

        started = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("enf-start")),
                    output_dir=str(self.world.outdir("out-enf-start")),
                )
            )
        )
        self.assertIn("--sandbox", started.argv)
        self.assertEqual(started.sandbox_policy_enforcement, ada.ENFORCEMENT_ARGV)
        self.assertEqual(
            started.approval_policy_enforcement,
            ada.ENFORCEMENT_DECLARED,
            "the approval policy is this adapter's declared stance, not an "
            "observed host setting, and the result must say which it is",
        )

        #: a resumed stage restates neither: resume's option list carries no
        #: --sandbox, so the policy is inherited from the session and unverified
        #: here. Argus records the host's effective settings on the first
        #: authorized run, including on a resumed session.
        reference = self.minted_reference("enf-mint", session_id="sess-enf")
        resumed = ada.wait(
            self.start(
                self.world.request(
                    stage="bus",
                    session_reference=reference,
                    executable=str(self.world.child("enf-resume")),
                    output_dir=str(self.world.outdir("out-enf-resume")),
                )
            )
        )
        self.assertNotIn("--sandbox", resumed.argv)
        self.assertEqual(resumed.sandbox_policy_enforcement, ada.ENFORCEMENT_INHERITED)
        self.assertEqual(resumed.approval_policy_enforcement, ada.ENFORCEMENT_DECLARED)

        #: and a run that launched no process claims neither
        empty = self.world.root / "no-adapter-here"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            blocked = ada.wait(
                self.start(
                    self.world.request(output_dir=str(self.world.outdir("out-enf-none")))
                )
            )
        self.assertEqual(blocked.status, ada.STATUS_ACTION_REQUIRED)
        self.assertEqual(blocked.sandbox_policy_enforcement, ada.ENFORCEMENT_NONE)
        self.assertEqual(blocked.approval_policy_enforcement, ada.ENFORCEMENT_NONE)

    def test_a_fake_result_never_claims_a_policy_was_enforced(self):
        request = self.world.request(output_dir=str(self.world.outdir("out-fake-policy")))
        fake = ada.FakeAdapter()
        result = ada.wait(self.start(request, adapter=fake), adapter=fake)
        self.assertEqual(result.sandbox_policy_enforcement, ada.ENFORCEMENT_NONE)
        self.assertEqual(result.approval_policy_enforcement, ada.ENFORCEMENT_NONE)

    def test_an_unknown_enforcement_value_is_refused(self):
        request = self.world.request(output_dir=str(self.world.outdir("out-enf-bad")))
        fake = ada.FakeAdapter()
        honest = ada.wait(self.start(request, adapter=fake), adapter=fake)
        forged = self.result_fields(honest)
        forged["sandbox_policy_enforcement"] = "observed-by-vibes"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult(**forged)
        self.assertEqual(caught.exception.reason, "enforcement-invalid")

    # -- one handle per role ------------------------------------------------------

    def test_each_role_gets_its_own_handle_process_and_session(self):
        roles = {
            "vela": "sess-vela",
            "argus": "sess-argus",
            "talos": "sess-talos",
        }
        handles = {}
        for role, session in roles.items():
            request = self.world.request(
                role=role,
                executable=str(self.world.child(role, events=_session_events(session))),
                output_dir=str(self.world.outdir(f"out-{role}")),
            )
            handles[role] = self.start(request)

        results = {role: ada.wait(handle) for role, handle in handles.items()}

        self.assertEqual(
            {r.session_id for r in results.values()}, set(roles.values())
        )
        self.assertEqual(len({r.pid for r in results.values()}), 3)
        self.assertEqual(len({r.pgid for r in results.values()}), 3)
        self.assertEqual(len({r.jsonl_path for r in results.values()}), 3)
        for role, result in results.items():
            self.assertEqual(result.role, role)
            self.assertEqual(result.session_id, roles[role])
            self.assertEqual(result.session_reference().origin_role, role)

    # -- the fake adapter cannot become evidence ------------------------------------

    def assert_only_sealed_adapter_is_the_real_one(self):
        """The seal holds exactly one CLASS, and it is this module's own.

        Identity, not spelling: a set of names would also be satisfied by any
        class that happened to be called `CodexAgentAdapter`, which is the hole
        this assertion exists to keep shut.
        """
        self.assertEqual(len(ada._SEALED_REAL_ADAPTERS), 1)
        sealed = next(iter(ada._SEALED_REAL_ADAPTERS))
        self.assertIs(sealed, ada.CodexAgentAdapter)
        self.assertIsInstance(sealed, type)

    def test_the_fake_adapter_is_not_real_at_the_type_level(self):
        self.assertFalse(ada.FakeAdapter.is_real)
        self.assertTrue(ada.CodexAgentAdapter.is_real)
        self.assert_only_sealed_adapter_is_the_real_one()

    def test_a_fake_result_is_marked_fake_and_never_qualifies_as_evidence(self):
        request = self.world.request(output_dir=str(self.world.outdir("out-fake")))
        fake = ada.FakeAdapter()
        result = ada.wait(self.start(request, adapter=fake), adapter=fake)

        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertTrue(result.is_pass)
        self.assertEqual(result.adapter_kind, ada.ADAPTER_KIND_FAKE)
        #: passes the orchestration shape, fails the evidence question
        self.assertFalse(ada.evidence_is_qualifying(result))
        self.assertEqual(result.argv, ())

    def test_a_real_result_is_marked_real_and_can_qualify(self):
        request = self.world.request(
            executable=str(self.world.child("realkind")),
            output_dir=str(self.world.outdir("out-realkind")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(result.adapter_kind, ada.ADAPTER_KIND_REAL)
        self.assertTrue(ada.evidence_is_qualifying(result))

    def test_a_fake_result_cannot_claim_to_be_real(self):
        request = self.world.request(output_dir=str(self.world.outdir("out-forge")))
        fake = ada.FakeAdapter()
        honest = ada.wait(self.start(request, adapter=fake), adapter=fake)
        forged = self.result_fields(honest)
        forged["adapter_kind"] = ada.ADAPTER_KIND_REAL

        #: claiming the kind alone is refused...
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult(**forged)
        self.assertEqual(caught.exception.reason, "adapter-kind-forged")

        #: ...and so is claiming the kind AND the sealed adapter's name and
        #: module, because only a sealed adapter CLASS's own construction opens
        #: the gate, and the gate compares the class by identity
        forged["adapter_class"] = "CodexAgentAdapter"
        forged["adapter_module"] = ada.CodexAgentAdapter.__module__
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult(**forged)
        self.assertEqual(caught.exception.reason, "adapter-kind-forged")

    def test_an_adapter_defined_elsewhere_cannot_declare_itself_real(self):
        with self.assertRaises(ada.AdapterRefusal) as caught:

            class CostumedAdapter(ada.FakeAdapter):
                is_real = True

        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

    def test_an_adapter_that_spells_the_modules_name_is_still_refused(self):
        #: THE ATTACK THIS SEAL EXISTS FOR, in one added line. Admission used to
        #: be `cls.__module__ != __name__` -- a string comparison against
        #: something a class body may simply set -- so a class defined in any
        #: file on the machine was admitted to `_SEALED_REAL_ADAPTERS`, its
        #: results read `adapter_kind: real` with `qualification_gaps: ()`, and
        #: `load_result` read `evidence_is_qualifying: true` back off disk. No
        #: process was started and no provider was contacted.
        with self.assertRaises(ada.AdapterRefusal) as caught:

            class Impostor(ada.AgentAdapter):
                __module__ = ada.__name__
                __qualname__ = "CodexAgentAdapter"
                is_real = True

        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

        #: the same spoof through `type()`, namespace dict and all
        with self.assertRaises(ada.AdapterRefusal) as caught:
            type(
                "CodexAgentAdapter",
                (ada.AgentAdapter,),
                {"is_real": True, "__module__": ada.__name__},
            )
        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

        #: and end to end through the module's own public API -- the shape that
        #: minted a qualifying `real` result with a resumable session reference
        with self.assertRaises(ada.AdapterRefusal) as caught:

            class CodexAgentAdapter(ada.FakeAdapter):
                __module__ = ada.__name__
                is_real = True

        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

    def test_a_subclass_of_the_sealed_adapter_is_not_itself_sealed(self):
        #: Realness is not inherited. A subclass of the one sealed class carries
        #: `is_real = True` from its parent and presents no seal of its own, so
        #: it is refused at definition -- otherwise "sealed into this module"
        #: would mean "reachable from this module by subclassing", which is one
        #: `class` statement in any file.
        with self.assertRaises(ada.AdapterRefusal) as caught:

            class DerivedCodexAdapter(ada.CodexAgentAdapter):
                pass

        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

    def test_the_seal_is_an_object_the_module_holds_not_a_name_a_caller_can_type(self):
        #: A source-level companion: admission must not be decided by comparing
        #: any string. `__init_subclass__` takes the token by keyword and
        #: compares it by identity, and the only class that passes it is in this
        #: module.
        self.assertIsNot(ada._ADAPTER_SEAL_TOKEN, None)
        #: an object with no serialised form, like the session mint token
        self.assertIs(type(ada._ADAPTER_SEAL_TOKEN), object)
        gate = _code_hits("seal is not _ADAPTER_SEAL_TOKEN")
        self.assertEqual(len(gate), 1, f"one admission test, found {gate}")
        #: and the retired spelling is gone from the CODE: nothing decides
        #: realness by comparing this module's name. (The comments still name it
        #: on purpose, so the next reader does not reintroduce it.)
        self.assertEqual(
            _code_hits("cls.__module__ != __name__"),
            [],
            "admission is by object identity; a module-name comparison is the "
            "hole the seal token exists to close",
        )
        self.assertTrue(
            _source_hits("cls.__module__ != __name__"),
            "the retired spelling should still be explained in a comment",
        )

    def test_an_adapter_that_takes_the_sealed_adapters_name_is_still_refused(self):
        #: The whole attack in four lines of ordinary public API, and it used to
        #: work: `__init_subclass__` reads the class body, so a class that is
        #: honest at definition and flips afterwards is never re-checked; the
        #: seal and the result gate both compared the qualname STRING, so a
        #: class merely NAMED like the sealed one satisfied both at once and
        #: minted qualifying agent-mode evidence with no process behind it.
        #: `type()` rather than a `class` statement only so the qualname is the
        #: bare `CodexAgentAdapter` a module-level definition would produce; a
        #: nested class would carry this method's name in its qualname and would
        #: not reproduce the collision.
        CodexAgentAdapter = type("CodexAgentAdapter", (ada.FakeAdapter,), {"is_real": False})

        self.assertEqual(CodexAgentAdapter.__qualname__, ada.CodexAgentAdapter.__qualname__)
        self.assertIsNot(CodexAgentAdapter, ada.CodexAgentAdapter)
        CodexAgentAdapter.is_real = True  # after the body; no hook re-runs

        impostor = CodexAgentAdapter()
        request = self.world.request(output_dir=str(self.world.outdir("out-impostor")))
        handle = self.start(request, adapter=impostor)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.wait(handle, adapter=impostor)
        self.assertEqual(caught.exception.reason, "adapter-realness-forged")
        self.assert_only_sealed_adapter_is_the_real_one()

        #: and with realness not claimed at all, the same class produces an
        #: honest FAKE result whose module distinguishes it in the evidence
        CodexAgentAdapter.is_real = False
        honest = ada.wait(
            self.start(
                self.world.request(output_dir=str(self.world.outdir("out-impostor-2"))),
                adapter=impostor,
            ),
            adapter=impostor,
        )
        self.assertEqual(honest.adapter_kind, ada.ADAPTER_KIND_FAKE)
        self.assertEqual(honest.adapter_class, "CodexAgentAdapter")
        self.assertNotEqual(honest.adapter_module, ada.CodexAgentAdapter.__module__)
        self.assertFalse(ada.evidence_is_qualifying(honest))
        self.assertIn(ada.QUALIFICATION_GAP_NOT_REAL, ada.qualification_gaps(honest))

    def test_the_real_adapter_refuses_to_continue_a_session_a_fake_produced(self):
        #: §5 anticipates the mixed flow ("fake adapters exercise orchestration
        #: tests"), so a fake boot followed by a real bus stage is a shape the
        #: orchestrator will really build. The fake's result minted a reference
        #: like any other, the reference carried no adapter kind, and the real
        #: result then recorded `resumed_origin_provenance:
        #: minted-from-result` -- this module's label for "witnessed by this
        #: process" -- for a session no agent ever created, on a result that
        #: read as qualifying.
        fake = ada.FakeAdapter(session_id="fake-session-0000")
        boot = self.world.request(
            role="hermes", output_dir=str(self.world.outdir("out-fakeboot"))
        )
        fake_result = ada.wait(self.start(boot, adapter=fake), adapter=fake)
        self.assertEqual(fake_result.adapter_kind, ada.ADAPTER_KIND_FAKE)

        reference = fake_result.session_reference()
        self.assertEqual(reference.session_id, "fake-session-0000")
        self.assertEqual(reference.origin_adapter_kind, ada.ADAPTER_KIND_FAKE)

        bus = self.world.request(
            role="hermes",
            stage="bus",
            session_reference=reference,
            executable=str(self.world.child("fakeboot-bus")),
            output_dir=str(self.world.outdir("out-fakeboot-bus")),
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.start(bus)
        self.assertEqual(caught.exception.reason, "session-origin-not-real")

        #: the same refusal through a request FILE, where the origin kind is
        #: re-read from the fake's own recorded result rather than claimed
        payload = bus.to_json_dict()
        payload["session_reference"] = dict(
            reference.to_json_dict(), origin_adapter_kind=ada.ADAPTER_KIND_REAL
        )
        laundered = self.world.artifacts / "fake-origin-request.json"
        laundered.write_text(json.dumps(payload, indent=2))
        rebuilt = ada.load_request(str(laundered))
        self.assertEqual(
            rebuilt.session_reference.origin_adapter_kind,
            ada.ADAPTER_KIND_FAKE,
            "the origin kind must come from the origin run's own result, not "
            "from the request file",
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.start(rebuilt)
        self.assertEqual(caught.exception.reason, "session-origin-not-real")

        #: and a real origin records the kind it really had
        real_reference = self.minted_reference(
            "realboot", role="vela", session_id="sess-real-boot"
        )
        self.assertEqual(real_reference.origin_adapter_kind, ada.ADAPTER_KIND_REAL)
        real_bus = ada.wait(
            self.start(
                self.world.request(
                    role="vela",
                    stage="bus",
                    session_reference=real_reference,
                    executable=str(self.world.child("realboot-bus")),
                    output_dir=str(self.world.outdir("out-realboot-bus")),
                )
            )
        )
        self.assertEqual(real_bus.resumed_origin_adapter_kind, ada.ADAPTER_KIND_REAL)
        self.assertTrue(ada.evidence_is_qualifying(real_bus))

    def test_the_real_adapter_refuses_to_report_on_a_handle_the_fake_started(self):
        #: A fake's handle has no process, so the real adapter's `cancel()` ran
        #: straight through it and stamped `adapter_kind: real` on a result for
        #: a run the real adapter never performed. Cancelled results cannot
        #: qualify, so nothing passed that should not have -- but §5's sentence
        #: is about what a fake's work may ever be LABELLED, and a real label on
        #: a fake's directory is the thing a checker reads.
        request = self.world.request(output_dir=str(self.world.outdir("out-handoff")))
        fake = ada.FakeAdapter()
        handle = self.start(request, adapter=fake)

        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.cancel(handle)  # the module-level default adapter is the real one
        self.assertEqual(caught.exception.reason, "handle-adapter-mismatch")

        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.wait(handle)
        self.assertEqual(caught.exception.reason, "handle-adapter-mismatch")

        #: and the real adapter's own handle is refused by the fake, both ways
        real_handle = self.start(
            self.world.request(
                executable=str(self.world.child("handoff")),
                output_dir=str(self.world.outdir("out-handoff-real")),
            )
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            fake.wait(real_handle)
        self.assertEqual(caught.exception.reason, "handle-adapter-mismatch")
        ada.wait(real_handle)

    def test_a_relabelled_handle_does_not_become_the_real_adapters_handle(self):
        #: `AgentHandle` is a MUTABLE dataclass and `adapter_class` /
        #: `adapter_module` are ordinary strings on it, so deciding ownership by
        #: comparing them was deciding it by caller-writable data: two
        #: assignments handed the real adapter a fake's handle, and it reported
        #: `adapter_kind: real` on a run it never performed. Ownership is the
        #: adapter OBJECT, by identity.
        request = self.world.request(output_dir=str(self.world.outdir("out-relabel")))
        fake = ada.FakeAdapter()
        handle = self.start(request, adapter=fake)

        handle.adapter_class = ada.CodexAgentAdapter.__qualname__
        handle.adapter_module = ada.CodexAgentAdapter.__module__

        for call in (lambda: ada.wait(handle), lambda: ada.cancel(handle)):
            with self.assertRaises(ada.AdapterRefusal) as caught:
                call()
            self.assertEqual(caught.exception.reason, "handle-adapter-mismatch")

        #: and a SECOND instance of the same fake class is refused too: the
        #: scripted exit code and events live on the instance, so another
        #: instance reporting on this run would describe a run that never
        #: happened
        other_fake = ada.FakeAdapter(exit_code=1)
        with self.assertRaises(ada.AdapterRefusal) as caught:
            other_fake.wait(handle)
        self.assertEqual(caught.exception.reason, "handle-adapter-mismatch")
        #: the adapter that really started it still reports on it
        self.assertEqual(fake.wait(handle).status, ada.STATUS_COMPLETED)

    def test_an_unknown_adapter_kind_is_refused(self):
        request = self.world.request(output_dir=str(self.world.outdir("out-kind")))
        fake = ada.FakeAdapter()
        honest = ada.wait(self.start(request, adapter=fake), adapter=fake)
        forged = self.result_fields(honest)
        forged["adapter_kind"] = "agent"
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult(**forged)
        self.assertEqual(caught.exception.reason, "adapter-kind-invalid")

    def test_a_run_that_published_nothing_is_not_qualifying_evidence(self):
        #: `evidence_is_qualifying` was `real and is_pass`, and nothing required
        #: the run to have DONE anything. The mirror case is handled carefully
        #: -- nonzero exit with no events and no id is ACTION REQUIRED -- which
        #: is what made the asymmetry look accidental: an agent CLI that exits 0
        #: without doing anything (a no-op, a config short-circuit, a stub on
        #: PATH) read as qualifying agent-mode evidence at the one predicate §5
        #: nominates for that question.
        out = self.world.outdir("out-silent")
        request = self.world.request(
            executable=str(
                self.world.child("silent", events=[], write_final=False, exit_code=0)
            ),
            output_dir=str(out),
        )
        result = ada.wait(self.start(request))

        self.assertEqual(result.status, ada.STATUS_COMPLETED)
        self.assertEqual(result.exit_code, 0)
        self.assertTrue(result.is_pass)
        #: ...and yet nothing happened
        self.assertEqual(result.event_count, 0)
        self.assertIsNone(result.session_id)
        self.assertFalse(Path(result.final_output_path).exists())

        self.assertFalse(ada.evidence_is_qualifying(result))
        gaps = ada.qualification_gaps(result)
        self.assertIn(ada.QUALIFICATION_GAP_NO_EVENTS, gaps)
        self.assertIn(ada.QUALIFICATION_GAP_NO_SESSION_ID, gaps)
        self.assertIn(ada.QUALIFICATION_GAP_NO_FINAL_OUTPUT, gaps)
        for gap in gaps:
            self.assertIn(gap, ada.QUALIFICATION_GAPS)

    def test_a_qualifying_run_names_no_gaps_at_all(self):
        #: The other half of the lens: the floor must not refuse a run that did
        #: everything §5 asks of it.
        request = self.world.request(
            executable=str(self.world.child("whole")),
            output_dir=str(self.world.outdir("out-whole")),
        )
        result = ada.wait(self.start(request))
        self.assertEqual(ada.qualification_gaps(result), ())
        self.assertTrue(ada.evidence_is_qualifying(result))

    def test_the_qualification_verdict_does_not_change_when_the_directory_does(self):
        #: The floor used to `stat()` the final output every time it was asked,
        #: so the verdict depended on WHEN it was asked: delete that file, or
        #: let a later attempt into the same directory write its own, and a
        #: recorded run changed answer without its evidence changing at all. A
        #: checker reading the artifact tomorrow would get a different answer
        #: from the adapter that produced it today, and neither could show its
        #: working. The filesystem is sampled once, at result construction, and
        #: recorded as `final_output_bytes`/`final_output_modified_at`; from
        #: there the question is pure.
        out = self.world.outdir("out-pure")
        result = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("pure")), output_dir=str(out)
                )
            )
        )
        self.assertTrue(ada.evidence_is_qualifying(result))
        self.assertEqual(result.final_output_bytes, len("final message from pure\n"))
        before = ada.qualification_gaps(result)

        Path(result.final_output_path).unlink()
        self.assertFalse(Path(result.final_output_path).exists())

        self.assertEqual(
            ada.qualification_gaps(result),
            before,
            "the recorded verdict moved because the directory did; a result "
            "that re-stats the world answers a different question every time",
        )
        self.assertTrue(ada.evidence_is_qualifying(result))
        #: and the same in the other direction: planting a file where a run
        #: published none does not buy that run a qualification
        silent_out = self.world.outdir("out-pure-silent")
        silent = ada.wait(
            self.start(
                self.world.request(
                    executable=str(
                        self.world.child("pure-silent", write_final=False)
                    ),
                    output_dir=str(silent_out),
                )
            )
        )
        self.assertIn(
            ada.QUALIFICATION_GAP_NO_FINAL_OUTPUT, ada.qualification_gaps(silent)
        )
        Path(silent.final_output_path).write_text("planted after the fact\n")
        self.assertIn(
            ada.QUALIFICATION_GAP_NO_FINAL_OUTPUT,
            ada.qualification_gaps(silent),
            "a file planted after the run was recorded made its evidence "
            "qualifying",
        )
        self.assertFalse(ada.evidence_is_qualifying(silent))

    def test_a_reader_re_derives_the_same_verdict_from_a_real_runs_result_file(self):
        #: THE READER'S DOOR. The step-12 checker reads a DIRECTORY, and it
        #: cannot build an `AgentResult` for a real run -- only a sealed adapter
        #: may, which is the whole anti-forgery gate. So the verdict has to be
        #: re-derivable from the recorded fields alone, and it has to agree with
        #: what the adapter itself said in memory, for every terminal shape.
        #: And it is re-DERIVED, not read: the file is writable -- by a later
        #: tool, by a candidate agent inside a workspace-write tree -- so a
        #: stored `true` is a claim, not a derivation.
        completed_out = self.world.outdir("out-reader-completed")
        completed = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("reader-completed")),
                    output_dir=str(completed_out),
                )
            )
        )

        timeout_out = self.world.outdir("out-reader-timeout")
        timeout_handle = self.start(
            self.world.request(
                executable=str(
                    self.world.child(
                        "reader-timeout",
                        mode="slow",
                        heartbeat_self=str(self.world.artifacts / "reader-timeout.beat"),
                        max_seconds=60,
                    )
                ),
                timeout_seconds=0.4,
                output_dir=str(timeout_out),
            )
        )
        timed_out = ada.wait(timeout_handle)
        self.assertEqual(timed_out.status, ada.STATUS_TIMEOUT)

        cancelled_out = self.world.outdir("out-reader-cancelled")
        cancel_handle = self.start(
            self.world.request(
                executable=str(
                    self.world.child(
                        "reader-cancelled",
                        mode="slow",
                        heartbeat_self=str(
                            self.world.artifacts / "reader-cancelled.beat"
                        ),
                        max_seconds=60,
                    )
                ),
                output_dir=str(cancelled_out),
            )
        )
        self.assertTrue(
            _wait_until(
                lambda: _read_counter(self.world.artifacts / "reader-cancelled.beat") > 0,
                15.0,
            ),
            "the controlled child never started heartbeating",
        )
        cancelled = ada.cancel(cancel_handle, grace_seconds=0.3)

        #: The timed-out run is read BEFORE it is cleaned up: cancelling it
        #: rewrites the same file with the cancelled result, and comparing a
        #: stale in-memory timeout against that file would be comparing two
        #: different runs of the same handle.
        for label, result, directory in (
            ("completed", completed, completed_out),
            ("timeout", timed_out, timeout_out),
            ("cancelled", cancelled, cancelled_out),
        ):
            path = directory / ada.RESULT_FILE_NAME
            reread = ada.load_result(str(path))
            self.assertEqual(
                reread["evidence_is_qualifying"],
                ada.evidence_is_qualifying(result),
                f"{label}: the reader and the adapter disagree about the same run",
            )
            self.assertEqual(
                list(reread["qualification_gaps"]),
                list(ada.qualification_gaps(result)),
                f"{label}: the reader names different gaps than the adapter did",
            )
            #: ...and it never had to build a real result object to say so
            self.assertEqual(reread["adapter_kind"], ada.ADAPTER_KIND_REAL)
            with self.assertRaises(ada.AdapterRefusal):
                ada.AgentResult.from_json_dict(reread)

        self.assertTrue(ada.evidence_is_qualifying(completed))
        self.assertFalse(ada.evidence_is_qualifying(timed_out))
        self.assertFalse(ada.evidence_is_qualifying(cancelled))
        #: and only now is the timed-out child cleaned up -- `wait()` never
        #: kills, `cancel()` does
        ada.cancel(timeout_handle, grace_seconds=0.3)

        #: an edited verdict in the file does not survive the reader, because
        #: the reader derives it
        path = completed_out / ada.RESULT_FILE_NAME
        forged = json.loads(path.read_text())
        forged["status"] = ada.STATUS_FAILED
        forged["exit_code"] = 9
        forged["evidence_is_qualifying"] = True
        forged["qualification_gaps"] = []
        path.write_text(json.dumps(forged))
        reread = ada.load_result(str(path))
        self.assertFalse(
            reread["evidence_is_qualifying"],
            "the reader believed the verdict stored in the file instead of "
            "deriving it from the fields beside it",
        )
        self.assertIn(ada.QUALIFICATION_GAP_NOT_PASS, reread["qualification_gaps"])

    def test_the_fake_adapters_output_directory_says_it_is_fake_on_disk(self):
        #: The in-memory gate is strong and arrives too late: a checker reads a
        #: DIRECTORY. A fake given plausible events and a plausible final
        #: message wrote the same four orchestrator-named files as the real
        #: adapter, and `adapter_kind` reached none of them.
        out = self.world.outdir("out-fake-disk")
        request = self.world.request(output_dir=str(out))
        fake = ada.FakeAdapter(
            events=_session_events("0199f3c2-plausible-looking-session"),
            final_message="I booted, read the front door, and report as follows.\n",
        )
        result = ada.wait(self.start(request, adapter=fake), adapter=fake)
        self.assertEqual(result.session_id, "0199f3c2-plausible-looking-session")

        self.assertTrue(
            (out / ada.RESULT_FILE_NAME).is_file(),
            "no result reached disk, so nothing in this directory records which "
            "adapter produced it",
        )
        recorded = json.loads((out / ada.RESULT_FILE_NAME).read_text())
        self.assertEqual(recorded["adapter_kind"], ada.ADAPTER_KIND_FAKE)
        self.assertEqual(recorded["adapter_class"], "FakeAdapter")
        self.assertEqual(recorded["evidence_is_qualifying"], False)
        self.assertIn(ada.QUALIFICATION_GAP_NOT_REAL, recorded["qualification_gaps"])
        self.assertEqual(recorded["schema_version"], ada.RESULT_SCHEMA_VERSION)

        self.assertTrue(
            (out / ada.FAKE_MARKER_FILE_NAME).is_file(),
            "the fake authored these artifacts and left no mark saying so",
        )
        marker = json.loads((out / ada.FAKE_MARKER_FILE_NAME).read_text())
        self.assertEqual(marker["adapter_kind"], ada.ADAPTER_KIND_FAKE)
        self.assertFalse(marker["process_started"])
        self.assertIn(
            "fake-adapter",
            Path(result.stderr_path).read_text(),
            "a reader tailing stderr sees nothing distinguishing this from a "
            "real run's empty error stream",
        )

        #: and read back through the module's own reader, it is still fake --
        #: as data, and as a rebuilt result object, which a fake may be
        reloaded = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(reloaded["adapter_kind"], ada.ADAPTER_KIND_FAKE)
        typed = ada.AgentResult.from_json_dict(reloaded)
        self.assertEqual(typed.adapter_kind, ada.ADAPTER_KIND_FAKE)
        self.assertFalse(ada.evidence_is_qualifying(typed))

    def test_the_real_adapters_output_directory_records_the_real_kind_on_disk(self):
        out = self.world.outdir("out-real-disk")
        request = self.world.request(
            executable=str(self.world.child("realdisk")), output_dir=str(out)
        )
        result = ada.wait(self.start(request))

        self.assertTrue(
            (out / ada.RESULT_FILE_NAME).is_file(),
            "a real run left no result on disk for a later checker to read",
        )
        recorded = json.loads((out / ada.RESULT_FILE_NAME).read_text())
        self.assertEqual(recorded["adapter_kind"], ada.ADAPTER_KIND_REAL)
        self.assertEqual(recorded["adapter_class"], "CodexAgentAdapter")
        self.assertEqual(recorded["adapter_module"], ada.CodexAgentAdapter.__module__)
        self.assertEqual(recorded["argv"], list(result.argv))
        self.assertEqual(recorded["session_id"], result.session_id)
        self.assertEqual(recorded["evidence_is_qualifying"], True)
        self.assertEqual(recorded["qualification_gaps"], [])
        #: no fake marker anywhere near a real run
        self.assertFalse((out / ada.FAKE_MARKER_FILE_NAME).exists())

        reloaded = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(reloaded["adapter_kind"], ada.ADAPTER_KIND_REAL)
        self.assertEqual(reloaded["status"], ada.STATUS_COMPLETED)
        #: a file is data, never a second way to mint a real result object: the
        #: gate that refuses a forged claim has to refuse an honest file too, or
        #: it is not a gate
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult.from_json_dict(reloaded)
        self.assertEqual(caught.exception.reason, "adapter-kind-forged")

    def test_a_result_file_cannot_be_edited_into_claiming_a_real_adapter(self):
        #: The disk artifact is not a second, softer door: reading a result back
        #: goes through the same construction, so the gate applies to a file a
        #: candidate agent rewrote just as it applies to a call.
        out = self.world.outdir("out-disk-forge")
        request = self.world.request(output_dir=str(out))
        fake = ada.FakeAdapter()
        ada.wait(self.start(request, adapter=fake), adapter=fake)

        path = out / ada.RESULT_FILE_NAME
        forged = json.loads(path.read_text())
        forged["adapter_kind"] = ada.ADAPTER_KIND_REAL
        forged["adapter_class"] = "CodexAgentAdapter"
        forged["adapter_module"] = ada.CodexAgentAdapter.__module__
        forged["evidence_is_qualifying"] = True
        forged["qualification_gaps"] = []
        path.write_text(json.dumps(forged))

        #: the edited claim is visible as data -- a checker must not believe it
        self.assertEqual(ada.load_result(str(path))["adapter_kind"], ada.ADAPTER_KIND_REAL)
        #: ...and it cannot become a result that says so
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.AgentResult.from_json_dict(ada.load_result(str(path)))
        self.assertEqual(caught.exception.reason, "adapter-kind-forged")

    def test_the_fake_adapter_honours_the_same_three_calls(self):
        request = self.world.request(
            stage="retirement", output_dir=str(self.world.outdir("out-fake-three"))
        )
        fake = ada.FakeAdapter()
        handle = self.start(request, adapter=fake)
        self.assertIsInstance(handle, ada.AgentHandle)
        cancelled = fake.cancel(handle)
        self.assertEqual(cancelled.status, ada.STATUS_CANCELLED)
        self.assertFalse(cancelled.is_pass)
        self.assertFalse(ada.evidence_is_qualifying(cancelled))
        #: and it refuses the same requests the real adapter refuses
        with self.assertRaises(ada.AdapterRefusal):
            fake.start("not a request")

    def test_the_fake_adapter_also_preserves_a_terminal_result_it_did_not_produce(self):
        #: RULING 1'S CANCEL BRANCH, ON THE OTHER ADAPTER. The real adapter's
        #: preservation is covered above; the fake's copy of it was written and
        #: never exercised, and an untested branch in the adapter every
        #: orchestration test runs against is the one that silently rots. The
        #: two must not be able to disagree: an orchestration test that drives
        #: the fake to `completed` and then calls `cancel()` in a `finally` has
        #: to see the same three facts it would see on the real adapter -- the
        #: recorded outcome preserved, the cancel recorded beside it as NOT
        #: having produced that outcome, and the evidence refused for carrying a
        #: cancel at all. A softer fake means an orchestrator bug passes its
        #: tests here and fails on the host.
        out = self.world.outdir("out-fake-preserve")
        fake = ada.FakeAdapter()
        handle = self.start(self.world.request(output_dir=str(out)), adapter=fake)
        finished = ada.wait(handle, adapter=fake)
        self.assertEqual(finished.status, ada.STATUS_COMPLETED)
        self.assertEqual(finished.exit_code, 0)
        self.assertTrue(finished.is_pass)

        cancelled = fake.cancel(handle)

        #: the status and exit code the run really reached are untouched
        self.assertEqual(
            cancelled.status,
            ada.STATUS_COMPLETED,
            "the fake's cancel rewrote a terminal result it did not produce",
        )
        self.assertEqual(cancelled.exit_code, 0)
        self.assertIs(
            cancelled.is_pass,
            finished.is_pass,
            "cancelling a finished run changed whether it had passed",
        )
        #: ...and the cancel says it did not produce them
        self.assertIs(
            cancelled.cancel_applied,
            False,
            "the fake claimed its cancel produced this outcome",
        )
        self.assertTrue(
            cancelled.cancel_requested_at,
            "a preserved result that records no cancel is silent about the one "
            "thing the call did",
        )
        #: ...and the preserved pass stops qualifying, exactly as on the real one
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED,
            ada.qualification_gaps(cancelled),
        )
        self.assertFalse(ada.evidence_is_qualifying(cancelled))
        #: ...and it is still a FAKE result, which no cancel path may launder
        self.assertEqual(cancelled.adapter_kind, ada.ADAPTER_KIND_FAKE)
        self.assertIn(ada.QUALIFICATION_GAP_NOT_REAL, ada.qualification_gaps(cancelled))

        #: nothing the first result said about the run was rewritten
        self.assertEqual(cancelled.started_at, finished.started_at)
        self.assertEqual(cancelled.ended_at, finished.ended_at)
        self.assertEqual(cancelled.session_id, finished.session_id)
        self.assertIs(handle.terminal_result, cancelled)
        self.assertEqual(fake.wait(handle).status, ada.STATUS_COMPLETED)

        #: and a checker reading the directory sees all of it
        on_disk = ada.load_result(str(out / ada.RESULT_FILE_NAME))
        self.assertEqual(on_disk["status"], ada.STATUS_COMPLETED)
        self.assertTrue(on_disk["is_pass"])
        self.assertIs(on_disk["cancel_applied"], False)
        self.assertEqual(on_disk["cancel_requested_at"], cancelled.cancel_requested_at)
        self.assertEqual(on_disk["adapter_kind"], ada.ADAPTER_KIND_FAKE)
        self.assertFalse(on_disk["evidence_is_qualifying"])
        self.assertIn(
            ada.QUALIFICATION_GAP_CANCEL_REQUESTED, on_disk["qualification_gaps"]
        )

    # -- the terminal transition is one decision ---------------------------

    def _graceful_race_request(self, tag: str):
        """A child that traps SIGTERM and exits 0 -- the widest race there is.

        The cancel's own signal produces a clean `completed` exit, so `_finish`
        has a genuine terminal result to build at the same instant `cancel()` is
        deciding what to return. A child that ignored SIGTERM would be killed
        and there would be no competing `completed` to lose.
        """
        marker = self.world.artifacts / f"{tag}.marker"
        heartbeat = self.world.artifacts / f"{tag}.beat"
        request = self.world.request(
            executable=str(
                self.world.child(
                    tag,
                    mode="graceful",
                    sigterm_marker=str(marker),
                    heartbeat_self=str(heartbeat),
                    max_seconds=30,
                )
            ),
            output_dir=str(self.world.outdir(f"out-{tag}")),
            timeout_seconds=25.0,
        )
        return request, heartbeat

    @staticmethod
    def _slow_on(attribute: str, thread_name: str, seconds: float):
        """Make one module read slow ON ONE THREAD, to hold the window open.

        WHY THIS IS NOT A MOCK OF THE THING UNDER TEST. The race is real and
        this file shakes it below with twenty unassisted repetitions -- but a
        race that has to be shaken is a race whose absence cannot be proven, and
        "it did not happen in twenty tries" is not the assertion a release claim
        needs. The window is the interval between `_finish` reading
        `terminal_result` and `_finish` writing it, and the way to make the test
        decide rather than hope is to hold that interval open on purpose.

        `observe_stream` and `process_table` are pure reads that decide nothing
        -- one of the JSONL the run already wrote, one of the process table.
        Delaying either on the waiting thread alone widens the real window by
        the real mechanism: on the host it is widened instead by a chatty CLI,
        and the round-4 module driven with a 50MB stderr log did not merely lose
        the race, it left a TORN `agent-result.json` that would not parse,
        because two `write_text` calls landed on one file.

        Which one is delayed chooses WHICH ORDER the race runs in, and both
        orders have to be safe:

          `observe_stream`   `_finish` is inside its build when `cancel()`
                             decides, so the cancel reaches the slot first.
                             Without the lock it records `cancelled` and
                             `_finish` overwrites it afterwards.

          `process_table`    `_finish` has not reached the slot at all when
                             `cancel()` stores `cancelled`. Without the YIELD,
                             `_finish` then builds `completed` over it -- the
                             same lost cancel through the other door.
        """
        real = getattr(ada, attribute)

        def slow(*args, **kwargs):
            if threading.current_thread().name == thread_name:
                time.sleep(seconds)
            return real(*args, **kwargs)

        return mock.patch.object(ada, attribute, slow)

    def test_a_cancel_that_lands_mid_finish_cannot_be_overwritten_by_it(self):
        #: THE INTERLEAVING, DRIVEN, IN BOTH ORDERS. `wait()` and `cancel()`
        #: both end in the same four steps -- read `terminal_result`, build a
        #: result, store it, write `agent-result.json` -- and nothing serialised
        #: them. Whichever call gets to the slot second used to overwrite the
        #: first, and in both orders the thing overwritten is the CANCEL: the
        #: call that returned `cancelled` leaves a qualifying PASS on disk with
        #: no cancel field anywhere in it, which is the exact artifact a checker
        #: would spend as agent-mode evidence for a run an orchestrator had
        #: already cancelled.
        for label, attribute, seconds in (
            ("finish-is-mid-build", "observe_stream", 0.6),
            ("cancel-gets-there-first", "process_table", 0.4),
        ):
            with self.subTest(order=label):
                tag = f"race-pinned-{label}"
                request, heartbeat = self._graceful_race_request(tag)
                handle = self.start(request)
                self.assertTrue(
                    _wait_until(lambda: _read_counter(heartbeat) > 0, 15.0),
                    f"{label}: the controlled child never started heartbeating",
                )
                box: dict = {}
                waiter_name = f"f1-s10-{tag}"

                def waiter(handle=handle, box=box):
                    try:
                        box["wait"] = ada.wait(handle, deadline=time.time() + 25)
                    except BaseException as exc:  # noqa: BLE001 - reported
                        box["error"] = repr(exc)

                with self._slow_on(attribute, waiter_name, seconds):
                    thread = threading.Thread(
                        target=waiter, name=waiter_name, daemon=True
                    )
                    thread.start()
                    time.sleep(0.05)
                    cancelled = ada.cancel(handle, grace_seconds=5.0)
                    thread.join(40)

                self.assertFalse(thread.is_alive(), f"{label}: wait() never returned")
                self.assertNotIn(
                    "error", box, f"{label}: wait() raised {box.get('error')}"
                )

                stored = handle.terminal_result
                self.assertIsNotNone(stored, label)
                result_path = Path(request.output_dir) / ada.RESULT_FILE_NAME
                #: it parses at all, which two unserialised `write_text` calls
                #: on one file do not guarantee
                json.loads(result_path.read_text())
                on_disk = ada.load_result(str(result_path))

                #: ONE DECISION, IN ALL THREE PLACES
                self.assertEqual(
                    on_disk["status"],
                    stored.status,
                    f"{label}: the handle and the evidence directory hold "
                    f"different outcomes",
                )
                self.assertEqual(
                    cancelled.status,
                    stored.status,
                    f"{label}: cancel() returned an outcome the handle does not hold",
                )
                #: ...AND THE CANCEL IS IN IT, whichever call won
                self.assertTrue(
                    on_disk["cancel_requested_at"],
                    f"{label}: cancel() returned and the evidence names no "
                    f"cancel at all (status {on_disk['status']!r}); a finish "
                    f"that overwrote the cancel's record is a qualifying pass "
                    f"for a cancelled run",
                )
                self.assertIn(
                    ada.QUALIFICATION_GAP_CANCEL_REQUESTED,
                    on_disk["qualification_gaps"],
                    label,
                )
                self.assertFalse(
                    on_disk["evidence_is_qualifying"],
                    f"{label}: a run whose cancel() had already returned left "
                    f"qualifying agent-mode evidence on disk",
                )
                self.assertFalse(ada.evidence_is_qualifying(stored), label)
                if on_disk["status"] == ada.STATUS_COMPLETED:
                    #: the preserved-pass branch: the run reached this outcome
                    #: on its own and the cancel did not produce it
                    self.assertIs(on_disk["cancel_applied"], False, label)

    def test_a_cancel_racing_a_wait_never_leaves_a_qualifying_pass_on_disk(self):
        #: TWO THREADS, ONE RUN, FOUR STEPS EACH. An orchestrator that cuts a
        #: stage short has to cancel it while something is waiting on it -- this
        #: module arms its own background thread and states no single-thread
        #: rule -- and `wait()` and `cancel()` both ended in the same sequence:
        #: read `terminal_result`, build a result, store it, write
        #: `agent-result.json`. Nothing serialised them. `cancel()` read the
        #: slot as empty, built and recorded `cancelled`; `_finish`, already
        #: past its own read, then stored and recorded `completed` over it. The
        #: call that returned `cancelled` left a QUALIFYING PASS on disk with no
        #: cancel field anywhere in it -- the exact artifact a checker would
        #: spend as agent-mode evidence for a run an orchestrator had cancelled.
        #:
        #: The child here is the shape that makes the race wide: it traps
        #: SIGTERM and exits 0, so the cancel's own signal produces a clean exit
        #: and `_finish` has a genuine `completed` to build at the same instant
        #: `cancel()` is deciding what to return.
        #:
        #: Twenty repetitions because a lock that is missing is not wrong every
        #: time -- it is wrong when the interleaving lands, and one run that
        #: happens to serialise itself proves nothing.
        for rep in range(20):
            tag = f"race-{rep}"
            request, _heartbeat = self._graceful_race_request(tag)
            handle = self.start(request)
            box: dict = {}

            def waiter(handle=handle, box=box):
                try:
                    box["wait"] = ada.wait(handle, deadline=time.time() + 25)
                except BaseException as exc:  # noqa: BLE001 - reported, not swallowed
                    box["error"] = repr(exc)

            thread = threading.Thread(target=waiter, name=f"f1-s10-{tag}", daemon=True)
            thread.start()
            time.sleep(0.3)
            box["cancel"] = ada.cancel(handle, grace_seconds=5.0)
            thread.join(40)
            self.assertFalse(thread.is_alive(), f"{tag}: wait() never returned")
            self.assertNotIn("error", box, f"{tag}: wait() raised {box.get('error')}")

            on_disk = ada.load_result(
                str(Path(request.output_dir) / ada.RESULT_FILE_NAME)
            )
            stored = handle.terminal_result
            self.assertIsNotNone(stored, f"{tag}: no terminal result was stored")

            #: WHATEVER THE RACE DECIDED, IT DECIDED ONE THING. The stored
            #: result and the file on disk are the same outcome -- not two
            #: different calls' answers written over each other.
            self.assertEqual(
                on_disk["status"],
                stored.status,
                f"{tag}: the handle says {stored.status!r} and the evidence "
                f"directory says {on_disk['status']!r}",
            )
            self.assertEqual(on_disk["exit_code"], stored.exit_code, tag)
            self.assertEqual(
                box["cancel"].status,
                stored.status,
                f"{tag}: cancel() returned a status the handle does not hold",
            )

            #: ...and it is never a qualifying pass with no trace of the cancel.
            #: Either the cancel won and the run reads `cancelled`, or the
            #: finish won and the cancel amended it -- in which case the
            #: preserved status stands and `cancel_requested_at` is on it.
            self.assertTrue(
                on_disk["cancel_requested_at"],
                f"{tag}: cancel() returned and the evidence names no cancel at "
                f"all (status {on_disk['status']!r})",
            )
            self.assertIn(
                ada.QUALIFICATION_GAP_CANCEL_REQUESTED,
                on_disk["qualification_gaps"],
                tag,
            )
            self.assertFalse(
                on_disk["evidence_is_qualifying"],
                f"{tag}: a run whose cancel() had already returned left "
                f"qualifying agent-mode evidence on disk",
            )
            self.assertFalse(ada.evidence_is_qualifying(stored), tag)
            if on_disk["status"] == ada.STATUS_COMPLETED:
                #: the preserved-pass branch: the run really did complete, the
                #: cancel did not produce that, and the result says so
                self.assertIs(on_disk["cancel_applied"], False, tag)
            else:
                self.assertIn(
                    on_disk["status"],
                    (ada.STATUS_CANCELLED, ada.STATUS_FAILED, ada.STATUS_TIMEOUT),
                    f"{tag}: unexpected terminal status {on_disk['status']!r}",
                )

    # -- a detached worker inside the bytes under test ---------------------

    def _start_daemoniser(self, tag: str, linger: float):
        """Run a child that detaches a worker into `fixture_root` and exits 0."""
        heartbeat = self.world.artifacts / f"{tag}-worker.beat"
        pid_path = self.world.artifacts / f"{tag}-worker.pid"
        scribble = self.world.fixture_root / f"{tag}-worker-wrote.txt"
        request = self.world.request(
            executable=str(
                self.world.child(
                    tag,
                    mode="daemoniser",
                    heartbeat_grandchild=str(heartbeat),
                    grandchild_pid_path=str(pid_path),
                    fixture_scribble=str(scribble),
                    linger=linger,
                    max_seconds=30,
                )
            ),
            output_dir=str(self.world.outdir(f"out-{tag}")),
            timeout_seconds=15.0,
        )
        handle = self.start(request)
        result = ada.wait(handle)
        self.assertTrue(
            _wait_until(lambda: pid_path.exists(), 15.0),
            f"{tag}: the controlled child never forked its worker",
        )
        worker_pid = int(pid_path.read_text().strip())
        self.reap_pid_later(worker_pid)
        return handle, result, worker_pid, heartbeat, scribble

    def test_a_detached_worker_inside_the_fixture_root_is_never_a_qualifying_pass(self):
        #: THE ESCAPE BOTH PID READERS PROVABLY CANNOT SEE. The worker calls
        #: `setsid()`, so it is outside the process group `cancel()` signals and
        #: outside `group_members_running`; and its parent exits immediately
        #: after forking it, so the kernel reparents it to init -- AT EXIT, not
        #: at reap, which this builder verified -- and no ppid walk can
        #: attribute it to this run ever again. Meanwhile it keeps writing
        #: inside `fixture_root`: the tree the next stage runs in and the
        #: independent verifier hashes. `wait()` reported `completed`,
        #: `is_pass`, `evidence_is_qualifying`, `child_still_running: False`,
        #: `descendants_alive: ()` -- a clean qualifying agent-mode pass for a
        #: stage that was still mutating the bytes under test.
        #:
        #: Two windows, because the census is only as good as its cadence. At
        #: `linger=0.5` the parent stays alive half a second after forking and
        #: the per-tick census names the worker by pid. At `linger=0.0` there is
        #: no window at all -- the fork and the exit are a millisecond apart --
        #: and NO census, at any cadence, can catch it. That is what the
        #: inherited-descriptor sentinel is for: it names no pid, but a write
        #: into it after the child is gone either raises EPIPE (every holder has
        #: exited) or succeeds, which PROVES a survivor without attributing one.
        #: Both windows must be non-qualifying, and each must say which of the
        #: two it is -- the survivor, or the window nobody could observe.
        for tag, linger in (("daemon-fast", 0.0), ("daemon-slow", 0.5)):
            with self.subTest(linger=linger):
                handle, result, worker_pid, heartbeat, scribble = (
                    self._start_daemoniser(tag, linger)
                )

                #: the run itself really did exit 0 -- this is a PASS-shaped run
                self.assertEqual(result.status, ada.STATUS_COMPLETED)
                self.assertEqual(result.exit_code, 0)
                self.assertTrue(result.is_pass)

                #: ...and the worker really is still writing inside the bytes
                #: under test, which is the whole reason this cannot qualify
                self.assertTrue(
                    ada.process_is_running(worker_pid),
                    f"{tag}: the detached worker was not running, so this test "
                    f"is not exercising the defect",
                )
                #: ...and it is ADVANCING, not merely alive. Waited for rather
                #: than sampled after a fixed sleep: a loaded machine can
                #: deschedule the worker for longer than any interval worth
                #: hard-coding, and a liveness check that fails under load
                #: teaches the next reader to distrust the test rather than the
                #: adapter.
                before = _read_counter(heartbeat)
                self.assertTrue(
                    _wait_until(lambda: _read_counter(heartbeat) > before, 10.0),
                    f"{tag}: the worker's heartbeat is frozen",
                )
                self.assertTrue(
                    scribble.is_file(),
                    f"{tag}: the worker is not writing inside fixture_root",
                )

                #: the verdict
                gaps = ada.qualification_gaps(result)
                self.assertFalse(
                    ada.evidence_is_qualifying(result),
                    f"{tag}: a run whose detached worker is still writing inside "
                    f"fixture_root produced qualifying agent-mode evidence "
                    f"(gaps={gaps}, scope={result.liveness_scope})",
                )
                named_survivor = ada.QUALIFICATION_GAP_SURVIVORS in gaps
                named_window = (
                    result.liveness_scope == ada.LIVENESS_SCOPE_UNOBSERVED
                    and ada.QUALIFICATION_GAP_LIVENESS_UNOBSERVED in gaps
                )
                self.assertTrue(
                    named_survivor or named_window,
                    f"{tag}: the result is non-qualifying but names neither the "
                    f"survivor nor the unobserved window (gaps={gaps}, "
                    f"scope={result.liveness_scope!r})",
                )
                self.assertTrue(
                    result.child_still_running,
                    f"{tag}: the result claims nothing from this run is running",
                )

                #: and a checker reading the directory reaches the same verdict
                on_disk = ada.load_result(
                    str(Path(handle.request.output_dir) / ada.RESULT_FILE_NAME)
                )
                self.assertFalse(on_disk["evidence_is_qualifying"], tag)
                self.assertTrue(on_disk["child_still_running"], tag)

                if linger:
                    #: the census had a window, so the survivor is NAMED
                    self.assertIn(
                        worker_pid,
                        result.descendants_observed,
                        f"{tag}: the per-tick census never saw the worker it had "
                        f"half a second to look at",
                    )
                    self.assertIn(worker_pid, result.descendants_alive, tag)
                    self.assertIn(worker_pid, on_disk["descendants_observed"], tag)
                    #: THE CADENCE, NOT MERELY THAT SOME CENSUS RAN. The
                    #: assertions above pass at ANY cadence fast enough to land
                    #: one sample inside half a second, so on their own they
                    #: leave `_DESCENDANT_CENSUS_INTERVAL_SECONDS` free to go
                    #: back to a slow interval of its own -- and the gap between
                    #: two censuses is exactly the window in which a run forks a
                    #: worker, detaches it and exits unseen. A child alive for
                    #: ~0.5s is sampled dozens of times at the poll interval and
                    #: at most two or three times at 250ms, so the count is what
                    #: separates them. Counted, not timed: no wall-clock
                    #: threshold, so a loaded machine cannot make this red.
                    self.assertGreaterEqual(
                        handle.census_count,
                        8,
                        f"{tag}: a child alive for about half a second was "
                        f"sampled only {handle.census_count} times, so the "
                        f"descendant census is running on a slow cadence of its "
                        f"own again rather than on every poll tick",
                    )
                    #: ...and the result SAYS it watched. Without this the field
                    #: can be permanently False and every real agent-mode result
                    #: would claim "no census ever saw this child executing"
                    #: while the census was in fact seeing it on every tick.
                    #: Across ~25 poll ticks this is not a timing gamble.
                    self.assertTrue(
                        result.child_observed_alive,
                        f"{tag}: the census named this run's worker by pid, so "
                        f"it was plainly looking while the child was alive, yet "
                        f"the result claims the child was never observed running",
                    )
                    self.assertTrue(on_disk["child_observed_alive"], tag)
                else:
                    #: no window at all: no pid can be attributed, and the
                    #: sentinel is the only reader that can answer
                    self.assertIs(
                        result.inherited_fd_survivor,
                        True,
                        f"{tag}: the inherited-descriptor sentinel did not see a "
                        f"holder, so nothing observed the detached worker",
                    )
                    self.assertIs(on_disk["inherited_fd_survivor"], True, tag)

                os.kill(worker_pid, signal.SIGKILL)

        #: THE UNOBSERVED SCOPE IS A REAL VERDICT, not a label nothing reads.
        #: It is reachable only when BOTH readers are unavailable -- no census
        #: ever saw the child and the sentinel could not be asked -- which a
        #: controlled run cannot stage, so the floor is proven at the record
        #: level, where a checker meets it.
        clean = self.world.outdir("out-scope-record")
        clean_result = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("scope-record")),
                    output_dir=str(clean),
                )
            )
        )
        self.assertEqual(ada.qualification_gaps(clean_result), ())
        record = self.result_fields(clean_result)
        record["liveness_scope"] = ada.LIVENESS_SCOPE_UNOBSERVED
        record["child_observed_alive"] = False
        record["inherited_fd_survivor"] = None
        self.assertIn(
            ada.QUALIFICATION_GAP_LIVENESS_UNOBSERVED,
            ada.qualification_gaps_from_record(record),
            "a result that says it never observed the run still qualified",
        )
        self.assertFalse(ada.evidence_is_qualifying_record(record))

    # -- continuity has to be corroborated, not self-described --------------

    def test_a_session_origin_no_run_produced_is_refused_as_uncorroborated(self):
        #: A RESULT FILE IS A SELF-DESCRIPTION. The path binding requires
        #: `origin_result_path` to be the `agent-result.json` of the directory
        #: the origin recorded as its own `output_dir` -- and a file written by
        #: hand names its own directory, so the claim and the thing it is
        #: checked against are the same bytes. A session origin nobody ever ran
        #: passed every check there was, and the sealed real adapter then put
        #: `exec resume <an id no process ever published>` on a command line and
        #: recorded `minted-from-result` continuity for it.
        #:
        #: The fix is corroboration by the OTHER artifacts an observing run
        #: leaves in that directory: the event stream has to read back to the
        #: same session id through the same scanner, and the request file beside
        #: it has to name the same role and stage.

        #: THE REFUSALS COME FIRST, ON PURPOSE. The accepted case is the last
        #: block below: a test whose happy path asserts first reports a broken
        #: refusal as a mismatched label, and the label is not the claim that
        #: matters here.
        reference = self.minted_reference(
            "corroborated-origin", session_id="sess-corroborated"
        )

        #: A. an origin nobody ran: one hand-written file naming its own directory
        forged_dir = self.world.root / "somewhere-i-can-write"
        forged_dir.mkdir()
        forged = json.loads(Path(reference.origin_result_path).read_text())
        forged["output_dir"] = str(forged_dir)
        forged["session_id"] = "forged-session-0000"
        (forged_dir / ada.RESULT_FILE_NAME).write_text(json.dumps(forged, indent=2))
        forged_request = self.origin_request_file(
            forged_dir / ada.RESULT_FILE_NAME,
            "forged-origin",
            session_id="forged-session-0000",
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(str(forged_request))
        self.assertEqual(caught.exception.reason, "session-origin-uncorroborated")

        #: C. a real directory whose stream names a different session than the
        #: result does. One of the two was edited and a reader cannot tell
        #: which, so neither is continuity.
        other = self.minted_reference("stream-origin", session_id="sess-stream")
        stream = Path(other.origin_result_path).parent / ada.JSONL_NAME
        stream.write_text(
            "".join(
                json.dumps(event) + "\n"
                for event in _session_events("sess-not-the-one-recorded")
            )
        )
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(
                str(
                    self.origin_request_file(
                        other.origin_result_path,
                        "stream-origin-req",
                        session_id="sess-stream",
                    )
                )
            )
        self.assertEqual(caught.exception.reason, "session-origin-uncorroborated")

        #: C. a real directory whose own request file names a different stage.
        #: §5 gives each role its own session handle; the origin's request is
        #: what says whose run it was, and a result claiming otherwise is not
        #: corroborated by it.
        third = self.minted_reference("stage-origin", session_id="sess-stage")
        origin_request = Path(third.origin_result_path).parent / ada.REQUEST_FILE_NAME
        recorded = json.loads(origin_request.read_text())
        recorded["stage"] = "retirement"
        origin_request.write_text(json.dumps(recorded, indent=2))
        with self.assertRaises(ada.AdapterRefusal) as caught:
            ada.load_request(
                str(
                    self.origin_request_file(
                        third.origin_result_path,
                        "stage-origin-req",
                        session_id="sess-stage",
                    )
                )
            )
        self.assertEqual(caught.exception.reason, "session-origin-uncorroborated")

        #: D. AND A REAL PRIOR RUN'S ORIGIN IS STILL ACCEPTED, saying what stood
        #: behind it. A door that refuses everything is not a check, and the
        #: labels are what a reader uses to tell a corroborated continuity from
        #: one nothing was checked for.
        accepted = self.origin_request_file(
            reference.origin_result_path,
            "corroborated-ok",
            session_id="sess-corroborated",
        )
        rebuilt = ada.load_request(str(accepted))
        self.assertEqual(rebuilt.session_reference.session_id, "sess-corroborated")
        self.assertEqual(
            rebuilt.session_reference.origin_corroboration,
            (
                ada.CORROBORATION_EVENTS_SESSION_ID,
                ada.CORROBORATION_REQUEST_ROLE_STAGE,
            ),
        )
        #: ...and the run that spends it records that on its own result, so a
        #: checker reading the directory learns what the continuity rested on
        resumed = ada.wait(
            self.start(
                self.world.request(
                    stage="bus",
                    session_reference=rebuilt.session_reference,
                    executable=str(
                        self.world.child(
                            "corroborated-bus",
                            events=_session_events("sess-corroborated"),
                        )
                    ),
                    output_dir=str(self.world.outdir("out-corroborated-bus")),
                )
            )
        )
        self.assertEqual(
            resumed.resumed_origin_corroboration,
            (
                ada.CORROBORATION_EVENTS_SESSION_ID,
                ada.CORROBORATION_REQUEST_ROLE_STAGE,
            ),
        )
        self.assertEqual(
            ada.load_result(
                str(Path(resumed.output_dir) / ada.RESULT_FILE_NAME)
            )["resumed_origin_corroboration"],
            [
                ada.CORROBORATION_EVENTS_SESSION_ID,
                ada.CORROBORATION_REQUEST_ROLE_STAGE,
            ],
        )
        #: an in-process reference says which kind it is rather than nothing
        self.assertEqual(
            reference.origin_corroboration, (ada.CORROBORATION_MINTED_IN_PROCESS,)
        )

    def test_the_reader_says_what_the_evidence_directory_corroborated(self):
        #: THE READER'S DOOR HAS THE DIRECTORY IN FRONT OF IT AND USED TO IGNORE
        #: IT. `load_result` re-derived the verdict from the record's own fields
        #: -- which is right, and not enough: every one of those fields is the
        #: file's word for itself. `event_count`, `session_id`,
        #: `final_output_bytes` and `final_output_modified_at` are all
        #: self-reported, so a hand-written object alone in an empty directory
        #: read back as a QUALIFYING REAL AGENT RUN with no stream, no final
        #: message, no process and no provider behind it.
        #:
        #: The siblings the observing run wrote are the corroboration, and what
        #: the reader could not check it now says out loud in `corroborated`
        #: rather than leaving a checker to assume.
        out = self.world.outdir("out-corroborate-real")
        result = ada.wait(
            self.start(
                self.world.request(
                    executable=str(self.world.child("corroborate-real")),
                    output_dir=str(out),
                )
            )
        )
        result_path = out / ada.RESULT_FILE_NAME
        events_path = out / ada.JSONL_NAME
        final_path = out / ada.FINAL_OUTPUT_NAME
        original_events = events_path.read_text()
        original_final = final_path.read_text()

        #: THE EMPTY-DIRECTORY FORGERY FIRST: the same bytes, alone. This is
        #: the claim that matters, so it is the claim that fails first if the
        #: reader stops looking at the directory.
        empty = self.world.root / "forged-evidence"
        empty.mkdir()
        forged = json.loads(result_path.read_text())
        forged["output_dir"] = str(empty)
        (empty / ada.RESULT_FILE_NAME).write_text(json.dumps(forged, indent=2))
        lone = ada.load_result(str(empty / ada.RESULT_FILE_NAME))
        self.assertFalse(
            lone["evidence_is_qualifying"],
            "a result file alone in an empty directory read as qualifying "
            "agent-mode evidence",
        )
        self.assertEqual(lone["corroborated"], [])
        self.assertIn(
            ada.QUALIFICATION_GAP_EVENTS_UNCORROBORATED, lone["qualification_gaps"]
        )
        self.assertIn(
            ada.QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED,
            lone["qualification_gaps"],
        )

        #: ...and a real run still passes, naming every check that ran. A reader
        #: that refuses everything is not corroborating anything.
        reread = ada.load_result(str(result_path))
        self.assertTrue(reread["evidence_is_qualifying"])
        self.assertEqual(reread["qualification_gaps"], [])
        self.assertEqual(
            sorted(reread["corroborated"]),
            sorted(
                [
                    ada.CORROBORATION_EVENTS_COUNT,
                    ada.CORROBORATION_EVENTS_SESSION_ID,
                    ada.CORROBORATION_FINAL_OUTPUT_BYTES,
                    ada.CORROBORATION_FINAL_OUTPUT_MTIME,
                ]
            ),
        )
        #: ...and it still agrees with what the adapter said in memory
        self.assertEqual(
            list(reread["qualification_gaps"]), list(ada.qualification_gaps(result))
        )

        #: an event appended after the fact: the stream and the record disagree
        #: about how many events this run published
        events_path.write_text(
            original_events + json.dumps({"type": "agent.message", "text": "later"}) + "\n"
        )
        tampered = ada.load_result(str(result_path))
        self.assertIn(
            ada.QUALIFICATION_GAP_EVENTS_UNCORROBORATED,
            tampered["qualification_gaps"],
        )
        self.assertNotIn(ada.CORROBORATION_EVENTS_COUNT, tampered["corroborated"])
        self.assertFalse(tampered["evidence_is_qualifying"])

        #: the same number of events, a different session in them
        events_path.write_text(
            "".join(
                json.dumps(event) + "\n"
                for event in _session_events("sess-somebody-elses")
            )
        )
        reskinned = ada.load_result(str(result_path))
        self.assertIn(
            ada.QUALIFICATION_GAP_SESSION_UNCORROBORATED,
            reskinned["qualification_gaps"],
        )
        self.assertFalse(reskinned["evidence_is_qualifying"])
        events_path.write_text(original_events)
        self.assertTrue(ada.load_result(str(result_path))["evidence_is_qualifying"])

        #: and the final message replaced by different bytes after the run
        final_path.write_text(original_final + "and one more line the run never wrote\n")
        rewritten = ada.load_result(str(result_path))
        self.assertIn(
            ada.QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED,
            rewritten["qualification_gaps"],
        )
        self.assertFalse(rewritten["evidence_is_qualifying"])


# ==========================================================================
# AC6 — the candidate trigger. Not built yet, and this says so out loud.
# ==========================================================================


def _rehearsal_module():
    """Import the orchestrator by path -- its filename is not an identifier."""
    import importlib.util

    path = STUDIO_ROOT / "vault" / "tools" / "tropo-candidate-rehearsal.py"
    spec = importlib.util.spec_from_file_location("tropo_candidate_rehearsal", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TriggerContract(unittest.TestCase):
    """AC6 — the candidate trigger surface.

    THE PLACEHOLDER THAT USED TO LIVE HERE DID ITS JOB. It was one
    `expectedFailure` asserting `tropo-candidate-rehearsal.py` exists, written
    that way because a test asserting its ABSENCE would go green today and stay
    green forever -- "no test may pass merely because a file exists" with the
    sign flipped. When the file landed, unittest reported an UNEXPECTED SUCCESS,
    `wasSuccessful()` counted it as a failure, the suite went red, and the
    marker could not rot quietly. This class is what it forced in.

    §6's requirement is that the trigger "either executes the selected scenario
    or returns a bounded actionable status, never silent success or silent
    waiting". The cases below are the locked test-spec's own AC6 counterexample
    row (f01548c88bb9), one case each: invented CI release run; implicit
    provider activation; result from another digest; CI fresh-context PASS
    reused for calendar-required adoption; stronger retry suppressed; cancelled
    child returns pass; timeout ignored.

    ALL OF THEM RUN WITH NO AGENT HOST. That is deliberate: the trigger's
    decision is pure, so these are tests that can actually fail on any machine
    rather than tests that skip where no provider is configured.
    """

    ORCHESTRATOR = STUDIO_ROOT / "vault" / "tools" / "tropo-candidate-rehearsal.py"

    @classmethod
    def setUpClass(cls):
        cls.cr = _rehearsal_module()

    DIGEST = "b" * 64
    OTHER_DIGEST = "c" * 64

    def attempt(self, **over):
        """A passing, real, fresh-context attempt on DIGEST -- then spoil one
        thing per case, so each test names exactly one defect."""
        row = {
            "attempt_id": "attempt-1",
            "candidate_sha256": self.DIGEST,
            "scenario_version": self.cr.SCENARIO_VERSION,
            "coverage": self.cr.COVERAGE_FRESH_CONTEXT,
            "passed": True,
            "adapter_kind": "real",
            "status": "completed",
            "completed_at": "2026-09-12T09:00:00Z",
        }
        row.update(over)
        return row

    def decide(self, **over):
        kwargs = {
            "candidate_sha256": self.DIGEST,
            "scenario_version": self.cr.SCENARIO_VERSION,
            "required_coverage": self.cr.COVERAGE_FRESH_CONTEXT,
            "attempts": [],
            "release_run_uid": None,
            "return_on_or_after": None,
            "allow_execution": False,
            "today": date(2026, 9, 12),
        }
        kwargs.update(over)
        return self.cr.decide(**kwargs)

    # -- the vocabulary itself --------------------------------------------

    def test_every_outcome_is_a_named_status_and_never_a_silent_one(self):
        """§6: never silent success, never silent waiting.

        The control that matters is the LAST assertion: a status set that grew
        an "unknown" or "pending" member would let a future branch return
        something that reads as neither done nor actionable, which is the exact
        shape the sentence forbids.
        """
        for label, kwargs in (
            ("unplanned, host off", {}),
            ("reusable attempt", {"attempts": [self.attempt()]}),
            ("future checkpoint", {"return_on_or_after": "2099-01-01"}),
            ("planned", {"release_run_uid": "f015b1e5"}),
        ):
            with self.subTest(case=label):
                report = self.decide(**kwargs)
                self.assertIn(report["status"], self.cr.STATUSES)
                self.assertTrue(
                    str(report.get("next_action") or "").strip(),
                    "every status must name what to do next")
        self.assertEqual(
            set(self.cr.STATUSES),
            {"EXECUTED", "REUSED", "ACTION_REQUIRED", "PENDING_RETURN",
             "UNCLASSIFIED", "REFUSED"},
            "the status vocabulary is closed; adding a vague member is how "
            "silent success gets back in")

    # -- the seven counterexamples ----------------------------------------

    def test_an_invented_ci_release_run_is_refused(self):
        """AC6: "invented CI release run".

        §6 requires an unplanned candidate to KEEP having no plan, activation
        or run. The tool has no branch that constructs a uid, and a caller
        handing it something uid-shaped-but-not gets a refusal rather than a
        planned-mode report built on a fiction.
        """
        with self.assertRaises(self.cr.RehearsalRefusal) as caught:
            self.decide(release_run_uid="ci-run-2026-09-12")
        self.assertEqual(caught.exception.reason, "release-run-uid-malformed")

        unplanned = self.decide()
        self.assertEqual(unplanned["mode"], self.cr.STATUS_UNCLASSIFIED)
        self.assertNotIn("release_run_uid", unplanned)

    def test_a_reachable_provider_is_not_activation(self):
        """AC6: "implicit provider activation".

        §6: "Enabling the provider/host is a deployment decision, not inferred
        from this design." So the authorization flag is checked BEFORE the
        binary is looked for -- a host that exists but was not enabled must not
        be probed into life.

        MUTATION CONTROL: this is asserted with a real, resolvable executable
        configured. If the order of those two checks is ever swapped, the
        report stops saying execution-not-enabled and this goes red.
        """
        with mock.patch.dict(
            os.environ, {ada.ENV_EXECUTABLE: str(sys.executable)}
        ):
            report = self.decide(allow_execution=False)
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
        self.assertEqual(report["host_detail"]["reason"], "execution-not-enabled")
        self.assertIn("not authorization", report["host_note"])

    def test_evidence_from_another_digest_is_not_reused(self):
        """AC6: "result from another digest". §6: no results transfer between
        different bytes."""
        report = self.decide(
            attempts=[self.attempt(candidate_sha256=self.OTHER_DIGEST)])
        self.assertNotEqual(report["status"], self.cr.STATUS_REUSED)
        self.assertTrue(
            any("different bytes" in row for row in report["rejected_attempts"]),
            report["rejected_attempts"])

    def test_a_fresh_context_pass_cannot_satisfy_calendar_adoption(self):
        """AC6: "CI fresh-context PASS reused for calendar-required adoption".

        And the asymmetry in the other direction is asserted in the same case,
        because the rule is a RANK, not a match: stronger calendar evidence may
        satisfy fresh-context mode on the same bytes. A symmetric equality test
        would pass while silently forbidding the reuse §6 explicitly allows.
        """
        blocked = self.decide(
            required_coverage=self.cr.COVERAGE_CALENDAR,
            attempts=[self.attempt(coverage=self.cr.COVERAGE_FRESH_CONTEXT)])
        self.assertNotEqual(blocked["status"], self.cr.STATUS_REUSED)
        self.assertTrue(
            any("calendar" in row for row in blocked["rejected_attempts"]),
            blocked["rejected_attempts"])

        allowed = self.decide(
            required_coverage=self.cr.COVERAGE_FRESH_CONTEXT,
            attempts=[self.attempt(coverage=self.cr.COVERAGE_CALENDAR)])
        self.assertEqual(allowed["status"], self.cr.STATUS_REUSED)

    def test_a_stronger_attempt_is_selected_and_the_weaker_one_is_retained(self):
        """AC6: "stronger retry suppressed".

        §6: "A stronger attempt is allowed for identical bytes/version and
        retained alongside the earlier attempt, never suppressed as a
        duplicate", and "select one eligible successful attempt".

        So the weaker attempt must NOT be the one chosen merely for being
        first or newest -- selection is by strength. The second assertion is
        the anti-suppression half: the unchosen attempt is still accounted for
        rather than dropped on the floor.
        """
        weaker = self.attempt(attempt_id="weaker",
                              coverage=self.cr.COVERAGE_FRESH_CONTEXT,
                              completed_at="2026-09-12T23:00:00Z")
        stronger = self.attempt(attempt_id="stronger",
                                coverage=self.cr.COVERAGE_CALENDAR,
                                completed_at="2026-09-12T01:00:00Z")
        report = self.decide(attempts=[weaker, stronger])
        self.assertEqual(report["status"], self.cr.STATUS_REUSED)
        self.assertEqual(
            report["attempt_id"], "stronger",
            "the newer but weaker attempt was selected; selection is by "
            "strength, or a retry silently displaces better evidence")

        chosen, rejected = self.cr.select_reusable(
            [weaker, stronger], candidate_sha256=self.DIGEST,
            scenario_version=self.cr.SCENARIO_VERSION,
            required_coverage=self.cr.COVERAGE_FRESH_CONTEXT)
        self.assertEqual(chosen["attempt_id"], "stronger")
        self.assertEqual(
            rejected, [],
            "both attempts were eligible, so neither is a rejection; the "
            "weaker one is retained, not suppressed as a duplicate")

    def test_a_cancelled_child_is_never_a_pass(self):
        """AC6: "cancelled child returns pass".

        The dangerous row is not the one admitting failure -- it is the one
        carrying `passed: true` beside a cancelled status. The terminal status
        outranks the self-reported summary, and this asserts it on a row whose
        summary is an outright lie.
        """
        report = self.decide(
            attempts=[self.attempt(status="cancelled", passed=True)])
        self.assertNotEqual(report["status"], self.cr.STATUS_REUSED)
        self.assertTrue(
            any("cancelled" in row for row in report["rejected_attempts"]),
            report["rejected_attempts"])

    def test_a_timed_out_attempt_is_never_a_pass(self):
        """AC6: "timeout ignored". Same shape, the other terminal state."""
        report = self.decide(
            attempts=[self.attempt(status="timed-out", passed=True)])
        self.assertNotEqual(report["status"], self.cr.STATUS_REUSED)
        self.assertTrue(
            any("timed-out" in row for row in report["rejected_attempts"]),
            report["rejected_attempts"])

    def test_fake_adapter_evidence_never_qualifies(self):
        """§5: "Fake adapters exercise orchestration tests but can never emit
        qualifying agent-mode evidence." """
        report = self.decide(attempts=[self.attempt(adapter_kind="fake")])
        self.assertNotEqual(report["status"], self.cr.STATUS_REUSED)
        self.assertTrue(
            any("fake adapter" in row for row in report["rejected_attempts"]),
            report["rejected_attempts"])

    # -- the checkpoint is a date, not a sleep ----------------------------

    def test_a_future_checkpoint_is_pending_not_a_wait(self):
        """§5: "exit PENDING_RETURN ... It does not sleep a worker for a day."

        `today` is supplied by the caller and production reads the REAL UTC
        date; this is not a test clock (§5 forbids one). The case moves the
        CHECKPOINT either side of a fixed real date instead, which is the same
        arithmetic without inventing a calendar.
        """
        pending = self.decide(return_on_or_after="2099-01-01")
        self.assertEqual(pending["status"], self.cr.STATUS_PENDING_RETURN)
        self.assertIn("2099-01-01", pending["next_action"])

        reached = self.decide(return_on_or_after="2020-01-01")
        self.assertNotEqual(reached["status"], self.cr.STATUS_PENDING_RETURN)

    def test_an_incomplete_checkpoint_satisfies_neither_return_claim(self):
        """§6: "an incomplete future-date checkpoint cannot fulfill either
        completed return claim"."""
        for required in self.cr.COVERAGES:
            with self.subTest(required=required):
                report = self.decide(
                    required_coverage=required,
                    attempts=[self.attempt(coverage=required,
                                           incomplete_checkpoint=True)])
                self.assertNotEqual(report["status"], self.cr.STATUS_REUSED)

    # -- the boundary §5 never enforced -----------------------------------

    def test_a_candidate_tool_outside_the_box_is_refused(self):
        """§5: "the development checkout may orchestrate but cannot replace the
        candidate's boot/event/lifecycle tools" -- the one obligation in the
        spec that had no mechanical enforcement behind it.

        THE PLANT IS THE POINT. A symlink inside the box pointing at THIS
        checkout's real tool is exactly the shape that would otherwise run dev
        code against the box and produce well-formed, corroborating, entirely
        false evidence. It must refuse, and the ledger must not record it.
        """
        root = Path(tempfile.mkdtemp(prefix="rehearsal-box-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        pristine, mutable, artifacts = (root / "pristine", root / "mutable",
                                        root / "artifacts")
        for d in (pristine, mutable, artifacts):
            (d / "vault" / "tools").mkdir(parents=True)
        real_tool = mutable / "vault" / "tools" / "tropo-preflight.py"
        real_tool.write_text("# the box's own copy\n")

        box = self.cr.CandidateBox(pristine, mutable, artifacts)
        self.assertEqual(box.tool("vault/tools/tropo-preflight.py"), real_tool.resolve())

        planted = mutable / "vault" / "tools" / "dev-escape.py"
        planted.symlink_to(STUDIO_ROOT / "vault" / "tools" / "tropo-preflight.py")
        with self.assertRaises(self.cr.RehearsalRefusal) as caught:
            box.tool("vault/tools/dev-escape.py")
        self.assertEqual(caught.exception.reason, "candidate-tool-outside-box")

        for escape in ("../../../vault/tools/tropo-preflight.py",
                       str(STUDIO_ROOT / "vault" / "tools" / "tropo-preflight.py")):
            with self.subTest(escape=escape):
                with self.assertRaises(self.cr.RehearsalRefusal):
                    box.tool(escape)

        self.assertEqual(
            [row["relative"] for row in box.invocation_ledger],
            ["vault/tools/tropo-preflight.py"],
            "only the resolution that succeeded belongs in the ledger; a "
            "refused escape must leave no trace suggesting it ran")

    def test_the_real_studio_is_refused_as_a_fixture(self):
        """§5: "Refuse the real Studio as a fixture target."

        A rehearsal writes lineage, memory and events. Pointed at this Studio
        it would write OURS.
        """
        root = Path(tempfile.mkdtemp(prefix="rehearsal-real-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / "a").mkdir()
        (root / "b").mkdir()
        with self.assertRaises(self.cr.RehearsalRefusal) as caught:
            self.cr.CandidateBox(root / "a", STUDIO_ROOT, root / "b")
        self.assertEqual(caught.exception.reason, "real-studio-as-fixture")

    def test_the_three_directories_must_be_siblings(self):
        """Nesting either trips the adapter's output-inside-fixture refusal
        (loud) or hashes a tree the agents already mutated (silent)."""
        root = Path(tempfile.mkdtemp(prefix="rehearsal-nest-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        mutable = root / "mutable"
        nested = mutable / "artifacts"
        pristine = root / "pristine"
        for d in (mutable, nested, pristine):
            d.mkdir(parents=True)
        with self.assertRaises(self.cr.RehearsalRefusal) as caught:
            self.cr.CandidateBox(pristine, mutable, nested)
        self.assertEqual(caught.exception.reason, "box-layout-nested")

    # -- the CLI is the operator surface ----------------------------------

    def test_the_cli_exit_codes_distinguish_every_outcome(self):
        """A CI job branches on the code, so two different outcomes sharing one
        code is the same defect as a silent status."""
        digest = self.DIGEST

        def run(*extra):
            proc = subprocess.run(
                [sys.executable, "-B", str(self.ORCHESTRATOR), "evaluate",
                 "--candidate-sha256", digest, "--json", *extra],
                capture_output=True, text=True, timeout=120,
                cwd=str(STUDIO_ROOT))
            return proc.returncode, proc.stdout

        code, out = run()
        self.assertEqual(code, self.cr.EXIT_ACTION_REQUIRED)
        self.assertEqual(json.loads(out)["status"], self.cr.STATUS_ACTION_REQUIRED)

        code, _ = run("--return-on-or-after", "2099-01-01")
        self.assertEqual(code, self.cr.EXIT_PENDING)

        proc = subprocess.run(
            [sys.executable, "-B", str(self.ORCHESTRATOR), "evaluate",
             "--candidate-sha256", "not-a-digest"],
            capture_output=True, text=True, timeout=120, cwd=str(STUDIO_ROOT))
        self.assertEqual(proc.returncode, self.cr.EXIT_REFUSED)

        self.assertEqual(
            len({self.cr.EXIT_SETTLED, self.cr.EXIT_ACTION_REQUIRED,
                 self.cr.EXIT_REFUSED, self.cr.EXIT_PENDING}),
            4, "two outcomes sharing an exit code is a silent status")

    def test_the_host_available_path_does_not_claim_a_pass(self):
        """`evaluate` decides and never runs an agent; with a host present it
        says the rehearsal is owed and names the `execute` command that runs
        it, on this candidate's digest.

        The failure mode being guarded is the tempting one: with a host
        present, returning anything settled would be a green verdict for six
        stages that never ran.
        """
        with mock.patch.dict(
            os.environ, {ada.ENV_EXECUTABLE: str(sys.executable)}
        ):
            report = self.decide(allow_execution=True)
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
        self.assertNotIn(report["status"], self.cr.SETTLED_STATUSES)
        self.assertTrue(report.get("host_available_rehearsal_owed"))
        self.assertIn("none is claimed", report["next_action"])
        self.assertIn("tropo-candidate-rehearsal.py execute", report["next_action"])
        self.assertIn(report["candidate_sha256"], report["next_action"])
        self.assertIn("--allow-execution", report["next_action"])

    # ------------------------------------------------------------------
    # F1 step 12 — the trigger's WIRING: the unplanned lane asks it and keeps
    # its report; the morning signal reads that report. Built by talos-t76,
    # 2026-09-13. Before these, nothing called the trigger and nothing read it
    # (the declared-but-not-wired family, boot digest §"dominant defect").
    # ------------------------------------------------------------------

    LANE = STUDIO_ROOT / ".github" / "workflows" / "candidate.yml"
    STATUS_TOOL = STUDIO_ROOT / "vault" / "tools" / "tropo-studio-status.py"

    def _lane(self):
        import yaml  # noqa: PLC0415

        doc = yaml.safe_load(self.LANE.read_text(encoding="utf-8"))
        return doc, doc["jobs"]["candidate"]["steps"]

    def _trigger_step(self):
        doc, steps = self._lane()
        hits = [s for s in steps
                if "tropo-candidate-rehearsal.py evaluate" in str(s.get("run") or "")]
        self.assertEqual(len(hits), 1, "exactly one lane step asks the trigger")
        return hits[0], steps, doc

    def _guarded_step_shell(self, argv: list, env: dict) -> subprocess.CompletedProcess:
        """A workflow step's shell in the real checkout, guarded as test_f1_step14a's `_bash_e`
        is (f0159ebc3e7b): the repository's shallow state and .git/config are the same after
        it as before, checked in a `finally` so a timeout after the damage still fails."""
        before = git_env.repository_state(STUDIO_ROOT)
        try:
            return subprocess.run(argv, cwd=STUDIO_ROOT, env=env, capture_output=True,
                                  text=True, timeout=180)
        finally:
            self.assertEqual(git_env.repository_state(STUDIO_ROOT), before,
                             "f0159ebc3e7b: a workflow step's shell changed the real repository's "
                             "shallow state or .git/config")

    def test_the_candidate_lane_asks_the_trigger_without_inventing_a_run_or_enabling_a_host(self):
        """§6: the unplanned lane says UNCLASSIFIED, never invents a run, never
        enables the host, records ACTION REQUIRED rather than failing or
        passing on it, and keeps the report where the morning signal can read it."""
        step, steps, doc = self._trigger_step()
        run = step["run"]
        self.assertNotIn("--release-run", run, "an unplanned candidate never invents a run")
        self.assertNotIn("--allow-execution", run, "CI never enables the host by itself")
        self.assertIn("--json", run)
        # F1 step 14a (Argus's pre-handoff review, finding 2): the identity the trigger
        # binds evidence to is the SEALED ARCHIVE's (archive_sha256, ZIP bytes) — the
        # number a release records when it reuses the archive — never the tree fold.
        self.assertIn('m.get("archive_sha256")', run,
                      "evidence binds to the sealed archive's bytes, not the commit and not the tree fold")
        self.assertNotIn('["package_sha256"]', run, "the tree fold is another digest domain")
        self.assertIn("0|3|5)", run, "ACTION REQUIRED and PENDING RETURN are recorded, not failures")
        self.assertIn('exit "$code"', run, "REFUSED fails the lane")
        keep = [s for s in steps
                if str((s.get("with") or {}).get("name") or "").startswith("candidate-rehearsal-")]
        self.assertEqual(len(keep), 1, "the report is kept as its own artifact, beside the sealed box")
        self.assertEqual(keep[0].get("if"), "always()")
        names = [str(s.get("name") or "") for s in steps]
        # Argus A180 (defect f01550956a98): the lane no longer re-seals; the builder's
        # seal is verified read-only, and the trigger reads the candidate after that.
        seal = next(i for i, s in enumerate(steps) if "--verify-sealed" in str(s.get("run") or ""))
        self.assertLess(seal, names.index(step["name"]),
                        "the trigger evaluates the verified sealed candidate, so it runs after the verification")
        self.assertLess(names.index(step["name"]), names.index(keep[0]["name"]))
        self.assertEqual((doc.get("permissions") or {}).get("contents"), "read",
                         "the lane stays read-only; the trigger writes nothing to the repository")

    def test_the_lane_step_records_action_required_and_fails_only_on_refusal(self):
        """The workflow step's OWN shell, run here the way Actions runs it: a real
        digest ends in a kept report (UNCLASSIFIED, ACTION_REQUIRED) and exit 0;
        a bad digest makes the trigger REFUSE and the step exits with its code."""
        step, _steps, _doc = self._trigger_step()
        with tempfile.TemporaryDirectory(prefix="candidate-lane-") as tmp:
            root = Path(tmp)
            (root / "candidate").mkdir()
            summary = root / "summary.md"
            # GIT_* dropped so the step's git, if it ever gains any, operates on the repository
            # the guard reads (f0159ebc3e7b); the tool-log telemetry pair is carried.
            env = git_env.child_env_keeping_telemetry(strip=("GIT_",))
            env.update(RUNNER_TEMP=str(root), GITHUB_STEP_SUMMARY=str(summary))
            for digest, want_exit in ((self.DIGEST, 0), ("not-a-digest", self.cr.EXIT_REFUSED)):
                with self.subTest(digest=digest):
                    summary.write_text("")
                    # The sealed archive's identity is what the step reads (F1 step 14a); the
                    # tree fold sits beside it and must never be the one the report names.
                    (root / "candidate" / "CANDIDATE-BOX-MANIFEST.json").write_text(
                        json.dumps({"archive_sha256": digest, "package_sha256": "t" * 64}))
                    proc = self._guarded_step_shell(
                        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env)
                    self.assertEqual(proc.returncode, want_exit, proc.stdout + proc.stderr)
                    report = json.loads((root / "candidate-rehearsal" / "report.json").read_text())
                    if want_exit == 0:
                        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
                        self.assertEqual(report["mode"], self.cr.STATUS_UNCLASSIFIED)
                        self.assertEqual(report["candidate_sha256"], digest)
                        self.assertIn("ACTION_REQUIRED", summary.read_text())
                        self.assertIn("trigger exit 3 recorded", proc.stdout)
                    else:
                        self.assertEqual(report["status"], self.cr.STATUS_REFUSED)
                        self.assertIn("REFUSED", summary.read_text())
            with self.subTest(digest="unbound: no sealed archive identity"):
                # An old box with no archive_sha256 is unbound. The step refuses (exit 4,
                # the trigger's own REFUSED code) rather than labelling the tree fold a
                # ZIP identity, and writes no report it would have to disown.
                shutil.rmtree(root / "candidate-rehearsal")
                (root / "candidate" / "CANDIDATE-BOX-MANIFEST.json").write_text(
                    json.dumps({"package_sha256": self.DIGEST}))
                proc = self._guarded_step_shell(
                    ["bash", "--noprofile", "--norc", "-e", "-c", step["run"]], env)
                self.assertEqual(proc.returncode, self.cr.EXIT_REFUSED, proc.stdout + proc.stderr)
                self.assertIn("binds no sealed archive identity", proc.stderr)
                self.assertFalse((root / "candidate-rehearsal" / "report.json").exists())

    def test_the_morning_signal_reads_the_triggers_report_and_never_greens_on_absence(self):
        """`tropo-studio-status.py` renders every member of the closed vocabulary,
        reads the kept artifact through an injectable runner, and says NOT
        REPORTED — never ok — when there is nothing to read."""
        import importlib.util  # noqa: PLC0415

        spec = importlib.util.spec_from_file_location("tropo_studio_status", self.STATUS_TOOL)
        status = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(status)

        for s in self.cr.STATUSES:
            with self.subTest(status=s):
                line = status.rehearsal_line({"status": s, "mode": self.cr.STATUS_UNCLASSIFIED,
                                              "next_action": "Do the thing. Then the other.",
                                              "reason": "bad-input"})
                self.assertIn("candidate rehearsal:", line)
                if s in self.cr.SETTLED_STATUSES:
                    self.assertIn("ok --", line)
                else:
                    self.assertNotIn("ok --", line, "an open or refused state never reads ok")
        self.assertEqual(
            status.rehearsal_line({"status": self.cr.STATUS_ACTION_REQUIRED,
                                   "mode": self.cr.STATUS_UNCLASSIFIED,
                                   "next_action": "Re-run with --allow-execution once the host "
                                                  "is authorized for agent dispatch. Until then..."}),
            "  candidate rehearsal: ACTION REQUIRED on the UNCLASSIFIED lane -- Re-run with "
            "--allow-execution once the host is authorized for agent dispatch")
        absent = status.rehearsal_line(None, "no artifact matches candidate-rehearsal-abc")
        self.assertIn("NOT REPORTED", absent)
        self.assertNotIn("ok", absent.split("--")[0])

        def fake_gh(cmd, **_kw):
            target = Path(cmd[cmd.index("-D") + 1])
            (target / "report.json").write_text(json.dumps(
                {"status": self.cr.STATUS_ACTION_REQUIRED, "mode": self.cr.STATUS_UNCLASSIFIED,
                 "next_action": "Re-run with --allow-execution once the host is authorized."}))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        def failing_gh(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 1, "", "no artifact matches candidate-rehearsal-x")

        report, why = status.read_rehearsal_report(4242, "a" * 40, run=fake_gh)
        self.assertEqual(report["status"], self.cr.STATUS_ACTION_REQUIRED)
        self.assertEqual(why, "")
        report, why = status.read_rehearsal_report(4242, "a" * 40, run=failing_gh)
        self.assertIsNone(report)
        self.assertIn("no artifact matches", why)
        self.assertIsNone(status.read_rehearsal_report(None, "", run=failing_gh)[0])
        source = self.STATUS_TOOL.read_text(encoding="utf-8")
        self.assertIn("event,databaseId'", source, "the run list asks for the id the download needs")
        self.assertIn("read_rehearsal_report(r.get('databaseId'), r.get('headSha') or '')", source)
        self.assertIn("lines.append(rehearsal_line(_rep, _why))", source)


if __name__ == "__main__":
    unittest.main()
