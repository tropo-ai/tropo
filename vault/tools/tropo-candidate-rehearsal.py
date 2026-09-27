#!/usr/bin/env python3
"""
---
uid: f015ac52dc20
title: candidate-rehearsal — Tool
name: candidate-rehearsal
type: tool
status: active
owner: talos
domain: "F1 §6's candidate trigger. Decides whether a candidate's three-agent rehearsal must run, may reuse an earlier attempt, or cannot run here — and says which, always, in a closed vocabulary that has no silent success and no silent wait. Evaluating that decision never needs an agent host; executing it does, and when the host is absent the answer is ACTION REQUIRED carrying the exact command, never a pass and never a poll."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-candidate-rehearsal.py evaluate --candidate-sha256 <digest> --scenario-version <v>"
script_path: vault/tools/tropo-candidate-rehearsal.py
belt: false
trigger_description: "Before a candidate is adopted by a release, and on every CI candidate build, to decide whether the three-agent rehearsal is owed and whether existing evidence can stand for it."
author: talos-t71
created: '2026-09-12'
created_by: talos-t71
schema_version: 2
governed_by: d5e1b4a3
member_of:
- 8dd772a0
refs:
- f01534a55e2b
- f015f679b22e
- f01548c88bb9
---

tropo-candidate-rehearsal — does this candidate owe a three-agent rehearsal?

WHAT THIS LANDING IS, AND WHAT IT IS NOT (talos-t71, 2026-09-12)
---------------------------------------------------------------
This is F1 §6's TRIGGER and the §5 boundary machinery the trigger has to stand
on. `evaluate` decides whether a rehearsal is owed and never runs an agent.
`execute` (F1 step 11a, talos-t76, 2026-09-13) runs §5's scenario — boot, bus,
late-reply, fresh-context return, retirement, successor — through
`lib/candidate_scenario.py` on a sealed candidate archive, on a host that was
EXPLICITLY enabled; anywhere else it reports ACTION REQUIRED rather than
pretending, and it never writes a release receipt (adoption is step 13's).

That split is deliberate and it is the honest one. Every one of AC6's seven
required counterexamples — invented CI release run, implicit provider
activation, result from another digest, a CI fresh-context PASS reused for a
calendar-required adoption, a stronger retry suppressed, a cancelled child
returning pass, a timeout ignored — is a property of the TRIGGER, decidable
with no agent host at all. Landing them now means AC6 is covered by tests that
can fail, on a machine with no provider, rather than blocked behind a host.

THE VOCABULARY IS CLOSED, BECAUSE §6 FORBIDS THE TWO WAYS OUT
-------------------------------------------------------------
§6: the trigger "either executes the selected scenario or returns a bounded
actionable status, never silent success or silent waiting." So every path out
of this tool ends in one of `STATUSES` and each one names what to do next.
There is no "unknown", no empty return, and no polling loop: a checkpoint that
has not come round yet is PENDING_RETURN with the date, not a sleep.

THE DEVELOPMENT CHECKOUT MAY ORCHESTRATE BUT MAY NOT SUBSTITUTE
---------------------------------------------------------------
§5 says it in one sentence — "the development checkout may orchestrate but
cannot replace the candidate's boot/event/lifecycle tools" — and nothing in
the tree enforced it. It is the most dangerous sentence in the spec, because
breaking it is INVISIBLE: this file lives in `vault/tools/` and runs with
`vault/tools` on `sys.path`; the box's copies sit at identical relative paths
because the builder copies the directory wholesale; and the box arrives with
`vault/00-index*` PURGED, so something must run a rebuild inside it before any
boot can read the vault. That is exactly the moment a well-meaning orchestrator
reaches for the nearest importable tool.

If it does, the failure is well-formed: real processes, real session ids, real
JSONL, evidence that corroborates itself, a qualifying verdict — and a
`release-harness` PASS attesting to code that never shipped.

So `CandidateBox.tool()` is the ONLY way this tool may name a candidate tool.
It resolves the path, refuses anything that is not inside the mutable copy
after symlinks are followed, and records every resolution in an invocation
ledger that goes into the evidence. `plant a dev-tree call and the verdict
flips` is a test, not a hope.

WHY THE PRISTINE AND MUTABLE COPIES ARE SIBLINGS
------------------------------------------------
§5: "Preserve a pristine extraction for hashing and run in a mutable disposable
copy", and orchestrator I/O lives "outside the pristine extraction". The
adapter refuses an output directory inside its fixture root in either
direction, so nesting these under one run root either trips that refusal
(loud, fine) or hashes a tree the agents just mutated (silent, fatal). They are
siblings here and `CandidateBox` asserts it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

STUDIO_ROOT = TOOLS_DIR.parent.parent

#: The scenario contract this tool implements. Evidence is keyed on it, so a
#: change here deliberately invalidates reuse of every earlier attempt.
SCENARIO_VERSION = "f1-three-agent.1"

# ---------------------------------------------------------------------------
# The closed status vocabulary (§6)
# ---------------------------------------------------------------------------

STATUS_EXECUTED = "EXECUTED"
STATUS_REUSED = "REUSED"
STATUS_ACTION_REQUIRED = "ACTION_REQUIRED"
STATUS_PENDING_RETURN = "PENDING_RETURN"
STATUS_UNCLASSIFIED = "UNCLASSIFIED"
STATUS_REFUSED = "REFUSED"

#: Every exit from this tool is one of these. A reader may switch on the set
#: exhaustively; there is no default branch and no absent answer.
STATUSES = (
    STATUS_EXECUTED,
    STATUS_REUSED,
    STATUS_ACTION_REQUIRED,
    STATUS_PENDING_RETURN,
    STATUS_UNCLASSIFIED,
    STATUS_REFUSED,
)

#: A status is "settled" when the candidate owes nothing further right now.
#: ACTION_REQUIRED and PENDING_RETURN are NOT settled — they are open states
#: with a named next action, which is the whole point of §6's sentence.
SETTLED_STATUSES = (STATUS_EXECUTED, STATUS_REUSED)

# Exit codes. Deliberately distinct so CI can branch without parsing prose.
EXIT_SETTLED = 0
EXIT_ACTION_REQUIRED = 3
EXIT_REFUSED = 4
EXIT_PENDING = 5

# ---------------------------------------------------------------------------
# Return coverage (§5 "Return session", §6 calendar rules)
# ---------------------------------------------------------------------------

COVERAGE_FRESH_CONTEXT = "fresh-context"
COVERAGE_CALENDAR = "calendar"
COVERAGES = (COVERAGE_FRESH_CONTEXT, COVERAGE_CALENDAR)

#: §6, and the ordering matters in one direction only: "Stronger calendar
#: evidence may satisfy fresh-context mode on the same bytes/version. A
#: fresh-context PASS cannot fulfill calendar mode." So this is a rank, not a
#: set membership test, and the asymmetry is the rule.
_COVERAGE_RANK = {COVERAGE_FRESH_CONTEXT: 1, COVERAGE_CALENDAR: 2}

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class RehearsalRefusal(Exception):
    """A contract violation. Always REFUSED, never a verdict about agents."""

    def __init__(self, reason: str, message: str, cure: str = "") -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.cure = cure


# ---------------------------------------------------------------------------
# The box boundary — the enforcement §5's sentence never had
# ---------------------------------------------------------------------------


class CandidateBox:
    """The three directories, their roles, and the rule that keeps them apart.

    `pristine` is hashed and never written to. `mutable` is where the candidate's
    own code runs and the agents mutate state. `artifacts` is orchestrator-owned
    output. They are SIBLINGS: the adapter refuses an output directory inside a
    fixture root in either direction, so nesting them either trips that refusal
    or silently hashes a tree the agents already changed.
    """

    def __init__(self, pristine: Path, mutable: Path, artifacts: Path) -> None:
        self.pristine = _require_dir(pristine, "pristine")
        self.mutable = _require_dir(mutable, "mutable")
        self.artifacts = _require_dir(artifacts, "artifacts")
        self._ledger: List[Dict[str, str]] = []
        self._assert_siblings()
        self._refuse_the_real_studio()

    # -- construction guards ------------------------------------------------

    def _assert_siblings(self) -> None:
        named = (("pristine", self.pristine), ("mutable", self.mutable),
                 ("artifacts", self.artifacts))
        for i, (a_name, a) in enumerate(named):
            for b_name, b in named[i + 1:]:
                if a == b or _contains(a, b) or _contains(b, a):
                    raise RehearsalRefusal(
                        "box-layout-nested",
                        f"the {a_name} and {b_name} directories overlap "
                        f"({a} / {b}). They must be siblings.",
                        cure=(
                            "Give each of --pristine, --mutable and --artifacts "
                            "its own directory, none inside another. The agent "
                            "adapter refuses an output directory inside its "
                            "fixture root, and a pristine copy nested under the "
                            "mutable one would be hashed after the agents "
                            "changed it."),
                    )

    def _refuse_the_real_studio(self) -> None:
        """§5: "Refuse the real Studio as a fixture target."

        Checked on the RESOLVED paths in both directions, so neither a symlink
        into the Studio nor a fixture that contains it slips through. This is
        the guard that stops a rehearsal from booting agents into the crew's
        own vault and writing to its lineage.
        """
        real = STUDIO_ROOT.resolve()
        for name, path in (("pristine", self.pristine), ("mutable", self.mutable),
                           ("artifacts", self.artifacts)):
            if path == real or _contains(real, path) or _contains(path, real):
                raise RehearsalRefusal(
                    "real-studio-as-fixture",
                    f"the {name} directory resolves inside this Studio "
                    f"({path}). §5 refuses the real Studio as a fixture "
                    f"target: a rehearsal writes to lineage, memory and the "
                    f"event bus, and those must be the box's, never ours.",
                    cure=(
                        "Extract the candidate somewhere outside "
                        f"{real} — a temporary directory is the normal "
                        "choice — and point --pristine/--mutable/--artifacts "
                        "there."),
                )

    # -- the only door to a candidate tool ---------------------------------

    def tool(self, relative: str) -> Path:
        """Resolve one of the CANDIDATE's tools, or refuse.

        THE WHOLE POINT. `relative` is interpreted against the mutable copy and
        the result is re-resolved and containment-checked, so a `..`, an
        absolute path, or a symlink pointing back at the development checkout
        all refuse here rather than running the wrong code. Every successful
        resolution is recorded, and the ledger travels with the evidence.
        """
        candidate = (self.mutable / relative)
        try:
            resolved = candidate.resolve()
        except OSError as exc:  # pragma: no cover - unresolvable path
            raise RehearsalRefusal(
                "candidate-tool-unresolvable",
                f"cannot resolve {relative!r} inside the candidate: {exc}",
                cure="Check that the candidate box extracted completely.",
            ) from exc

        if not _contains(self.mutable, resolved):
            raise RehearsalRefusal(
                "candidate-tool-outside-box",
                f"{relative!r} resolves to {resolved}, which is outside the "
                f"candidate's mutable copy ({self.mutable}). §5: the "
                f"development checkout may orchestrate but cannot replace the "
                f"candidate's boot/event/lifecycle tools.",
                cure=(
                    "Name a path relative to the candidate box. If the tool is "
                    "genuinely missing from the box, that is a finding about "
                    "the build, not something to work around by reaching for "
                    "this checkout's copy."),
            )
        if not resolved.is_file():
            raise RehearsalRefusal(
                "candidate-tool-missing",
                f"the candidate has no {relative!r} (looked at {resolved}). "
                f"Nothing was run.",
                cure=(
                    "Confirm the candidate built completely. A tool the box "
                    "does not carry cannot be substituted from this checkout."),
            )
        self._ledger.append({"relative": relative, "resolved": str(resolved)})
        return resolved

    @property
    def invocation_ledger(self) -> Tuple[Dict[str, str], ...]:
        """Every candidate tool this run resolved, in order.

        Evidence, not decoration: a checker reading a rehearsal's artifacts can
        confirm that every tool named ran from the box, without re-deriving
        where the box was.
        """
        return tuple(dict(row) for row in self._ledger)


def _contains(parent: Path, child: Path) -> bool:
    """True when `child` is `parent` or sits underneath it, resolved."""
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _require_dir(path: Path, label: str) -> Path:
    resolved = Path(path).resolve()
    if not resolved.is_dir():
        raise RehearsalRefusal(
            "box-directory-missing",
            f"the {label} directory does not exist: {resolved}",
            cure=f"Create it, or point --{label} at the directory you meant.",
        )
    return resolved


# ---------------------------------------------------------------------------
# Attempt reuse (§6)
# ---------------------------------------------------------------------------


def attempt_key(candidate_sha256: str, scenario_version: str,
                required_coverage: str) -> str:
    """§6: "The trigger keys attempt reuse on candidate digest, scenario version
    and effective required return coverage."

    All three, always. Dropping any one of them is a way to reuse evidence that
    answers a different question: another digest is other bytes, another
    scenario version is another contract, and a lower coverage is a weaker
    proof. "No results transfer between different bytes" is the same sentence
    read from the other end.
    """
    _require_sha256(candidate_sha256)
    _require_coverage(required_coverage)
    if not scenario_version.strip():
        raise RehearsalRefusal(
            "scenario-version-empty",
            "the scenario version is empty, so no attempt could be keyed to "
            "the contract it proves.",
            cure=f"Pass --scenario-version (this build implements "
                 f"{SCENARIO_VERSION}).",
        )
    return "|".join((candidate_sha256, scenario_version.strip(), required_coverage))


def evidence_satisfies(required_coverage: str, attempt: Dict[str, Any],
                       candidate_sha256: str, scenario_version: str) -> Tuple[bool, str]:
    """Can this earlier attempt stand for what is required now?

    Returns (yes, why_not). The reasons are the AC6 counterexample list read
    forwards, and each is a separate branch on purpose so a test can remove one
    and watch exactly one verdict move.
    """
    if str(attempt.get("candidate_sha256") or "") != candidate_sha256:
        return False, (
            "it was produced against different bytes "
            f"({str(attempt.get('candidate_sha256') or '(none)')[:12]} vs "
            f"{candidate_sha256[:12]}). §6: no results transfer between "
            "different bytes.")

    if str(attempt.get("scenario_version") or "") != scenario_version:
        return False, (
            f"it proves scenario {attempt.get('scenario_version')!r}, not "
            f"{scenario_version!r} — a different contract.")

    #: F1 step 13: an attempt whose retained artifact is missing, moved or changed
    #: (resolved once by `load_attempts`) is rejected by name here, never silently
    #: dropped and never read by adoption.
    problem = str(attempt.get("artifact_problem") or "").strip()
    if problem:
        return False, f"{problem}. Retained artifacts are the evidence; a reference to nothing is not."

    #: THE TERMINAL STATUS OUTRANKS THE SELF-REPORTED FLAG, and the order of
    #: these two checks is the point. AC6's fault matrix names "cancelled child
    #: returns pass" and "timeout ignored" as required counterexamples, which
    #: means the dangerous attempt is not the one that admits it failed — it is
    #: the one carrying `passed: true` beside a status that says otherwise.
    #: `passed` is a summary somebody wrote; `status` is what the run actually
    #: ended as. A reader that consults the summary first can be lied to by it.
    status = str(attempt.get("status") or "").strip().lower()
    if status and status not in ("completed", "passed"):
        return False, (
            f"it ended as {status!r}, not a completed run. A cancelled or "
            f"timed-out attempt is never a pass, whatever its summary claims.")

    if not attempt.get("passed"):
        return False, "it did not pass."

    if attempt.get("adapter_kind") != "real":
        return False, (
            "it came from a fake adapter. §5: fake adapters exercise "
            "orchestration tests but can never emit qualifying agent-mode "
            "evidence.")

    if attempt.get("incomplete_checkpoint"):
        return False, (
            "it is an unfinished future-date checkpoint. §6: an incomplete "
            "future-date checkpoint cannot fulfill either completed return "
            "claim.")

    got = str(attempt.get("coverage") or "")
    if got not in _COVERAGE_RANK:
        return False, f"its return coverage {got!r} is not one of {COVERAGES}."

    if _COVERAGE_RANK[got] < _COVERAGE_RANK[required_coverage]:
        return False, (
            f"it proves {got} return coverage and {required_coverage} is "
            "required. §6: a fresh-context PASS cannot fulfill calendar mode.")

    return True, ""


def select_reusable(attempts: Sequence[Dict[str, Any]], *, candidate_sha256: str,
                    scenario_version: str, required_coverage: str
                    ) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Pick ONE eligible attempt, and say why each rejected one was rejected.

    §6: "At adoption, select one eligible successful attempt and write one
    receipt" and "A stronger attempt is allowed for identical bytes/version and
    retained alongside the earlier attempt, never suppressed as a duplicate."

    So this SELECTS and never discards: rejected attempts come back as stated
    reasons, and among eligible ones the STRONGEST coverage wins rather than
    the first or the newest. Picking the newest would let a weaker retry
    displace stronger calendar evidence on the same bytes, which is the
    suppression that sentence forbids.
    """
    eligible: List[Dict[str, Any]] = []
    rejected: List[str] = []
    for attempt in attempts:
        ok, why = evidence_satisfies(required_coverage, attempt, candidate_sha256,
                                     scenario_version)
        label = str(attempt.get("attempt_id") or "(unlabelled attempt)")
        if ok:
            eligible.append(attempt)
        else:
            rejected.append(f"{label}: {why}")
    if not eligible:
        return None, rejected
    eligible.sort(
        key=lambda a: (_COVERAGE_RANK.get(str(a.get("coverage")), 0),
                       str(a.get("completed_at") or "")),
        reverse=True,
    )
    return eligible[0], rejected


