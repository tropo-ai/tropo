#!/usr/bin/env python3
"""The minimal cold runner.

Stream 1 of v1.92 (dev-spec 5b608d28), AC6. The order is a mechanism, not a
label: this walks a release profile's declared slots in order, one step at
a time, reads the AC5 profile's own executor bindings to know what comes
next, executes deterministic steps, and halts at the first judgment step
naming its executor class and a runnable command — the profile's consumer,
so the seam does not ship with zero of them.

SAFETY BOUNDARY, BY CONSTRUCTION, NOT BY A GUARD. A walk halts permanently
at the FIRST judgment step it reaches and never resumes past it within one
call. The only step in the publish-the-artifact slot of the shipped v1.92
profile — the one irreversible outward act — has an `entry` shaped to be
dynamically invoked, but it sits behind two judgment steps earlier in the
walk order and is therefore unreachable from a cold walk today. Execution
is additionally opt-in (`execute=False` by default; the CLI requires
`--execute`), so the default invocation of this tool, on any profile,
performs no side effect at all. If a future profile ever placed a
dynamically-invocable entry before the first judgment step, this boundary
would need re-examining explicitly — noting it here so it is a decision,
not a surprise.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from lib.release_profile import (  # noqa: E402
    ReleaseProfile,
    iter_release_profile_uids,
    load_profile,
)
from lib import release_gates  # noqa: E402  (v1.95 Spine B AC3)
from lib import release_bindings  # noqa: E402
from lib import release_verify  # noqa: E402  (F1 step 6: node -> instrument, for automatic preparation)

__all__ = [
    "RunAction", "RunOutcome", "RunContext", "walk", "first_action",
    "resolve_context", "step_status", "TERMINAL_STEP_STATES",
]

#: A step in one of these states has already happened. Read from the run's own
#: `run.state.json`, which the pipeline runtime maintains — NOT re-derived from
#: the journal here. This runner having its own opinion of what is done would be
#: a second source for one fact, which is the defect class that cost this Studio
#: v1.92's whole release week.
#
#: F1 step 5a (design step5 §6): `not_applicable` is the engine's word for a
#: step this release's claim policy excludes. It is terminal — nothing is left
#: to do — but the walk REPORTS it as not applicable, never as done work.
NOT_APPLICABLE = "not_applicable"
TERMINAL_STEP_STATES = frozenset({"verified", "completed", "skipped", NOT_APPLICABLE})

#: The two OPTIONAL policy keys the pipeline engine writes into run.state.json
#: (design step5 §6, §13). A run whose policy is ABSENT carries neither, and a
#: missing key means no policy behaviour at all.
POLICY_CONTEXT_KEY = "policy_context"
POLICY_NODES_KEY = "policy_nodes"
#: policy_context.status that halts the walk at the next binding.
POLICY_DRIFTED = "DRIFTED"
#: policy_context.status that never halts; its reason is shown once.
POLICY_UNVERIFIABLE = "UNVERIFIABLE"
#: policy_nodes[uid].state values that halt the walk BEFORE that step's done
#: check and before any step-start, for tool and playbook nodes alike — with
#: or without a command, because a node in one of these states with no command
#: is a run nobody should walk past quietly. A node in ANY state that names a
#: `next_action` halts too (F1 step 5a B1 fix, T74 2026-09-12): the engine's
#: answer is self-describing, so a new commanded state never needs registering
#: here a second time. The first cut of the B1 fix projected BLOCKED with a
#: repair the engine had computed and this walker showed to nobody. BLOCKED
#: joined the set in the third cut: a standing FAIL on the bytes about to ship,
#: an unvalidatable row, a policy row the binding does not authorize — every
#: BLOCKED shape is a run nobody should walk past, command or no command.
POLICY_HALT_NODE_STATES = frozenset({"STALE", "POLICY_PENDING", "BLOCKED"})


@dataclass(frozen=True)
class RunAction:
    """One step the runner reports, in the order it walked.

    `command` is the runnable thing a human or agent must do: the
    binding's own `entry` for a deterministic step, or a constructed
    instruction naming the executor class for a judgment step. `invoked`
    is True only when this step was a deterministic step that the runner
    ACTUALLY called (requires `execute=True` and an `entry` shaped as
    `<path>:<callable>`) — a report of intent is never conflated with a
    report of action.
    """

    step_uid: str
    slot: str
    deterministic: bool
    executor: Optional[str]
    description: str
    command: str
    invoked: bool = False
    #: True when the run's own state already recorded this step terminal, so
    #: the runner skipped it. This is what makes a re-run resumable instead of
    #: destructive.
    already_done: bool = False
    #: Set when an executed step raised. A step that failed is never reported
    #: as invoked-and-fine; the walk stops here.
    error: Optional[str] = None
    #: True when the run's state records this step `not_applicable`: the claim
    #: policy excluded it. Terminal (already_done is also True) but reported as
    #: "NOT APPLICABLE (claim policy)", never as an ordinary done step.
    not_applicable: bool = False


@dataclass(frozen=True)
class RunOutcome:
    """The result of one cold walk.

    `status` is "complete" when every step in the profile was deterministic
    and the walk finished without stopping, or "halted" when a judgment
    step was reached. A halt is a terminal verdict, not a failure: the
    runner is not authorized to act past a decision only a named executor
    may make.
    """

    status: str
    actions: List[RunAction]
    halted_at: Optional[RunAction] = None
    #: Set when status == "failed": the step whose execution raised.
    failed_at: Optional[RunAction] = None
    #: The reason an UNVERIFIABLE claim-policy context gave, when the walk saw
    #: one. It never halts; it is shown once where the walk reports context.
    policy_notice: Optional[str] = None


class RunStateUnreadable(RuntimeError):
    """The run's own record of what is done could not be read. Never downgraded
    to "nothing is done" — that inverts resume into re-run at the exact moment
    the file is damaged."""


@dataclass(frozen=True)
class RunContext:
    """What a real release step needs to be CALLED, not merely named.

    Every entry in the shipped profile takes arguments — an activation uid, a
    run folder, a candidate path — and the runner used to invoke each one as a
    bare `fn()`. That is why `--execute` had never executed a single step since
    it was declared in v1.92 Stream 1: the first call raised TypeError before
    anything could happen. One context, resolved once from the run's own files,
    adapted per step below.
    """

    vault_root: Path
    release_plan_uid: str
    run_dir: Path
    activation_uid: str
    version: Optional[str] = None
    candidate: Optional[Path] = None
    release_entry_uid: Optional[str] = None
    #: who is performing this walk, stamped onto records the steps write.
    #: NOT defaulted to this tool's own filename: that is a product
    #: literal, and test_release_profile_seam_v192 refuses one here —
    #: "the machine does not know what it is shipping". It caught this
    #: exact line. Supplied by --actor; the neutral default is honest
    #: about being unattributed rather than guessing an agent.
    actor: str = "unattributed-runner"
    #: F1 step 14a: a candidate-lane directory (manifest, box/, sealed archive)
    #: the build step may reuse unchanged when eligible. Supplied by
    #: --candidate-box; None means build through the current path.
    candidate_box: Optional[Path] = None
    candidate_source_root: Optional[Path] = None


def _load_tool(name: str, base_dir: Path):
    """Import a hyphenated sibling tool by filename. They are scripts, not
    modules, so a plain import cannot reach them."""
    path = base_dir / name
    if not path.is_file():
        return None
    module_name = "release_run_tool_%s" % name.replace("-", "_").replace(".", "_")
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def recognize_release_close(run_dir: Path, *, dry_run: bool = False) -> dict:
    """Ask the state owner to recognize an existing close; never publish."""
    runtime = _load_tool("9e7003b1.py", TOOLS_DIR)
    if runtime is None:
        return {"recognized": False, "changed": False,
                "diagnostic": "pipeline runtime unavailable"}
    return runtime.recognize_release_close(run_dir, dry_run=dry_run)


def step_status(run_dir: Path) -> Dict[str, str]:
    """Per-step state as the pipeline runtime recorded it.

    `run.state.json` is the declared home of this fact. Reading it is what makes
    a re-run resumable rather than destructive: a step already `verified` is not
    run again, and the runner never forms its own view of what is done.
    """
    return _statuses_of(_read_run_state(run_dir))


def _read_run_state(run_dir: Path) -> Dict[str, Any]:
    """The whole of the run's `run.state.json`, or {} when there is none.

    One reader for both the step statuses and the F1 policy keys, so the walk
    re-reads ONE snapshot per binding and never pairs a status from one read
    with a policy node from another.
    """
    state_path = run_dir / "run.state.json"
    if not state_path.is_file():
        return {}
    try:
        body = json.loads(state_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError) as exc:
        # D-7: `{}` meant two irreconcilable things — "this run has done
        # nothing" and "I could not read what this run has done". Under
        # --execute the second silently became the first and the runner re-ran
        # the release from the fan-in validator through the build. A
        # half-written state file is what an interrupted pipeline run leaves
        # behind, so this is the one moment the promise mattered and the one
        # moment it inverted.
        raise RunStateUnreadable(
            "%s could not be read (%s). Refusing to walk: an unreadable state "
            "file is not an empty one, and treating it as empty re-runs steps "
            "that may already have happened." % (state_path, exc))
    if not isinstance(body, dict):
        raise RunStateUnreadable(
            "%s is not a JSON object. Refusing to walk: a state file of the "
            "wrong shape is not an empty one." % (state_path,))
    return body


def _statuses_of(body: Dict[str, Any]) -> Dict[str, str]:
    raw = body.get("step_status") or {}
    return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def _policy_mapping(body: Dict[str, Any], key: str, run_dir: Path) -> Optional[dict]:
    """A present policy key must be a mapping. Absent is no policy; a key of
    the wrong shape refuses exactly like an unreadable file, never reads as
    absent (the D-7 inversion, for the policy keys)."""
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RunStateUnreadable(
            "%s carries %r as %s, not a mapping. Refusing to walk: a policy key "
            "of the wrong shape is not an absent one."
            % (run_dir / "run.state.json", key, type(value).__name__))
    return value


def _policy_halt_command(body: Dict[str, Any], step_uid: str,
                         run_dir: Path) -> Optional[str]:
    """What stops the walk at this binding under the claim policy, or None.

    Design step5 §6: checked BEFORE the done check and before any step-start.
    DRIFTED is run-wide; STALE and POLICY_PENDING are per node, for tool and
    playbook nodes alike, and so is any node that names a `next_action`
    (B1 fix: a BLOCKED node with `reverify-step` halts here, naming it).
    UNVERIFIABLE never halts. The text follows the precondition halts' shape:
    the reason, then the command to run.
    """
    policy_context = _policy_mapping(body, POLICY_CONTEXT_KEY, run_dir)
    if policy_context is not None and policy_context.get("status") == POLICY_DRIFTED:
        recovery = policy_context.get("recovery")
        return ("this run's claim policy is DRIFTED: %s\n"
                "           Recovery, then run this command again:\n"
                "               %s"
                % (policy_context.get("reason") or "(the engine gave no reason)",
                   recovery or "(the engine named no recovery; do not guess one)"))
    nodes = _policy_mapping(body, POLICY_NODES_KEY, run_dir)
    node = nodes.get(step_uid) if nodes is not None else None
    if node is None:
        return None
    if not isinstance(node, dict):
        raise RunStateUnreadable(
            "%s carries %s[%r] as %s, not a mapping. Refusing to walk."
            % (run_dir / "run.state.json", POLICY_NODES_KEY, step_uid,
               type(node).__name__))
    state = node.get("state")
    next_action = node.get("next_action")
    if state not in POLICY_HALT_NODE_STATES and not next_action:
        return None
    reason = node.get("reason") or "(the engine gave no reason)"
    if not next_action:
        return ("claim policy holds this step %s: %s\n"
                "           (the engine named no next action; do not guess one — "
                "the reason above is the whole answer)" % (state, reason))
    return ("claim policy holds this step %s: %s\n"
            "           Run this, then run this command again:\n"
            "               %s" % (state, reason, next_action))


#: F1 §6 / step 13: the harness gate is the one node with candidate-only evidence to
#: adopt, and the per-run discovery manifest is the walk's only signal to try.
HARNESS_INSTRUMENT = "release-harness"
HARNESS_GATE_NODE = release_verify.INSTRUMENT_NODES[HARNESS_INSTRUMENT]
ADOPTION_MANIFEST_NAME = "candidate-attempts.json"


def _adoption_manifest(context: RunContext) -> Optional[Path]:
    """The run's candidate-attempts.json, when the operator (or the lane's download) left one."""
    if context is None or not getattr(context, "run_dir", None):
        return None
    path = Path(context.run_dir) / ADOPTION_MANIFEST_NAME
    return path if path.is_file() else None


def _pending_policy_exclusion(body: Dict[str, Any], step_uid: str, run_dir: Path) -> bool:
    """Is this node a claim-policy exclusion whose row is not yet recorded?

    True exactly for the projection's POLICY_PENDING state whose next action is
    the engine's exclusion writer. Every other halt (DRIFTED, STALE, BLOCKED, a
    node with some other next action) stays a halt: automatic preparation
    materializes exclusions and nothing else.
    """
    nodes = _policy_mapping(body, POLICY_NODES_KEY, run_dir)
    node = nodes.get(step_uid) if nodes is not None else None
    if not isinstance(node, dict) or node.get("state") != "POLICY_PENDING":
        return False
    return "apply-policy-skip" in str(node.get("next_action") or "")


def _policy_notice(body: Dict[str, Any], run_dir: Path) -> Optional[str]:
    """The UNVERIFIABLE context's reason, for the one line that reports it."""
    policy_context = _policy_mapping(body, POLICY_CONTEXT_KEY, run_dir)
    if policy_context is None or policy_context.get("status") != POLICY_UNVERIFIABLE:
        return None
    return "UNVERIFIABLE — %s" % (
        policy_context.get("reason") or "(the engine gave no reason)",)


