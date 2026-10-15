#!/usr/bin/env python3
"""
---
uid: f01587879b75
title: "tropo-verify — run an acceptance criterion as the non-author"
name: tropo-verify
type: tool
status: active
owner: argus
domain: "Run a locked dev-spec's acceptance criterion as the non-author in a throwaway worktree, read the verdict from the bytes, run the declared control, and append one verification_receipt to the spec's own run journal."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-verify.py <dev-spec-uid> --criterion <ACn> --as <agent>
script_path: vault/tools/tropo-verify.py
destructive: false
governance_category: lifecycle
created: 2026-09-19
created_by: argus-a187
governed_by: 8dd772a0
member_of:
  - 8dd772a0
schema_version: 2
trigger_description: Reach for this when you verify someone else's locked dev-spec - it runs one acceptance criterion's command as the non-author in a throwaway worktree, reads the verdict from the bytes, runs the declared control and appends a verification receipt to the record.
belt: true
belt_moment: verify and land
---

Run a locked dev-spec's acceptance criterion as the non-author, in a throwaway worktree.

Dev-spec f0153d5c0e74. Session V1 (argus-a187, 2026-09-19) built AC1 to AC4:
the worktree runner, the refusal of what cannot run, the verdict read from the
bytes, and the control run. Session V2 (argus-a187) writes the receipt into the
spec's own run journal through `lib/verification_receipt.py` (AC5) and moves the
runtime's readers onto "only pass is a pass" (AC6); V3 adds --show and the close's
split.

THE RECEIPT. One `verification_receipt` per run, appended to the spec's run
journal at the verify-dev-spec step (0b6b244c), in the run tropo-close-dev
resolves. Its overall verdict is `pass` only when the run covered every
criterion of the spec and each passed: the runtime marks a step verified on
any pass receipt, so a partial run must never write one. It names the
worktree's commit, captured before and after each run, never the shared tree,
which is usually dirty with other agents' work.

WHY IT EXISTS. On v1.100's build night every non-author verification was
assembled by hand: make a worktree, run the command, read the exit, plant a
regression, restore it, write the numbers as prose. Every failure that night
was in the hand-assembly: a count measured before the author's last edit, a
control that stayed green on a stray /tmp file, a hash cited from memory. This
tool is that hand-assembly done the same way every time.

THREE RULES, and when the spec did not anticipate a choice, these decide it:

    never claim a run that did not happen;
    never let two different states print the same verdict;
    never touch the shared tree.

VERDICTS. Only `pass` is a pass, anywhere.

    pass          exit 0, a test count above zero, and a control that produced
                  its expected verdict
    fail          nonzero exit
    vacuous       the runner counted zero tests (`Ran 0`), whatever the exit —
                  or every test it counted was SKIPPED, which executed nothing
    partial       exit 0 and tests ran, but some were SKIPPED (`OK (skipped=1)`).
                  A declared skip is an honest statement of unbuilt work: not a
                  pass, because the skipped case did not execute, and not a
                  fail, because nothing that ran is broken. It is a third thing
                  and it prints as one (f0152dd99f6d)
    blind         the control produced the same verdict as the command, so the
                  command could not have told the two trees apart
    unverified    the command passed and there is no control, or the control
                  produced neither the command's verdict nor the expected one,
                  or THE CONTROL NEVER RAN, or THE CONTROL REFUSED TO FIRE and
                  said so in its own output (rule 3: a control that prints
                  `CONTROL REFUSED` has declared it could not aim, so its
                  nonzero exit reports the refusal and not the code)
    not-run       the shell could not execute the command at all (127 command
                  not found, 126 not executable). Nothing ran, which is the
                  opposite of "ran and failed" despite both being nonzero
                  exits. A control with this verdict can never satisfy
                  `control_expect` — that confusion produced a false `pass` on
                  fe6cd3c99, where an uncommitted control script was absent
                  from the throwaway worktree, exited 127, and was read as
                  "failed as declared"
    unmeasured    the command ran, and every failure it reported is a package
                  this verifier's worktree could not load (tropo-app/node_modules
                  not linked; f015f5a2b4bf). The claim was not measured, so it is
                  never a pass and never a fail, and the control is not run. Re-run
                  with --with-node-modules from a tree that has the modules
    not-yet       the criterion carries the v1.12 "form verified, run at build"
                  marker and what it names is not built yet; nothing was run
    interrupted   the run was killed or timed out

A REFUSAL is not a verdict. When a command names a file or a test class that
does not exist, or the worktree cannot be made, nothing runs, nothing is
recorded as a run, and the tool exits 4.

    python3 vault/tools/tropo-verify.py <dev-spec-uid> --as <slug>
    python3 vault/tools/tropo-verify.py <dev-spec-uid> --criterion AC3 --as <slug> [--commit <sha>]
    python3 vault/tools/tropo-verify.py <dev-spec-uid> --as <slug> --with-index --json

EXIT CODES: 0 every criterion run passed · 2 at least one verdict other than
pass · 3 could not reach an answer (no git, spec unreadable) · 4 refused (a
criterion could not be run, or the spec could not be found).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shlex
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOOLS = Path(__file__).resolve().parent
STUDIO_ROOT = TOOLS.parent.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import criterion_controls  # noqa: E402
from lib import tested_tree  # noqa: E402
from lib import verification_receipt as VR  # noqa: E402

#: The dev pipeline's verify-dev-spec step: where a dev-spec's criterion receipts live.
VERIFY_DEV_SPEC_STEP = "0b6b244c"


def _load_checker():
    """The verifiability checker, imported and never copied (AC4).

    One resolver decides whether a command's targets exist, for the lock, the
    validator, the whole-Studio scan and this tool. A second copy here would be
    the defect family this Studio names first: one fact, two readers.
    """
    name = "tropo_check_spec_verifiability_for_verify"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, TOOLS / "tropo-check-spec-verifiability.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CHECKER = _load_checker()
FORM_VERIFIED_MARKER = CHECKER.FORM_VERIFIED_MARKER

EXIT_PASS = 0
EXIT_NOT_PASS = 2
EXIT_OPERATIONAL = 3
EXIT_REFUSED = 4

PASS, FAIL, VACUOUS, BLIND = "pass", "fail", "vacuous", "blind"
#: Tests ran and exited 0, and some were SKIPPED. unittest says so on the line
#: above its exit — `OK (skipped=1)` — and counts the skipped test in `Ran N`, so
#: until f0152dd99f6d (metis-g141, from talos-t87 having to shout AC13's skip by
#: hand) this tool read it as the same verdict as `OK`. A case that did not
#: execute rendering as a case that succeeded: the second instance of that shape
#: in this file, after NOT_RUN.
PARTIAL = "partial"
UNVERIFIED, NOT_YET, INTERRUPTED = "unverified", "not-yet", "interrupted"
#: The shell could not execute the command at all: 127 is "command not found",
#: 126 is "found but not executable". NOTHING RAN, which is categorically
#: different from "ran and failed" and must never satisfy a control that
#: expects failure. Added after metis-g141 measured a FALSE PASS on
#: fe6cd3c99: AC4's control script was not yet committed, so it did not exist
#: in the throwaway worktree, exited 127, was read as FAIL, matched
#: `control_expect: fail`, and the criterion displayed `pass` on a control that
#: had never run. A verification tool reporting pass on a check that did not
#: execute is the worst defect it can carry.
NOT_RUN = "not-run"
#: The command ran, and every failure it reported is this verifier's environment
#: lacking a dependency (failures_all_missing_package, in a worktree whose
#: tropo-app/node_modules was not linked). The claim was not measured: never a pass,
#: never a fail. It was `unverified` until Metis G147 (878) ran the evidence bridge,
#: which admits an uncontrolled `unverified` as "command passed, no control" and so
#: accepted a member beside an unmeasured criterion. Ruled by argus-a200 on
#: f015f5a2b4bf: two different states never print the same verdict.
UNMEASURED = "unmeasured"
VERDICTS = (PASS, FAIL, VACUOUS, BLIND, UNVERIFIED, NOT_YET, INTERRUPTED, NOT_RUN, PARTIAL,
            UNMEASURED)

#: Shell exit codes that mean the command never started.
SHELL_CANNOT_EXECUTE = frozenset({126, 127})

#: Checker findings that mean the command cannot run as written. A
#: SELECTOR-VACUOUS finding is not here on purpose: that command runs, and the
#: bytes then say `Ran 0`, which is the vacuous verdict. Refusing it would hide
#: the very state the verdict exists to name.
UNRUNNABLE_KINDS = frozenset({
    "PHANTOM-TARGET", "PHANTOM-TARGET-SILENT", "PHANTOM-NAME",
    "NO-VERIFY", "NO-COMMAND", "RELEASE-COUPLED",
})

#: The per-machine index files. They are gitignored, so a worktree has none.
INDEX_FILES = (
    "vault/00-index.jsonl",
    "vault/00-index.sqlite",
    "vault/00-archive-index.jsonl",
    "vault/00-project-tree.jsonl",
)

DEFAULT_TIMEOUT_SECONDS = 1200
TAIL_LINES = 40

#: The cockpit's dependency tree, gitignored, so never in a fresh worktree (f015f5a2b4bf).
NODE_MODULES_REL = "tropo-app/node_modules"
#: Node's own words when a package is absent, e.g.
#: `Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'tsx' imported from ...`.
_MISSING_PACKAGE_RE = re.compile(r"ERR_MODULE_NOT_FOUND\]?:?\s*Cannot find package '([^']+)'")
_UNITTEST_FAILED_RE = re.compile(r"^FAILED \((.*)\)\s*$", re.MULTILINE)
_UNITTEST_BLOCK_RE = re.compile(r"^(?:FAIL|ERROR): .*$", re.MULTILINE)


def failures_all_missing_package(tail: str) -> Optional[str]:
    """The package, when EVERY failure the run reports is Node's ERR_MODULE_NOT_FOUND for it.

    f015f5a2b4bf's fallback: a run that could not load 'tsx' did not measure the
    criterion, so it is not evidence that the code is wrong. Proven from the run's
    WHOLE output (verify passes `run_in`'s `_output`; the 40-line tail cut the real
    AC7's first block): the unittest summary (`FAILED (failures=N, errors=M)`) must be
    present, the text must hold N+M failure blocks, and every block must name the
    same missing package. Anything else (a cut text, one real assertion among them,
    a runner this does not parse) returns None and the run stays `fail`, which is the
    direction that cannot hide a defect.
    """
    summaries = _UNITTEST_FAILED_RE.findall(tail or "")
    if not summaries:
        return None
    counts = dict(re.findall(r"(\w+)=(\d+)", summaries[-1]))
    total = int(counts.get("failures", 0)) + int(counts.get("errors", 0))
    starts = [m.start() for m in _UNITTEST_BLOCK_RE.finditer(tail)]
    if total == 0 or len(starts) != total:
        return None
    ends = starts[1:] + [tail.rfind("FAILED (")]
    packages = set()
    for start, end in zip(starts, ends):
        found = set(_MISSING_PACKAGE_RE.findall(tail[start:end]))
        if len(found) != 1:
            return None
        packages |= found
    return packages.pop() if len(packages) == 1 else None

_UNITTEST_RAN_RE = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)
_PYTEST_COUNT_RE = re.compile(r"(\d+) (passed|failed|errors?)\b")
_PYTEST_NONE_RE = re.compile(r"\bno tests ran\b")
#: unittest: `OK (skipped=1)`, `FAILED (failures=1, skipped=2)`. pytest: `1 skipped`.
_UNITTEST_SKIPPED_RE = re.compile(r"^(?:OK|FAILED) \(.*?\bskipped=(\d+)", re.MULTILINE)
# f0153e9ef4cf (metis-g143, 2026-09-20): the old pattern, r"(\d+) skipped\b", was
# UNANCHORED and matched "17 (48 skipped: no governed uid)" in a release BUILD's
# manifest line, so the deletion spec's headline criterion verified as `partial`
# with "48 of None test(s) SKIPPED" — a skip count with no test count. pytest
# writes its counts on ONE terminal summary line, fenced with "=" and ending in
# "in <seconds>s"; only that line is a runner saying it skipped tests.
_PYTEST_SKIPPED_RE = re.compile(r"^=+ .*?\b(\d+) skipped\b.*? in [\d.]+s =*$", re.MULTILINE)


class Refused(Exception):
    """Nothing was run. The message names why."""


class Operational(Exception):
    """No answer could be reached (no git, an unreadable spec)."""


# ---------------------------------------------------------------------------
# The bytes of one run
# ---------------------------------------------------------------------------

@dataclass
class RunBytes:
    """What one process did, read from the process and never from its prose."""
    command: str
    worktree: str
    exit_code: Optional[int]
    interrupted: bool
    ran: Optional[int]
    ran_line: Optional[str]
    wall_seconds: float
    output_sha256: str
    tail: str
    verdict: str
    #: How many of `ran` the runner says it SKIPPED. Last, with a default, so a
    #: receipt written before this field existed still loads.
    skipped: int = 0


def count_tests(output: str) -> tuple:
    """(number of tests the runner reports, the line it said it in), or (None, None).

    unittest prints `Ran N tests in …`, once per suite, so several suites in
    one command are summed. pytest prints `N passed` / `N failed` in its
    summary, or `no tests ran`. A command that is neither (a `--check`, a
    grep) reports no count, which is recorded as None and never read as zero.
    """
    unittest_runs = _UNITTEST_RAN_RE.findall(output)
    if unittest_runs:
        lines = [ln for ln in output.splitlines() if _UNITTEST_RAN_RE.match(ln + "\n")]
        return sum(int(n) for n in unittest_runs), " | ".join(lines)
    if _PYTEST_NONE_RE.search(output):
        return 0, _PYTEST_NONE_RE.search(output).group(0)
    pytest_counts = _PYTEST_COUNT_RE.findall(output)
    if pytest_counts:
        return (sum(int(n) for n, _ in pytest_counts),
                ", ".join(f"{n} {kind}" for n, kind in pytest_counts))
    return None, None


def count_skipped(output: str) -> int:
    """How many tests the runner says it skipped. Summed across suites.

    Read from the runner's own summary line, which it prints whether or not
    anyone reads it. Zero when the output names no skip.
    """
    unittest_skips = _UNITTEST_SKIPPED_RE.findall(output)
    if unittest_skips or _UNITTEST_RAN_RE.search(output):
        return sum(int(n) for n in unittest_skips)
    return sum(int(n) for n in _PYTEST_SKIPPED_RE.findall(output))


def verdict_from_bytes(exit_code: Optional[int], interrupted: bool,
                       ran: Optional[int], skipped: int = 0) -> str:
    """The command's verdict from what the process did (AC2).

    Order matters, and each branch names the state it must not be confused with:
    a killed run is not a failure of the code; `Ran 0` is not a pass even when
    the runner exits 0 (and on newer Pythons it exits 5, which is not a failure
    of the code either); only then does the exit code decide.

    A command that reports no test count and exits 0 (a `--check`, a grep) is
    a pass on its exit code, and the record says `ran: null`, so a reader can
    tell it from a counted pass.
    """
    if interrupted or exit_code is None:
        return INTERRUPTED
    # BEFORE the exit-code branch, because 127 is a nonzero exit that means the
    # opposite of a failing test: the command was never executed. Reading it as
    # FAIL is what produced a false `pass` on an uncommitted control script.
    if exit_code in SHELL_CANNOT_EXECUTE:
        return NOT_RUN
    if ran == 0:
        return VACUOUS
    # Every counted test skipped: `Ran 3 ... OK (skipped=3)` executed NOTHING.
    # That is `Ran 0` wearing a count, so it gets the same verdict.
    if ran is not None and skipped >= ran:
        return VACUOUS
    if exit_code != 0:
        return FAIL
    # After FAIL on purpose: a run that both failed and skipped is a failure.
    if skipped:
        return PARTIAL
    return PASS


def _scrubbed_env() -> Dict[str, str]:
    """The environment a criterion runs in: no GIT_* variables.

    A git-running command that inherits GIT_DIR or GIT_WORK_TREE acts on the
    shared checkout instead of the worktree it was handed; one fixture flipped
    this Studio's checkout bare for forty minutes that way (studio memory
    f0158f934b60).
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_in(worktree: Path, command: str, timeout: float) -> RunBytes:
    """Run one shell command with its working directory in the worktree.

    The wall clock is read around the process. The whole process group is
    killed on timeout, so a command that forks cannot outlive its verdict.

    The returned RunBytes also carries the whole decoded output as `_output`, an
    in-memory attribute and NOT a dataclass field, so asdict() and the receipt never
    see it (the schema note at _tail_preserving_declarations). f015f5a2b4bf: the
    missing-package reader needs every failure block, and the real AC7 put its first
    block 59 lines from the end, past the 40-line tail. Kept on this one function so
    it stays the single seam tests patch (WorktreeIsolation does).
    """
    started = time.monotonic()
    proc = subprocess.Popen(
        ["/bin/bash", "-c", command], cwd=str(worktree), env=_scrubbed_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    interrupted = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        interrupted = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        out, _ = proc.communicate()
    wall = time.monotonic() - started
    exit_code = proc.returncode
    if exit_code is not None and exit_code < 0:
        interrupted = True
    text = out.decode("utf-8", errors="replace")
    ran, ran_line = count_tests(text)
    skipped = count_skipped(text)
    run = RunBytes(
        command=command, worktree=str(worktree),
        exit_code=None if interrupted else exit_code, interrupted=interrupted,
        ran=ran, ran_line=ran_line, wall_seconds=round(wall, 3),
        output_sha256=hashlib.sha256(out).hexdigest(),
        tail=_tail_preserving_declarations(text),
        verdict=verdict_from_bytes(None if interrupted else exit_code, interrupted, ran,
                                   skipped),
        skipped=skipped)
    run._output = text
    return run


def _tail_preserving_declarations(text: str) -> str:
    """The last TAIL_LINES, plus any control declaration the window would drop.

    A control prints `CONTROL APPLIED:` BEFORE it execs the criterion's command,
    so on any control whose test prints more than TAIL_LINES lines the declaration
    falls outside the window. Measured: f0152aba5a10 AC2 and AC3 declare correctly
    and were read as declaring nothing, flipping two passing criteria to
    `unverified` — a false red manufactured by the reader, not by the control.

    Hoisting the line verbatim keeps RunBytes' schema unchanged (a new field would
    land in every receipt and oblige every reader) and makes the declaration
    visible to a human reading the output, which it previously was not.

    Refusal markers are hoisted on the same rule. A refusing control exits at once
    so its output is short today, which is why increment 1 never met this — that is
    luck about output volume, not a property worth depending on.
    """
    lines = text.splitlines()
    window = lines[-TAIL_LINES:]
    hoisted = []
    for pattern in (_AIM_RE, _REFUSAL_RE):
        match = pattern.search(text)
        if not match:
            continue
        line = text[match.start():].splitlines()[0]
        if line not in window and line not in hoisted:
            hoisted.append(line)
    return "\n".join(hoisted + window)


# ---------------------------------------------------------------------------
# The worktree
# ---------------------------------------------------------------------------

def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], env=_scrubbed_env(),
                              capture_output=True, text=True, check=check)
    except FileNotFoundError as exc:
        raise Operational(f"git is not installed: {exc}") from exc