# ---------------------------------------------------------------------------
# Input modes (§6)
# ---------------------------------------------------------------------------


def classify_mode(release_run_uid: Optional[str], *, box: Optional[CandidateBox] = None
                  ) -> Tuple[str, str]:
    """Planned or unplanned, and never invented.

    §6: an unplanned scheduled candidate "has no plan, activation or run and
    must keep that property. Its report says UNCLASSIFIED ... it may not create
    policy skips or claim a reduced release set."

    The AC6 counterexample this closes is "invented CI release run": the ONLY
    way this tool reports planned mode is a release run uid handed to it by a
    caller that already had one. It never mints, derives or guesses one, which
    is why there is no branch here that constructs a uid.
    """
    if release_run_uid is None or not str(release_run_uid).strip():
        return STATUS_UNCLASSIFIED, (
            "no release run was supplied, so this is an unplanned candidate. "
            "It runs the ordinary baseline gates and may produce candidate-only "
            "evidence; it may not create policy skips or claim a reduced "
            "release set.")
    uid = str(release_run_uid).strip()
    from lib import governed_path  # noqa: PLC0415  (the one home of the uid shape)
    if not governed_path.is_governed_uid_shape(uid):
        raise RehearsalRefusal(
            "release-run-uid-malformed",
            f"--release-run {uid!r} is not a uid. A planned candidate's run "
            f"identity is verified before selection (§6); it is never "
            f"constructed here.",
            cure="Pass the uid of the existing locked release run, or omit "
                 "--release-run entirely for an unplanned candidate.",
        )
    return "PLANNED", f"planned candidate bound to release run {uid}."