def run_is_walkable(run_dir: Path, runs_root: Optional[Path] = None) -> Optional[str]:
    """Why this run must not be walked, or None.

    D-9 (adversarial review): on the abandoned run the fire precondition was
    ALREADY SATISFIED — its journal carries an orchestrator_invoked row from
    before it was abandoned — while every step read as never done. So an
    abandoned run walked as a live one with the gate on the outward act
    pre-satisfied.

    READ THE FIELD IN THE RIGHT DIRECTION. My first version refused any run
    carrying `supersedes_activation`, and that field means this run supersedes
    ANOTHER — it marks the SURVIVOR. It refused `cd68bea8`, the run that
    actually shipped, and let the abandoned `42261546` walk. The
    abandoned run carries no marker of its own at all: it is identified only by
    a later run naming ITS activation. Caught by running it against both real
    runs instead of trusting a field name.
    """
    state_path = run_dir / "run.state.json"
    if not state_path.is_file():
        return None
    try:
        body = json.loads(state_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return None  # D-7 handles unreadable state; not this check's job
    status = str(body.get("run_status") or "").lower()
    if status and status not in ("active", "running", "open"):
        return "this run is %r, not active" % status

    activation = str(body.get("activation_uid") or "")
    if not activation:
        # 4.2 (closing review): the ONE real abandoned run on disk carries
        # `{"run_nonce": "..."}` and nothing else — no run_status, no
        # activation. It was abandoned precisely BECAUSE it could never
        # bootstrap, so it never acquired the fields either detection path
        # looked for, while its journal still carries an orchestrator_invoked
        # row that leaves the fire gate open. Both paths missed the only run
        # that exhibits the problem.
        #
        # A run that never bootstrapped has no steps, no authorization key and
        # no release folder. There is nothing to walk.
        return ("this run has no activation in its state — it never "
                "bootstrapped, so it has no steps to walk")
    root = runs_root if runs_root is not None else run_dir.parent
    if not root.is_dir():
        return None
    for other in sorted(root.glob("release-pipeline-*")):
        if other.resolve() == run_dir.resolve():
            continue
        other_state = other / "run.state.json"
        if not other_state.is_file():
            continue
        try:
            other_body = json.loads(other_state.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            continue
        if str(other_body.get("supersedes_activation") or "") == activation:
            return ("this run's activation %s was superseded by %s (%s)"
                    % (activation, other.name,
                       str(other_body.get("supersession_reason") or "superseded")[:80]))
    return None


def plan_is_walkable(vault_root: Path, release_plan_uid: str) -> Optional[str]:
    """Why this release PLAN must not be driven, or None.

    The plan owns its own lifecycle and says so in its frontmatter: the
    abandoned v1.92 plan carries `status: cancelled` with an `abandon_reason`
    naming Mike's authorization. The run it opened carries none of that — a run
    abandoned before bootstrap never acquires the fields a reader would check.
    So ask the plan, which is where the fact is declared.
    """
    path = Path(vault_root) / "vault" / "files" / ("%s.md" % release_plan_uid)
    if not path.is_file():
        return None
    # F1 (fourth verification): this read only the first 60 lines, an arbitrary
    # cap I chose without measuring real frontmatter. The cancelled plan this
    # function's own docstring names declares `status:` at line 64, and another
    # at line 127 — so the guard was DEAD on 2 of the 11 cancelled plans on
    # disk, including the one it was written for. Its test stayed green because
    # the fixture was a four-line file: structurally incapable of reaching the
    # boundary it was meant to prove.
    #
    # Parse the whole frontmatter block instead of guessing how long it is.
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else text[3:]
    for line in block.splitlines():
        if line.startswith("status:"):
            status = line.split(":", 1)[1].strip().strip("'\"").lower()
            if status in ("cancelled", "canceled", "abandoned", "superseded"):
                return "release plan %s is %r" % (release_plan_uid, status)
            return None
    return None


def resolve_context(
    vault_root: Path, release_plan_uid: str, version: Optional[str] = None,
    candidate: Optional[Path] = None, base_dir: Optional[Path] = None,
    actor: Optional[str] = None, candidate_box: Optional[Path] = None,
    candidate_source_root: Optional[Path] = None,
) -> RunContext:
    """Resolve the run folder and identity from the plan uid alone.

    The operator has a release PLAN uid in hand; everything else is looked up
    from files inside the run, never from the index — the index is per-machine
    derived state and a release must not depend on whether a rebuild has run.
    """
    base_dir = base_dir if base_dir is not None else TOOLS_DIR
    orchestrator = _load_tool(
        release_bindings.OPERATOR_TOOLING["orchestrator_module"], base_dir)
    if orchestrator is None or not hasattr(orchestrator, "resolve_run_dir"):
        raise RuntimeError("cannot load the orchestrator module's resolve_run_dir")
    run_dir = Path(orchestrator.resolve_run_dir(Path(vault_root), release_plan_uid))
    activation_uid = ""
    auth = run_dir / "release-authorization.json"
    if auth.is_file():
        try:
            activation_uid = str(
                (json.loads(auth.read_text(encoding="utf-8")) or {}).get("activation_uid") or "")
        except (OSError, ValueError):
            activation_uid = ""
    if not activation_uid:
        state = run_dir / "run.state.json"
        if state.is_file():
            try:
                activation_uid = str(
                    (json.loads(state.read_text(encoding="utf-8")) or {}).get("activation_uid") or "")
            except (OSError, ValueError):
                activation_uid = ""
    # The plan DECLARES the version it is cutting. Making the operator retype it
    # is a mechanical command landing on their keyboard for a fact the substrate
    # already holds — and counting exactly those is this release's deliverable.
    # An explicit --version still wins; this only fills the blank.
    if not version:
        plan_path = Path(vault_root) / "vault" / "files" / ("%s.md" % release_plan_uid)
        if plan_path.is_file():
            text = plan_path.read_text(encoding="utf-8", errors="replace")
            end = text.find("\n---", 3) if text.startswith("---") else -1
            block = text[3:end] if end != -1 else ""
            for line in block.splitlines():
                if line.startswith("release_version:"):
                    version = line.split(":", 1)[1].strip().strip("'\"") or None
                    break
    # Same reasoning as release_version directly above: the plan DECLARES the
    # release entry this build writes its history onto. Reading it here is one
    # fewer fact the operator has to hold, and the release-history step cannot
    # run without it.
    release_entry_uid = _plan_field(vault_root, release_plan_uid, "release_entry_uid")
    return RunContext(
        vault_root=Path(vault_root), release_plan_uid=release_plan_uid,
        run_dir=run_dir, activation_uid=activation_uid,
        version=version, candidate=candidate,
        release_entry_uid=release_entry_uid,
        candidate_box=candidate_box,
        candidate_source_root=candidate_source_root,
        **({"actor": actor} if actor else {}),
    )


def _plan_field(vault_root: Path, release_plan_uid: str, field: str) -> Optional[str]:
    """Read one scalar from the release plan's frontmatter.

    From the PLAN FILE, never the index: a release must not depend on whether a
    rebuild has run on this machine (resolve_context's own rule, applied to one
    more field instead of open-coded a second time).
    """
    plan_path = Path(vault_root) / "vault" / "files" / ("%s.md" % release_plan_uid)
    if not plan_path.is_file():
        return None
    text = plan_path.read_text(encoding="utf-8", errors="replace")
    end = text.find("\n---", 3) if text.startswith("---") else -1
    block = text[3:end] if end != -1 else ""
    prefix = "%s:" % field
    for line in block.splitlines():
        if line.startswith(prefix):
            return line.split(":", 1)[1].strip().strip("'\"") or None
    return None


# An adapter returns a FAILURE REASON, or None when the step genuinely passed.
#
# D-2 (independent adversarial review, 2026-08-26): the walk used to treat "the
# callable returned" as "the step succeeded". Only a raised exception could fail
# a step — and the real steps do not raise. `compare_current` returns
# {"verdict": "fail"}; the harness receipt returns EXIT_REFUSED; the freeze
# returns a refusal string. All three reported RAN and the walk continued.
# Worse, one function held two contradictory notions of failure: the
# bare-command path used subprocess check=True and DID fail, while the callable
# path used by five of the six real steps had no definition of failure at all.
def _adapt_capture_baseline(fn, ctx: RunContext) -> Optional[str]:
    return _verdict_failure(fn(ctx.activation_uid), "capture_baseline")


def _adapt_compare_current(fn, ctx: RunContext) -> Optional[str]:
    return _verdict_failure(fn(ctx.activation_uid), "compare_current")


def _adapt_harness_receipt(fn, ctx: RunContext) -> Optional[str]:
    return _exit_code_failure(fn(["--activation-uid", ctx.activation_uid]))


def _verdict_failure(result: Any, what: str) -> Optional[str]:
    """A gate that returns a verdict dict has failed when the verdict is not a
    pass. Reading `verdict` is reading the declared field, not guessing."""
    if isinstance(result, dict):
        verdict = str(result.get("verdict") or "")
        if verdict and verdict not in ("pass", "ok", "clean", "green"):
            return "%s returned verdict %r" % (what, verdict)
    return _exit_code_failure(result)


def _exit_code_failure(result: Any) -> Optional[str]:
    """CLI mains return exit codes. Nonzero is a refusal, not a return."""
    if isinstance(result, bool):
        return None
    if isinstance(result, int) and result != 0:
        return "step returned exit code %d" % result
    if isinstance(result, tuple) and len(result) == 2 and result[1]:
        # decide()-shaped (payload, refusal)
        return "step refused: %s" % (result[1],)
    return None


LOCK_STATIC_OK_VERDICTS = ("pass", "skipped-inputs-absent")


def _tree_head(root: Path) -> str:
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10)
    except Exception:  # noqa: BLE001
        return ""
    return (out.stdout or "").strip() if out.returncode == 0 else ""


def require_clean_lock_static(run_dir: Path, tree_commit: str, *, source_binding=None) -> None:
    """v1.95 Spine B AC3 (f015997f8d8e): the runner refuses a real build without
    a clean lock-static preflight FOR THIS TREE.

    Reads <run_dir>/preflight.jsonl (written by the release preflight CLI with
    --run-dir, one row per gate per phase). Requires lock-static rows whose
    tree_commit equals HEAD, and for each gate takes its LATEST such row: every
    verdict must be pass or skipped-inputs-absent (skipped is honest at
    lock-static — the box does not exist yet; it is a refusal at candidate).
    Absent, stale, or refusing: raise, naming the missing or refusing gate ids
    and both commits. There is no waiver argument — a gate a caller can decline
    is not a gate. The build's own bypasses (--force on the overwrite guard,
    the Step 1 enforcement-gate skip variable, DRY_RUN) are unchanged and named in
    the spec so nobody reads 'no waiver' as 'no bypass anywhere'. Eight v1.94
    attempts stopped one guard at a time; this is the rule that the driver ran
    the preflight that reports them all, and cured them, before the build.
    """
    import json
    path = Path(run_dir) / release_gates.PREFLIGHT_EVIDENCE_FILENAME
    if not path.is_file():
        raise ValueError(
            "no lock-static preflight for this run: %s is absent. Run the release "
            "preflight CLI at --phase lock-static with --run-dir %s and --plan-uid "
            "<plan> until it is clean, then build." % (path, run_dir))
    latest: Dict[str, dict] = {}
    seen_commits = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("phase") != "lock-static":
            continue
        seen_commits.add(str(row.get("tree_commit") or ""))
        if str(row.get("tree_commit") or "") != tree_commit:
            continue
        latest[str(row.get("gate_id"))] = row
    if not latest:
        raise ValueError(
            "no lock-static rows for the tree about to be built (HEAD %s); the "
            "preflight evidence names %s. Re-run the lock-static preflight on this "
            "tree, cure what it names, then build." % (
                tree_commit[:12] or "?",
                ", ".join(sorted(c[:12] or "(no tree_commit)" for c in seen_commits)) or "no lock-static rows"))
    refusing = sorted(g for g, r in latest.items() if r.get("verdict") not in LOCK_STATIC_OK_VERDICTS)
    if source_binding is not None:
        stale = sorted(g for g, r in latest.items() if r.get("source_binding") != source_binding)
        if stale:
            raise ValueError("lock-static source/live-authority binding is absent or stale: %s; re-run preflight" % ", ".join(stale))
    if refusing:
        raise ValueError(
            "lock-static preflight is not clean for HEAD %s: %s. Cure every named "
            "gate and re-run the preflight; the build is not attempted on a tree "
            "the gates refused." % (tree_commit[:12], ", ".join(
                "%s [%s]" % (g, latest[g].get("verdict")) for g in refusing)))


def _adapt_build_release(fn, ctx: RunContext):
    """The build step's `main()` takes no argv parameter and parses sys.argv
    itself, so the invocation is supplied the only way it accepts one.
    --target, not --bump: the runner is cutting a NAMED version, never guessing
    the next one."""
    if not ctx.version:
        raise ValueError("step 8654900a needs --version (the release being cut)")
    # v1.95 Spine B AC3: no clean lock-static row for this tree, no build.
    if ctx.candidate_source_root is not None:
        if ctx.candidate_box is None:
            raise ValueError("explicit candidate source requires a sealed candidate box")
        from lib import release_gate_inputs
        inputs = release_gate_inputs.build_context(
            ctx.vault_root, ctx.release_plan_uid, version_string=ctx.version,
            activation_uid=ctx.activation_uid, source_root=ctx.candidate_source_root)
        require_clean_lock_static(ctx.run_dir, inputs["tree_commit"],
                                  source_binding=inputs["source_binding"])
    else:
        require_clean_lock_static(ctx.run_dir, _tree_head(ctx.vault_root))
    saved = sys.argv
    try:
        # --activation-uid is REQUIRED, not optional. stage6_package_authority
        # refuses a package it cannot attribute — "Deliberately no fallback.
        # There is no 'if we cannot resolve a run, carry on' branch ... a gate a
        # caller can decline is not a gate." Sending only --target left it None
        # and a runner-driven walk could not get through the build step at all.
        #
        # Found by talos-t52's independent rewrite. An adversarial pass had
        # already raised it; I mis-triaged that finding as being about the
        # discarded return value, fixed that half, and left this one. And the
        # flag is absent from the tool's --help because it is parsed by hand
        # from sys.argv, so checking --help nearly made me dismiss a correct
        # report — the help output is not the interface.
        sys.argv = [release_bindings.OPERATOR_TOOLING["build_argv0"],
                    "--target", ctx.version,
                    "--activation-uid", ctx.activation_uid]
        # F1 step 14a: an operator-supplied candidate-lane directory whose sealed
        # archive the build may reuse unchanged when eligible. Never inferred.
        if ctx.candidate_box is not None:
            sys.argv += ["--reuse-candidate-box", str(ctx.candidate_box)]
        if ctx.candidate_source_root is not None:
            sys.argv += ["--candidate-source-root", str(ctx.candidate_source_root)]
        return _exit_code_failure(fn())
    finally:
        sys.argv = saved


def _adapt_freeze_candidate(fn, ctx: RunContext) -> Optional[str]:
    """Supply the freeze step's RUNTIME arguments.

    The declaration names the callable that RECORDS the freeze; this supplies
    the two values a static declaration cannot know, because they do not exist
    until a release is running. That division is the point: an adapter must
    never be where a wrong callable hides, and a declaration must never pretend
    to know a run folder.
    """
    if ctx.candidate is None:
        raise ValueError("the freeze step needs --candidate (the built .zip)")
    return _exit_code_failure(fn([
        "--run-dir", str(ctx.run_dir),
        "--candidate", str(ctx.candidate),
        "--emit",
    ]))


#: step_uid -> how to CALL that step's entry. Keyed by step so the knowledge
#: lives in one readable place; a step with no adapter falls back to a bare
#: `fn()`, which keeps fixture profiles working unchanged.
ADAPTERS: Dict[str, Callable[[Any, RunContext], Any]] = {
    "f9365ede": _adapt_capture_baseline,
    "4262d5fa": _adapt_compare_current,
    "a0f2bea8": _adapt_harness_receipt,
    "8654900a": _adapt_build_release,
    "7de2c49f": _adapt_freeze_candidate,
}


def _args_release_history(ctx: RunContext) -> List[str]:
    """Supply the release-history step's RUNTIME arguments.

    `--release-entry-uid` is REQUIRED by the script and is a per-release fact,
    so the profile's static declaration cannot carry it and must not pretend to
    (the freeze adapter's rule, same reason). Without it the step exits 2 on
    argparse before doing anything.
    """
    if not ctx.release_entry_uid:
        raise ValueError(
            "step 2e9b1db7 needs release_entry_uid, which release plan %s does "
            "not declare" % ctx.release_plan_uid)
    # --registry-path and --executor-agent are NOT optional in practice:
    # the script defaults the registry to a studio-root path that has never
    # been authoritative, and defaults the row's created_by to
    # "unknown-agent". Both defaults write successfully and wrongly, which is
    # this walk's whole failure family. The path comes from the bindings
    # module because the runner may not name a product literal.
    return ["--release-entry-uid", ctx.release_entry_uid,
            "--release-plan-uid", ctx.release_plan_uid,
            "--registry-path",
            str(ctx.vault_root
                / release_bindings.OPERATOR_TOOLING["subsystem_registry_path"]),
            "--executor-agent", ctx.actor]


#: step_uid -> extra argv appended to a BARE-COMMAND entry. The sibling of
#: ADAPTERS for steps declared as a shell command rather than a callable.
#: Both tables exist because both declaration shapes ship in the real profile;
#: neither may silently invoke a step with arguments it does not take.
COMMAND_ARGS: Dict[str, Callable[[RunContext], List[str]]] = {
    "2e9b1db7": _args_release_history,
}


def _record_step(drive, context, step_uid: str) -> Optional[str]:
    """Tell the runtime the step completed, and return a failure reason if it
    could not be recorded.

    A step that RAN but was never recorded is worse than a step that failed:
    nothing downstream becomes eligible, resume has nothing to read, and the
    walk reports success. One helper so the two invocation paths cannot drift
    apart again — which is exactly how the bare-command path came to be missing
    this entirely.
    """
    if context is None:  # a cold walk has no run to drive
        return None
    recorded = drive(context, "step-complete", step_uid,
                     ["--artifact-links", str(context.run_dir)])
    if recorded:
        return "step ran but could not be recorded: %s" % recorded
    return None

def _requires_orchestrator_invoked(ctx: RunContext) -> Optional[str]:
    """The publish step may not be reached until the principal has run the
    orchestrator, because the release scorecard cannot be valid without it.

    WHY THIS IS A GATE AND NOT SOMETHING THE RUNNER DOES ITSELF. The obvious
    "fix" is for this runner to write the orchestrator-invoked event on its own
    during the walk. That would be forgery. That event records, in its
    own author's words, "the moment Mike runs the bare orchestrator" — it is
    stamped `actor: "mike"` and it is counted as a PRINCIPAL INPUT on the
    release scorecard, the instrument that measures how many gestures a release
    costs the human. A machine writing it would inflate the count of human
    gestures with a gesture no human made, in the one number built to keep us
    honest about that. So the runner refuses to pass, and says what to run.

    This is the defect that cost v1.92 its completion, turned into a gate: the
    correct order was written down (LOCK -> BOOTSTRAP -> STEPS -> BUILD ->
    STAGE -> PREFLIGHT -> ORCHESTRATOR -> FIRE) and nothing enforced it, so the
    orchestrator step was skipped, `orchestrator_started_at` stayed null, the
    scorecard was invalid, and the saga could not close. Prose became a gate
    that reads world state.
    """
    # D-9: this used to scan only run_dir/run.jsonl while the scorecard's own
    # reader scans the journal AND the canonical event bus, joined on
    # data.pipeline_run_uid — and that reader's docstring explains why the
    # second store is not optional: "scope_locked has NEVER appeared in a
    # release run journal — not once. It is emitted to the canonical event bus
    # by the lock tool." A gate bound to one store, for a vocabulary that
    # demonstrably writes to both, would refuse forever on any run whose
    # orchestrator event landed on the bus.
    #
    # So it asks the declared reader instead of being a third one.
    orchestrator = _load_tool(
        release_bindings.OPERATOR_TOOLING["orchestrator_module"], TOOLS_DIR)
    if orchestrator is None or not hasattr(orchestrator, "_journal_timestamps"):
        return ("cannot load the release orchestrator to check whether the "
                "orchestrator step has run")
    try:
        identity = orchestrator._identity(ctx.run_dir) or {}
        stamps = orchestrator._journal_timestamps(ctx.run_dir, identity, ctx.vault_root)
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        # SystemExit is NOT an Exception, and _identity raises it by design on a
        # run whose journal names no saga. I fixed exactly this in the execution
        # path (D-5) two hours before writing it again here, which is the whole
        # argument for the guard below rather than for being careful.
        #
        # Fail closed. A gate that crashes on a malformed run is worse than one
        # that refuses: the traceback stops the walk with no cure named, and a
        # caller that caught it would read the crash as "no opinion".
        return ("could not read this run's moments (%s: %s) — refusing rather "
                "than assuming the orchestrator ran"
                % (type(exc).__name__, exc))
    # 3d8d4351 §2: a stamp only counts on a BOOTSTRAPPED run. The abandoned
    # run that became d9025a97 carried a pre-bootstrap orchestrator_invoked
    # row while every step read never-done — the stamp opened the fire gate
    # on a run with no steps to fire. Both ends of the class are cured now:
    # the writer refuses unbootstrapped runs (the orchestrator tool's
    # shared guard), and this reader discounts any stamp that predates the state
    # file's activation — the row may be historical; the gate answers the run
    # as it stands.
    if stamps.get("orchestrator_started_at"):
        state_path = ctx.run_dir / "run.state.json"
        bootstrapped = False
        if state_path.is_file():
            try:
                bootstrapped = bool(str((json.loads(
                    state_path.read_text(encoding="utf-8")) or {}
                ).get("activation_uid") or ""))
            except (OSError, ValueError):
                bootstrapped = False
        if not bootstrapped:
            return ("an orchestrator stamp exists but this run never bootstrapped "
                    "(no activation in run.state.json), so the stamp is pre-bootstrap "
                    "residue, not evidence — the d9025a97 class.\n"
                    "           Bootstrap the run, then run the orchestrator:\n"
                    "               %s"
                    % (release_bindings.OPERATOR_TOOLING["orchestrator_command"] % ctx.release_plan_uid,))
        return None
    return (
        "the orchestrator has not been run for this release, so the release "
        "scorecard cannot be valid and the saga cannot complete.\n"
        "           Run this, then run this command again:\n"
        "               %s" % (release_bindings.OPERATOR_TOOLING[
            "orchestrator_command"] % ctx.release_plan_uid,)
    )


#: step_uid -> a check that must pass before the walk may reach that step.
#: These read world state, never a claim that something happened.
PRECONDITIONS: Dict[str, Callable[[RunContext], Optional[str]]] = {
    "3dd817cb": _requires_orchestrator_invoked,
}


#: What an operator runs for a step the runner will not invoke itself. Flags
#: verified against the tool's own --help, per AC4.
NOT_INVOKED_COMMANDS: Dict[str, str] = {
    "3dd817cb": release_bindings.OPERATOR_TOOLING["publish_command"],
}


#: The one irreversible outward act. Never invoked by this runner, at any flag.
#: It has its own authorization gate and its own TTY confirmation, and routing a
#: fire through a walk would put a second, weaker door on the same room.
NEVER_INVOKED = frozenset({"3dd817cb"})

#: D-6: keying the boundary to a literal uid means a profile that renumbers the
#: publish step, or adds a second one, walks straight past it. The SLOT is the
#: declared structure; the uid is one instance of it. Both are checked, so the
#: guard survives a step being renamed.
PUBLISH_SLOTS = frozenset({"publish-the-artifact"})


def _is_outward_act(step_uid: str, slot: str) -> bool:
    return step_uid in NEVER_INVOKED or slot in PUBLISH_SLOTS


def _resolve_callable(entry: str, base_dir: Path):
    """Resolve a `<path>:<callable>` entry to a live Python callable, or
    None when the entry is not shaped that way or does not resolve — a
    bare command string (most of today's real tool bindings) is reported,
    never guessed at as something to import."""
    if entry.count(":") != 1:
        return None
    script_part, _, callable_name = entry.partition(":")
    script_path = Path(script_part)
    if not script_path.is_absolute():
        script_path = base_dir / script_path
    if not script_path.is_file():
        return None
    module_name = "release_run_dynamic_%s" % abs(hash(str(script_path)))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    # Registering before exec_module avoids the dataclasses/py3.9 load-by-
    # path AttributeError Argus A156 flagged when he declared the binding
    # contract — the same hazard applies to any module loaded this way.
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return getattr(module, callable_name, None)


#: The enforced path for recording that a human gate was satisfied. The
#: standalone `human-signoff` CLI was retired at v1.66; `resume` is the one
#: path that carries the independence checks. Flags verified against the
#: tool's own --help, which is what AC4 exists to keep true.
SIGNOFF_COMMAND = release_bindings.OPERATOR_TOOLING["signoff_command"]


def _drive_runtime(ctx: RunContext, subcommand: str, step_uid: str,
                   extra: Optional[List[str]] = None) -> Optional[str]:
    """Tell the pipeline runtime what this walk just did.

    THE DEFECT THIS CLOSES, found by the first real release this runner ever
    drove: the runner executed a step and never told the runtime. The step
    stayed `declared`, `current_step` stayed None, and only the first step was
    ever eligible — so the doc leg refused with "not eligible in this run" and
    the walk could not pass step one on a real release.

    Worse, the resume this runner is built around reads step state from the
    run's own record, and NOTHING WROTE IT. Every resume test passed because
    the fixtures wrote that state by hand. Only a real release could surface
    this, because only a real release has a runtime holding an opinion.

    A walker that does not advance the run is not a driver. This is the walk's
    half of the contract.
    """
    runtime = TOOLS_DIR / "9e7003b1.py"
    if not runtime.is_file() or not ctx.activation_uid:
        return "cannot reach the pipeline runtime to record %s" % subcommand
    # The runtime stamps every event it writes with its global --actor, default
    # "user". Until 2026-09-04 this walk never forwarded ctx.actor, so a run driven
    # with --actor metis-g119 journaled f9365ede and 2e9b1db7 as actor=user — and
    # the scorecard counts principal gestures BY ACTOR, so an agent's mechanical
    # step read as a human gesture. Measured on the v1.94 run by metis-g119; the
    # steps argus-a169 fired directly carried his actor because he ran the
    # runtime himself. One fact (who acted), two writers, one forwarded.
    cmd = [sys.executable, str(runtime), "--activation-uid", ctx.activation_uid,
           "--actor", ctx.actor, subcommand, step_uid] + list(extra or [])
    result = subprocess.run(cmd, capture_output=True, text=True,
                            cwd=str(ctx.vault_root))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        return "%s %s refused: %s" % (subcommand, step_uid,
                                      detail[-1] if detail else "no detail")
    return None


#: How the walk records itself with the pipeline runtime. Production always
#: uses the real driver; tests may substitute one, and two tests assert that
#: THIS default is the real one and that the walk actually calls it — a
#: tolerant no-op driver is how the original defect hid for a whole cycle.
RUNTIME_DRIVER = _drive_runtime


def _judgment_command(
    executor: Optional[str], entry: str, context: Optional[RunContext] = None
) -> str:
    """What the operator must actually DO and then RUN at a judgment step.

    This used to return "read and perform playbook <uid> as executor class
    'vela'" — a description, not a command. An operator who has done the work
    is then stuck: nothing tells them how to record it, so the walk halts at
    the same step forever. That is the shape this Studio keeps shipping, and
    A155 named it inside Argus's own boot contract: a step that names a tool
    without its exact invocation is the defect.

    With a context the second line is runnable verbatim except for the
    principal's name.
    """
    doing = "perform %s as executor class %r" % (entry, executor)
    if context is None:
        return doing
    if not context.activation_uid:
        # D-8: this used to return the bare description — verbatim the shape
        # this function's own docstring calls the defect — with no warning on
        # the halt line. Measured across the twelve release runs on disk, two
        # are in that state. Say so, rather than quietly becoming the thing
        # AC4 was written to remove.
        return ("%s\n           then record it — but this run names no "
                "activation, so the signoff command cannot be built. Find it in "
                "the run's release-authorization.json or run.state.json, then:\n"
                "               %s" % (doing, SIGNOFF_COMMAND % "<activation-uid>"))
    return "%s\n           then record it and re-run this command:\n               %s" % (
        doing, SIGNOFF_COMMAND % context.activation_uid,
    )


def walk(
    profile: ReleaseProfile,
    base_dir: Optional[Path] = None,
    execute: bool = False,
    context: Optional[RunContext] = None,
    drive=None,
) -> RunOutcome:
    """Walk a profile's steps in declared order, resuming past what is done.

    Without a `context` this behaves exactly as it always has: a cold report
    that halts at the first judgment step and, under `execute`, calls resolvable
    entries with no arguments (which is all a fixture profile needs).

    With a `context` it becomes the resumable runner the one-command release
    needs:

    * a step the run's own `run.state.json` records terminal is SKIPPED, so
      re-running is safe and picks up where the last call stopped — including
      past judgment steps a human has since satisfied;
    * a deterministic step is invoked through its adapter, with the arguments
      it actually takes;
    * a bare-command entry is run as a subprocess from the Studio root, rather
      than being reported and silently not done;
    * a step that raises stops the walk as "failed" — never reported as fine;
    * a pending judgment step halts the walk and names what a human must do;
    * the run's state is re-read before every binding, and the claim policy
      halts BEFORE the done check (DRIFTED context; STALE or POLICY_PENDING
      node), naming the engine's reason and command. Neither policy key
      present means none of this happens.

    The publish step is never invoked here (see NEVER_INVOKED): it owns its own
    authorization and TTY confirmation, and a walk must not become a second,
    weaker door to the same room.
    """
    base_dir = base_dir if base_dir is not None else TOOLS_DIR
    drive = drive if drive is not None else RUNTIME_DRIVER
    actions: List[RunAction] = []
    notice: Optional[str] = None

    def _outcome(status: str, **kw) -> RunOutcome:
        return RunOutcome(status=status, actions=actions, policy_notice=notice, **kw)

    for slot_spec in profile.slots:
        for binding in slot_spec.steps:
            # F1 step 5a (design step5 §6): re-read run.state.json before EVERY
            # binding. The engine rewrites it after each step, so a snapshot
            # taken once at the top walks straight past a halt it wrote since.
            state = _read_run_state(context.run_dir) if context is not None else {}
            if context is not None:
                notice = notice or _policy_notice(state, context.run_dir)
                held = _policy_halt_command(state, binding.step_uid, context.run_dir)
                if held is not None and execute and _pending_policy_exclusion(
                        state, binding.step_uid, context.run_dir):
                    # F1 step 6 (Argus's C3): AUTOMATIC FREEZE PREPARATION. A node
                    # the bound claim policy excludes, whose exclusion row is not
                    # yet on the record, is materialized HERE, through the ONE
                    # engine writer (`apply-policy-skip`), once, under the walk's
                    # own actor — before the walk reaches the freeze door, which
                    # is the "when preparing freeze" §2 names. The writer keeps
                    # every rule it has (prior PASS stays, an unresolved FAIL
                    # blocks, a selected or unqualified instrument refuses, a
                    # retry is NO CHANGE), so what the walk does here is decide
                    # nothing: it asks the writer and reads the projection back.
                    # A dry walk (no --execute) still halts with the command, as
                    # before, and writes nothing.
                    instrument = release_verify.instrument_for_node(binding.step_uid)
                    prepared = (drive(context, "apply-policy-skip", instrument)
                                if instrument else
                                "node %s names no instrument" % binding.step_uid)
                    actions.append(RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=binding.deterministic, executor=binding.executor,
                        description="claim-policy exclusion recorded through the "
                                    "engine writer (automatic freeze preparation)",
                        command="apply-policy-skip %s" % (instrument or "?"),
                        invoked=prepared is None, error=prepared,
                    ))
                    state = _read_run_state(context.run_dir)
                    held = _policy_halt_command(state, binding.step_uid, context.run_dir)
                    if prepared:
                        held = ("automatic freeze preparation refused for %s: %s\n"
                                "           %s" % (instrument or binding.step_uid, prepared,
                                                   held or "(the projection now holds nothing)"))
                if held is not None:
                    action = RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=binding.deterministic,
                        executor=binding.executor, description=binding.description,
                        command=held, invoked=False,
                    )
                    actions.append(action)
                    return _outcome("halted", halted_at=action)
            if (context is not None and binding.step_uid == HARNESS_GATE_NODE
                    and _statuses_of(state).get(binding.step_uid, "") not in TERMINAL_STEP_STATES
                    and _adoption_manifest(context) is not None):
                # F1 §6 / step 13 (the C3 shape, beside the exclusion above): AUTOMATIC
                # ADOPTION PREPARATION. When a per-run candidate-attempts.json sits
                # beside the run's journal and the harness gate is still pending, the
                # walk asks the ONE engine writer (`adopt-candidate-evidence`) once,
                # under its own actor, before the gate runs. The writer keeps every
                # rule it has — the bound policy, the required coverage, the complete
                # scenario checker, independence, a standing PASS or FAIL, a retry as
                # NO CHANGE — so the walk decides nothing: it asks, and the gate then
                # reads the journal as it always has. A dry walk names what it would
                # do and writes nothing; a refusal halts, naming the writer's reason.
                manifest = _adoption_manifest(context)
                if execute:
                    prepared = drive(context, "adopt-candidate-evidence", HARNESS_INSTRUMENT)
                    actions.append(RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=binding.deterministic, executor=binding.executor,
                        description="candidate-only evidence adopted through the engine "
                                    "writer (automatic adoption preparation, F1 §6)",
                        command="adopt-candidate-evidence %s" % HARNESS_INSTRUMENT,
                        invoked=prepared is None, error=prepared,
                    ))
                    if prepared:
                        action = RunAction(
                            step_uid=binding.step_uid, slot=slot_spec.slot,
                            deterministic=binding.deterministic, executor=binding.executor,
                            description=binding.description,
                            command=("automatic adoption preparation refused for %s: %s\n"
                                     "           The manifest %s names the attempts considered; "
                                     "missing, failed, obsolete or nonmatching evidence runs again "
                                     "through the selected path (see the refusal's NEXT line)."
                                     % (HARNESS_INSTRUMENT, prepared, manifest)),
                            invoked=False,
                        )
                        actions.append(action)
                        return _outcome("halted", halted_at=action)
                    state = _read_run_state(context.run_dir)
                else:
                    actions.append(RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=binding.deterministic, executor=binding.executor,
                        description="would adopt candidate-only evidence through the engine "
                                    "writer before the harness gate (dry walk: nothing written)",
                        command="adopt-candidate-evidence %s  # %s is beside the run"
                                % (HARNESS_INSTRUMENT, manifest.name),
                        invoked=False,
                    ))
            status = _statuses_of(state).get(binding.step_uid, "")
            if status in TERMINAL_STEP_STATES:
                actions.append(RunAction(
                    step_uid=binding.step_uid, slot=slot_spec.slot,
                    deterministic=binding.deterministic, executor=binding.executor,
                    description=binding.description,
                    command=binding.entry if binding.deterministic
                    else _judgment_command(binding.executor, binding.entry, context),
                    invoked=False, already_done=True,
                    not_applicable=(status == NOT_APPLICABLE),
                ))
                continue

            precondition = PRECONDITIONS.get(binding.step_uid)
            if precondition is not None and context is not None:
                unmet = precondition(context)
                if unmet:
                    action = RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=binding.deterministic,
                        executor=binding.executor, description=binding.description,
                        command=unmet, invoked=False,
                    )
                    actions.append(action)
                    return _outcome("halted", halted_at=action)

            if binding.deterministic:
                invoked = False
                error: Optional[str] = None
                if execute and not _is_outward_act(binding.step_uid, slot_spec.slot):
                    if context is not None:
                        opened = drive(context, "step-start", binding.step_uid)
                        if opened:
                            error = opened
                    try:
                        if error:
                            raise RuntimeError(error)
                        fn = _resolve_callable(binding.entry, base_dir)
                        if fn is not None:
                            adapter = ADAPTERS.get(binding.step_uid)
                            if adapter is not None and context is not None:
                                failure = adapter(fn, context)
                            else:
                                failure = _exit_code_failure(fn())
                            if failure:
                                error = failure
                            else:
                                invoked = True
                                recorded = _record_step(
                                    drive, context, binding.step_uid)
                                if recorded:
                                    error = recorded
                                    invoked = False
                        elif context is not None and binding.entry.strip():
                            # A bare command string. Reporting it and doing
                            # nothing is how a step silently never runs.
                            #
                            # TWO defects lived here until argus-a160 drove the
                            # first walk that ever REACHED one of these steps
                            # (2e9b1db7 was unreachable behind the profile's
                            # step-order defect, so this branch had never run
                            # against a real release):
                            #
                            #  1. No arguments. Identical to the defect A159
                            #     fixed on the callable path above — fixed
                            #     there, left here, because only the callable
                            #     path had ever executed. COMMAND_ARGS is this
                            #     path's ADAPTERS.
                            #  2. NO RUNTIME RECORDING — the worse one, because
                            #     it fails SILENTLY. The callable path records
                            #     step-complete; this one set invoked=True and
                            #     returned. A bare-command step would run,
                            #     report success, and leave the runtime never
                            #     marking it complete — so nothing downstream
                            #     becomes eligible and resume has nothing to
                            #     read. That is verbatim the class A159 named
                            #     as one of the two defects only a real release
                            #     found; it was fixed on one path of two.
                            command = binding.entry
                            extra = COMMAND_ARGS.get(binding.step_uid)
                            if extra is not None:
                                command = " ".join(
                                    [command]
                                    + [shlex.quote(a) for a in extra(context)])
                            subprocess.run(
                                command, shell=True, check=True,
                                cwd=str(context.vault_root),
                            )
                            invoked = True
                            recorded = _record_step(
                                drive, context, binding.step_uid)
                            if recorded:
                                error = recorded
                                invoked = False
                    except SystemExit as exc:
                        # D-5: `except Exception` does not catch SystemExit, and
                        # an adapted CLI main() exits that way — so a refusing
                        # build tore the whole walk down instead of failing its
                        # step. A zero exit is that tool's success.
                        code = exc.code if exc.code is not None else 0
                        if code not in (0, None):
                            error = "step exited with code %r" % (code,)
                        else:
                            invoked = True
                    except Exception as exc:  # noqa: BLE001 — surfaced, never swallowed
                        error = "%s: %s" % (type(exc).__name__, exc)
                action = RunAction(
                    step_uid=binding.step_uid, slot=slot_spec.slot,
                    deterministic=True, executor=binding.executor,
                    description=binding.description, command=binding.entry,
                    invoked=invoked, error=error,
                )
                actions.append(action)
                if error is not None:
                    return _outcome("failed", failed_at=action)
                if execute and not invoked and context is not None:
                    # F3 (independent verification, 2026-08-26): a pending step
                    # the runner did not invoke must NOT fall through to
                    # "complete". With the publish step pending, an executing
                    # walk previously printed "[complete] every step in this
                    # profile is deterministic" and returned 0 — a green report
                    # over a step that never happened, which is the exact shape
                    # that let v1.92 ship without its scorecard. Reproduced at
                    # the LAST step of the walk, in the tool built to prevent it.
                    halt = RunAction(
                        step_uid=binding.step_uid, slot=slot_spec.slot,
                        deterministic=True, executor=binding.executor,
                        description=binding.description,
                        command=NOT_INVOKED_COMMANDS.get(
                            binding.step_uid,
                            "this step was not invoked by the runner; run its "
                            "entry yourself: %s" % binding.entry),
                        invoked=False,
                    )
                    actions[-1] = halt
                    return _outcome("halted", halted_at=halt)
            else:
                action = RunAction(
                    step_uid=binding.step_uid, slot=slot_spec.slot,
                    deterministic=False, executor=binding.executor,
                    description=binding.description,
                    command=_judgment_command(binding.executor, binding.entry, context),
                    invoked=False,
                )
                actions.append(action)
                return _outcome("halted", halted_at=action)

    # THE COMPLETION VERDICT. `complete` used to mean "the for-loop ended",
    # which is not a fact about the release: with the publish step pending and
    # everything else terminal, a walk printed "complete" and exited 0 for a
    # release whose one irreversible outward act had never happened. Both
    # independent verifiers reproduced it, and the first repair closed only the
    # --execute path, leaving the default dry run still reporting complete.
    #
    # A release is complete when every step is RECORDED terminal. Anything else
    # is `incomplete`, and the operator is told which steps are outstanding.
    # 4.1 (closing review): this was guarded by `if context is not None`, so a
    # context-free walk could still report "complete" over a publish step that
    # was never invoked. Not reachable with the shipped profile, but the claim
    # this makes — "complete is a fact about the release, not about the loop
    # ending" — held only on one path, and a claim that holds on one path is the
    # shape of every defect in this cycle.
    # WITHOUT a context there is no release to be complete ABOUT: no plan, no
    # run, no recorded state. "complete" there means the profile walked to its
    # end, which is what this function's cold-report contract has always said
    # and what the printed line says ("every step in this profile is
    # deterministic"). The closing review flagged the asymmetry and judged it a
    # sharp edge rather than a false report; changing it broke a documented
    # cold-walk contract to chase a claim the cold path never makes.
    if context is not None:
        outstanding = [a for a in actions if not a.already_done]
        if outstanding:
            return _outcome("incomplete")
    return _outcome("complete")