def resolve_commit(repo: Path, commit: Optional[str]) -> str:
    """The full sha the worktree is made at. Default: the shared tree's HEAD."""
    ref = commit or "HEAD"
    res = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    if res.returncode != 0 or not res.stdout.strip():
        raise Refused(f"cannot make a worktree: {ref!r} is not a commit in {repo}")
    return res.stdout.strip()


class Worktree:
    """A detached `git worktree` under the scratch space, removed by its exact path (AC1).

    Removal is in `__exit__`, so it happens on a failed or interrupted run too,
    and it is checked: a worktree that is still on disk, or still registered,
    after removal is recorded on the result rather than assumed gone.
    """

    def __init__(self, repo: Path, commit: str, scratch: Path, name: str):
        self.repo = repo
        self.commit = commit
        self.path = scratch / name
        self.removed: Optional[bool] = None

    def __enter__(self) -> "Worktree":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            raise Refused(f"cannot make a worktree: {self.path} already exists")
        res = _git(self.repo, "worktree", "add", "--detach", str(self.path),
                   self.commit, check=False)
        if res.returncode != 0:
            raise Refused("cannot make a worktree at "
                          f"{self.commit[:12]}: {res.stderr.strip() or res.stdout.strip()}")
        return self

    def __exit__(self, *exc) -> None:
        _git(self.repo, "worktree", "remove", "--force", str(self.path), check=False)
        if self.path.exists():
            shutil.rmtree(self.path, ignore_errors=True)
            _git(self.repo, "worktree", "prune", check=False)
        listed = _git(self.repo, "worktree", "list", "--porcelain", check=False).stdout
        self.removed = (not self.path.exists()
                        and f"worktree {self.path}" not in listed)