# ---------------------------------------------------------------------------
# Calendar checkpoint (§5 return session)
# ---------------------------------------------------------------------------


def checkpoint_state(return_on_or_after: Optional[str], today: date
                     ) -> Tuple[bool, str]:
    """Has the real calendar reached the checkpoint?

    §5: "--return-on-or-after YYYY-MM-DD ... exit PENDING_RETURN, preserve the
    same fixture/artifact manifest, then an explicit later invocation on or
    after that real UTC date starts the return/successor phases. It does not
    sleep a worker for a day."

    `today` is passed in rather than read here so the caller owns the clock —
    and the caller reads the REAL UTC date. That is not a test clock: §5
    forbids one, and the cases exercise this by choosing checkpoint dates
    behind and ahead of the real today, never by moving today.
    """
    if not return_on_or_after:
        return True, ""
    stamp = str(return_on_or_after).strip()
    if not _DATE_RE.match(stamp):
        raise RehearsalRefusal(
            "checkpoint-date-malformed",
            f"--return-on-or-after {stamp!r} is not a YYYY-MM-DD date.",
            cure="Pass a real UTC calendar date, e.g. --return-on-or-after "
                 "2026-09-20.",
        )
    try:
        checkpoint = date(*(int(part) for part in stamp.split("-")))
    except ValueError as exc:
        raise RehearsalRefusal(
            "checkpoint-date-malformed",
            f"--return-on-or-after {stamp!r} is not a real date: {exc}",
            cure="Pass a real UTC calendar date, e.g. --return-on-or-after "
                 "2026-09-20.",
        ) from exc
    if today >= checkpoint:
        return True, f"the checkpoint date {stamp} has been reached."
    return False, (
        f"the checkpoint date {stamp} has not been reached yet (today is "
        f"{today.isoformat()} UTC).")


# ---------------------------------------------------------------------------
# Host availability (§6)
# ---------------------------------------------------------------------------


def host_state(*, allow_execution: bool, executable: Optional[str] = None) -> Tuple[bool, str, Dict[str, Any]]:
    """Is an agent host available AND explicitly enabled?

    Two separate questions, and conflating them is AC6's "implicit provider
    activation" counterexample. §6: "Keep the current CI prohibition on
    automatic agent dispatch until its host configuration/authorization is
    explicitly enabled ... Enabling the provider/host is a deployment decision,
    not inferred from this design."

    So a resolvable binary is NOT permission. `allow_execution` is the operator
    saying yes, and it is checked FIRST — a host that exists but was not
    enabled must not even be probed into life.

    WHICH BINARY: THE ADAPTER'S ORDER (talos-t77, 2026-09-13; f015f753d320, the
    first real run's first finding). The `--executable` option, then
    `TROPO_CODEX_EXECUTABLE`, then PATH — the precedence
    `candidate_agent_adapter.resolve_executable` applies when the orchestrator
    starts the agent. This gate read only the last two, so the first real run
    named its binary on its own command line and was refused before anything
    ran. Existence and the execute bit stay the adapter's to judge at start;
    the detail names which source decided.
    """
    if not allow_execution:
        return False, (
            "agent execution is not enabled for this invocation. A reachable "
            "provider is not authorization: enabling the host is a deployment "
            "decision and is never inferred."
        ), {"reason": "execution-not-enabled"}

    try:
        from lib import candidate_agent_adapter as ada  # noqa: PLC0415
    except ImportError as exc:
        return False, f"the agent adapter could not be imported: {exc}", {
            "reason": "adapter-unimportable"}

    option = (executable or "").strip()
    configured = (os.environ.get(ada.ENV_EXECUTABLE) or "").strip()
    if option:
        found, source = option, "option"
    elif configured:
        found, source = configured, "env"
    else:
        found, source = shutil.which(ada.EXECUTABLE_NAME), "PATH"
    if not found:
        return False, (
            f"no agent executable is configured or on PATH "
            f"({ada.EXECUTABLE_NAME!r})."
        ), {"reason": ada.REASON_ADAPTER_MISSING,
            "env_var": ada.ENV_EXECUTABLE,
            "env_value": configured}
    return True, f"agent execution is enabled and {found} resolves.", {
        "executable": str(found), "executable_source": source}


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------


def decide(*, candidate_sha256: str, scenario_version: str, required_coverage: str,
           attempts: Sequence[Dict[str, Any]], release_run_uid: Optional[str],
           return_on_or_after: Optional[str], allow_execution: bool,
           today: date) -> Dict[str, Any]:
    """The whole trigger, as data. No I/O, no agents, no clock of its own.

    Returns a report whose `status` is always one of STATUSES. Kept pure so the
    seven AC6 counterexamples are unit-testable on a machine with no provider,
    which is what makes them tests that can actually fail rather than tests
    that skip.
    """
    _require_sha256(candidate_sha256)
    _require_coverage(required_coverage)

    mode, mode_note = classify_mode(release_run_uid)
    report: Dict[str, Any] = {
        "schema_version": 1,
        "scenario_version": scenario_version,
        "candidate_sha256": candidate_sha256,
        "required_coverage": required_coverage,
        "mode": mode,
        "mode_note": mode_note,
        "attempt_key": attempt_key(candidate_sha256, scenario_version,
                                   required_coverage),
        "evaluated_at": _now_iso(),
    }

    reusable, rejected = select_reusable(
        attempts, candidate_sha256=candidate_sha256,
        scenario_version=scenario_version, required_coverage=required_coverage)
    report["rejected_attempts"] = rejected

    if reusable is not None:
        report["status"] = STATUS_REUSED
        report["attempt_id"] = reusable.get("attempt_id")
        report["coverage_proved"] = reusable.get("coverage")
        report["next_action"] = (
            "Nothing to run. This candidate already has a passing rehearsal "
            "on these exact bytes at this scenario version, with return "
            "coverage at or above what is required.")
        return report

    reached, checkpoint_note = checkpoint_state(return_on_or_after, today)
    if not reached:
        report["status"] = STATUS_PENDING_RETURN
        report["checkpoint_note"] = checkpoint_note
        report["return_on_or_after"] = return_on_or_after
        report["next_action"] = (
            f"Preserve this fixture and artifact manifest, and run this exact "
            f"command again on or after {return_on_or_after} (UTC). Nothing "
            f"sleeps and nothing polls; the checkpoint is a date, not a wait.")
        return report

    available, host_note, host_detail = host_state(allow_execution=allow_execution)
    report["host_note"] = host_note
    report["host_detail"] = host_detail
    if not available:
        report["status"] = STATUS_ACTION_REQUIRED
        report["next_action"] = _action_required_next(host_detail, report)
        return report

    #: `evaluate` decides; it never runs an agent. Reporting ACTION REQUIRED
    #: here is the honest answer: the trigger has decided the rehearsal is owed
    #: and nothing has run. It is deliberately NOT a pass, and the status
    #: vocabulary has no "would have run" member. The run is the `execute`
    #: verb's, on the sealed archive, and it is named here so the next action
    #: is one command and not a search.
    report["status"] = STATUS_ACTION_REQUIRED
    report["next_action"] = (
        "The trigger says this candidate owes a rehearsal and the host is "
        "available. Run it on the sealed archive: python3 vault/tools/"
        "tropo-candidate-rehearsal.py execute --candidate-archive "
        "<candidate-box.zip> --candidate-sha256 "
        f"{candidate_sha256} --fixture-root <an empty directory outside this "
        f"Studio> --required-coverage {required_coverage} --model <model> "
        "--allow-execution. Nothing has run from this evaluation: no evidence "
        "was produced and none is claimed.")
    report["host_available_rehearsal_owed"] = True
    return report


def _action_required_next(host_detail: Dict[str, Any], report: Dict[str, Any]) -> str:
    reason = str(host_detail.get("reason") or "")
    if reason == "execution-not-enabled":
        return (
            "Re-run with --allow-execution once the host is authorized for "
            "agent dispatch. Until then this candidate's rehearsal is owed and "
            "unrun — which is a recorded state, not a failure and not a pass.")
    env_var = host_detail.get("env_var")
    if env_var:
        return (
            f"Point the adapter at an agent binary and re-run this exact "
            f"command: export {env_var}=/full/path/to/codex. On a Mac running "
            f"Codex desktop the CLI is usually at "
            f"~/.codex/plugins/.plugin-appserver/codex; confirm with "
            f"`<that path> --version` first.")
    return (
        "Resolve the adapter problem named above, then re-run this exact "
        "command.")


# ---------------------------------------------------------------------------
# Small guards
# ---------------------------------------------------------------------------