def first_action(profile: ReleaseProfile) -> Optional[RunAction]:
    """The very first action a cold walk reports, from a clean state with
    nothing else run and nothing executed. The runner's cold-start
    property (AC6): computing it has no side effect at all."""
    outcome = walk(profile, execute=False)
    return outcome.actions[0] if outcome.actions else None


def _print_outcome(outcome: RunOutcome) -> None:
    tail = {outcome.halted_at, outcome.failed_at}
    for action in outcome.actions:
        if action in tail:
            continue
        kind = "tool" if action.deterministic else "playbook"
        if action.not_applicable:
            mark = "NOT APPLICABLE (claim policy)"
        elif action.already_done:
            mark = "already done"
        elif action.invoked:
            mark = "RAN"
        else:
            mark = "reported (not invoked)"
        print(f"  [{mark}] {action.step_uid} ({action.slot}, {kind}) — {action.description}")

    if outcome.status == "failed" and outcome.failed_at is not None:
        bad = outcome.failed_at
        print(f"  [FAILED] {bad.step_uid} ({bad.slot}) — {bad.description}")
        print(f"           {bad.error}")
        print(f"           command: {bad.command}")
        return

    if outcome.status == "halted" and outcome.halted_at is not None:
        halt = outcome.halted_at
        print(
            f"  [HALTED] {halt.step_uid} ({halt.slot}) — executor={halt.executor!r}: "
            f"{halt.description}"
        )
        print(f"           command: {halt.command}")
        print()
        print("  NEXT: that step needs a human or a named agent. Do it, then run "
              "this exact command again — completed steps are skipped.")
        return

    if outcome.status == "incomplete":
        outstanding = [a for a in outcome.actions if not a.already_done]
        print("  [INCOMPLETE] %d step(s) are not recorded done — this release "
              "has NOT shipped:" % len(outstanding))
        for a in outstanding:
            print("               %s (%s) — %s" % (a.step_uid, a.slot, a.description))
        print()
        print("  Re-run with --execute to perform the ones the runner can do.")
        return
    if all(a.already_done for a in outcome.actions) and outcome.actions:
        print("  [complete] every step in this release is already done. "
              "Nothing to do.")
    else:
        print("  [complete] every step in this profile is deterministic.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "profile_uid", nargs="?", default=None,
        help="the uid of a type: release-profile vault entry. Omit to auto-discover "
        "the one release-profile entry under vault/files/ — a stranger should not "
        "need to already know a uid to run this cold.",
    )
    parser.add_argument(
        "--vault-path", default=".", help="Studio root (default: current directory)"
    )
    parser.add_argument(
        "--release-plan-uid", default=None,
        help="the release PLAN uid. Supplying it resolves the run folder and "
        "activation from the run's own files, skips steps already recorded "
        "done, and invokes each step with the arguments it actually takes. "
        "Without it this stays a cold, context-free report.",
    )
    parser.add_argument(
        "--version", default=None,
        help="the version being cut (e.g. X.Y.Z) — required only by the build step",
    )
    parser.add_argument(
        "--candidate", default=None,
        help="path to the built .zip — required only by the freeze step",
    )
    parser.add_argument(
        "--candidate-box", default=None,
        help="F1 step 14a: a candidate-lane directory (CANDIDATE-BOX-MANIFEST.json, box/, "
             "candidate-box.zip) whose sealed archive the build step may reuse unchanged "
             "when eligible; the build names any mismatch and builds normally otherwise",
    )
    parser.add_argument("--candidate-source-root", default=None,
                        help="Explicit clean source for sealed candidate reuse; live authority remains at --vault-path")
    parser.add_argument(
        "--actor", default=None,
        help="who is performing this walk (e.g. argus-a160); stamped onto "
             "records the steps write",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually invoke resolvable deterministic steps. Off by default: a cold "
        "walk with no flag reports intent and invokes nothing.",
    )
    parser.add_argument("--recognize-close", type=Path, metavar="RUN_DIR",
                        help="recognize existing publisher closure in this run; never walk or publish")
    parser.add_argument("--dry-run", action="store_true",
                        help="preview --recognize-close without changing the state file")
    args = parser.parse_args(argv)
    if args.candidate_source_root is not None and (
            not args.candidate_source_root.strip() or not args.candidate_box or not args.release_plan_uid):
        parser.error("--candidate-source-root requires a nonblank path, --candidate-box and --release-plan-uid")
    if args.recognize_close is not None:
        result = recognize_release_close(args.recognize_close, dry_run=args.dry_run)
        print(json.dumps(result, indent=2))
        return 0 if result["recognized"] else 1
    vault_root = Path(args.vault_path)

    if args.profile_uid is None:
        candidates = iter_release_profile_uids(vault_root)
        if len(candidates) != 1:
            print(
                f"ERROR: expected exactly one type: release-profile entry to "
                f"auto-discover under {vault_root / 'vault' / 'files'}, found "
                f"{len(candidates)}: {candidates}. Pass profile_uid explicitly.",
                file=sys.stderr,
            )
            return 2
        profile_uid = candidates[0]
    else:
        profile_uid = args.profile_uid

    try:
        # AC5's leaf validation existed only in the test. Production called
        # load_profile with no declared_leaves, so every leaf-validation path
        # the test exercises was dead here: an independent adversarial pass
        # deleted a real leaf from the governing pipeline and AC5+AC6 stayed
        # fully green while AC2 went 11-failed. The profile kept binding a step
        # that was no longer a leaf, and the seam never noticed.
        profile = load_profile(
            vault_root, profile_uid,
            declared_leaves=release_bindings.declared_leaves(vault_root),
        )
    except Exception as exc:  # operational-misuse class, never a release verdict
        print(f"ERROR: cannot load release profile {profile_uid}: {exc}", file=sys.stderr)
        return 2

    context = None
    if args.release_plan_uid:
        try:
            context = resolve_context(
                vault_root, args.release_plan_uid, version=args.version,
                candidate=Path(args.candidate) if args.candidate else None,
                candidate_box=Path(args.candidate_box) if args.candidate_box else None,
                candidate_source_root=Path(args.candidate_source_root) if args.candidate_source_root else None,
                actor=args.actor,
            )
        except Exception as exc:  # operational misuse, never a release verdict
            print(f"ERROR: cannot resolve release plan {args.release_plan_uid}: {exc}",
                  file=sys.stderr)
            return 2

    if context is not None:
        blocked = plan_is_walkable(vault_root, args.release_plan_uid) or \
            run_is_walkable(context.run_dir)
        if blocked:
            print("ERROR: refusing to walk %s — %s. A superseded or closed run "
                  "still carries its old moments, so walking it can find the "
                  "fire gate already satisfied while every step reads as never "
                  "done." % (context.run_dir.name, blocked), file=sys.stderr)
            return 2

    outcome = walk(profile, execute=args.execute, context=context)
    print(f"=== {profile.product} ({profile.uid}) — {outcome.status} ===")
    _print_context(context, outcome, args.execute)
    _print_outcome(outcome)
    return 1 if outcome.status == "failed" else 0


def _print_context(context: Optional[RunContext], outcome: RunOutcome,
                   execute: bool) -> None:
    """The walk's context block. An UNVERIFIABLE claim-policy context never
    halts; its reason is shown here, once (design step5 §6)."""
    if context is None:
        return
    print(f"    plan {context.release_plan_uid} · run {context.run_dir.name} · "
          f"activation {context.activation_uid or '<unresolved>'}")
    if outcome.policy_notice:
        print(f"    claim policy: {outcome.policy_notice}")
    if not execute:
        print("    (dry run — pass --execute to actually invoke pending steps)")


if __name__ == "__main__":
    raise SystemExit(main())