def _copy_index(shared: Path, worktree: Path) -> List[str]:
    copied = []
    for rel in INDEX_FILES:
        src = shared / rel
        if src.is_file():
            dst = worktree / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel)
    return copied


# ---------------------------------------------------------------------------
# One criterion
# ---------------------------------------------------------------------------

@dataclass
class CriterionResult:
    criterion: str
    verdict: Optional[str]            # None when refused: a refusal is not a verdict
    rationale: str
    refused: bool = False
    commit: Optional[str] = None
    index: Optional[str] = None
    command_run: Optional[RunBytes] = None
    control: Optional[str] = None
    control_expect: Optional[str] = None
    control_run: Optional[RunBytes] = None
    worktrees_removed: List[bool] = field(default_factory=list)
    #: The command worktree's identity, read when it was made and after the run,
    #: reconciled by tested_tree.bind_execution. None only for a refusal.
    tree: Optional[Dict[str, Any]] = None
    #: Whether tropo-app/node_modules was provisioned into the worktrees, recorded the
    #: way `index` is (f015f5a2b4bf). None only for a refusal before any worktree.
    node_modules: Optional[str] = None
    #: Where this criterion's controls came from, and every record read to find them
    #: (lib.criterion_controls, f0155a6cf829): the dev-spec's own control, the paired
    #: test-spec's, none, or a declared source that could not be read.
    control_source: str = ""
    #: One entry per paired test-spec control, each run in its own worktree and judged
    #: by the same rules as a criterion's own control. Empty for a dev-spec control,
    #: which keeps using `control` / `control_run` exactly as before.
    paired_controls: List[Dict[str, Any]] = field(default_factory=list)


class _GitEnvScrubbed:
    """GIT_* removed from this process's environment for the duration.

    tested_tree reads the tree with a plain subprocess, which inherits the
    environment, so a caller's GIT_DIR would make it describe a different
    repository. Everything else in this tool already runs with `_scrubbed_env`.
    """

    def __enter__(self):
        self.saved = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
        for key in self.saved:
            del os.environ[key]

    def __exit__(self, *exc):
        os.environ.update(self.saved)


def _identity(path: Path) -> tested_tree.TreeIdentity:
    with _GitEnvScrubbed():
        return tested_tree.read_tree_identity(path)


def find_spec(root: Path, uid: str) -> Path:
    files = root / "vault" / "files"
    hits = sorted({*files.glob(f"{uid}.md"), *files.glob(f"*-{uid}.md")})
    if len(hits) != 1:
        raise Refused(f"dev-spec {uid}: {len(hits)} files match in {files}; need exactly one")
    return hits[0]


def _no_paired_record(uid: str) -> Dict[str, Any]:
    """The record reader for a caller that resolved no paired record: none is read."""
    raise LookupError("this caller reads no paired record")


def _record_reader_at_commit(repo: Path, commit: str):
    """read_record for lib.criterion_controls: a paired record AS COMMITTED at `commit`.

    The same one reader as the dev-spec (spec_at_commit): the controls that decide a
    criterion come from the tree whose code is run, never from the shared working tree
    (f015c9eb85e0). A record absent at the commit raises LookupError, which the
    resolver reports as an unresolved source rather than as "no controls"."""
    def read_record(uid: str) -> Dict[str, Any]:
        try:
            _rel, _blob, text = spec_at_commit(repo, commit, uid)
        except Refused as exc:
            raise LookupError(f"not readable at commit {commit[:12]}: {exc}") from exc
        record = _frontmatter_of_text(text)
        if record is None:
            raise ValueError(f"front matter does not parse at commit {commit[:12]}")
        return record
    return read_record


def spec_at_commit(repo: Path, commit: str, uid: str) -> tuple:
    """(repo-relative path, git blob id, text) of the dev-spec AS COMMITTED at `commit`.

    THE CRITERIA AND THE CODE MUST COME FROM THE SAME TREE (f015c9eb85e0, metis-g142).
    Until this existed `verify_spec` read the spec from the SHARED WORKING TREE and ran
    its commands at `--commit` — one run, two readers — and the receipt recorded only the
    commit. She measured both directions: a control committed but absent from the working
    tree was invisible, and a control present only in a DIRTY working tree produced
    `pass ... at 758fc7932064` for a commit whose spec does not contain that control at
    all. A pass bound to a commit that does not contain what it says it ran.

    So the spec is read from git, at the commit, and its blob id goes in the receipt: the
    receipt names the exact bytes the criteria came from, and anyone can `git cat-file -p`
    them. An uncommitted spec is REFUSED by name, because there is no commit at which its
    criteria and its code could both be true.
    """
    listed = _git(repo, "ls-tree", "-r", "-z", commit, "--", "vault/files").stdout
    hits = []
    for entry in listed.split("\0"):
        if "\t" not in entry:
            continue
        meta, path = entry.split("\t", 1)
        name = path.rsplit("/", 1)[-1]
        if name == f"{uid}.md" or name.endswith(f"-{uid}.md"):
            hits.append((meta.split()[2], path))
    if len(hits) != 1:
        raise Refused(f"dev-spec {uid}: {len(hits)} files match AT COMMIT {commit[:12]}; need "
                      "exactly one. The criteria are read from the commit the code is run at, "
                      "so an uncommitted spec (or uncommitted criteria) cannot be verified: "
                      "commit the spec, then verify that commit")
    blob, path = hits[0]
    return path, blob, _git(repo, "cat-file", "-p", blob).stdout


def _frontmatter_of_text(text: str) -> Optional[Dict[str, Any]]:
    """The checker's own parser, on text that came from git rather than from disk."""
    with tempfile.TemporaryDirectory(prefix="tropo-verify-spec-") as holder:
        path = Path(holder) / "spec.md"
        path.write_text(text, encoding="utf-8")
        return CHECKER._frontmatter(path)


def unrunnable(spec_path: Path, studio_root: Path, criterion_id: str) -> List[str]:
    """Why this criterion's command cannot run, from the checker's own resolver (AC4).

    Judged at the close phase, where nothing is exempt, because the question
    here is not "may this be locked?" but "is what it names on disk now?".
    """
    report = CHECKER.check_spec(spec_path, studio_root, at=CHECKER.AT_CLOSE, statuses=None)
    if report is None:
        raise Operational(f"{spec_path.name} is not a readable dev-spec")
    return [f"[{f.kind}] {f.detail}" for f in report.findings
            if f.criterion == criterion_id and f.kind in UNRUNNABLE_KINDS]


def control_unrunnable(command: str, worktree: Path) -> List[str]:
    """Why this control cannot run, decided BEFORE it is executed (f0152c17aaf0 rule 1).

    THE SHAPE IS f015d78d8cea's: check what a command RUNS, never what it is
    HANDED. Executing first and reading the exit status is exactly how prose
    became a `pass` — /bin/bash exits 2 on a syntax error, and 2 is non-zero, and
    non-zero was the whole test.

    TWO CAUSES, BOTH MEASURED ON 2026-09-20 AND BOTH CHECKED HERE:

      (a) it is not a shell command at all. `bash -n` PARSES without executing,
          which is the only way to ask "could this run?" without the answer being
          "it exited non-zero, so yes it failed properly". Today's field held a
          receipt paragraph containing an unquoted `(`; it exited 2 in 0.002s
          having run nothing and was read as "the control produced fail, as
          declared".

      (b) it names a script that is not THERE. metis-g143's second cause: a real,
          correct script whose path resolved in the shared tree and not in the
          throwaway worktree the control actually runs in. A repo-root check
          passes that and the run still does nothing, which is why this takes the
          worktree as an argument and never the studio root.
    """
    reasons: List[str] = []
    if not command.strip():
        return ["the control is empty"]

    syntax = subprocess.run(["/bin/bash", "-n", "-c", command],
                            capture_output=True, text=True)
    if syntax.returncode != 0:
        detail = (syntax.stderr or syntax.stdout or "").strip().splitlines()
        return ["does not parse as a shell command, so it can only ever exit "
                "non-zero WITHOUT RUNNING: "
                + (detail[0] if detail else f"bash -n exit {syntax.returncode}")]

    try:
        scripts = control_scripts(command, worktree)
    except ValueError as exc:            # parsed by bash, not by shlex: report, do not guess
        return [f"cannot be tokenised to resolve what it runs ({exc})"]

    for token, resolved, unresolved, direct in scripts:
        present = False
        if not unresolved:
            try:
                present = resolved.exists()
            except OSError as exc:           # an untraversable parent: Metis review 204, again
                unresolved = f"its path cannot be read here ({type(exc).__name__})"
        if unresolved:
            reasons.append(
                f"names {token}, whose location cannot be resolved statically "
                f"({unresolved}). It is not reported missing; it is not run either, "
                f"because a control this check cannot place is not yet evidence.")
        elif not present:
            reasons.append(
                f"names {token}, which does not exist in the worktree it will run in "
                f"(resolved as {_relative_to(resolved, worktree)} in {worktree}). A path "
                f"that resolves in the shared tree and not here is a control that does "
                f"nothing.")
        elif direct and not os.access(resolved, os.X_OK):
            # Only a DIRECTLY invoked script needs the bit; `bash x.sh` does not.
            reasons.append(f"invokes {token} directly and it is not executable")
    return reasons