def _require_sha256(value: str) -> None:
    if not _SHA256_RE.match(str(value or "")):
        raise RehearsalRefusal(
            "candidate-digest-malformed",
            f"--candidate-sha256 {value!r} is not a 64-character lowercase "
            f"hex digest. The digest is how evidence is bound to bytes, so a "
            f"malformed one is refused rather than normalised.",
            cure="Pass the candidate's real sha256, e.g. from "
                 "`shasum -a 256 <candidate>`.",
        )


def _require_coverage(value: str) -> None:
    if value not in COVERAGES:
        raise RehearsalRefusal(
            "coverage-unknown",
            f"required coverage {value!r} is not one of {COVERAGES}.",
            cure=f"Pass --required-coverage {COVERAGE_FRESH_CONTEXT} or "
                 f"--required-coverage {COVERAGE_CALENDAR}.",
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_of_tree(root: Path) -> str:
    """A stable digest of the pristine extraction.

    Sorted relative paths and their bytes, so two extractions of the same
    candidate agree regardless of walk order or filesystem.
    """
    digest = hashlib.sha256()
    root = Path(root).resolve()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# The scenario record — §5's "versioned schema" — and the checker that reads it
# (F1 step 11c, built ahead of the orchestrator on Argus's step 13 decision 3:
# "Refuse qualifying adoption until the complete current scenario checker
# passes all required stages … Implement and test the seam now")
# ---------------------------------------------------------------------------

#: Written by the orchestrator beside the adapter's per-role results, under the
#: attempt's artifacts directory. §5: "Aggregate scenario results under the
#: existing run artifacts with a versioned schema … These files are evidence
#: under the current run, not another governed artifact type."
SCENARIO_RECORD_NAME = "scenario-record.json"
SCENARIO_RECORD_SCHEMA_VERSION = 1

#: §5's stages, in the order the scenario runs them and in the ADAPTER'S spelling
#: (candidate_agent_adapter.STAGES — one vocabulary, asserted equal by the tests):
#: §5's "Return session" is the fresh-context-return request, and "Retirement"
#: is the retirement request plus the successor's fresh-process boot. Every one
#: must carry a verdict and every verdict must be "pass" before the record can
#: stand for the instrument: "Only the existing receipt writer may summarize them
#: as release-harness agent-mode PASS after the checker validates every required
#: stage."
SCENARIO_STAGES = ("boot", "bus", "late-reply", "fresh-context-return", "retirement", "successor")

#: §5's closing sentence, one required field per clause, in its order. Thirteen.
#: Absence of any one is a shape refusal before anything is read: a record that
#: cannot say which run, which bytes, which contract, which adapter, where it
#: ran, when, how each stage ended, which messages, which files, what was seen
#: versus said, what timed out, and what it concluded, is not evidence.
SCENARIO_RECORD_FIELDS = (
    "schema_version",   # a versioned schema
    "execution",        # execution provenance: the runner's canonical principal uid and label (Argus, 727)
    "release_run_uid",  # run identity (null for an unplanned candidate — never invented)
    "candidate_sha256", # candidate identity
    "scenario_version", # scenario version
    "adapter",          # model/adapter labels
    "workspace",        # workspace isolation evidence
    "times",            # real execution times and requested return date
    "stages",           # per-stage outcomes
    "bus_ring",         # request and reply IDs
    "artifacts",        # transcript/report/lineage/handoff paths and hashes
    "observation",      # observed-versus-reported distinction
    "bounds",           # timeout/late results
    "outcome",          # final verdict, with the return coverage it proved
)
ARTIFACT_KINDS = ("transcript", "report", "lineage", "handoff", "agent-result")
#: The four artifact kinds every scenario leaves behind; agent-result rows are
#: required per stage on top of these.
REQUIRED_ARTIFACT_KINDS = ("transcript", "report", "lineage", "handoff")
#: §5's two coverage labels, exactly as the evidence spells them ("Label this
#: coverage fresh-context-return, never calendar-day-two").
RETURN_COVERAGE_LABELS = ("fresh-context-return", "calendar-return")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _parse_timestamp(value: Any) -> Optional[datetime]:
    """A real UTC timestamp or None. Accepts the studio's `…Z` form and ISO offsets."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def load_scenario_record(evidence_dir: Path) -> Dict[str, Any]:
    """The record an attempt's evidence directory carries, or a refusal that says why not."""
    path = Path(evidence_dir) / SCENARIO_RECORD_NAME
    if not path.is_file():
        raise RehearsalRefusal(
            "scenario-record-missing",
            f"{path} does not exist; this evidence directory carries no scenario record, "
            f"so no stage can be validated and nothing here can stand for the instrument.",
            cure="Run the scenario through tropo-candidate-rehearsal.py; the orchestrator writes "
                 f"{SCENARIO_RECORD_NAME} beside the agent results.",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RehearsalRefusal(
            "scenario-record-unreadable",
            f"{path} is not valid JSON ({exc}); nothing in it can be validated.",
            cure="Re-run the scenario; a record is written whole or not at all.",
        ) from exc
    if not isinstance(data, dict):
        raise RehearsalRefusal(
            "scenario-record-shape",
            f"{path} holds a {type(data).__name__}, not a record.",
            cure="Re-run the scenario.",
        )
    return data


def _relative_artifact(evidence_dir: Path, rel: str) -> Optional[Path]:
    """The artifact's path under the evidence directory, or None when it escapes it."""
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        return None
    root = Path(evidence_dir).resolve()
    target = (root / rel).resolve()
    if root not in target.parents:
        return None
    return target


def _ring_problems(ring: Any) -> List[str]:
    """§5's bus stage as a RING of three distinct identities, not three rows."""
    problems: List[str] = []
    if not isinstance(ring, list) or len(ring) != 3:
        return ["bus_ring does not hold exactly three requests — three identities, one ring (§5)"]
    senders: List[str] = []
    recipients: List[str] = []
    seen: Dict[str, set] = {"request_id": set(), "reply_id": set(), "challenge": set()}
    for index, hop in enumerate(ring):
        if not isinstance(hop, dict):
            problems.append(f"bus_ring[{index}] is not a mapping")
            continue
        for key in ("request_id", "reply_id", "sender", "recipient", "challenge"):
            if not str(hop.get(key) or "").strip():
                problems.append(f"bus_ring[{index}].{key} is empty")
        sender, recipient = str(hop.get("sender") or ""), str(hop.get("recipient") or "")
        if sender and sender == recipient:
            problems.append(f"bus_ring[{index}] is addressed to its own sender")
        if hop.get("reply_final") is not True:
            problems.append(f"bus_ring[{index}].reply_final is not true; final:false does not satisfy the ring (§5)")
        for key in seen:
            value = str(hop.get(key) or "")
            if value and value in seen[key]:
                problems.append(f"bus_ring[{index}].{key} {value!r} is duplicated; duplicate ids do not satisfy the ring")
            seen[key].add(value)
        senders.append(sender)
        recipients.append(recipient)
    if len(set(senders)) != 3 or sorted(senders) != sorted(recipients):
        problems.append(
            f"bus_ring is not a ring of three distinct identities (senders {sorted(set(senders))}, "
            f"recipients {sorted(set(recipients))}); §5: all three originate a request and each addressed "
            f"recipient answers — the same pair three times is one conversation, not a ring")
    return problems


def _workspace_problems(workspace: Any, evidence_dir: Path) -> List[str]:
    """Workspace isolation, RE-DERIVED from the retained directories — never read off a boolean."""
    problems: List[str] = []
    if not isinstance(workspace, dict):
        return ["workspace is not a mapping"]
    paths: Dict[str, Optional[Path]] = {}
    for key in ("pristine", "mutable", "artifacts"):
        raw = str(workspace.get(key) or "").strip()
        if not raw:
            problems.append(f"workspace.{key} is empty")
            paths[key] = None
            continue
        path = Path(raw)
        if not path.is_dir():
            problems.append(f"workspace.{key} {raw} is not a retained directory on this machine: "
                            f"unavailable, not verified — isolation cannot be shown from a path that is not there")
            paths[key] = None
            continue
        paths[key] = path.resolve()
    artifacts = paths.get("artifacts")
    if artifacts is not None and artifacts != Path(evidence_dir).resolve():
        problems.append(f"workspace.artifacts {artifacts} is not this evidence directory {Path(evidence_dir).resolve()}")
    present = [(k, p) for k, p in paths.items() if p is not None]
    if len(present) == 3:
        nested = [f"{a}/{b}" for i, (a, pa) in enumerate(present) for (b, pb) in present[i + 1:]
                  if pa == pb or _contains(pa, pb) or _contains(pb, pa)]
        if nested:
            problems.append(f"workspace directories overlap ({', '.join(nested)}); pristine, mutable and "
                            f"artifacts must be siblings (§5) — the recorded siblings flag is not evidence")
        elif workspace.get("siblings") is not True:
            problems.append("workspace.siblings is not recorded true although the directories are siblings; "
                            "the record must state what the orchestrator verified")
        real = STUDIO_ROOT.resolve()
        touching = [k for k, p in present if p == real or _contains(real, p) or _contains(p, real)]
        if touching:
            problems.append(f"workspace.{', '.join(touching)} lies inside or around this Studio ({real}); "
                            f"§5 refuses the real Studio as a fixture target — the recorded flag is not evidence")
        elif workspace.get("real_studio_refused") is not True:
            problems.append("workspace.real_studio_refused is not recorded true; the record must state what the "
                            "orchestrator verified")
    pristine = paths.get("pristine")
    recorded_hash = str(workspace.get("pristine_sha256") or "")
    if not _HEX64.match(recorded_hash):
        problems.append("workspace.pristine_sha256 is not a sha256; the pristine extraction was not hashed")
    elif pristine is not None:
        actual = sha256_of_tree(pristine)
        if actual != recorded_hash:
            problems.append(f"the retained pristine extraction at {pristine} hashes to {actual[:12]}, not the "
                            f"recorded {recorded_hash[:12]}; the candidate bytes the scenario ran were not these")
    return problems


def check_scenario_record(record: Any, evidence_dir: Path, *, candidate_sha256: str,
                          scenario_version: str, now: Optional[datetime] = None) -> List[str]:
    """Every STRUCTURAL reason this record cannot stand for a release-harness PASS; empty
    means the record is whole and consistent with what is retained on disk.

    THE STRUCTURAL CHECKER, NOT QUALIFICATION (Argus, step 13 review, event 720: "a
    useful structural validator, but not yet the complete stage checker"). It reads what
    a run left on disk and compares it to §5 — bytes, contract, real adapter, a sibling
    workspace re-derived from retained directories and a re-hashed pristine extraction,
    real times, five passing stages, a ring of three DISTINCT identities, an adapter
    result behind every stage for every role that the adapter's own reader
    (`load_result`) re-derives and corroborates against its retained stream and final
    output, every named artifact present with its hash, something observed as well as
    reported, no timeout and no late reply, and a calendar return bounded by the recorded
    execution and by now. Each rule is its own sentence so a test can remove one thing
    and watch exactly one problem appear.

    An empty list here AUTHORIZES NOTHING. Qualification is `verify_scenario_evidence`,
    which today names its own unavailability; adoption refuses on either.
    """
    from lib import candidate_agent_adapter as _adapter  # noqa: PLC0415

    problems: List[str] = []
    if not isinstance(record, dict):
        return [f"the scenario record is a {type(record).__name__}, not a mapping"]
    missing = [field for field in SCENARIO_RECORD_FIELDS if field not in record]
    if missing:
        return [f"the scenario record is missing {', '.join(missing)}; §5's schema has "
                f"{len(SCENARIO_RECORD_FIELDS)} required fields and nothing is readable without them"]
    now = now or datetime.now(timezone.utc)
    evidence_dir = Path(evidence_dir)

    if record["schema_version"] != SCENARIO_RECORD_SCHEMA_VERSION:
        problems.append(f"schema_version {record['schema_version']!r} is not "
                        f"{SCENARIO_RECORD_SCHEMA_VERSION}; another schema is another contract")
    if str(record["candidate_sha256"]) != candidate_sha256:
        problems.append(f"the record covers bytes {str(record['candidate_sha256'])[:12]}, not "
                        f"{candidate_sha256[:12]}; no results transfer between different bytes (§6)")
    if str(record["scenario_version"]) != scenario_version:
        problems.append(f"the record proves scenario {record['scenario_version']!r}, not "
                        f"{scenario_version!r} — a different contract")
    run_uid = record["release_run_uid"]
    if run_uid is not None and not (isinstance(run_uid, str) and run_uid.strip()):
        problems.append("release_run_uid must be a run uid or null (an unplanned candidate never invents one)")

    adapter = record["adapter"]
    if not isinstance(adapter, dict):
        problems.append("adapter is not a mapping")
    else:
        if adapter.get("kind") != _adapter.ADAPTER_KIND_REAL:
            problems.append(f"adapter.kind is {adapter.get('kind')!r}, not 'real' — a fake adapter can "
                            f"never emit qualifying agent-mode evidence (§5)")
        for key in ("class", "model"):
            if not str(adapter.get(key) or "").strip():
                problems.append(f"adapter.{key} is empty; the model and adapter are recorded, never assumed")

    execution = record["execution"]
    if not isinstance(execution, dict):
        problems.append("execution is not a mapping; the original executor is unbound (727)")
    else:
        uid = str(execution.get("executor_principal_uid") or "").strip()
        if not _PRINCIPAL_UID_RE.match(uid):
            problems.append(f"execution.executor_principal_uid {uid!r} is not a canonical principal uid; the "
                            f"original executor is unbound (727)")
        if not str(execution.get("executor") or "").strip():
            problems.append("execution.executor is empty; the original executor's label is not preserved")

    problems.extend(_workspace_problems(record["workspace"], evidence_dir))

    times = record["times"]
    started = completed = None
    requested = None
    if not isinstance(times, dict):
        problems.append("times is not a mapping")
        times = {}
    else:
        started = _parse_timestamp(times.get("started_at"))
        completed = _parse_timestamp(times.get("completed_at"))
        if started is None or completed is None:
            problems.append("times.started_at / times.completed_at are not real UTC timestamps")
        else:
            if completed < started:
                problems.append("times.completed_at precedes times.started_at")
            if completed > now:
                problems.append("times.completed_at is in the future — no test clock, no backdated event (§5)")
        requested = times.get("requested_return_date")
        if requested is not None and not _DATE_RE.match(str(requested)):
            problems.append("times.requested_return_date is not YYYY-MM-DD")
            requested = None

    stages = record["stages"]
    if not isinstance(stages, dict):
        problems.append("stages is not a mapping")
        stages = {}
    else:
        for stage in SCENARIO_STAGES:
            outcome = stages.get(stage)
            if not isinstance(outcome, dict) or "verdict" not in outcome:
                problems.append(f"stage {stage!r} records no verdict")
            elif outcome["verdict"] != "pass":
                problems.append(f"stage {stage!r} ended {outcome['verdict']!r}; every required stage must pass")
        unknown = sorted(set(stages) - set(SCENARIO_STAGES))
        if unknown:
            problems.append(f"unknown stage(s) {', '.join(unknown)}; §5 names exactly {', '.join(SCENARIO_STAGES)}")

    ring = record["bus_ring"]
    ring_problems = _ring_problems(ring)
    problems.extend(ring_problems)
    #: The ring-versus-roles comparison is asked only of a well-formed ring; a broken
    #: ring is one defect with one sentence above, never two.
    ring_identities = (sorted({str(h.get("sender") or "") for h in ring if isinstance(h, dict)})
                       if isinstance(ring, list) and not ring_problems else [])

    artifacts = record["artifacts"]
    stages_with_results: set = set()
    roles_with_results: set = set()
    if not isinstance(artifacts, list) or not artifacts:
        problems.append("artifacts is empty; a scenario that left no transcript, report, lineage or handoff proved nothing")
    else:
        kinds_seen: set = set()
        for index, artifact in enumerate(artifacts):
            if not isinstance(artifact, dict):
                problems.append(f"artifacts[{index}] is not a mapping")
                continue
            kind = str(artifact.get("kind") or "")
            rel = str(artifact.get("path") or "")
            if kind not in ARTIFACT_KINDS:
                problems.append(f"artifacts[{index}].kind {kind!r} is not one of {', '.join(ARTIFACT_KINDS)}")
            #: Recorded is recorded: the "no <kind> artifact" and "no agent result behind
            #: stage" rules are about what the record LISTS. A listed file that is missing
            #: or changed is one defect with one sentence below, never two.
            kinds_seen.add(kind)
            if kind == "agent-result":
                stage = str(artifact.get("stage") or "")
                if stage not in SCENARIO_STAGES:
                    problems.append(f"agent result {rel!r} names stage {stage!r}, not one of {', '.join(SCENARIO_STAGES)}")
                else:
                    stages_with_results.add(stage)
                if str(artifact.get("role") or "").strip():
                    roles_with_results.add(str(artifact.get("role")).strip())
            target = _relative_artifact(evidence_dir, rel)
            if target is None:
                problems.append(f"artifacts[{index}].path {rel!r} is not a path under the evidence directory")
                continue
            if not target.is_file():
                problems.append(f"artifact {rel!r} is missing from the evidence directory (moved or deleted)")
                continue
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            if actual != str(artifact.get("sha256") or ""):
                problems.append(f"artifact {rel!r} hashes to {actual[:12]}, not the recorded "
                                f"{str(artifact.get('sha256') or '')[:12] or '(none)'}; it changed after the record")
                continue
            if kind == "agent-result":
                #: THE ADAPTER'S OWN READER (Argus, 720: "use the adapter's retained-stream/result
                #: verifier rather than only qualification_gaps_from_record over caller-written
                #: counts"): load_result re-derives the verdict from the recorded fields AND
                #: corroborates them against the retained events.jsonl and last-message.txt
                #: beside the file. A count somebody typed does not survive it.
                try:
                    loaded = _adapter.load_result(str(target))
                except Exception as exc:  # noqa: BLE001 — an unreadable result is a named problem
                    problems.append(f"agent result {rel!r} cannot be read by the adapter: {exc}")
                    continue
                gaps = list(loaded.get("qualification_gaps") or [])
                if gaps:
                    problems.append(f"agent result {rel!r} does not qualify: {', '.join(gaps)}")
                for key in ("role", "stage"):
                    claimed = str(artifact.get(key) or "").strip()
                    recorded = str(loaded.get(key) or "").strip()
                    if claimed and recorded and claimed != recorded:
                        problems.append(f"agent result {rel!r} is listed as {key} {claimed!r} but records {recorded!r}")
        for kind in REQUIRED_ARTIFACT_KINDS:
            if kind not in kinds_seen:
                problems.append(f"no {kind} artifact is recorded")
        for stage in SCENARIO_STAGES:
            if stage not in stages_with_results:
                problems.append(f"stage {stage!r} has no agent result recorded behind it; a stage verdict "
                                f"without an adapter record is a claim")
        if len(roles_with_results) < 3:
            problems.append(f"agent results cover {len(roles_with_results)} distinct role(s) "
                            f"({', '.join(sorted(roles_with_results)) or 'none'}); §5 runs three distinct "
                            f"identities and each must leave its own results")
        elif ring_identities and sorted(roles_with_results) != ring_identities:
            problems.append(f"the ring's identities {ring_identities} are not the roles that left agent "
                            f"results {sorted(roles_with_results)}; the bus was not exercised by the agents "
                            f"that ran")

    observation = record["observation"]
    if not isinstance(observation, dict) or not isinstance(observation.get("observed"), list) \
            or not isinstance(observation.get("reported_only"), list):
        problems.append("observation must carry the lists `observed` and `reported_only`; "
                        "the distinction is the evidence (§5)")
    elif not observation["observed"] and not observation["reported_only"]:
        problems.append("observation distinguishes nothing: both lists are empty")

    bounds = record["bounds"]
    if not isinstance(bounds, dict):
        problems.append("bounds is not a mapping")
    else:
        timeout = bounds.get("timeout_seconds")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            problems.append("bounds.timeout_seconds is not a positive number; the scenario ran under no bound")
        if bounds.get("timed_out") is True:
            problems.append("the scenario timed out; a timeout is never a pass (AC6: 'timeout ignored')")
        late = bounds.get("late_replies")
        if not isinstance(late, list):
            problems.append("bounds.late_replies is not a list")
        elif late:
            problems.append(f"{len(late)} late reply(ies) are recorded; late evidence requires an explicit "
                            f"rerun and cannot flip a completed report (§5)")

    outcome = record["outcome"]
    if not isinstance(outcome, dict):
        problems.append("outcome is not a mapping")
    else:
        if outcome.get("verdict") != "pass":
            problems.append(f"the final verdict is {outcome.get('verdict')!r}")
        coverage = outcome.get("return_coverage")
        if coverage not in RETURN_COVERAGE_LABELS:
            problems.append(f"outcome.return_coverage {coverage!r} is not one of {', '.join(RETURN_COVERAGE_LABELS)}")
        else:
            return_stage = stages.get("fresh-context-return") if isinstance(stages, dict) else None
            if not (isinstance(return_stage, dict) and return_stage.get("fresh_context") is True):
                problems.append("the fresh-context-return stage does not record fresh_context: true; both coverages "
                                "require a successful fresh context (§5)")
            if coverage == "calendar-return":
                actual = _parse_timestamp(times.get("actual_return_at")) if isinstance(times, dict) else None
                if requested is None:
                    problems.append("calendar-return is claimed with no requested_return_date")
                elif actual is None:
                    problems.append("calendar-return is claimed with no real times.actual_return_at")
                else:
                    #: THE REAL RETURN IS BOUNDED BY THE RECORDED EXECUTION AND BY NOW (Argus,
                    #: 720: a 2099 checkpoint "becomes a false qualification"). A return that
                    #: happened after the run completed, or after this moment, did not happen
                    #: inside the evidence that claims it.
                    if actual > now:
                        problems.append("times.actual_return_at is in the future; a return that has not "
                                        "happened cannot have been observed")
                    if completed is not None and actual > completed:
                        problems.append("times.actual_return_at is after times.completed_at; the return is not "
                                        "inside the recorded execution")
                    if started is not None and actual < started:
                        problems.append("times.actual_return_at precedes times.started_at")
                    if actual.date() < date.fromisoformat(str(requested)):
                        problems.append(f"the real return {actual.date().isoformat()} precedes the requested "
                                        f"checkpoint {requested}; an incomplete future-date checkpoint fulfils "
                                        f"nothing (§5/§6)")
                    if completed is not None and date.fromisoformat(str(requested)) > completed.date():
                        problems.append(f"the requested checkpoint {requested} is after the recorded completion "
                                        f"{completed.date().isoformat()}; the run ended before its own checkpoint")
    return problems


#: F1 step 11c's QUALIFYING verifier: lib/candidate_scenario.verify_stages, built together
#: with the orchestrator (Argus, step 13 review, event 720). It reads every stage from
#: facts — the adapter's retained streams per turn (send, reply, drain; Argus, 725), the
#: Studio identity, the activation runs and lineage, the ring through the candidate's own
#: answered-state reader, the late hop with its held and released drains, the once-only
#: retirement of the CAPTURED generation and its letter, the successor's fresh birth,
#: recovered challenge and retained retirement audit — and names every absence. While it was not built
#: this flag was False and adoption refused by name; it is True now, so a record whose
#: facts all verify qualifies. A fixture that satisfies it is a test input, never
#: acceptance: the first real run on an enabled host is the encounter.
QUALIFYING_VERIFIER_AVAILABLE = True


def verify_scenario_evidence(record: Any, evidence_dir: Path, *, candidate_sha256: str,
                             scenario_version: str, now: Optional[datetime] = None) -> List[str]:
    """Every reason this evidence does not QUALIFY as a release-harness PASS.

    Structural problems first, in the structural checker's words. A record that is
    whole then meets the qualifying verifier (`lib.candidate_scenario.verify_stages`),
    whose named problems refuse next. An empty structural list must never authorize
    adoption (Argus, 720): only when the stage facts also verify, and the verifier is
    declared available, does this return an empty list — what the stages actually proved.
    """
    problems = check_scenario_record(record, evidence_dir, candidate_sha256=candidate_sha256,
                                     scenario_version=scenario_version, now=now)
    if problems:
        return problems
    #: The stage facts (F1 step 11c, lib/candidate_scenario.verify_stages): the adapter's own
    #: reading of every retained result, the candidate's own answered-state reader over the
    #: box's events for the ring and the late drain, the box's lineage and letter for the
    #: retirement and the successor's recovery. Named problems refuse before the flag is
    #: consulted, so a whole-but-false record never reads as "merely unavailable".
    from lib import candidate_scenario as _scenario  # noqa: PLC0415
    stage_problems = _scenario.verify_stages(record, Path(evidence_dir), now=now)
    if stage_problems:
        return stage_problems
    if not QUALIFYING_VERIFIER_AVAILABLE:
        return [f"actual stage verification for {scenario_version} is not available in this build: the "
                f"record is structurally whole, and that is not qualification (F1 §5). The verifier that reads "
                f"the adapter's retained streams per turn, the candidate's answered-state reader for "
                f"the ring, the late drain, and the retirement/lineage facts is step 11's, built with the "
                f"orchestrator; until it lands, no receipt is written on schema facts."]
    return []


# ---------------------------------------------------------------------------
# execute — §5's scenario on a sealed candidate archive (F1 step 11a/b)
# ---------------------------------------------------------------------------


def _unpack_archive(archive: Path, into: Path) -> None:
    """Unpack the sealed candidate archive member by member; a member that would land
    outside `into` refuses — an archive that escapes its box is not a box."""
    import zipfile  # noqa: PLC0415

    into = Path(into).resolve()
    into.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        #: every member is judged BEFORE any byte is written, so a refusing archive
        #: leaves the box empty rather than half-unpacked around the escaping member
        for info in zf.infolist():
            target = (into / info.filename).resolve()
            if target != into and into not in target.parents:
                raise RehearsalRefusal(
                    "archive-member-escapes",
                    f"archive member {info.filename!r} would land outside {into}; the candidate archive is not a box.",
                    cure="Use the sealed candidate-box.zip the candidate lane produced.")
        for info in zf.infolist():
            target = (into / info.filename).resolve()
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            mode = (info.external_attr >> 16) & 0o7777
            if mode:
                os.chmod(target, mode)


#: The canonical principal-uid shape (lib.governed_path), the same the signoff targets use.
_PRINCIPAL_UID_RE = re.compile(r"^(%s)$" % __import__("lib.governed_path", fromlist=["UID_HEX_PATTERN"]).UID_HEX_PATTERN)


def resolve_executor(label: str) -> Dict[str, str]:
    """The runner's execution provenance (Argus, 727): the explicit `--executor` label resolved
    through the Studio's identity primitive to its canonical registered principal uid. An
    unresolvable label REFUSES before any agent runs — attribution is never invented."""
    name = str(label or "").strip()
    if not name:
        raise RehearsalRefusal(
            "executor-missing",
            "no --executor was given; the scenario record binds the runner's canonical principal at admission "
            "and nothing runs unattributed.",
            cure="Pass --executor <your registered principal name>.")
    #: the engine's own resolver (L0c, d996b941) lives under .tropo/scripts/lib; the engine
    #: puts that directory on the path before importing it, and so does this
    scripts = STUDIO_ROOT / ".tropo" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from lib._identity import _resolve_principal_uid  # noqa: PLC0415
    uid = _resolve_principal_uid(name, STUDIO_ROOT)
    if not uid:
        raise RehearsalRefusal(
            "executor-unresolved",
            f"--executor {name!r} does not resolve to a registered principal in this Studio; the run would be "
            f"unattributed, so it does not start.",
            cure="Pass the exact name of a registered, active principal.")
    return {"executor_principal_uid": str(uid), "executor": name}


def execute(*, archive: Path, fixture_root: Path, candidate_sha256: str, scenario_version: str,
            required_coverage: str, release_run_uid: Optional[str], return_on_or_after: Optional[str],
            model: str, timeout_seconds: float, allow_execution: bool, executable: Optional[str] = None,
            executor: str = "", today: Optional[date] = None) -> Dict[str, Any]:
    """Run the three-agent lifecycle on the sealed candidate archive, or say exactly why not.

    The same two gates `evaluate` keeps (a run is never invented; the host is never
    inferred) come first; then the archive must hash to the candidate identity it is
    offered as (F1 step 14a: the ZIP bytes are the identity); then the box is laid out as
    siblings under `fixture_root` — pristine unpacked and hashed, mutable unpacked and
    run in, artifacts orchestrator-owned — and `lib.candidate_scenario.ScenarioRun`
    drives the six stages with the real adapter. The report's status is the record's
    verdict: EXECUTED on pass, PENDING_RETURN at an unreached checkpoint, ACTION REQUIRED
    otherwise, each with the record's path. Nothing here emits a release receipt.
    """
    _require_sha256(candidate_sha256)
    _require_coverage(required_coverage)
    mode, mode_note = classify_mode(release_run_uid)
    report: Dict[str, Any] = {
        "schema_version": 1, "scenario_version": scenario_version, "candidate_sha256": candidate_sha256,
        "required_coverage": required_coverage, "mode": mode, "mode_note": mode_note,
        "attempt_key": attempt_key(candidate_sha256, scenario_version, required_coverage),
        "evaluated_at": _now_iso(),
    }
    reached, checkpoint_note = checkpoint_state(return_on_or_after, today or datetime.now(timezone.utc).date())
    #: the verb's own --executable reaches the gate (f015f753d320): the gate and the
    #: orchestrator read one statement of which binary runs
    available, host_note, host_detail = host_state(allow_execution=allow_execution, executable=executable)
    report["host_note"] = host_note
    report["host_detail"] = host_detail
    if not available:
        report["status"] = STATUS_ACTION_REQUIRED
        report["next_action"] = _action_required_next(host_detail, report)
        return report
    #: execution provenance is resolved BEFORE anything is unpacked or asked: an unattributed
    #: run does not start (727)
    execution = resolve_executor(executor)
    report["execution"] = dict(execution)
    archive = Path(archive)
    if not archive.is_file():
        raise RehearsalRefusal("candidate-archive-missing", f"--candidate-archive {archive} does not exist.",
                               cure="Point --candidate-archive at the sealed candidate-box.zip.")
    from lib import release_package  # noqa: PLC0415
    actual = release_package.hash_final_zip(archive)
    if actual != candidate_sha256:
        raise RehearsalRefusal(
            "candidate-archive-mismatch",
            f"the archive hashes to {actual[:12]} but was offered as candidate {candidate_sha256[:12]}; evidence "
            f"binds to bytes, and these are other bytes.",
            cure="Pass the archive's own sha256 (the manifest's archive_sha256) as --candidate-sha256.")
    root = Path(fixture_root).resolve()
    pristine, mutable, artifacts = root / "pristine", root / "mutable", root / "artifacts"
    from lib import candidate_agent_adapter as ada  # noqa: PLC0415
    from lib import candidate_scenario as scenario  # noqa: PLC0415

    def _inputs(checkpoint: Optional[str]) -> "scenario.ScenarioInputs":
        return scenario.ScenarioInputs(
            candidate_sha256=candidate_sha256, scenario_version=scenario_version,
            required_coverage=required_coverage, model=model, timeout_seconds=float(timeout_seconds),
            release_run_uid=(str(release_run_uid).strip() if release_run_uid else None),
            return_on_or_after=checkpoint, executable=executable, execution=dict(execution))

    #: §5's calendar checkpoint, second half: a fixture root holding a PENDING run's own record
    #: is not "not empty" — it is the run that paused, and it resumes here on or after its own
    #: real date, against the same bytes, never a fresh unpack.
    preserved = None
    preserved_path = artifacts / scenario.SCENARIO_RECORD_NAME
    if preserved_path.is_file():
        try:
            preserved = json.loads(preserved_path.read_text(encoding="utf-8"))
        except ValueError:
            preserved = None
    checkpoint = return_on_or_after
    if isinstance(preserved, dict) and (preserved.get("bounds") or {}).get("pending_return"):
        requested = str((preserved.get("times") or {}).get("requested_return_date") or "")
        if return_on_or_after and requested and str(return_on_or_after) != requested:
            raise RehearsalRefusal(
                "resume-checkpoint-differs",
                f"the preserved run's checkpoint is {requested}; this invocation names {return_on_or_after}. "
                f"A return resumes the run that paused, on its own date.",
                cure=f"Re-run with --return-on-or-after {requested}, or omit it.")
        checkpoint = requested or return_on_or_after
        if not pristine.is_dir() or not mutable.is_dir():
            raise RehearsalRefusal(
                "resume-fixture-missing",
                f"the preserved run's pristine or mutable copy is gone from {root}; the fixture that paused "
                f"cannot return.",
                cure="Rerun the whole scenario in an empty fixture root; the preserved record is not evidence.")
        box = CandidateBox(pristine, mutable, artifacts)
        try:
            record = scenario.ScenarioRun(box, ada.CodexAgentAdapter(), _inputs(checkpoint)).resume(preserved)
        except scenario.ScenarioRefusal as exc:
            raise RehearsalRefusal(exc.reason, exc.message,
                                   cure="Rerun the whole scenario in an empty fixture root against the archive "
                                        "it names; a paused run resumes only as itself.") from exc
        report["resumed"] = True
        report["resumed_from"] = str(preserved_path)
    else:
        for d in (pristine, mutable):
            if d.exists() and any(d.iterdir()):
                raise RehearsalRefusal(
                    "fixture-root-not-empty",
                    f"{d} already holds files; a rehearsal unpacks the candidate into an empty fixture root.",
                    cure="Point --fixture-root at an empty directory outside this Studio.")
        for d in (pristine, mutable, artifacts):
            d.mkdir(parents=True, exist_ok=True)
        #: the box's own guards (siblings; never the real Studio) speak BEFORE a byte is
        #: unpacked, so a fixture root inside the Studio refuses with the Studio untouched
        try:
            box = CandidateBox(pristine, mutable, artifacts)
        except RehearsalRefusal:
            for d in (pristine, mutable, artifacts):
                try:
                    d.rmdir()
                except OSError:
                    pass
            raise
        _unpack_archive(archive, pristine)
        _unpack_archive(archive, mutable)
        record = scenario.ScenarioRun(box, ada.CodexAgentAdapter(), _inputs(checkpoint)).run()
    report["record"] = str(artifacts / scenario.SCENARIO_RECORD_NAME)
    report["verdict"] = record["outcome"]["verdict"]
    report["box_ledger"] = list(getattr(box, "_ledger", []))
    if record["outcome"]["verdict"] == "pass":
        report["status"] = STATUS_EXECUTED
        report["next_action"] = ("Register this attempt in the release run's candidate-attempts.json (evidence_dir = "
                                 f"{artifacts}, record_sha256 = the sha256 of {scenario.SCENARIO_RECORD_NAME}) and let "
                                 "the walk adopt it; nothing here wrote a release receipt.")
    elif (record.get("bounds") or {}).get("pending_return"):
        report["status"] = STATUS_PENDING_RETURN
        report["checkpoint_note"] = checkpoint_note
        report["return_on_or_after"] = checkpoint
        report["next_action"] = (f"Preserve {root} and run this exact command again on or after "
                                 f"{checkpoint} (UTC): the run resumes at the return stage in this fixture.")
    else:
        report["status"] = STATUS_ACTION_REQUIRED
        failed = [s for s in scenario.STAGES if (record["stages"].get(s) or {}).get("verdict") not in ("pass",)]
        report["next_action"] = (f"The scenario did not pass ({', '.join(failed[:3])} …); read {report['record']} and "
                                 f"the report beside it, cure the named problem, and rerun. No evidence is claimed.")
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _render(report: Dict[str, Any]) -> str:
    lines = ["", "=" * 78]
    lines.append(f"CANDIDATE REHEARSAL — {report['status']}")
    lines.append("=" * 78)
    lines.append(f"  candidate        {report['candidate_sha256'][:12]}")
    lines.append(f"  scenario         {report['scenario_version']}")
    lines.append(f"  return coverage  {report['required_coverage']} required")
    lines.append(f"  mode             {report['mode']} — {report['mode_note']}")
    if report.get("host_note"):
        lines.append(f"  host             {report['host_note']}")
    if report.get("checkpoint_note"):
        lines.append(f"  checkpoint       {report['checkpoint_note']}")
    if report.get("attempt_id"):
        lines.append(f"  reusing          {report['attempt_id']} "
                     f"({report.get('coverage_proved')} coverage)")
    rejected = report.get("rejected_attempts") or []
    if rejected:
        lines.append("")
        lines.append(f"  earlier attempts NOT reused ({len(rejected)}) — each is "
                     f"retained, none suppressed:")
        for row in rejected:
            lines.append(f"    · {row}")
    lines.append("")
    lines.append("NEXT —")
    lines.append(f"  {report['next_action']}")
    lines.append("=" * 78)
    return "\n".join(lines)


#: F1 step 13: the per-run discovery file the walker offers to adoption when it is
#: present beside the run's journal. A REFERENCE manifest to retained candidate
#: artifacts, never a second evidence store (Argus, step 13 decision 1).
ATTEMPTS_MANIFEST_NAME = "candidate-attempts.json"


def load_attempts(path: Optional[str]) -> List[Dict[str, Any]]:
    """Earlier attempts from a discovery manifest, their artifacts resolved and checked once.

    F1 step 13 (Argus, decision 1): "Resolve relative evidence locations against the
    manifest, retain original artifact hashes, and name missing/moved artifacts." So an
    attempt MAY carry `evidence_dir` — the artifacts directory the orchestrator wrote,
    relative to the manifest's own directory or absolute — and `record_sha256`, the
    sha256 of that directory's scenario-record.json when the attempt was registered.
    Both are resolved here: `evidence_dir` becomes absolute, and a record that is
    missing, moved, unhashed or changed puts `artifact_problem` on the attempt. The
    selector then rejects it BY NAME (§6: "every rejected attempt is named, none
    suppressed") and adoption never reads it. An attempt that names no evidence_dir is
    the trigger's original shape and passes through untouched: adoption, not
    evaluation, is where an artifact is required.
    """
    if not path:
        return []
    p = Path(path)
    if not p.is_file():
        raise RehearsalRefusal(
            "attempts-file-missing",
            f"--attempts {path} does not exist. No earlier attempts were read, "
            f"so none could be reused.",
            cure="Point --attempts at the JSON file holding prior attempts, or "
                 "omit it if there are none.",
        )
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RehearsalRefusal(
            "attempts-file-unreadable",
            f"--attempts {path} is not valid JSON ({exc}). Nothing was reused "
            f"and nothing is claimed.",
            cure="Fix the file, or omit --attempts.",
        ) from exc
    if isinstance(data, dict):
        data = data.get("attempts") or []
    if not isinstance(data, list):
        raise RehearsalRefusal(
            "attempts-file-shape",
            f"--attempts {path} must hold a JSON list of attempts, or an "
            f"object with an 'attempts' list.",
            cure="Wrap the attempts in a list.",
        )
    base = p.resolve().parent
    resolved: List[Dict[str, Any]] = []
    for row in data:
        if not isinstance(row, dict):
            resolved.append(row)
            continue
        row = dict(row)
        ref = str(row.get("evidence_dir") or "").strip()
        if ref:
            evidence = Path(ref)
            if not evidence.is_absolute():
                evidence = base / evidence
            evidence = evidence.resolve()
            row["evidence_dir"] = str(evidence)
            record = evidence / SCENARIO_RECORD_NAME
            recorded = str(row.get("record_sha256") or "").strip()
            if not evidence.is_dir():
                row["artifact_problem"] = f"its evidence directory {evidence} is missing or moved"
            elif not record.is_file():
                row["artifact_problem"] = (f"its evidence directory {evidence} holds no "
                                           f"{SCENARIO_RECORD_NAME}")
            elif not recorded:
                row["artifact_problem"] = ("it names an evidence directory but no record_sha256; "
                                           "an artifact without its registered hash cannot be shown "
                                           "unchanged")
            else:
                actual = hashlib.sha256(record.read_bytes()).hexdigest()
                if actual != recorded:
                    row["artifact_problem"] = (f"its {SCENARIO_RECORD_NAME} hashes to {actual[:12]}, "
                                               f"not the registered {recorded[:12]}; the artifact "
                                               f"changed after the attempt was recorded")
        resolved.append(row)
    return resolved


#: The name the trigger's first landing used; kept for its readers.
_load_attempts = load_attempts


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tropo-candidate-rehearsal.py",
        description="Decide whether a candidate owes a three-agent rehearsal, "
                    "may reuse an earlier attempt, or cannot run here.",
        epilog=(
            f"Exit codes: {EXIT_SETTLED} settled (EXECUTED or REUSED) · "
            f"{EXIT_ACTION_REQUIRED} ACTION REQUIRED · {EXIT_REFUSED} REFUSED · "
            f"{EXIT_PENDING} PENDING_RETURN. Every run ends in exactly one of "
            f"{', '.join(STATUSES)} — there is no silent success and no wait."),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="verb", required=True)

    ev = sub.add_parser(
        "evaluate",
        help="decide and report, never execute (needs no agent host)")
    ev.add_argument("--candidate-sha256", required=True,
                    help="the candidate's real sha256; evidence binds to bytes")
    ev.add_argument("--scenario-version", default=SCENARIO_VERSION,
                    help=f"the scenario contract (default: {SCENARIO_VERSION})")
    ev.add_argument("--required-coverage", default=COVERAGE_FRESH_CONTEXT,
                    choices=list(COVERAGES),
                    help="the return coverage this release needs proved")
    ev.add_argument("--release-run", default=None,
                    help="uid of the existing locked release run. Omit for an "
                         "unplanned candidate — it is never invented here.")
    ev.add_argument("--attempts", default=None,
                    help="JSON file of earlier attempts to consider for reuse")
    ev.add_argument("--return-on-or-after", default=None,
                    help="real UTC date (YYYY-MM-DD) for a calendar checkpoint")
    ev.add_argument("--allow-execution", action="store_true",
                    help="the host is authorized for agent dispatch. A "
                         "reachable provider is NOT authorization.")
    ev.add_argument("--json", action="store_true", help="print the report as JSON")

    ex = sub.add_parser(
        "execute",
        help="run §5's three-agent lifecycle on a sealed candidate archive (needs an explicitly enabled host)")
    ex.add_argument("--candidate-archive", required=True, help="the sealed candidate-box.zip")
    ex.add_argument("--candidate-sha256", required=True, help="the archive's own sha256 (archive_sha256)")
    ex.add_argument("--fixture-root", required=True,
                    help="an empty directory OUTSIDE this Studio; pristine/, mutable/ and artifacts/ are laid out in it")
    ex.add_argument("--scenario-version", default=SCENARIO_VERSION)
    ex.add_argument("--required-coverage", default=COVERAGE_FRESH_CONTEXT, choices=list(COVERAGES))
    ex.add_argument("--release-run", default=None, help="uid of the existing locked release run (never invented)")
    ex.add_argument("--return-on-or-after", default=None, help="real UTC date (YYYY-MM-DD) for a calendar checkpoint")
    ex.add_argument("--model", required=True, help="the model to record and run; never defaulted")
    ex.add_argument("--timeout-seconds", type=float, default=1800.0)
    ex.add_argument("--executable", default=None, help="the agent executable; else configuration or PATH")
    ex.add_argument("--executor", required=True,
                    help="the registered principal running this rehearsal (you), bound into the record at admission")
    ex.add_argument("--allow-execution", action="store_true",
                    help="the host is authorized for agent dispatch. A reachable provider is NOT authorization.")
    ex.add_argument("--json", action="store_true", help="print the report as JSON")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.verb == "execute":
        return _main_execute(args)
    try:
        report = decide(
            candidate_sha256=args.candidate_sha256,
            scenario_version=args.scenario_version,
            required_coverage=args.required_coverage,
            attempts=load_attempts(args.attempts),
            release_run_uid=args.release_run,
            return_on_or_after=args.return_on_or_after,
            allow_execution=args.allow_execution,
            today=datetime.now(timezone.utc).date(),
        )
    except RehearsalRefusal as exc:
        payload = {"status": STATUS_REFUSED, "reason": exc.reason,
                   "message": exc.message, "cure": exc.cure}
        if getattr(args, "json", False):
            print(json.dumps(payload, indent=2))
        else:
            print(f"\nCANDIDATE REHEARSAL — REFUSED ({exc.reason})",
                  file=sys.stderr)
            print(f"  {exc.message}", file=sys.stderr)
            if exc.cure:
                print(f"\nNEXT —\n  {exc.cure}", file=sys.stderr)
        return EXIT_REFUSED

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_render(report))

    if report["status"] in SETTLED_STATUSES:
        return EXIT_SETTLED
    if report["status"] == STATUS_PENDING_RETURN:
        return EXIT_PENDING
    if report["status"] == STATUS_REFUSED:
        return EXIT_REFUSED
    return EXIT_ACTION_REQUIRED


def _main_execute(args) -> int:
    try:
        report = execute(
            archive=Path(args.candidate_archive), fixture_root=Path(args.fixture_root),
            candidate_sha256=args.candidate_sha256, scenario_version=args.scenario_version,
            required_coverage=args.required_coverage, release_run_uid=args.release_run,
            return_on_or_after=args.return_on_or_after, model=args.model,
            timeout_seconds=args.timeout_seconds, allow_execution=args.allow_execution,
            executable=args.executable, executor=args.executor)
    except RehearsalRefusal as exc:
        payload = {"status": STATUS_REFUSED, "reason": exc.reason, "message": exc.message, "cure": exc.cure}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"\nCANDIDATE REHEARSAL — REFUSED ({exc.reason})", file=sys.stderr)
            print(f"  {exc.message}", file=sys.stderr)
            if exc.cure:
                print(f"\nNEXT —\n  {exc.cure}", file=sys.stderr)
        return EXIT_REFUSED
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_render(report))
    if report["status"] in SETTLED_STATUSES:
        return EXIT_SETTLED
    if report["status"] == STATUS_PENDING_RETURN:
        return EXIT_PENDING
    return EXIT_ACTION_REQUIRED


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