#: Tokens that end one simple command and begin the next. A newline outside quotes is
#: one, which is why the lexer below treats it as punctuation and not as whitespace.
_COMMAND_BREAKS = frozenset({"&&", "||", ";", ";;", "|", "&", "\n"})
#: The only joins across which a `cd` certainly moves the next command (None: the
#: command's start or end). `|` and `&` put the cd in a subshell; `||` makes it optional.
_CD_JOINS = frozenset({None, "&&", ";", "\n"})


def control_scripts(command: str, worktree: Path
                    ) -> List[Tuple[str, Optional[Path], Optional[str], bool]]:
    """Every script a control names, resolved in the directory it will RUN in.

    f015c8796108: this check resolved each `.py`/`.sh` token against the worktree
    root and ignored the command's own `cd`. The Studio writes nearly every control as
    `cd vault/tools && python3 -B tests/<file>.py ...`, so a real, present script read
    as missing and the control was reported blind without running (AC10 of the v1.102
    slice, measured by argus-a199). The walk below takes the command's simple commands
    in order and applies each leading `cd <dir>` before resolving the tokens after it.

    A `cd` is followed only when bash is certain to run the next command where it
    leaves: its target is a literal path that exists in the worktree, and it is joined
    on both sides by `&&`, `;` or a newline. A `cd` joined by `|` or `&` runs in a
    subshell and moves nothing; a `cd` after `||` may not run; a `cd` that ran only
    because an earlier command succeeded (`A && cd x`) stops deciding where later
    commands run at the next `;`, newline or `||`. Metis's review 204 reproduced the
    first three as false "missing" verdicts on present scripts.

    What it cannot follow (any `cd` outside that rule, a `cd` whose target is not a
    literal path, `pushd`/`popd`, a subshell) ends the walk: every later script comes
    back with that reason instead of a path, and is never reported as missing. This
    is a bounded walk, not a shell parser: refusing what it cannot place is the ruling.

    Returns (token, resolved path or None, why it is unresolved or None, directly
    invoked). Raises ValueError when the command cannot be tokenised.
    """
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    tokens = list(lexer)
    cwd = Path(worktree)
    lost: Optional[str] = None
    conditional = False                  # the last cd ran only if an earlier command succeeded
    found: List[Tuple[str, Optional[Path], Optional[str], bool]] = []

    def close(words: List[str], before: Optional[str], after: Optional[str]) -> None:
        nonlocal cwd, lost, conditional
        if not words:
            return
        if lost is None and words[0] == "cd":
            target = words[1] if len(words) == 2 else None
            joined = next((sep for sep in (before, after) if sep not in _CD_JOINS), None)
            if target is None or target == "-" or any(ch in target for ch in "$`~*?"):
                lost = f"`{' '.join(words)}` cannot be followed statically"
            elif joined is not None:
                lost = (f"`{' '.join(words)}` is joined by `{joined}`, so whether it moves "
                        f"the next command is decided at run time")
            else:
                moved = Path(target) if Path(target).is_absolute() else cwd / target
                try:
                    present, unreadable = moved.is_dir(), None
                except OSError as exc:       # e.g. an untraversable parent (Metis review 204)
                    present, unreadable = False, type(exc).__name__
                if unreadable:
                    lost = (f"`{' '.join(words)}` names a directory this check cannot read "
                            f"({unreadable}), so where the next command runs is decided at "
                            f"run time")
                elif not present:
                    lost = (f"`{' '.join(words)}` names no directory present here, so "
                            f"where the next command runs is decided at run time")
                else:
                    cwd = moved
                    conditional = conditional or before == "&&"
            return
        if lost is None and words[0] in ("pushd", "popd"):
            lost = f"`{words[0]}` cannot be followed statically"
            return
        for i, token in enumerate(words):
            if not token.endswith((".sh", ".py")) or any(ch in token for ch in "*?"):
                continue                 # not a script, or a glob that resolves at run time
            if lost is not None:
                found.append((token, None, lost, i == 0))
            elif any(ch in token for ch in "$`"):
                found.append((token, None, "its path is built at run time", i == 0))
            else:
                path = Path(token)
                found.append((token, path if path.is_absolute() else cwd / token, None, i == 0))

    words: List[str] = []
    before: Optional[str] = None
    for token in tokens:
        if token in _COMMAND_BREAKS or token in ("(", ")"):
            close(words, before, token)
            words = []
            before = token
            if token in ("(", ")") and lost is None:
                lost = "a subshell cannot be followed statically"
            elif conditional and token in (";", "\n", "||") and lost is None:
                lost = ("a `cd` that ran only if an earlier command succeeded no longer "
                        "decides where the commands after this separator run")
        else:
            words.append(token)
    close(words, before, None)
    return found


def _relative_to(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def control_aimed(run: "RunBytes") -> Optional[str]:
    """The control's own statement that it FIRED, and at what (rule 3, increment 2).

    Returns the declaration line, or None when the control made no such statement.
    """
    if not run or not (run.tail or "").strip():
        return None
    match = _AIM_RE.search(run.tail)
    if not match:
        return None
    line = run.tail[match.start():].splitlines()[0]
    return line.strip()


#: Where the control corpus lives inside a worktree, for the ratchet below.
CONTROL_DIR_REL = "vault/tools/tests"


def aim_declaration_required(worktree) -> bool:
    """The RATCHET, and its condition is MEASURED STATE, never a date.

    argus-a192's ruling, 2026-09-22, and it is sharper than the named-row-with-an-
    owner I proposed: *"Do not ratchet on a date or on someone remembering. Ratchet
    on the state: the check refuses when ZERO live controls declare no aim. While
    any control is undeclared it warns; the moment the last one is taught, it flips
    itself to refusing, permanently. Nobody has to own a calendar entry, nobody has
    to notice, and it cannot rot — the teaching IS the trigger."*

    A date-based ratchet needs a human to arrive on the right day. This one arrives
    on its own, and its own condition is the thing we wanted taught anyway.

    WHY REFUSING CANNOT SIMPLY BE HARDCODED ON. Three live controls declared
    nothing when this was ruled. Refusing on day one would have flipped three
    criteria to `unverified` WITH NO DEFECT BEHIND THEM, and f01518b9a6e7 is
    explicit that the response to a gate everyone knows is spurious is to override
    it — camouflage on the day it matters. A false red is not the safe direction.

    WHAT MAKES IT PERMANENT rather than a value that can drift back. The reading is
    computed from the corpus, so in principle one sloppy new control could relax the
    gate for everyone. It cannot in practice, because
    `TheVocabularyHasOneHome.test_every_control_declares_its_aim` fails the suite on
    any control that does not declare — the corpus cannot regress silently, so the
    measured state cannot fall back. The latch is the drift check, not a stored flag
    that someone would have to maintain.

    A tree with no control corpus at all (an extracted box) returns False: nothing
    to require, and inventing a requirement there would refuse work for the absence
    of the very files being judged.
    """
    directory = Path(worktree) / CONTROL_DIR_REL
    if not directory.is_dir():
        return False
    controls = sorted(directory.glob("control_*"))
    if not controls:
        return False
    in_scope = 0
    for path in controls:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False          # cannot read the corpus: do not tighten blindly
        if not _is_wired_control(text):
            continue
        in_scope += 1
        if CONTROL_AIM_MARKER not in text:
            return False
    return in_scope > 0


#: What makes a control file SUBJECT to the aim requirement. Not its name, and not
#: a hand-maintained list that would become a second registry to drift.
#:
#: A control that mutates the running checkout and does not restore MUST declare a
#: throwaway-worktree precondition (f015705989f2) — so carrying that guard is the
#: structural signature of a wired mutate-in-place control, which is exactly the
#: population whose aim we need declared.
#:
#: Measured over the corpus on 2026-09-22: the partition is exact and has no
#: exceptions. Eight files carry the guard and now declare an aim; four do not
#: carry it and correctly declare none — the hand-runnable reference
#: (control_ac11_f015053eb8c7.sh, which restores executably), a read-only control
#: (control_boot_report_size), and three harnesses that build their own tmpdir
#: (control_pair, control_pair_refused, control_tool_entry). Requiring an aim of
#: those would demand a declaration about a mutation they never make.
_WIRED_CONTROL_SIGNATURES = (
    "control_require_throwaway_worktree",          # the shared shell guard
    '(REPO / ".git").is_dir()',                    # the Python controls' own form
)


def _is_wired_control(text: str) -> bool:
    return any(sig in text for sig in _WIRED_CONTROL_SIGNATURES)


def control_is_in_scope_for_aim(command: str, worktree) -> bool:
    """Is THIS control one the aim requirement applies to?

    The requirement's scope is wired mutate-in-place controls — the ones that
    change the running checkout and do not restore. `aim_declaration_required`
    already scopes the CORPUS reading that way, and the verdict branch did not
    scope the SUBJECT, which is the defect this closes.

    Measured live, 2026-09-23: metis-g145's `control_ac4b_f015578a82ba.sh` is an
    own-tmpdir control with no worktree guard, correctly declaring no aim under
    the corpus partition — and `f015578a82ba` AC4b was refused `unverified` for
    exactly that. A FALSE RED on the deletion spec, on the release's critical
    path, produced by the cure rather than by the control. metis-g145 and
    vela-v84 hit it from two directions within a day of it shipping, and the
    drift check that shipped in the same commit is what surfaced it.

    The conflict g145 named — tropo-verify telling an own-tmpdir control to
    declare an aim while the partition test forbids it — dissolves here rather
    than in either rule: an out-of-scope control is never asked, so it is never
    refused and never needs to declare.

    An unresolvable control path (a glob, a shell pipeline, an unreadable file)
    returns False. Refusing on a subject we cannot read is the false-red
    direction, which is the whole lesson of this fix.
    """
    # The same resolver as the pre-check (f015c8796108): one fact, where a control's
    # script lives, read one way. Resolving here against the root while the pre-check
    # follows the command's `cd` would exempt a house-form wired control from the aim
    # rule by accident. Measured 2026-09-27: 0 of the 14 wired-control invocations in
    # the specs use the house form, so no verdict moves today.
    try:
        scripts = control_scripts(command, Path(worktree))
    except ValueError:
        return False
    for _token, resolved, unresolved, _direct in scripts:
        if unresolved or resolved is None:
            return False
        try:
            return _is_wired_control(resolved.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return False
    return False


def control_blind(run: "RunBytes") -> Optional[str]:
    """Why this control's bytes are not evidence that it RAN (f0152c17aaf0 rule 2).

    A non-zero exit with zero work is not evidence of anything. Returns the reason
    it is blind, or None when the bytes show real work.

    NOT symmetrical with `fail` on purpose: `fail` is a claim about the WORLD and
    `blind` is a claim about the RUN. Collapsing them is the defect.
    """
    # 126/127 are NOT handled here on purpose. `verdict_from_bytes` already turns
    # them into NOT_RUN (metis-g141's cure after the false pass on fe6cd3c99) and
    # `verify` already refuses a NOT_RUN control. A second reader of that fact,
    # inside the fix for two readers of one fact, is the joke writing itself —
    # I had written one and deleted it.
    if run.ran is None and not (run.tail or "").strip():
        return ("it produced no output and no test count, so nothing here shows it "
                "did any work")
    return None


#: The token a control prints to say IT COULD NOT AIM — that it did not perform its
#: mutation and therefore its exit status says nothing about the code under test.
#: The convention is metis-g143's, established in `control_ac1_f015578a82ba.sh`:
#:
#:     echo "CONTROL REFUSED: $TARGET is already absent; the control cannot be aimed
#:           and a non-zero exit here would be indistinguishable from the mutation working."
#:     exit 9
#:
#: Matched at the START OF A LINE so a test whose ordinary output happens to discuss
#: refusal cannot trip it; the convention emits it as its own line.
CONTROL_REFUSAL_MARKER = "CONTROL REFUSED"

#: The SECOND author-written declaration with the same meaning, added 2026-09-22
#: (talos-t89) after measuring that increment 1 read only one dialect of two.
#:
#: `control_linkage_f0152aba5a10.py` and `control_list_f0152f241971.py` declare a
#: control that could not aim as `CONTROL DID NOT APPLY: <why>` and exit 2 — nine
#: such lines across the two files. Exit 2 is not in SHELL_CANNOT_EXECUTE, the
#: marker did not match, and so the refusal was read as `fail`, SATISFIED
#: `control_expect: fail`, and the criterion reported `pass`. That is precisely
#: the defect this record cures, still live, on the two controls that between them
#: back EIGHT of the thirteen live control-backed criteria (f0152aba5a10 AC1-AC6
#: and AC8; f0152f241971 AC8).
#:
#: It is a distinct statement worth keeping distinct — "I could not aim" rather
#: than "I refuse to run here" — so it is taught to the reader rather than edited
#: out of seven call sites. The bare `REFUSED:` those two files used for the
#: primary-checkout guard IS normalised to `CONTROL REFUSED`, because a bare
#: `REFUSED:` at line start is plausible ordinary test output and widening the
#: match to it would buy a false-red class for nothing.
#:
#: SAFE BY MEASUREMENT, the condition f01518b9a6e7 sets for any tightening: all
#: THIRTEEN live control-backed criteria were run in their own throwaway worktrees
#: on 2026-09-22 before this line was written. Every one exits 1 with real output
#: (839-20,339 bytes) and NOT ONE emits either marker. Reading this costs zero
#: false reds on the live corpus.
CONTROL_NOT_APPLIED_MARKER = "CONTROL DID NOT APPLY"

#: One home for the vocabulary, so the next control does not invent a third
#: dialect unnoticed. `test_every_control_file_refusal_is_one_the_tool_reads`
#: (tests/test_verify_control_refused_f0152c17aaf0.py) walks every control_* file
#: in vault/tools/tests and fails on a refusal-shaped declaration this tuple does
#: not cover. (The name here was stale until talos-t98, 2026-09-28.)
CONTROL_REFUSAL_MARKERS = (CONTROL_REFUSAL_MARKER, CONTROL_NOT_APPLIED_MARKER)
_REFUSAL_RE = re.compile(
    r"^\s*(?:%s)\b" % "|".join(re.escape(m) for m in CONTROL_REFUSAL_MARKERS), re.M)

#: RULE 3, SECOND INCREMENT (f0152c17aaf0, ruled by argus-a192 2026-09-22).
#:
#: The POSITIVE mirror of the refusal: the control's own statement that it DID
#: fire, and at what. Increment 1 reads "I could not aim"; this reads "I aimed,
#: here". Both are author-written declarations, which is the one signal this rule
#: established as not being inference from a criterion's English.
#:
#: WHY IT IS NEEDED, and the reasoning that was corrected to get here. The gap
#: the record named was `exit 1 · ran None` — a control that emits something and
#: carries no test count. I first reasoned that twelve of thirteen already print
#: a real `Ran N`, so this served a population of one. THAT WAS WRONG IN AN
#: IMPORTANT WAY: `ran N` proves TESTS RAN, not that the control's MUTATION
#: APPLIED. A control whose patch silently fails to take, whose tests then fail
#: for an unrelated reason, reads `exit 1 · ran 36` and counts as fired. `Ran N`
#: is not a substitute for a declared aim.
#:
#: MEASURED BEFORE DESIGNING: ten of the thirteen live controls ALREADY declared
#: their aim — in THREE dialects (`control applied:`, `control <ACn>:`,
#: `control:`) — and nothing read any of them. Same shape as increment 1: the
#: declaration existed, unread. Argus's ruling was that a reader built for one of
#: three dialects is the defect cured at 8a932fa64 one increment later and by the
#: same hand, so the dialects are NORMALISED to this one marker and the drift
#: check that makes an eleventh impossible ships in the SAME COMMIT.
CONTROL_AIM_MARKER = "CONTROL APPLIED"
_AIM_RE = re.compile(r"^\s*%s\b" % re.escape(CONTROL_AIM_MARKER), re.M)


def control_refused(run: "RunBytes") -> Optional[str]:
    """The control's own statement that it did not fire (f0152c17aaf0 rule 3).

    Returns the refusal line, or None when the control made no such statement.

    RULE 3, FIRST INCREMENT, AND DELIBERATELY NOT A PROSE MATCH. The record's
    rule 3 asks that `control_expect: fail` mean *failed for the reason the
    criterion names*, and warns in the same breath that a stricter match with no
    evidence behind it is how a false red gets overridden into camouflage
    (`f01518b9a6e7`). Inferring intent from a criterion's English is exactly that
    trap. So this reads the one thing that is not inference: THE CONTROL'S OWN
    DECLARATION THAT IT DID NOT FIRE.

    That declaration already existed and was read by nothing. metis-g143 wrote the
    refusal into the AC1 control precisely "so a control that did not run can no
    longer be counted as one that did" — and measured on 2026-09-20 by talos-t88,
    a control emitting this marker and exiting 9 was read as `fail`, matched
    `control_expect: fail`, and the criterion reported `pass`. Her intent was
    unrealised: declared, not wired.

    WHY IT IS SAFE, measured rather than argued. All eleven control-backed criteria
    live in v1.100 were run and their full output captured: every one exits 1 with
    real output (753–17,501 bytes) and NOT ONE emits this marker. So reading it
    costs zero false reds on the live corpus, which is the condition `f01518b9a6e7`
    sets for any tightening.

    NOT KEYED ON THE EXIT CODE. metis-g143's script pairs the marker with `exit 9`,
    but 9 is an ordinary nonzero status a real tool may return for its own reasons,
    and inventing meaning for a number is how the next collision gets built. The
    marker is an explicit, author-written protocol token; the exit code is recorded
    beside it as corroboration, never as the trigger.
    """
    found = _REFUSAL_RE.search(run.tail or "")
    if not found:
        return None
    line = (run.tail or "")[found.start():].splitlines()[0].strip()
    return line


class Verifier:
    def __init__(self, repo: Path, uid: str, as_slug: str, commit: Optional[str],
                 scratch: Path, with_index: bool, timeout: float,
                 with_node_modules: bool = False):
        self.repo = repo.resolve()
        self.uid = uid
        self.as_slug = as_slug
        self.commit = resolve_commit(self.repo, commit)
        self.scratch = scratch.resolve()
        self.with_index = with_index
        self.with_node_modules = with_node_modules
        self.timeout = timeout
        self._n = 0
        if self.scratch == self.repo or self.repo in self.scratch.parents:
            raise Refused(f"scratch {self.scratch} is inside the shared tree {self.repo}; "
                          "a worktree there would show up in it")

    def _worktree(self, criterion_id: str) -> Worktree:
        self._n += 1
        name = f"{self.uid}-{criterion_id}-{os.getpid()}-{self._n}"
        return Worktree(self.repo, self.commit, self.scratch, name)

    def _prepare(self, wt: Worktree) -> str:
        if not self.with_index:
            return "absent"
        copied = _copy_index(self.repo, wt.path)
        head = _git(self.repo, "rev-parse", "HEAD", check=False).stdout.strip()
        return (f"copied from shared tree at {head[:12]} ({', '.join(copied)})"
                if copied else "absent (--with-index: the shared tree has none)")

    def _provision_node_modules(self, wt: Worktree) -> str:
        """Link the shared tree's tropo-app/node_modules into the worktree (f015f5a2b4bf).

        node_modules is gitignored, so a fresh worktree never has it, and any criterion
        that reaches the cockpit tests fails on ERR_MODULE_NOT_FOUND for 'tsx'. A
        symlink, not a copy: the tree is large and read-only here. Recorded on every
        result the way --with-index is, so a receipt says whether it was measured.
        """
        if not self.with_node_modules:
            return "not provisioned"
        shared = self.repo / NODE_MODULES_REL
        target = wt.path / NODE_MODULES_REL
        if not shared.is_dir():
            return "absent (--with-node-modules: the shared tree has none)"
        if not target.parent.is_dir():
            return "absent (--with-node-modules: this commit has no tropo-app/)"
        if target.exists() or target.is_symlink():
            return f"present in the worktree already ({NODE_MODULES_REL})"
        target.symlink_to(shared.resolve(), target_is_directory=True)
        return f"linked from shared tree ({shared.resolve()})"

    def verify(self, criterion: Dict[str, Any],
               controls: Optional[criterion_controls.Resolution] = None) -> CriterionResult:
        cid = str(criterion.get("id") or "?")
        verify = criterion.get("verify") if isinstance(criterion.get("verify"), dict) else {}
        method = str(verify.get("method") or "").strip()
        command = str(verify.get("command") or "").strip()
        evidence = str(verify.get("evidence") or "")
        if controls is None:
            # A caller that resolved nothing gets the criterion's own control only. No
            # paired record is read, and the result never claims one was (f0155a6cf829).
            controls = criterion_controls.resolve(criterion, {}, self.uid, _no_paired_record)
        own = controls.controls[0] if controls.controls and not controls.paired else None
        control = own.command if own else None
        control_expect = own.expect if own else FAIL
        result = CriterionResult(criterion=cid, verdict=None, rationale="",
                                 commit=self.commit, control=control,
                                 control_expect=control_expect,
                                 control_source=controls.describe())
        if method != "automated" or not command:
            result.refused = True
            result.rationale = (f"method {method or 'unset'!r}"
                                + ("" if command else ", no command")
                                + ": there is nothing this tool can run")
            return result
        bad = [c for c in controls.controls if c.expect not in VERDICTS]
        if bad:
            result.refused = True
            result.rationale = "; ".join(
                f"control_expect {c.expect!r} is not a verdict"
                + ("" if c.behavior is None else f" (from {c.source})") for c in bad)
            return result

        wt = self._worktree(cid)
        try:
            with wt:
                spec_in_tree = find_spec(wt.path, self.uid)
                reasons = unrunnable(spec_in_tree, wt.path, cid)
                if reasons and FORM_VERIFIED_MARKER in evidence:
                    result.verdict = NOT_YET
                    result.rationale = ("carries the v1.12 marker and what it names is "
                                        "not built at this commit; not run: "
                                        + "; ".join(reasons))
                    return result
                if reasons:
                    result.refused = True
                    result.rationale = "cannot run as written: " + "; ".join(reasons)
                    return result
                before = _identity(wt.path)
                result.index = self._prepare(wt)
                result.node_modules = self._provision_node_modules(wt)
                result.command_run = run_in(wt.path, command, self.timeout)
                bound = tested_tree.bind_execution(before, _identity(wt.path))
                result.tree = {"commit_sha": bound.commit_sha, "state": bound.state,
                               "detail": bound.detail}
        except Refused as exc:
            result.refused = True
            result.rationale = str(exc)
            return result
        finally:
            if wt.removed is not None:
                result.worktrees_removed.append(wt.removed)

        first = result.command_run.verdict
        if first == FAIL and not str(result.node_modules or "").startswith("linked"):
            # f015f5a2b4bf's fallback: a run whose ONLY failures are a package Node could
            # not load did not measure the criterion. The RUN is unmeasured, so the
            # criterion is, whatever its control (argus-a200's contract): the control
            # is never run, because nothing it could show would be about the claim.
            package = failures_all_missing_package(
                getattr(result.command_run, "_output", None) or result.command_run.tail)
            if package:
                result.command_run.verdict = UNMEASURED
                result.verdict = UNMEASURED
                result.rationale = (
                    f"UNMEASURED, not failed: every failure the command reports is "
                    f"ERR_MODULE_NOT_FOUND for '{package}', and {NODE_MODULES_REL} was "
                    f"{result.node_modules} in the worktree. Re-run with "
                    f"--with-node-modules from a tree that has it.")
                return result
        if first != PASS:
            result.verdict = first
            result.rationale = self._why(result.command_run)
            return result
        if controls.unresolved:
            # f0155a6cf829: a declared control source nobody could read is missing
            # evidence, never "no control". `unverified` would be admitted by the
            # evidence bridge as "command passed, no control", so this is BLIND, the
            # verdict of a control that cannot be placed.
            result.verdict = BLIND
            result.rationale = (f"the command passed; {controls.describe()}. A control "
                                f"this check cannot place is not yet evidence, so it is "
                                f"never read as the criterion having none.")
            return result
        if not controls.controls:
            result.verdict = UNVERIFIED
            result.rationale = ("the command passed and the criterion declares no "
                                "control, so nothing shows it could have failed "
                                f"({controls.describe()})")
            return result
        if not controls.paired:
            result.verdict, result.rationale, result.control_run = self._judge_control(
                result, cid + "-control", first, control, control_expect)
            return result

        # Paired test-spec controls (f0155a6cf829): EVERY one is run and judged, each in
        # its own worktree, by exactly the rules a criterion's own control meets. The
        # criterion passes only when every one produced its expected verdict.
        verdicts = []
        for n, ctl in enumerate(controls.controls):
            verdict, why, run = self._judge_control(
                result, f"{cid}-control-{n}", first, ctl.command, ctl.expect)
            verdicts.append(verdict)
            result.paired_controls.append({
                "source": ctl.source, "control": ctl.command, "control_expect": ctl.expect,
                "verdict": verdict, "rationale": why, "control_run": _run_brief(run)})
        if all(v == PASS for v in verdicts):
            result.verdict = PASS
            result.rationale = (f"the command passed and every paired control produced its "
                                f"expected verdict: {controls.describe()}")
        else:
            result.verdict = next(v for v in _SEVERITY if v in verdicts)
            short = [f"{c['source']}: {c['verdict']}" for c in result.paired_controls
                     if c["verdict"] != PASS]
            result.rationale = (f"the command passed; {len(short)} of {len(verdicts)} paired "
                                f"control(s) did not produce their expected verdict "
                                f"({'; '.join(short)}). Each one's reason is in "
                                f"paired_controls.")
        return result

    def _judge_control(self, result: CriterionResult, name: str, first: str,
                       control: str, control_expect: str
                       ) -> Tuple[str, str, Optional[RunBytes]]:
        """One control, in its own fresh worktree, judged by rules 1-3 of f0152c17aaf0.

        Returns (verdict, rationale, the control's run, or None when it never ran).
        The criterion's own control and each paired test-spec control go through here,
        so the two paths cannot judge by different rules (f0155a6cf829)."""
        # The control runs in its OWN fresh worktree (AC3): a mutation must
        # never reach the command's tree, and the command's leftovers must
        # never reach the control's.
        cwt = self._worktree(name)
        aim_required = False
        aim_in_scope = False
        run: Optional[RunBytes] = None
        try:
            with cwt:
                self._prepare(cwt)
                self._provision_node_modules(cwt)
                # RULE 1 (f0152c17aaf0): decide whether this control CAN run before
                # running it, in the worktree it will run in. Checked inside the
                # worktree context and never against the shared tree, because "it
                # resolves at the repo root" is exactly the check that passes a
                # control which then does nothing.
                blockers = control_unrunnable(control, cwt.path)
                if blockers:
                    return (BLIND,
                            "the command passed; THE CONTROL WAS NOT RUN because it "
                            "cannot run as written: " + "; ".join(blockers)
                            + ". A control that cannot execute is not evidence, and its "
                            "non-zero exit must never be read as `fail`.", None)
                run = run_in(cwt.path, control, self.timeout)
                # Read the ratchet HERE, inside the worktree's lifetime. It was
                # first read after this block and the worktree is removed in the
                # `finally` below, so the directory was always gone and the state
                # always read False — the refusal could never fire. A
                # declared-but-not-wired mechanism inside the cure for that family;
                # found by RUNNING it, not by reading it (talos-t89).
                aim_required = aim_declaration_required(cwt.path)
                aim_in_scope = control_is_in_scope_for_aim(control, cwt.path)
        except Refused as exc:
            return UNVERIFIED, f"the command passed; the control could not run: {exc}", run
        finally:
            if cwt.removed is not None:
                result.worktrees_removed.append(cwt.removed)

        second = run.verdict
        # RULE 3 (f0152c17aaf0): the control SAID it could not aim. Read its own
        # words before reading its exit status — a refusal is a stronger and more
        # specific statement than any inference from bytes, and it is the only
        # signal here that the control's author wrote on purpose. First, because a
        # refusing control produces output and a nonzero exit, so every branch
        # below would otherwise read it as a control that fired.
        refusal = control_refused(run)
        if refusal:
            return (UNVERIFIED,
                    f"the command passed; THE CONTROL REFUSED TO FIRE and said so: "
                    f"{refusal!r}. Its exit ({run.exit_code}) reports that "
                    f"refusal, not a failure of the code, so it cannot satisfy "
                    f"`control_expect`. Re-aim the control, or the criterion is unproven.",
                    run)
        # RULE 3, INCREMENT 2: the control must SAY it fired, and at what.
        # AFTER the refusal branch on purpose — a control that declared it could
        # not aim has already been answered, and asking it for an aim declaration
        # too would report the same state twice in two vocabularies.
        # The requirement is the MEASURED ratchet: while any control in this tree
        # declares no aim, a missing declaration is reported and the run proceeds;
        # once every control declares, it refuses.
        aim = control_aimed(run)
        aim_note = ""
        if not aim and aim_in_scope:
            if aim_required:
                return (UNVERIFIED,
                        f"the command passed; THE CONTROL DECLARED NO AIM. Its exit "
                        f"({run.exit_code}) and test count say something ran, "
                        f"not that this control's mutation APPLIED — a patch that silently "
                        f"fails to take, with tests then failing for an unrelated reason, "
                        f"looks identical from here. Print `{CONTROL_AIM_MARKER}: <what you "
                        f"changed>` from the control, or the criterion is unproven.", run)
            # Carried in `rationale`, NOT a new CriterionResult field: the result is
            # serialised into every receipt, and a new key would oblige every reader
            # in 9e7003b1.py. Same restraint increment 1 used to avoid a new verdict
            # string — "who else reads this?"
            aim_note = (
                f" NOTE: the control declared no aim (no `{CONTROL_AIM_MARKER}:` line); "
                f"not refused, because at least one control in this tree still declares "
                f"none. This tightens to a refusal by itself once the last one is taught "
                f"(rule 3 increment 2, measured ratchet).")
        # RULE 2 (f0152c17aaf0): bytes that show no work are `blind`, never `fail`.
        # Placed before the NOT_RUN branch's siblings so no comparison can reach a
        # control that did nothing.
        why_blind = control_blind(run)
        if why_blind:
            return (BLIND,
                    f"the command passed; THE CONTROL IS BLIND: {why_blind}. Its exit "
                    f"({run.exit_code}) says only that it stopped, not "
                    f"that it did anything, so it cannot satisfy `control_expect`.", run)
        # A control that never executed proves nothing, and it must not be able
        # to satisfy `control_expect` by accident. This branch precedes every
        # comparison for that reason: NOT_RUN is not a verdict about the code.
        if second == NOT_RUN:
            return (UNVERIFIED,
                    "the command passed; the CONTROL NEVER RAN "
                    f"(exit {run.exit_code}: the shell could not execute it) — "
                    "nothing here shows the command could have failed. Check the control's "
                    "path exists in a fresh worktree: an uncommitted script is absent there.",
                    run)
        if second == first:
            verdict = BLIND
            rationale = (f"the control also produced {second}: the command "
                         "cannot tell the controlled tree from this one")
        elif second == control_expect:
            verdict = PASS
            rationale = (f"the command passed and the control produced "
                         f"{second}, as declared")
        else:
            verdict = UNVERIFIED
            rationale = (f"the command passed; the control produced {second}, "
                         f"expected {control_expect}")
        return verdict, rationale + aim_note, run

    @staticmethod
    def _why(run: RunBytes) -> str:
        if run.verdict == INTERRUPTED:
            return f"killed or timed out after {run.wall_seconds}s"
        if run.verdict == VACUOUS and run.ran:
            return (f"all {run.ran} counted test(s) were SKIPPED, so nothing executed "
                    f"({run.ran_line}); exit {run.exit_code}")
        if run.verdict == VACUOUS:
            return f"the runner counted zero tests ({run.ran_line}); exit {run.exit_code}"
        if run.verdict == PARTIAL:
            return (f"{run.skipped} of {run.ran} test(s) were SKIPPED and did not execute "
                    f"({run.ran_line}); exit {run.exit_code}. A skip is declared unbuilt "
                    f"work, not a pass: read the skip reason in the tail")
        return f"exit {run.exit_code}" + (f"; {run.ran_line}" if run.ran_line else "")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _line_of(label: str) -> str:
    """`argus-a186` -> `argus`: the author/verifier comparison is by agent line."""
    return str(label or "").split("-")[0].strip().lower()


#: Worst first: the overall verdict of a receipt that is not a pass is the worst
#: verdict any criterion in it produced.
#: NOT_RUN and PARTIAL were both missing from this ordering (found by argus-a189
#: while adding PARTIAL): a receipt whose only non-pass verdict was `not-run` fell
#: through to the `unverified` default. Never a false pass, but the wrong name.
_SEVERITY = (FAIL, INTERRUPTED, NOT_RUN, UNMEASURED, BLIND, VACUOUS, PARTIAL, UNVERIFIED, NOT_YET)
_TAIL_IN_RECEIPT = 10


def _load_by_path(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run_brief(run: Optional[RunBytes]) -> Optional[Dict[str, Any]]:
    if run is None:
        return None
    brief = asdict(run)
    brief.pop("worktree", None)  # a scratch path that no longer exists names nothing
    brief["tail"] = "\n".join(str(brief.get("tail") or "").splitlines()[-_TAIL_IN_RECEIPT:])
    return brief


def _receipt_identity(results: List[CriterionResult]) -> tested_tree.TreeIdentity:
    """One tree for the whole receipt, or an honest reason there is none."""
    trees = [r.tree for r in results if r.tree]
    if not trees:
        return tested_tree.TreeIdentity(None, "unknown", "no criterion ran, so no tree was tested")
    for t in trees:
        if t["state"] != "clean" or not t["commit_sha"]:
            return tested_tree.TreeIdentity(None, t["state"], t["detail"])
    shas = {t["commit_sha"] for t in trees}
    if len(shas) > 1:
        return tested_tree.TreeIdentity(None, "moved", f"criteria ran on {len(shas)} commits")
    return tested_tree.TreeIdentity(shas.pop(), "clean", "")


def receipt_parts(results: List[CriterionResult], all_ids: List[str], verifier: str,
                  author: str, commit: str,
                  spec_source: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The receipt this run earns, or None when nothing ran (every criterion refused).

    THE OVERALL VERDICT IS `pass` ONLY WHEN THIS RUN COVERED EVERY CRITERION OF THE
    SPEC AND EACH ONE PASSED. The runtime marks a step verified on any receipt
    whose verdict is pass (`derive_state`), so a one-criterion run that wrote an
    overall pass would verify the whole verify-dev-spec step on one criterion's
    word. A partial run records each criterion's verdict and an overall verdict
    that is not a pass.
    """
    recorded = [r for r in results if not r.refused]
    if not recorded:
        return None
    per_criterion = [{"criterion": r.criterion, "verdict": r.verdict, "rationale": r.rationale}
                     for r in recorded]
    passed = {r.criterion for r in recorded if r.verdict == PASS}
    covered_all = set(all_ids) <= {r.criterion for r in recorded}
    if covered_all and passed == set(all_ids):
        overall = PASS
        why = f"all {len(all_ids)} criteria run and passed, each with its control"
    else:
        present = {r.verdict for r in recorded}
        overall = next((v for v in _SEVERITY if v in present), UNVERIFIED)
        why = (f"{len(passed)} of {len(all_ids)} criteria passed in this run"
               + ("" if covered_all else f"; this run covered {len(recorded)} of {len(all_ids)}"))
    fields = [
        ("rubric_scores", {"exit_criteria_coverage": round(len(passed) / len(all_ids), 4)
                           if all_ids else 0.0}),
        ("overall_rationale", f"tropo-verify: {why}"),
        ("verifier", verifier),
        ("author", author),
        ("verifier_is_author_line", bool(author) and _line_of(author) == _line_of(verifier)),
        ("tropo_verify", {
            "commit": commit,
            # Which bytes the criteria came from. `git cat-file -p <blob>` reproduces them.
            "spec": spec_source,
            "runs": [{"criterion": r.criterion, "index": r.index,
                      "node_modules": r.node_modules,
                      "command": _run_brief(r.command_run), "control": r.control,
                      "control_expect": r.control_expect,
                      "control_run": _run_brief(r.control_run),
                      # f0155a6cf829: where the controls came from, and each paired one.
                      "control_source": r.control_source,
                      "paired_controls": r.paired_controls} for r in recorded],
        }),
    ]
    return {"verdict": overall, "per_criterion": per_criterion, "fields": fields,
            "identity": _receipt_identity(recorded)}


def _party_uid(studio: Path, slug: str) -> Optional[str]:
    """The verifier's party uid from its unified agent entry, or None."""
    for path in (studio / "vault" / "agents").glob("*.md"):
        fm = CHECKER._frontmatter(path) or {}
        if str(fm.get("agent") or "").lower() == slug.lower() and fm.get("party_uid"):
            return str(fm["party_uid"])
    return None


def write_receipt(studio: Path, uid: str, parts: Dict[str, Any], verifier: str) -> str:
    """Append the receipt to the spec's own run journal at verify-dev-spec (AC5).

    The run is found by tropo-close-dev's `resolve_run`, and the event is made
    and appended by the engine's own `make_event` and `append_event`, so this
    tool is one more caller of each rather than a second copy. Returns what
    happened, in words; never raises for a run it cannot find.
    """
    close_dev = _load_by_path("tropo_close_dev_for_verify", TOOLS / "tropo-close-dev.py")
    found = close_dev.resolve_run(uid, studio=studio)
    if found["stop"]:
        return f"not written: {found['stop']}"
    engine = _load_by_path("engine_9e7003b1_for_verify", TOOLS / "9e7003b1.py")
    events = engine.read_events(found["run_folder"])
    declared = any((e.get("event") == "step_declared")
                   and VERIFY_DEV_SPEC_STEP in (e.get("step"), (e.get("data") or {}).get("step_id"))
                   for e in events)
    if not declared:
        # Refused on purpose. A lock-seeded run holds one `run_created` event with
        # `bootstrap_pending`, and the runtime adopts that seed only while it is the
        # journal's single event. A receipt appended now would block this run's
        # bootstrap for good (proven by running, argus-a187 2026-09-19: the runtime
        # answers "already has events"). So the cure is the bootstrap, not the write.
        return (f"not written: run {found['run_uid']} has not declared the verify-dev-spec "
                f"step {VERIFY_DEV_SPEC_STEP}, so there is no step to attach it to. If the run "
                f"is still its lock seed, writing here would block its bootstrap for good; "
                f"bootstrap it first: python3 vault/tools/9e7003b1.py --activation-uid "
                f"{found['activation_uid']} bootstrap")
    data = VR.build("tropo-verify", parts["verdict"], parts["per_criterion"], parts["fields"],
                    subject=f"dev-spec {uid} (tropo-verify)", identity=parts["identity"])
    event = engine.make_event("verification_receipt", _party_uid(studio, verifier) or verifier,
                              actor_label=verifier, step=VERIFY_DEV_SPEC_STEP,
                              trace_id=str(found["activation_uid"]),
                              parent_span_id=(events[-1].get("span_id") if events else None),
                              data=data)
    engine.append_event(found["run_folder"], event)
    _refresh_release_pages(studio, uid)
    return (f"written: verdict {parts['verdict']} to "
            f"{found['run_folder'].relative_to(studio)} at step {VERIFY_DEV_SPEC_STEP}")


def _refresh_release_pages(studio: Path, uid: str) -> None:
    """The release pages after a verification receipt is appended (dev-spec f015075f4be2, B5).

    Touched is the verified spec, whose page shows the receipt as evidence. Advisory: it
    never raises into the verifier and prints nothing on stdout (the adapter's one line
    goes to stderr), so the report and its --json form are unchanged."""
    try:
        from lib import release_board_refresh
        release_board_refresh.refresh_after_write(studio, [uid], gesture="verify")
    except Exception as exc:  # noqa: BLE001 - a release page is never the gate
        print(f"release pages: not refreshed ({type(exc).__name__}); repair: "
              "python3 vault/tools/tropo-render-roadmap.py --refresh-releases", file=sys.stderr)


def verify_spec(repo: Path, uid: str, as_slug: str, criterion: Optional[str] = None,
                commit: Optional[str] = None, scratch: Optional[Path] = None,
                with_index: bool = False,
                timeout: float = DEFAULT_TIMEOUT_SECONDS,
                write: bool = True,
                with_node_modules: bool = False) -> Dict[str, Any]:
    repo = repo.resolve()
    scratch = scratch or Path(os.environ.get("TROPO_VERIFY_SCRATCH")
                              or Path(tempfile.gettempdir()) / "tropo-verify")
    verifier = Verifier(repo, uid, as_slug, commit, scratch, with_index, timeout,
                        with_node_modules=with_node_modules)
    # ONE READER: the spec as committed at the commit the code runs at (f015c9eb85e0).
    spec_rel, spec_blob, spec_text = spec_at_commit(repo, verifier.commit, uid)
    fm = _frontmatter_of_text(spec_text)
    if fm is None or fm.get("type") != "dev-spec":
        raise Operational(f"{spec_rel} at {verifier.commit[:12]} is not a readable dev-spec")
    criteria = [c for c in (fm.get("acceptance_criteria") or []) if isinstance(c, dict)]
    # The shared tree's copy is looked at for ONE reason: to say so when it differs. A
    # verifier who just added a control and did not commit it must be told it did not run.
    shared_differs, shared_note = False, ""
    try:
        shared_fm = CHECKER._frontmatter(find_spec(repo, uid)) or {}
        shared_differs = (shared_fm.get("acceptance_criteria") or []) != (
            fm.get("acceptance_criteria") or [])
    except Refused as exc:
        shared_differs, shared_note = True, str(exc)
    if criterion:
        criteria = [c for c in criteria if str(c.get("id")) == criterion]
        if not criteria:
            raise Refused(f"dev-spec {uid} has no criterion {criterion!r}")
    author = str(fm.get("author") or fm.get("created_by") or "")
    all_ids = [str(c.get("id")) for c in (fm.get("acceptance_criteria") or [])
               if isinstance(c, dict)]
    # f0155a6cf829: each criterion's controls resolve through lib.criterion_controls, the
    # resolver the evidence bridge uses too, with paired records read at the same commit.
    read_record = _record_reader_at_commit(repo, verifier.commit)
    results = [verifier.verify(c, criterion_controls.resolve(c, fm, uid, read_record))
               for c in criteria]
    spec_source = {"read_from": "commit", "commit": verifier.commit, "path": spec_rel,
                   "blob": spec_blob, "shared_tree_criteria_differ": shared_differs}
    if shared_note:
        spec_source["shared_tree_note"] = shared_note
    parts = receipt_parts(results, all_ids, as_slug, author, verifier.commit, spec_source)
    if parts is None:
        receipt = "not written: every criterion was refused, so nothing ran to record"
    elif not write:
        receipt = f"not written (--no-receipt): would record verdict {parts['verdict']}"
    else:
        receipt = write_receipt(repo, uid, parts, as_slug)
    return {
        "spec": uid,
        "spec_status": fm.get("status"),
        "verifier": as_slug,
        "author": author,
        "verifier_is_author_line": bool(author) and _line_of(author) == _line_of(as_slug),
        "commit": verifier.commit,
        "spec_source": spec_source,
        "results": [asdict(r) for r in results],
        "receipt_verdict": parts["verdict"] if parts else None,
        "receipt": receipt,
    }


def _exit_for(report: Dict[str, Any]) -> int:
    results = report["results"]
    if any(r["refused"] for r in results):
        return EXIT_REFUSED
    if results and all(r["verdict"] == PASS for r in results):
        return EXIT_PASS
    return EXIT_NOT_PASS


def _render(report: Dict[str, Any]) -> str:
    out = [f"tropo-verify {report['spec']} ({report['spec_status']}) as {report['verifier']} "
           f"at {report['commit'][:12]}"]
    source = report.get("spec_source") or {}
    if source:
        out.append(f"criteria read from {source.get('path')} AT THE COMMIT "
                   f"(blob {str(source.get('blob'))[:12]})")
    if source.get("shared_tree_criteria_differ"):
        out.append("WARN: the shared tree's copy of this spec has DIFFERENT criteria from the "
                   "commit's. What ran is the COMMIT's. A control or command you edited and did "
                   "not commit DID NOT RUN; commit it and verify that commit."
                   + (f" ({source['shared_tree_note']})" if source.get("shared_tree_note") else ""))
    if report["verifier_is_author_line"]:
        out.append(f"WARN: the verifier ({report['verifier']}) is the author's line "
                   f"({report['author']}); this run is recorded, and it is not a non-author run")
    for r in report["results"]:
        label = "REFUSED" if r["refused"] else r["verdict"]
        out.append(f"  {r['criterion']:<6} {label:<11} {r['rationale']}")
        for key in ("command_run", "control_run"):
            run = r.get(key)
            if run:
                out.append(f"         {key.split('_')[0]}: exit {run['exit_code']} · "
                           f"ran {run['ran']} · {run['wall_seconds']}s · "
                           f"sha256 {run['output_sha256'][:12]}")
        if r.get("index"):
            out.append(f"         index: {r['index']}")
        if r.get("node_modules"):
            out.append(f"         node_modules: {r['node_modules']}")
        if r.get("control_source") and not r["refused"]:
            out.append(f"         controls: {r['control_source']}")
        for paired in r.get("paired_controls") or []:
            run = paired.get("control_run") or {}
            out.append(f"           {paired['source']}: {paired['verdict']}"
                       + (f" · exit {run.get('exit_code')} · ran {run.get('ran')}" if run else
                          " · not run"))
        if r["worktrees_removed"] and not all(r["worktrees_removed"]):
            out.append("         WARN: a worktree was NOT removed; see `git worktree list`")
    out.append(f"  receipt: {report['receipt']}")
    return "\n".join(out)


def show(repo: Path, uid: str) -> Dict[str, Any]:
    """Which criteria of this spec carry a receipt, whose, on which commit; which are prose (AC7)."""
    repo = repo.resolve()
    fm = CHECKER._frontmatter(find_spec(repo, uid))
    if fm is None or fm.get("type") != "dev-spec":
        raise Operational(f"{uid} is not a readable dev-spec")
    ids = [str(c.get("id")) for c in (fm.get("acceptance_criteria") or []) if isinstance(c, dict)]
    close_dev = _load_by_path("tropo_close_dev_for_verify", TOOLS / "tropo-close-dev.py")
    found = close_dev.resolve_run(uid, studio=repo)
    # f0155913b62c defect 1: the walk now SKIPS a record it cannot parse instead
    # of dying on it, so the view has to say which record it skipped. A walk that
    # silently drops records is the other half of the defect it just cured —
    # before this, one bad record made every spec read "view-unreadable" and the
    # cause was only on stderr. `skipped_records` is deliberately NOT the existing
    # `unreadable`, which counts malformed JOURNAL LINES: two different failures
    # sharing one field is how a reader stops being able to tell them apart.
    skipped = found.get("unreadable") or []
    if found["stop"]:
        return {"spec": uid, "run": None, "no_run": found["stop"],
                "by_criterion": {cid: None for cid in ids}, "unreadable": [],
                "skipped_records": skipped}
    rec = VR.criterion_receipts(found["run_folder"], ids)
    return {"spec": uid, "run": found["run_uid"], "no_run": None,
            "skipped_records": skipped, **rec}


def render_show(report: Dict[str, Any]) -> str:
    out = [f"tropo-verify --show {report['spec']}"
           + (f" (run {report['run']})" if report["run"] else f" (no run: {report['no_run']})")]
    for cid, r in report["by_criterion"].items():
        if r is None:
            out.append(f"  {cid:<6} prose only")
            continue
        who = str(r.get("verifier") or "?") + (" (author's line)" if r.get("verifier_is_author_line") else "")
        out.append(f"  {cid:<6} {str(r.get('verdict')):<11} {who} · "
                   f"{str(r.get('commit') or 'no commit')[:12]} · {r.get('at')}")
    for where in report["unreadable"]:
        out.append(f"  UNREADABLE journal line {where}: not JSON, so any receipt on it cannot be counted")
    for path, reason in report.get("skipped_records") or []:
        out.append(f"  SKIPPED RECORD {path}: {reason}. The walk continued and every "
                   f"other record was read; fix that record and re-run. "
                   f"(f0155913b62c — one bad record used to take this view down "
                   f"for every spec.)")
    return "\n".join(out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("uid", help="the dev-spec to verify")
    ap.add_argument("--show", action="store_true",
                    help="print each criterion's latest receipt, or 'prose only'; runs nothing")
    ap.add_argument("--as", dest="as_slug", help="the verifier (agent slug); required unless --show")
    ap.add_argument("--criterion", help="one criterion id, e.g. AC3 (default: all)")
    ap.add_argument("--commit", help="commit to verify at (default: the shared tree's HEAD)")
    ap.add_argument("--root", type=Path, default=STUDIO_ROOT,
                    help="the Studio whose worktree is made (default: this one)")
    ap.add_argument("--scratch", type=Path,
                    help="where worktrees are made (default: $TROPO_VERIFY_SCRATCH, "
                         "else <tmp>/tropo-verify); never inside the Studio")
    ap.add_argument("--with-index", action="store_true",
                    help="copy the per-machine index files into each worktree (recorded)")
    ap.add_argument("--with-node-modules", action="store_true",
                    help="link the shared tree's tropo-app/node_modules into each worktree "
                         "(recorded); without it, a run whose only failures are a package "
                         "Node could not load reads unmeasured, never fail")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS,
                    help=f"seconds per command (default {DEFAULT_TIMEOUT_SECONDS})")
    ap.add_argument("--no-receipt", action="store_true",
                    help="run and print, but append nothing to the run journal")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.show:
        try:
            shown = show(args.root, args.uid)
        except Refused as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return EXIT_REFUSED
        except Operational as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_OPERATIONAL
        print(json.dumps(shown, indent=2) if args.json else render_show(shown))
        return EXIT_NOT_PASS if shown["unreadable"] else EXIT_PASS
    if not args.as_slug:
        ap.error("--as is required unless --show")
    try:
        report = verify_spec(args.root, args.uid, args.as_slug, args.criterion,
                             args.commit, args.scratch, args.with_index, args.timeout,
                             write=not args.no_receipt,
                             with_node_modules=args.with_node_modules)
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except Operational as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_OPERATIONAL
    print(json.dumps(report, indent=2) if args.json else _render(report))
    return _exit_for(report)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
