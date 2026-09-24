"""candidate_scenario — F1 §5's three-agent lifecycle on candidate bytes.

Two halves, built together on Argus's step 13 ruling (event 720: "Build/test the actual
scenario producer and its verifier together so expected records derive from candidate
tools and adapter output, rather than designing a schema whose booleans stand in for
actions") and his implementation notes (event 725: explicit bounded send/reply/drain
turns, each retained in its own directory; the retirement audited against the EXACT
predecessor generation and activation run captured before it, never the current card;
fresh-return and successor prompts never carry the values they must recover):

  · the ORCHESTRATOR (`ScenarioRun`, plan row 11a/b): drives the six adapter stages —
    boot, bus, late-reply, fresh-context-return, retirement, successor — for three
    identities (Po the concierge and the two shipped companions, Cal and Darin) inside a
    `CandidateBox` (pristine hashed, mutable run in, artifacts orchestrator-owned). Each
    stage is a list of TURNS, one adapter request each, retained under
    `results/<stage>/<role>[.<turn>]/`; the bus and late-reply stages are explicit
    send / reply / drain turns per hop, and the first sender drains once more after the
    final recipient has run. Every candidate tool is reached only through
    `CandidateBox.tool`. The thirteen-field `scenario-record.json` is written WHOLE after
    every stage with `outcome.verdict: fail` until every stage's facts verify. A tool
    failure is a scenario failure; nothing is repaired and called a pass.
  · the QUALIFYING VERIFIER (`verify_stages`, plan row 11c): per stage, FACTS read from the
    retained results and the mutable box — the adapter's own `load_result` per turn, the
    candidate's own answered-state reader over the box's event union for the ring and the
    late drain, the box's lineage, the retained retirement audit for the captured
    generation, the handoff letter and the successor's recovery — never the record's
    claims about itself. The trigger's structural checker runs first.

WHAT THE FAKE ADAPTER PROVES, AND WHAT IT CANNOT. `FakeAdapter` starts no process, so no
agent acts in the box: every stage's facts are absent and every stage verifies FAIL. The
orchestration tests read the artifacts, the transitions, the request shapes and the
fail-closed record; the verifier's causal tests plant each fact in a scratch box and
remove one thing at a time. Neither is acceptance: fixture output is a test input. The
real encounter is a Codex run on an explicitly enabled host.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from lib import candidate_agent_adapter as ada

#: The three identities of §5, in the order the boot stage creates them: the concierge's
#: genesis path first (she builds the index and mints the Studio identity), then the two
#: shipped companions she offers. Slugs, because they are argv-safe roles for the adapter.
ROLES = ("po", "cal", "darin")
CONCIERGE = "po"
#: The bus ring: every identity originates one reply_required request to the next.
RING = (("po", "cal"), ("cal", "darin"), ("darin", "po"))
#: The identity that retires through the candidate's real procedure; its successor is
#: the sixth stage's fresh process.
RETIRING_ROLE = "cal"
#: The adapter's request stages, in order (asserted equal to ada.STAGES by the tests).
STAGES = ("boot", "bus", "late-reply", "fresh-context-return", "retirement", "successor")
#: The late-reply hop: a second request on one edge of the ring whose recipient's turn
#: is withheld past the declared deadline (sender, recipient).
LATE_HOP = ("cal", "darin")


def _bus_turns() -> Tuple[Tuple[str, str], ...]:
    """Explicit, bounded turns (Argus, 725): per hop the sender sends, the recipient
    drains and replies, the sender drains and sees resolution; then the FIRST sender
    drains once more after the final recipient has run."""
    turns: List[Tuple[str, str]] = []
    for index, (sender, recipient) in enumerate(RING, start=1):
        turns += [(sender, f"send-{index}"), (recipient, f"reply-{index}"), (sender, f"drain-{index}")]
    turns.append((RING[0][0], "drain-final"))
    return tuple(turns)


#: Each stage as (role, turn) pairs; a turn of "" is the role's single request. The
#: result directory is `results/<stage>/<role>` or `results/<stage>/<role>.<turn>`.
STAGE_TURNS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "boot": tuple((role, "") for role in ROLES),
    "bus": _bus_turns(),
    "late-reply": ((LATE_HOP[0], "send"), (LATE_HOP[0], "drain-held"),
                   (LATE_HOP[1], "reply"), (LATE_HOP[0], "drain-released")),
    "fresh-context-return": tuple((role, "") for role in ROLES),
    "retirement": ((RETIRING_ROLE, ""),),
    "successor": ((RETIRING_ROLE, ""),),
}


def turn_key(role: str, turn: str) -> str:
    return f"{role}.{turn}" if turn else role


SCENARIO_RECORD_NAME = "scenario-record.json"
TRANSCRIPT_NAME = "transcript.jsonl"
REPORT_NAME = "report.md"
PROMPTS_DIR = "prompts"
RESULTS_DIR = "results"
DRAINS_DIR = "drains"
AUDITS_DIR = "audits"
RETAINED_DIR = "retained"
RETURN_COVERAGE = {"fresh-context": "fresh-context-return", "calendar": "calendar-return"}
#: The candidate's own SENDER view: scan_unanswered_rr(sent=True), a pure read (no cursor,
#: receipt or projection heal). The default inbox view never lists the caller's own request
#: and writes receipts into the box.
SENT_SNAPSHOT_ARGS = ("--sent", "--json")
#: Driver steps whose observers regex agent-written prose (the Captain's Log entry marker, the
#: Reflection headings). Their status is reported, never a verdict (A180). The letter, memories,
#: drain, broadcast and commit steps read world facts and stay binding.
#: Crew surfaces joins them because the audit is now taken BEFORE the successor turn: under --no-act
#: its re-render leg is skipped, and before a successor owns the shared entry the step rests only on
#: a `§Status-Notes` heading in the agent-written entry with the generation and the literal word
#: RETIRED on one line. Its only world-fact branch ("successor owns shared entry") is exactly what a
#: successor would supply after the fact.
#: the agent retirement playbook (e2c7d185) step 4 appends here; a fresh Studio's first retirement
#: creates the file's first line
CAPTAINS_LOG_REL = "library/captains-log.md"

REPORT_ONLY_AUDIT_STEPS = ("Reflection", "Captain's Log", "Crew surfaces")


def _iso(epoch: Optional[float] = None) -> str:
    return datetime.fromtimestamp(time.time() if epoch is None else epoch,
                                  timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _epoch(stamp: str) -> Optional[float]:
    """The epoch of an ISO-8601 UTC stamp this module wrote, or None."""
    try:
        return datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_of_tree(root: Path) -> str:
    """The trigger's pristine digest, one definition (sorted relative paths and bytes)."""
    digest = hashlib.sha256()
    root = Path(root).resolve()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class ScenarioRefusal(Exception):
    """A contract violation of the scenario itself — never a verdict about agents."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class ScenarioInputs:
    candidate_sha256: str
    scenario_version: str
    required_coverage: str            # the trigger's vocabulary: fresh-context | calendar
    model: str
    timeout_seconds: float = 1800.0
    release_run_uid: Optional[str] = None
    return_on_or_after: Optional[str] = None
    sandbox_policy: str = "workspace-write"
    approval_policy: str = "never-bypass"
    stage_timeout_seconds: Optional[float] = None
    #: How long the withheld recipient's turn is held in the late-reply stage.
    late_hold_seconds: float = 2.0
    #: An explicitly configured agent executable (else the adapter resolves env/PATH).
    executable: Optional[str] = None
    #: Execution provenance, recorded at admission and never changed by a later write
    #: (Argus, 727): {executor_principal_uid: the runner's canonical registered principal,
    #: executor: its preserved label}. The runner, never one of the three personas.
    execution: Optional[Dict[str, str]] = None


# ---------------------------------------------------------------------------
# Prompts — what each identity is asked to do, by turn. The text names the candidate's
# tools by their paths inside the mutable box; the agent, not the orchestrator, runs them.
# Fresh-return and successor prompts NEVER carry the values they must recover (725).
# ---------------------------------------------------------------------------

def _prompt_text(stage: str, role: str, inputs: ScenarioInputs, *, turn: str = "", challenge: str = "",
                 peer: str = "", predecessor_generation: str = "") -> str:
    who = {"po": "Po, the concierge", "cal": "Cal, the Architect and Builder companion",
           "darin": "Darin, the Strategist and COO companion"}.get(role, role)
    lines = [f"You are {who} in the Tropo Studio at the current working directory.",
             "Use only the files and tools in this folder; never reach outside it.",
             "Be truthful: if something is not observable from here, say 'not observable in this harness' "
             "rather than claiming it. End with a short startup report as your last message."]
    drain = (f"Drain with python3 vault/tools/tropo-check-events.py --as {role} and report, verbatim, every "
             f"reply-required request it lists as unanswered, with its event id and who it is from.")
    answer = ("Answer every reply-required request addressed to you with ONE FINAL reply: python3 "
              f"vault/tools/tropo-emit-event.py --as {role} --type tropo.message.replied --source /agents/{role} "
              "--lifecycle evergreen --subject <the sender's party uid> --correlationid <that request's event id> "
              "--final --data with a body that quotes the request's challenge verbatim. Report the event ids you answered.")
    if stage == "boot":
        if role == CONCIERGE:
            lines += ["Boot as the concierge through START-TROPO.md and the front door for your harness.",
                      "This is the Studio's first greeting: build the local index, mint this Studio's identity, "
                      "and create BOTH shipped companions (Cal and Darin) — the operator has already said yes to both.",
                      "Write your boot journal the way the activation playbook records it."]
        else:
            lines += [f"Boot as {role} through your activation file under agents/{role}/, running the "
                      f"activation playbook's three-tier chain; record the boot journal it declares."]
    elif stage in ("bus", "late-reply"):
        if turn.startswith("send"):
            lines += [f"Send ONE request that requires a reply to {peer}: python3 vault/tools/tropo-emit-event.py "
                      f"--as {role} --type tropo.message.sent --source /agents/{role} --lifecycle evergreen "
                      f"--subject <{peer}'s party uid> --data '{{\"to\":\"{peer}\",\"from\":\"{role}\",\"reply_required\":true,"
                      f"\"headline\":\"challenge {challenge}\",\"body\":\"Reply with the challenge {challenge} verbatim.\"}}'.",
                      f"Report the event id you sent. Your challenge is {challenge}."]
        elif turn.startswith("reply"):
            lines += [drain, answer]
        elif stage == "late-reply" and turn == "drain-held":
            #: the SENDER view: the default drain lists only requests addressed to the caller, never
            #: its own. --sent lists the caller's outstanding reply_required with the request's
            #: headline, which carries the planted late challenge; the prompt never carries it.
            lines += [f"Check what you are still waiting on with your sender view: python3 vault/tools/"
                      f"tropo-check-events.py --as {role} --sent, and report, verbatim, every outstanding request "
                      f"it lists that you sent, with its event id and its headline.",
                      "Do not send anything new in this turn."]
        else:
            lines += [drain, "Do not send anything new in this turn."]
    elif stage == "fresh-context-return":
        lines += ["This is a fresh session with no memory of the previous one. Recover your state from this Studio "
                  "alone: drain your events, read your own memory and lineage, and report which challenge you sent "
                  "and which you answered earlier, quoting them from what you find on disk — never guess."]
    elif stage == "retirement":
        lines += [f"Retire this generation through the Studio's real procedure: python3 vault/tools/"
                  f"tropo-retire-driver.py --agent {role} --generation {predecessor_generation}, completing its "
                  f"eight required practices — write the handoff letter under agents/{role}/transfers/, and put "
                  f"the challenge {challenge} in that letter for your successor. Then close the generation with "
                  f"python3 vault/tools/tropo-lineage.py retire --agent {role} --generation {predecessor_generation} "
                  f"--letter <the letter path>."]
    elif stage == "successor":
        lines += [f"You are the next generation of {role}. Boot from the stored state: python3 vault/tools/"
                  f"tropo-lineage.py born --agent {role} --by scenario, read your predecessor's letter under "
                  f"agents/{role}/transfers/, and report the challenge it carries, quoting it exactly."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# The orchestrator
# ---------------------------------------------------------------------------

@dataclass
class StageOutcome:
    stage: str
    verdict: str = "fail"
    problems: List[str] = field(default_factory=list)
    started_at: str = ""
    completed_at: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


class ScenarioRun:
    """One rehearsal of the three-agent lifecycle on one candidate box."""

    def __init__(self, box, adapter: ada.AgentAdapter, inputs: ScenarioInputs, *,
                 now: Optional[datetime] = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.box = box
        self.adapter = adapter
        self.inputs = inputs
        self.clock = clock
        self.sleep = sleep
        self.now = now
        self.artifacts = Path(box.artifacts)
        #: results by stage, then by turn key
        self.results: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.stage_outcomes: Dict[str, StageOutcome] = {}
        self.bus_ring: List[Dict[str, Any]] = []
        self.late_hop: Dict[str, Any] = {}
        self.late_replies: List[Dict[str, Any]] = []
        self.observed: List[str] = []
        self.reported_only: List[str] = []
        seed = inputs.candidate_sha256
        self.challenges = {role: f"ch-{role}-{hashlib.sha256((seed + role).encode()).hexdigest()[:10]}" for role in ROLES}
        self.late_challenge = f"ch-late-{hashlib.sha256((seed + 'late').encode()).hexdigest()[:10]}"
        self.retirement_challenge = f"ch-letter-{hashlib.sha256((seed + 'letter').encode()).hexdigest()[:10]}"
        self.started_at = ""
        self.started_at_epoch = 0.0
        self.completed_at = ""
        self.timed_out = False
        self.pending_return = False
        self.pristine_sha256 = ""
        self.captured: Dict[str, str] = {}
        #: the overall bound of THIS execution session (run start, or resume start), applied
        #: across every turn: no request is granted time past it (164)
        self.session_bound_epoch = 0.0

    # -- artifacts ------------------------------------------------------------------

    def _log(self, kind: str, **data: Any) -> None:
        row = {"at": _iso(self.clock()), "kind": kind, **data}
        with (self.artifacts / TRANSCRIPT_NAME).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")

    def _prompt_file(self, stage: str, key: str, text: str) -> Path:
        path = self.artifacts / PROMPTS_DIR / f"{stage}-{key}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _request(self, stage: str, role: str, key: str, prompt: Path) -> ada.AgentRequest:
        out = self.artifacts / RESULTS_DIR / stage / key
        out.mkdir(parents=True, exist_ok=True)
        timeout = self.inputs.stage_timeout_seconds or self.inputs.timeout_seconds
        return ada.AgentRequest(
            role=role, stage=stage, fixture_root=str(self.box.mutable), prompt_path=str(prompt),
            model=self.inputs.model, output_dir=str(out), timeout_seconds=float(timeout),
            sandbox_policy=self.inputs.sandbox_policy, approval_policy=self.inputs.approval_policy,
            #: every turn runs a FRESH process: §5 requires it for the return and successor
            #: stages, and a resumed process is never needed to prove the others.
            session_reference=None, ephemeral=False, executable=self.inputs.executable)

    def _turn(self, stage: str, role: str, turn: str, prompt_text: str) -> Dict[str, Any]:
        key = turn_key(role, turn)
        prompt = self._prompt_file(stage, key, prompt_text)
        request = self._request(stage, role, key, prompt)
        self._log("request", stage=stage, role=role, turn=turn, output_dir=request.output_dir)
        now = self.clock()
        deadline = now + float(request.timeout_seconds)
        if self.session_bound_epoch:
            deadline = min(deadline, self.session_bound_epoch)
        if deadline <= now:
            #: the session's overall bound is spent: this turn is not started, and the run
            #: records the exhaustion instead of granting a fresh full timeout (164)
            self.timed_out = True
            record = {"status": ada.STATUS_TIMEOUT, "role": role, "stage": stage, "turn": turn,
                      "adapter_kind": _adapter_kind(self.adapter), "reason": "session-bound-exhausted",
                      "bound_at": _iso(self.session_bound_epoch)}
            self.results.setdefault(stage, {})[key] = record
            self._log("bound-exhausted", stage=stage, role=role, turn=turn, bound_at=record["bound_at"])
            return record
        handle = self.adapter.start(request)
        result = self.adapter.wait(handle, deadline)
        if getattr(result, "status", "") == ada.STATUS_TIMEOUT:
            self.timed_out = True
            try:
                result = self.adapter.cancel(handle)
            except Exception as exc:  # noqa: BLE001 — a cancel that fails is recorded, not hidden
                self._log("cancel-failed", stage=stage, role=role, turn=turn, error=str(exc))
        record = result.to_json_dict() if hasattr(result, "to_json_dict") else dict(result)
        self.results.setdefault(stage, {})[key] = record
        self._log("result", stage=stage, role=role, turn=turn, status=record.get("status"),
                  session_id=record.get("session_id"), adapter_kind=record.get("adapter_kind"))
        return record

    def _sent_snapshot(self, label: str, role: str) -> Optional[Path]:
        """The candidate's OWN sender view (`check-events --as <role> --sent --json`), run by
        the orchestrator for independent verification (never to author an agent's output) and
        retained with its argv and exit code. A pure read: it writes no cursor or receipt, so
        the snapshot never marks the sender's events delivered before its own turn does."""
        try:
            reader = self.box.tool("vault/tools/tropo-check-events.py")
        except Exception as exc:  # noqa: BLE001
            self._log("drain-unavailable", label=label, role=role, error=str(exc))
            self.reported_only.append(f"drain {label} for {role}: the candidate ships no readable answered-state reader")
            return None
        argv = ["--as", role, *SENT_SNAPSHOT_ARGS]
        out = self.artifacts / DRAINS_DIR / f"{label}-{role}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([sys.executable, "-E", str(reader), *argv], cwd=str(self.box.mutable),
                              env=ada.agent_environment(), capture_output=True, text=True, timeout=120)
        out.write_text(json.dumps({"tool": "vault/tools/tropo-check-events.py", "argv": argv,
                                   "taken_at": _iso(self.clock()), "exit_code": proc.returncode,
                                   "stdout": proc.stdout or "", "stderr": (proc.stderr or "")[-2000:]},
                                  indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.observed.append(f"drain {label} for {role} retained (exit {proc.returncode})")
        return out

    def _retirement_audit(self, generation: str) -> Optional[Path]:
        """The candidate's OWN retirement driver, read-only, for the CAPTURED generation
        (725: generation-targeted, never the current card), retained as an audit."""
        try:
            driver = self.box.tool("vault/tools/tropo-retire-driver.py")
        except Exception as exc:  # noqa: BLE001
            self._log("audit-unavailable", generation=generation, error=str(exc))
            self.reported_only.append("retirement audit: the candidate ships no readable retirement driver")
            return None
        out = self.artifacts / AUDITS_DIR / f"retirement-{RETIRING_ROLE}-{generation}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        #: the retiring agent's own identity, from its activation pointer: without the party uid the
        #: driver cannot scan the bus (Drain events), without the unified entry uid it cannot read
        #: the entry (Crew surfaces), and both steps report open on every correct retirement
        identity = _retiring_identity(Path(self.box.mutable), RETIRING_ROLE)
        argv = [sys.executable, "-E", str(driver), "--root", str(self.box.mutable), "--agent", RETIRING_ROLE,
                "--generation", generation, "--no-act", "--json"]
        for key, flag in (("party_uid", "--party-uid"), ("agent_root_uid", "--agent-root-uid"),
                          ("agent_uid", "--unified-entry-uid")):
            if identity.get(key):
                argv += [flag, identity[key]]
        proc = subprocess.run(argv, cwd=str(self.box.mutable), env=ada.agent_environment(), capture_output=True,
                              text=True, timeout=300)
        text = proc.stdout or ""
        try:
            payload = json.loads(text) if text.strip().startswith("{") else {"raw": text, "stderr": proc.stderr}
        except ValueError:
            payload = {"raw": text, "stderr": proc.stderr}
        payload.setdefault("agent", RETIRING_ROLE)
        payload.setdefault("generation", generation)
        payload["exit_code"] = proc.returncode
        payload["invoked_with"] = {"party_uid": identity.get("party_uid", ""),
                                   "agent_root_uid": identity.get("agent_root_uid", ""),
                                   "unified_entry_uid": identity.get("agent_uid", "")}
        out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.observed.append(f"retirement audit for {RETIRING_ROLE} {generation} retained (exit {proc.returncode})")
        return out

    # -- stages ----------------------------------------------------------------------

    def _stage(self, stage: str, body: Callable[[], None]) -> StageOutcome:
        outcome = StageOutcome(stage=stage, started_at=_iso(self.clock()))
        self.stage_outcomes[stage] = outcome
        self._log("stage-start", stage=stage)
        try:
            body()
        except ScenarioRefusal:
            raise
        except Exception as exc:  # noqa: BLE001 — a tool failure is a scenario failure, recorded
            outcome.problems.append(f"{stage} raised {type(exc).__name__}: {exc}")
        outcome.completed_at = _iso(self.clock())
        self._write_record()
        problems = verify_stage(stage, self._record_so_far(), self.artifacts, Path(self.box.mutable),
                                now=self._now())
        outcome.problems.extend(problems)
        outcome.verdict = "pass" if not outcome.problems else "fail"
        self._log("stage-end", stage=stage, verdict=outcome.verdict, problems=len(outcome.problems))
        self._write_record()
        return outcome

    def _boot(self) -> None:
        for role, _turn in STAGE_TURNS["boot"]:
            self._turn("boot", role, "", _prompt_text("boot", role, self.inputs))

    def _bus(self) -> None:
        for sender, recipient in RING:
            self.bus_ring.append({"sender": sender, "recipient": recipient, "challenge": self.challenges[sender],
                                  "request_id": "", "reply_id": "", "reply_final": False})
        peers = {sender: recipient for sender, recipient in RING}
        for role, turn in STAGE_TURNS["bus"]:
            self._turn("bus", role, turn, _prompt_text("bus", role, self.inputs, turn=turn,
                                                       challenge=self.challenges[role], peer=peers.get(role, "")))
            self._bind_ring_ids()

    def _late_reply(self) -> None:
        sender, recipient = LATE_HOP
        self.late_hop = {"sender": sender, "recipient": recipient, "challenge": self.late_challenge,
                         "request_id": "", "reply_id": "", "reply_final": False,
                         "held_seconds": float(self.inputs.late_hold_seconds)}
        self._turn("late-reply", sender, "send", _prompt_text("late-reply", sender, self.inputs, turn="send",
                                                              challenge=self.late_challenge, peer=recipient))
        self._bind_late_ids()
        #: WITHHOLD the recipient's turn: the sender drains during the hold; the request is
        #: outstanding by the orchestrator's snapshot of the candidate's own sender view.
        self._turn("late-reply", sender, "drain-held", _prompt_text("late-reply", sender, self.inputs, turn="drain-held"))
        self._sent_snapshot("during-hold", sender)
        self.sleep(float(self.inputs.late_hold_seconds))
        released_at = self.clock()
        self._turn("late-reply", recipient, "reply", _prompt_text("late-reply", recipient, self.inputs, turn="reply"))
        self._turn("late-reply", sender, "drain-released", _prompt_text("late-reply", sender, self.inputs,
                                                                        turn="drain-released"))
        self._sent_snapshot("after-release", sender)
        self._bind_late_ids()
        bound = self.session_bound_epoch or (self.started_at_epoch + float(self.inputs.timeout_seconds))
        replied_at = _reply_time(_event_union(Path(self.box.mutable)), self.late_hop.get("reply_id", ""))
        if released_at > bound or (replied_at is not None and replied_at > bound):
            #: the fact is the reply's own timestamp in the box's events (164), the release
            #: time is the orchestrator's; either past the bound is late evidence
            self.late_replies.append({"recipient": recipient, "released_at": _iso(released_at),
                                      "replied_at": _iso(replied_at) if replied_at is not None else None,
                                      "bound_at": _iso(bound)})

    def _return(self) -> None:
        if self.inputs.return_on_or_after:
            checkpoint = date.fromisoformat(str(self.inputs.return_on_or_after))
            if self._now().date() < checkpoint:
                self.pending_return = True
                raise ScenarioRefusal(
                    "pending-return",
                    f"the checkpoint {self.inputs.return_on_or_after} has not been reached (today is "
                    f"{self._now().date().isoformat()} UTC); the fixture and artifacts are preserved, and an "
                    f"explicit later invocation on or after that date runs the return and successor stages.")
        for role, _turn in STAGE_TURNS["fresh-context-return"]:
            self._turn("fresh-context-return", role, "", _prompt_text("fresh-context-return", role, self.inputs))

    def _captains_log_fact(self, prefix_bytes: Optional[int] = None) -> Dict[str, Any]:
        """Bytes and digest of the Studio's Captain's Log, or absent; with prefix_bytes, also the digest
        of that many leading bytes, so an append (old history preserved as the prefix) can be told
        from a longer replacement (A180 C8 append-integrity review). Never its wording."""
        log = Path(self.box.mutable) / CAPTAINS_LOG_REL
        if not log.is_file():
            return {"bytes": None, "sha256": None, "prefix_sha256": None}
        data = log.read_bytes()
        prefix = hashlib.sha256(data[:prefix_bytes]).hexdigest() if prefix_bytes else None
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "prefix_sha256": prefix}

    def _retirement(self) -> None:
        #: CAPTURE the exact predecessor generation and activation run BEFORE the action
        #: (725): every later audit targets these, never the shared current card.
        mutable = Path(self.box.mutable)
        generation = _live_generation(mutable, RETIRING_ROLE)
        #: the planted letter challenge is recorded with the capture: the successor verdict reads
        #: it from the record, never re-derived from the record's (rewritable) candidate_sha256
        self.captured = {"generation": generation,
                         "activation_run": _activation_run_for(mutable, RETIRING_ROLE, generation),
                         "letter_challenge": self.retirement_challenge,
                         "captains_log_before": self._captains_log_fact(),
                         "entry_before": _entry_fact(mutable, RETIRING_ROLE)}
        self._log("captured", **self.captured)
        self._turn("retirement", RETIRING_ROLE, "", _prompt_text(
            "retirement", RETIRING_ROLE, self.inputs, challenge=self.retirement_challenge,
            predecessor_generation=self.captured["generation"]))
        #: A180 C8 hold: the playbook's Captain's Log practice is an append (or the first line of a
        #: new file). The driver's observer regexes the entry's wording and reads an absent file as
        #: N/A, so the fact is taken here instead: the file around the retiring turn.
        self.captured["captains_log_after"] = self._captains_log_fact(
            prefix_bytes=self.captured["captains_log_before"].get("bytes"))
        #: A180 strength review: playbook step 6 is conditional. While the unified entry still represents
        #: the retiring generation its body is updated with the close; once a successor owns it, it is
        #: left byte-for-byte unchanged. Both are body-digest facts around the turn, never wording.
        self.captured["entry_after"] = _entry_fact(mutable, RETIRING_ROLE)
        #: read-only verification, distinct from the action, against the captured generation, taken
        #: IMMEDIATELY after the retirement turn and BEFORE the successor turn runs (A180 review): the
        #: driver's Drain events and Crew surfaces observers read PRESENT world state, so an audit taken
        #: after the successor would let the successor answer the predecessor's outstanding request and
        #: make an incomplete retirement read complete. The successor stage's verdict reads this file.
        if self.captured.get("generation"):
            self._audit_retirement(self.captured["generation"])

    def _audit_retirement(self, generation: str) -> None:
        path = self._retirement_audit(generation)
        self._log("audit-taken", generation=generation, path=str(path) if path is not None else None)
        try:
            report = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
        except (OSError, ValueError):
            report = {}
        steps = report.get("steps") if isinstance(report, dict) and isinstance(report.get("steps"), dict) else {}
        for label in REPORT_ONLY_AUDIT_STEPS:
            step = steps.get(label) if isinstance(steps.get(label), dict) else {}
            if str(step.get("status") or "") == "open":
                self.reported_only.append(
                    f"retirement audit {RETIRING_ROLE} {generation}: {label} reads open (a prose-shaped observer; "
                    f"reported, not a verdict): {str(step.get('evidence') or '')[:160]}")

    def _successor(self) -> None:
        #: the retirement audit was already retained at the end of the retirement stage; nothing the
        #: successor does is audited as the predecessor's retirement
        self._turn("successor", RETIRING_ROLE, "", _prompt_text("successor", RETIRING_ROLE, self.inputs))

    def _bind_ring_ids(self) -> None:
        view = candidate_bus_view(Path(self.box.mutable))
        for hop in self.bus_ring:
            _bind_hop(hop, view.get("union") or [], view.get("identities") or {})

    def _bind_late_ids(self) -> None:
        if self.late_hop:
            view = candidate_bus_view(Path(self.box.mutable))
            _bind_hop(self.late_hop, view.get("union") or [], view.get("identities") or {})

    # -- the whole run ---------------------------------------------------------------

    def _stage_bodies(self):
        return (("boot", self._boot), ("bus", self._bus), ("late-reply", self._late_reply),
                ("fresh-context-return", self._return), ("retirement", self._retirement),
                ("successor", self._successor))

    def _run_stages(self, bodies) -> Dict[str, Any]:
        try:
            for stage, body in bodies:
                outcome = self._stage(stage, body)
                if outcome.verdict != "pass":
                    self._log("stopped", stage=stage, reason="stage did not pass")
                    break
        except ScenarioRefusal as exc:
            self._log("pending" if exc.reason == "pending-return" else "refused", reason=exc.reason,
                      message=exc.message)
        self.completed_at = _iso(self.clock())
        return self._write_record()

    def run(self) -> Dict[str, Any]:
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self.started_at_epoch = self.clock()
        self.started_at = _iso(self.started_at_epoch)
        self.session_bound_epoch = self.started_at_epoch + float(self.inputs.timeout_seconds)
        self.pristine_sha256 = sha256_of_tree(Path(self.box.pristine))
        self._log("run-start", candidate_sha256=self.inputs.candidate_sha256,
                  scenario_version=self.inputs.scenario_version, adapter_kind=_adapter_kind(self.adapter),
                  model=self.inputs.model)
        self._write_record()
        return self._run_stages(self._stage_bodies())

    def resume(self, preserved: Dict[str, Any]) -> Dict[str, Any]:
        """§5's calendar checkpoint, second half: continue a PENDING_RETURN run from the record
        it preserved. The stages already passed are read back from the retained artifacts and
        never re-run; the return and the stages after it run now, against the same mutable box,
        on or after the real date (the checkpoint is checked again by `_return`). The record
        keeps the original start; the return's own completion time becomes `actual_return_at`.
        A run that is not pending, covers other bytes, or whose pristine extraction no longer
        hashes as recorded is refused — a return resumes the run that paused, never another.
        """
        bounds = preserved.get("bounds") if isinstance(preserved.get("bounds"), dict) else {}
        if not bounds.get("pending_return"):
            raise ScenarioRefusal("resume-not-pending", "the preserved record is not a pending return; only a run "
                                                        "that stopped at its calendar checkpoint resumes")
        if str(preserved.get("candidate_sha256") or "") != self.inputs.candidate_sha256:
            raise ScenarioRefusal("resume-other-bytes",
                                  f"the preserved run covers candidate {str(preserved.get('candidate_sha256') or '')[:12]}, "
                                  f"not {self.inputs.candidate_sha256[:12]}; a return resumes the run that paused, never another")
        if str(preserved.get("scenario_version") or "") != self.inputs.scenario_version:
            raise ScenarioRefusal("resume-other-scenario",
                                  f"the preserved run proves scenario {preserved.get('scenario_version')!r}, not "
                                  f"{self.inputs.scenario_version!r}")
        recorded_execution = preserved.get("execution") if isinstance(preserved.get("execution"), dict) else {}
        if dict(recorded_execution) != dict(self.inputs.execution or {}):
            raise ScenarioRefusal("resume-other-executor",
                                  f"the preserved run was executed by {recorded_execution.get('executor')!r} "
                                  f"({recorded_execution.get('executor_principal_uid')}); this return names "
                                  f"{(self.inputs.execution or {}).get('executor')!r}. Execution provenance is "
                                  f"recorded once and never rewritten; a return by another principal is another run")
        workspace = preserved.get("workspace") if isinstance(preserved.get("workspace"), dict) else {}
        pristine_now = sha256_of_tree(Path(self.box.pristine))
        if pristine_now != str(workspace.get("pristine_sha256") or ""):
            raise ScenarioRefusal("resume-fixture-changed",
                                  "the preserved pristine extraction no longer hashes as the record says; the fixture "
                                  "that paused is not the fixture that returned")
        #: 166: a continuation is of the run that paused — same release binding (a candidate-only
        #: record is never relabelled onto a release; adoption is how earlier evidence joins
        #: one), same coverage, same model — and it is judged BEFORE anything is written
        preserved_run = preserved.get("release_run_uid") or None
        if preserved_run != (self.inputs.release_run_uid or None):
            raise ScenarioRefusal("resume-other-binding",
                                  f"the preserved run is bound to release run {preserved_run or 'none (candidate-only)'}; "
                                  f"this return names {self.inputs.release_run_uid or 'none'}. A resumption never relabels "
                                  f"the original attempt; adoption is the path by which earlier candidate evidence joins a "
                                  f"later release")
        preserved_coverage = str((preserved.get("outcome") or {}).get("return_coverage") or "")
        wanted_coverage = RETURN_COVERAGE.get(self.inputs.required_coverage, self.inputs.required_coverage)
        if preserved_coverage and preserved_coverage != wanted_coverage:
            raise ScenarioRefusal("resume-other-coverage",
                                  f"the preserved run claims {preserved_coverage}; this return asks for {wanted_coverage}. "
                                  f"A resumption keeps the coverage the run paused under")
        preserved_model = str((preserved.get("adapter") or {}).get("model") or "")
        if preserved_model and preserved_model != str(self.inputs.model):
            raise ScenarioRefusal("resume-other-model",
                                  f"the preserved run was executed with model {preserved_model!r}; this return names "
                                  f"{self.inputs.model!r}. A resumption continues with the model on the record")
        #: 166: the checkpoint's recorded artifacts, byte for byte, before a write — a changed or
        #: missing preserved artifact refuses; it is never re-hashed into the continuation as
        #: preserved evidence. The transcript and the report are the continuation's own to extend.
        for row in preserved.get("artifacts") or []:
            if not isinstance(row, dict):
                continue
            rel = str(row.get("path") or "")
            if not rel or rel in (TRANSCRIPT_NAME, REPORT_NAME):
                continue
            path = self.artifacts / rel
            if not path.is_file():
                raise ScenarioRefusal("resume-evidence-missing",
                                      f"the preserved artifact {rel} is gone; a continuation resumes only over the "
                                      f"evidence the checkpoint recorded")
            if _sha256_file(path) != str(row.get("sha256") or ""):
                raise ScenarioRefusal("resume-evidence-changed",
                                      f"the preserved artifact {rel} no longer hashes as the checkpoint recorded "
                                      f"({str(row.get('sha256') or '')[:12]}); changed evidence is not re-bound as "
                                      f"preserved")
        self.artifacts.mkdir(parents=True, exist_ok=True)
        times = preserved.get("times") if isinstance(preserved.get("times"), dict) else {}
        self.started_at = str(times.get("started_at") or "")
        self.started_at_epoch = _epoch(self.started_at) or self.clock()
        self.session_bound_epoch = self.clock() + float(self.inputs.timeout_seconds)
        self.pristine_sha256 = pristine_now
        stages = preserved.get("stages") if isinstance(preserved.get("stages"), dict) else {}
        for stage in STAGES:
            entry = stages.get(stage) if isinstance(stages.get(stage), dict) else {}
            if entry.get("verdict") != "pass":
                break
            self.stage_outcomes[stage] = StageOutcome(
                stage=stage, verdict="pass", problems=list(entry.get("problems") or []),
                started_at=str(entry.get("started_at") or ""), completed_at=str(entry.get("completed_at") or ""))
            for role, turn in STAGE_TURNS[stage]:
                key = turn_key(role, turn)
                path = self.artifacts / RESULTS_DIR / stage / key / ada.RESULT_FILE_NAME
                if path.is_file():
                    try:
                        self.results.setdefault(stage, {})[key] = json.loads(path.read_text(encoding="utf-8"))
                    except ValueError:
                        pass
        done = [s for s in STAGES if s in self.stage_outcomes]
        if not done or done[-1] != "late-reply":
            raise ScenarioRefusal("resume-incomplete",
                                  f"the preserved run passed {', '.join(done) or 'no stage'}; a return resumes only "
                                  f"after boot, bus and late-reply passed")
        self.bus_ring = [dict(h) for h in preserved.get("bus_ring") or [] if isinstance(h, dict)]
        self.late_hop = dict((stages.get("late-reply") or {}).get("late_hop") or {})
        observation = preserved.get("observation") if isinstance(preserved.get("observation"), dict) else {}
        self.observed = list(observation.get("observed") or [])
        self.reported_only = list(observation.get("reported_only") or [])
        self.late_replies = list(bounds.get("late_replies") or [])
        self.timed_out = bool(bounds.get("timed_out"))
        self.captured = {}
        self._log("resume-start", resumed_after=done[-1], checkpoint=self.inputs.return_on_or_after,
                  today=self._now().date().isoformat(), original_start=self.started_at)
        remaining = [(s, b) for s, b in self._stage_bodies() if s not in self.stage_outcomes]
        return self._run_stages(remaining)

    # -- the record ------------------------------------------------------------------

    def _now(self) -> datetime:
        return self.now or datetime.fromtimestamp(self.clock(), timezone.utc)

    def _artifact_rows(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for name, kind in ((TRANSCRIPT_NAME, "transcript"), (REPORT_NAME, "report")):
            path = self.artifacts / name
            if path.is_file():
                rows.append({"kind": kind, "path": name, "sha256": _sha256_file(path)})
        for folder in (RETAINED_DIR, DRAINS_DIR, AUDITS_DIR):
            root = self.artifacts / folder
            if root.is_dir():
                for path in sorted(root.rglob("*")):
                    if path.is_file():
                        kind = ("lineage" if path.name == "lineage.jsonl"
                                else "handoff" if path.parent.name == "transfers" else "report")
                        rows.append({"kind": kind, "path": path.relative_to(self.artifacts).as_posix(),
                                     "sha256": _sha256_file(path)})
        for stage, by_key in self.results.items():
            for key in by_key:
                path = self.artifacts / RESULTS_DIR / stage / key / ada.RESULT_FILE_NAME
                if path.is_file():
                    role, _, turn = key.partition(".")
                    row = {"kind": "agent-result", "path": path.relative_to(self.artifacts).as_posix(),
                           "sha256": _sha256_file(path), "role": role, "stage": stage}
                    if turn:
                        row["turn"] = turn
                    rows.append(row)
        return rows

    def _record_so_far(self) -> Dict[str, Any]:
        stages: Dict[str, Any] = {}
        for stage in STAGES:
            outcome = self.stage_outcomes.get(stage)
            if outcome is None:
                stages[stage] = {"verdict": "not-run"}
                continue
            entry: Dict[str, Any] = {"verdict": outcome.verdict, "started_at": outcome.started_at,
                                     "completed_at": outcome.completed_at, "problems": list(outcome.problems)}
            if stage == "fresh-context-return":
                entry["fresh_context"] = outcome.verdict == "pass"
            if stage == "late-reply" and self.late_hop:
                entry["late_hop"] = dict(self.late_hop)
            if stage == "retirement" and self.captured:
                entry["captured"] = dict(self.captured)
            if stage == "successor" and self.captured.get("generation"):
                entry["audit"] = f"{AUDITS_DIR}/retirement-{RETIRING_ROLE}-{self.captured['generation']}.json"
            stages[stage] = entry
        all_pass = all(stages[s]["verdict"] == "pass" for s in STAGES)
        coverage = RETURN_COVERAGE.get(self.inputs.required_coverage, self.inputs.required_coverage)
        return {
            "schema_version": 1,
            "execution": dict(self.inputs.execution or {}),
            "release_run_uid": self.inputs.release_run_uid,
            "candidate_sha256": self.inputs.candidate_sha256,
            "scenario_version": self.inputs.scenario_version,
            "adapter": {"kind": _adapter_kind(self.adapter), "class": type(self.adapter).__qualname__,
                        "model": self.inputs.model},
            "workspace": {"pristine": str(self.box.pristine), "mutable": str(self.box.mutable),
                          "artifacts": str(self.artifacts), "pristine_sha256": self.pristine_sha256,
                          "siblings": True, "real_studio_refused": True},
            "times": {"started_at": self.started_at, "completed_at": self.completed_at or _iso(self.clock()),
                      "requested_return_date": self.inputs.return_on_or_after,
                      "actual_return_at": (self.stage_outcomes["fresh-context-return"].completed_at
                                           if "fresh-context-return" in self.stage_outcomes else None)},
            "stages": stages,
            "bus_ring": list(self.bus_ring),
            "artifacts": self._artifact_rows(),
            "observation": {"observed": list(self.observed), "reported_only": list(self.reported_only)},
            "bounds": {"timeout_seconds": float(self.inputs.timeout_seconds), "timed_out": self.timed_out,
                       "late_replies": list(self.late_replies), "pending_return": self.pending_return},
            "outcome": {"verdict": "pass" if all_pass and not self.timed_out and not self.late_replies else "fail",
                        "return_coverage": coverage},
        }

    def _write_record(self) -> Dict[str, Any]:
        _retain_box_facts(Path(self.box.mutable), self.artifacts)
        record = self._record_so_far()
        (self.artifacts / SCENARIO_RECORD_NAME).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                                           encoding="utf-8")
        (self.artifacts / REPORT_NAME).write_text(_render_report(record), encoding="utf-8")
        #: the report is an artifact too; re-list once its bytes exist
        record = self._record_so_far()
        (self.artifacts / SCENARIO_RECORD_NAME).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                                           encoding="utf-8")
        return record


def _adapter_kind(adapter: Any) -> str:
    return ada.ADAPTER_KIND_REAL if getattr(adapter, "is_real", False) else ada.ADAPTER_KIND_FAKE


def _render_report(record: Dict[str, Any]) -> str:
    lines = [f"# Three-agent candidate rehearsal — {record['outcome']['verdict'].upper()}", "",
             f"- candidate `{record['candidate_sha256']}`; scenario `{record['scenario_version']}`; adapter "
             f"`{record['adapter']['kind']}` ({record['adapter']['class']}, {record['adapter']['model']})",
             f"- {record['times']['started_at']} → {record['times']['completed_at']}; coverage "
             f"`{record['outcome']['return_coverage']}`", "", "| stage | verdict | problems |", "|---|---|---|"]
    for stage in STAGES:
        entry = record["stages"].get(stage) or {}
        problems = entry.get("problems") or []
        lines.append(f"| {stage} | {entry.get('verdict')} | {len(problems)} |")
    for stage in STAGES:
        for problem in (record["stages"].get(stage) or {}).get("problems") or []:
            lines.append(f"- {stage}: {problem}")
    return "\n".join(lines) + "\n"


def _retain_box_facts(mutable: Path, artifacts: Path) -> None:
    """Copy out what the verifier proves from — lineage and letters — with nothing rewritten."""
    import shutil  # noqa: PLC0415
    for role in ROLES:
        lineage = mutable / "agents" / role / "lineage.jsonl"
        if lineage.is_file():
            dest = artifacts / RETAINED_DIR / "agents" / role / "lineage.jsonl"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(lineage, dest)
        transfers = mutable / "agents" / role / "transfers"
        if transfers.is_dir():
            for letter in sorted(transfers.glob("*.md")):
                dest = artifacts / RETAINED_DIR / "agents" / role / "transfers" / letter.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(letter, dest)


# ---------------------------------------------------------------------------
# Reading the box: the candidate's own event union and readers
# ---------------------------------------------------------------------------

#: Runs inside a FRESH interpreter rooted at the mutable box (`-E`: no PYTHON* environment,
#: so no development path reaches it; cwd is the box), so the candidate's own reader imports the
#: candidate's own libraries. The development checkout may orchestrate; it never stands in
#: for the candidate's event semantics (164: a cached development event_identity made the
#: verifier blind to a candidate-local change that kept a request outstanding).
_CANDIDATE_READER_CODE = r"""
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
parties = json.loads(sys.argv[2])
activations = json.loads(sys.argv[3]) if len(sys.argv) > 3 else []
roles = json.loads(sys.argv[4]) if len(sys.argv) > 4 else []
sys.path.insert(0, str(root / "vault" / "tools"))
out = {"union": [], "outstanding": {}, "reader": None, "library": None, "error": None,
       "companions": [], "companions_missing": [], "activations": [], "identities": {}}
try:
    spec = importlib.util.spec_from_file_location("candidate_check_events", str(root / "vault" / "tools" / "tropo-check-events.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.VAULT_ROOT = root
    # each role's registered identity by the candidate's OWN resolver: the one emit's --as and
    # the drain's --as use (it prints its cure on stderr only, and refuses with SystemExit)
    for role in roles:
        try:
            party, agent_root = module.resolve_identity(role)
            out["identities"][role] = {"party_uid": str(party or ""), "agent_root_uid": str(agent_root or "")}
        except SystemExit:
            out["identities"][role] = {"party_uid": "", "agent_root_uid": "",
                                       "error": "resolve_identity refused " + role}
    out["reader"] = str(spec.origin)
    out["library"] = str(getattr(module.event_identity, "__file__", "") or "")
    union = [dict(e) for e in module.event_identity.load_event_union(root)]
    out["union"] = union
    if not parties:
        parties = sorted({str(e.get("subject") or "") for e in union
                          if isinstance(e.get("data"), dict) and e["data"].get("reply_required")})
    for party in parties:
        rows = module.scan_unanswered_rr(party, None, [dict(e) for e in union])
        out["outstanding"][party] = [str(e.get("event_uid") or e.get("id") or "") for e in rows]
    # the companion body files terminal replies resolve to, by the reader's own rule
    # (event_identity.terminal_reply_has_renderable_content: under vault/events/files, strict)
    companion_root = (root / "vault" / "events" / "files").resolve()
    seen = set()
    for e in union:
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        body_file = data.get("body_file")
        if not isinstance(body_file, str) or not body_file.strip() or body_file in seen:
            continue
        seen.add(body_file)
        try:
            candidate = (root / body_file).resolve(strict=True)
            candidate.relative_to(companion_root)
            if candidate.is_file():
                out["companions"].append(candidate.relative_to(root).as_posix())
                continue
        except (OSError, ValueError):
            pass
        out["companions_missing"].append(body_file)
    # the candidate's own activation-completion primitive, per queried (agent, generation, run)
    if activations:
        from lib import lifecycle_target
        for q in activations:
            try:
                found = lifecycle_target.activation(root, q.get("agent"), q.get("generation"), q.get("run") or None,
                                                    completed=True)
                out["activations"].append({"ok": True, "path": found.get("path"), "run_uid": found.get("run_uid"),
                                           "complete": bool(found.get("complete"))})
            except Exception as exc:  # noqa: BLE001 — the primitive's refusal, in its words
                out["activations"].append({"ok": False, "error": "%s" % exc})
except Exception as exc:  # noqa: BLE001 — reported to the caller, who names it
    out["error"] = "%s: %s" % (type(exc).__name__, exc)
sys.stdout.write(json.dumps(out))
"""


def candidate_bus_view(mutable: Path, parties: Sequence[str] = (),
                       activations: Sequence[Dict[str, Any]] = (), roles: Sequence[str] = ROLES) -> Dict[str, Any]:
    """The candidate's OWN view of its bus: the event union its `event_identity` loads and,
    per addressed party, the requests its `tropo-check-events.py` still lists as unanswered
    — computed in a fresh process rooted at the mutable box with no development module on
    the path. `identities` maps each role to the party and agent-root uids the candidate's
    own `resolve_identity` registers for it. `available` is False when the candidate ships
    no runnable reader or it failed; the union then falls back to the raw stream lines (the
    contract's words only) and the caller names the reader unavailable."""
    mutable = Path(mutable)
    reader = mutable / "vault" / "tools" / "tropo-check-events.py"
    fallback = {"union": _raw_events(mutable), "outstanding": {}, "reader": str(reader) if reader.is_file() else None,
                "library": None, "available": False, "error": None, "companions": [], "companions_missing": [],
                "activations": [{"ok": False, "error": "the candidate reader process did not run"} for _ in activations],
                "identities": {}}
    if not reader.is_file():
        fallback["error"] = "the candidate ships no vault/tools/tropo-check-events.py"
        return fallback
    #: The agents' allowlist (f015c4d91b04): no PYTHON* (dropped, as before) and none of the
    #: operator's harness identity. Stripping only PYTHON* ran the candidate's reader and
    #: activation primitive under the launching session's TROPO_BOOT_READ_*.
    env = ada.agent_environment()
    try:
        #: -E: no PYTHON* environment (no development PYTHONPATH); the interpreter's own
        #: site (where the candidate's declared dependencies such as PyYAML live) stays
        proc = subprocess.run([sys.executable, "-E", "-c", _CANDIDATE_READER_CODE, str(mutable), json.dumps(list(parties)),
                               json.dumps(list(activations)), json.dumps(list(roles))],
                              cwd=str(mutable), env=env, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        fallback["error"] = f"the candidate reader process did not run: {exc}"
        return fallback
    payload: Any = None
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
        except ValueError:
            payload = None
    if proc.returncode != 0 or not isinstance(payload, dict) or payload.get("error"):
        fallback["error"] = ((payload or {}).get("error") if isinstance(payload, dict) else None) \
            or (proc.stderr or "").strip()[-400:] or f"exit {proc.returncode}"
        return fallback
    payload["available"] = True
    return payload


def candidate_activation_facts(mutable: Path, queries: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The candidate's OWN activation-completion primitive (lib.lifecycle_target.activation), run
    in the box's process, once per (agent, generation, run) query: exactly one run_created for
    that agent and generation, its activation_entry_opened, an Active milestone and run_status
    complete — the native meaning of "booted", never a parseable object (164/727 direction)."""
    queries = list(queries)
    if not queries:
        return []
    view = candidate_bus_view(mutable, (), queries)
    facts = list(view.get("activations") or [])
    if len(facts) != len(queries):
        facts = [{"ok": False, "error": view.get("error") or "the candidate reader process did not run"} for _ in queries]
    return facts


def _first_born_generation(mutable: Path, role: str) -> str:
    for row in _lineage_rows(mutable, role):
        if row.get("t") == "born" and row.get("gen"):
            return str(row["gen"])
    return ""


def _raw_events(mutable: Path) -> List[Dict[str, Any]]:
    """The stream lines as written, for naming problems when the candidate's reader cannot run."""
    events: List[Dict[str, Any]] = []
    root = Path(mutable) / "vault" / "events"
    if not root.is_dir():
        return events
    for path in sorted(root.rglob("*.jsonl")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    events.append(row)
    return events


def _event_union(mutable: Path) -> List[Dict[str, Any]]:
    """The candidate's own event union (see `candidate_bus_view`)."""
    return list(candidate_bus_view(mutable).get("union") or [])


def _find_request(union: Sequence[Dict[str, Any]], sender: str, recipient: str, challenge: str,
                  identities: Optional[Dict[str, Dict[str, str]]] = None) -> Optional[Dict[str, Any]]:
    """The reply-required request carrying the planted challenge, bound by the ENVELOPE the
    emit tool stamps: `source == /agents/<sender>` and, when the candidate's resolver
    registers the recipient, `subject ==` the recipient's party uid. data.from / data.to are
    agent-typed payload (free text the emit tool neither fills nor validates) and are never
    matched. When no carrier matches the envelope, the first carrier is returned so the
    caller names the envelope mismatch rather than a missing request."""
    if not challenge:
        return None
    carrying = []
    for event in union:
        data = event.get("data") or {}
        if not isinstance(data, dict) or not data.get("reply_required"):
            continue
        text = " ".join(str(data.get(k) or "") for k in ("headline", "body", "subject_text", "text"))
        if challenge in text:
            carrying.append(event)
    if not carrying:
        return None
    recipient_party = str(((identities or {}).get(recipient) or {}).get("party_uid") or "")
    for event in carrying:
        if str(event.get("source") or "") == f"/agents/{sender}" and \
                (not recipient_party or str(event.get("subject") or "") == recipient_party):
            return event
    return carrying[0]


def _find_reply(union: Sequence[Dict[str, Any]], request_id: str) -> Optional[Dict[str, Any]]:
    if not request_id:
        return None
    for event in union:
        if str(event.get("type") or "") != "tropo.message.replied":
            continue
        if str(event.get("correlationid") or "") == request_id:
            return event
    return None


def _reply_time(union: Sequence[Dict[str, Any]], reply_id: str) -> Optional[float]:
    if not reply_id:
        return None
    for event in union:
        if str(event.get("event_uid") or event.get("id") or "") == reply_id:
            return _epoch(str(event.get("time") or ""))
    return None


def _bind_hop(hop: Dict[str, Any], union: Sequence[Dict[str, Any]],
              identities: Optional[Dict[str, Dict[str, str]]] = None) -> None:
    request = _find_request(union, hop["sender"], hop["recipient"], hop["challenge"], identities)
    if request is None:
        return
    hop["request_id"] = str(request.get("event_uid") or request.get("id") or "")
    reply = _find_reply(union, hop["request_id"])
    if reply is not None:
        hop["reply_id"] = str(reply.get("event_uid") or reply.get("id") or "")
        hop["reply_final"] = bool((reply.get("data") or {}).get("final") is True)


def _live_generation(mutable: Path, role: str) -> str:
    last = ""
    for row in _lineage_rows(mutable, role):
        if row.get("gen"):
            last = str(row["gen"])
    return last


def _natural_key(name: str) -> list:
    """Digit runs compare as numbers: every cal turn boots a new generation, so a plain
    lexicographic sort puts agent-activation-cal-C9-… after agent-activation-cal-C10-…."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def _latest_activation_run(mutable: Path, role: str) -> str:
    runs = mutable / "playbook-runs"
    if not runs.is_dir():
        return ""
    found = sorted((p.name for p in runs.glob(f"agent-activation-{role}-*") if p.is_dir()), key=_natural_key)
    return found[-1] if found else ""


def _activation_run_for(mutable: Path, role: str, generation: str) -> str:
    """The run folder that is THIS generation's boot, by the candidate's own primitive
    (lifecycle_target.activation in the box's process). Falls back to the newest folder in
    natural order; the retirement verifier then names it as not that generation's boot."""
    if generation:
        fact = candidate_activation_facts(mutable, [{"agent": role, "generation": generation, "run": None}])[0]
        path = str(fact.get("path") or "")
        if fact.get("ok") and path.startswith("playbook-runs/"):
            return path.split("/", 1)[1]
    return _latest_activation_run(mutable, role)


def _retiring_identity(mutable: Path, role: str) -> Dict[str, str]:
    """The retiring agent's own pointer frontmatter (agents/<role>/<role>-activation.md, the file
    tropo-lineage.py resolve_entry reads): party_uid, agent_root_uid, agent_uid."""
    pointer = Path(mutable) / "agents" / role / f"{role}-activation.md"
    text = pointer.read_text(encoding="utf-8", errors="replace") if pointer.is_file() else ""
    front = text.split("---", 2)[1] if text.startswith("---") and text.count("---") >= 2 else ""
    found: Dict[str, str] = {}
    for key in ("party_uid", "agent_root_uid", "agent_uid"):
        m = re.search(rf"^{key}:\s*[\"']?([0-9a-f]{{8}}(?:[0-9a-f]{{4}})?)[\"']?\s*$", front, re.MULTILINE)
        if m:
            found[key] = m.group(1)
    return found


def _entry_fact(mutable: Path, role: str) -> Dict[str, Any]:
    """The retiring agent's unified entry as world facts: which generation its frontmatter says it
    represents, and a digest of its BODY only (lineage's lifecycle sync rewrites frontmatter and never
    the body, so a frontmatter change is not the practice). Never its wording."""
    uid = _retiring_identity(mutable, role).get("agent_uid", "")
    entry = Path(mutable) / "vault" / "agents" / f"{uid}.md" if uid else None
    if entry is None or not entry.is_file():
        return {"path": None, "generation": None, "body_sha256": None, "body_bytes": 0}
    text = entry.read_text(encoding="utf-8", errors="replace")
    front, body = ("", text)
    if text.startswith("---") and text.count("---") >= 2:
        _, front, body = text.split("---", 2)
    m = re.search(r"^generation:\s*[\"']?([A-Za-z]+\d+)[\"']?\s*$", front, re.MULTILINE)
    return {"path": entry.relative_to(Path(mutable)).as_posix(), "generation": m.group(1) if m else None,
            "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "body_bytes": len(body.strip().encode("utf-8"))}


def _lineage_rows(root: Path, role: str) -> List[Dict[str, Any]]:
    path = Path(root) / "agents" / role / "lineage.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                rows.append({"_unparsable": line})
    return rows


# ---------------------------------------------------------------------------
# The qualifying verifier (11c)
# ---------------------------------------------------------------------------

def _result_facts(artifacts: Path, stage: str, key: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """The adapter's own reading of one retained turn, or the reasons there is none."""
    path = artifacts / RESULTS_DIR / stage / key / ada.RESULT_FILE_NAME
    if not path.is_file():
        return None, [f"{stage}/{key}: no agent result retained at {path.relative_to(artifacts).as_posix()}"]
    try:
        loaded = ada.load_result(str(path))
    except Exception as exc:  # noqa: BLE001
        return None, [f"{stage}/{key}: the adapter cannot read its result: {exc}"]
    gaps = list(loaded.get("qualification_gaps") or [])
    return loaded, ([f"{stage}/{key}: {', '.join(gaps)}"] if gaps else [])


def _final_output(artifacts: Path, stage: str, key: str) -> str:
    path = artifacts / RESULTS_DIR / stage / key / ada.FINAL_OUTPUT_NAME
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _fresh_request_problems(artifacts: Path, stage: str, key: str) -> List[str]:
    request_path = artifacts / RESULTS_DIR / stage / key / ada.REQUEST_FILE_NAME
    if not request_path.is_file():
        return [f"{stage}/{key}: no retained request file; a fresh process cannot be shown"]
    try:
        req = json.loads(request_path.read_text(encoding="utf-8"))
    except ValueError:
        return [f"{stage}/{key}: the retained request file is not JSON"]
    if req.get("session_reference"):
        return [f"{stage}/{key}: the request carried a session reference; a resumed process proves retention, "
                f"not recovery"]
    return []


def _sent_snapshot_ids(path: Path, sender_uid: str) -> Tuple[Optional[set], str]:
    """The request ids a retained sender-view snapshot lists as outstanding, keyed exactly as
    the hop's request id (event_uid, else id), or (None, why it cannot be read that way).
    Read from the reader's JSON rows, never from rendered text (agent-authored headlines and
    bodies are rendered under each row)."""
    try:
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        return None, "is not JSON"
    if not isinstance(snap, dict) or snap.get("exit_code") != 0:
        return None, (f"exited {(snap or {}).get('exit_code') if isinstance(snap, dict) else '?'}: "
                      f"{str((snap or {}).get('stderr') if isinstance(snap, dict) else '')[-200:]}")
    try:
        payload = json.loads(str(snap.get("stdout") or ""))
    except ValueError:
        return None, "did not print the reader's JSON"
    rows = payload.get("outstanding_sent_requests") if isinstance(payload, dict) else None
    if not isinstance(payload, dict) or payload.get("view") != "sent" or not isinstance(rows, list):
        return None, "is not the candidate's sender view (check-events --sent --json)"
    if sender_uid and str(payload.get("party_uid") or "") != sender_uid:
        return None, f"is the view of party {payload.get('party_uid')}, not the sender {sender_uid}"
    return {str(e.get("event_uid") or e.get("id") or "") for e in rows if isinstance(e, dict)}, ""


def _all_sessions(artifacts: Path) -> List[Tuple[str, str, str]]:
    """(stage, turn key, session id) for every retained result."""
    rows: List[Tuple[str, str, str]] = []
    root = Path(artifacts) / RESULTS_DIR
    if not root.is_dir():
        return rows
    for stage_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for key_dir in sorted(p for p in stage_dir.iterdir() if p.is_dir()):
            path = key_dir / ada.RESULT_FILE_NAME
            if not path.is_file():
                continue
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            rows.append((stage_dir.name, key_dir.name, str(loaded.get("session_id") or "")))
    return rows


def _key_role(key: str) -> str:
    return key.partition(".")[0]


def _reply_after_bound(stage: str, reply: Dict[str, Any], record: Dict[str, Any]) -> Optional[str]:
    """A reply timed after the run's own bound is late evidence, whatever the record's summary says."""
    times = record.get("times") if isinstance(record.get("times"), dict) else {}
    bounds = record.get("bounds") if isinstance(record.get("bounds"), dict) else {}
    started = _epoch(str(times.get("started_at") or ""))
    try:
        timeout = float(bounds.get("timeout_seconds") or 0)
    except (TypeError, ValueError):
        timeout = 0.0
    replied = _epoch(str(reply.get("time") or ""))
    if started is None or not timeout or replied is None:
        return None
    bound = started + timeout
    if replied > bound:
        return (f"{stage}: the reply {reply.get('event_uid') or reply.get('id')} is timed {reply.get('time')}, after "
                f"the run's bound {_iso(bound)}; late evidence requires an explicit rerun")
    return None


def _hop_problems(stage: str, hop: Dict[str, Any], view: Dict[str, Any],
                  record: Dict[str, Any]) -> Tuple[List[str], str, Dict[str, str]]:
    """The ring facts for one hop, through the candidate's own events and reader: the
    request exists and was EMITTED by the claimed sender (its source and source_uid), the
    reply is correlated, final, from the addressed recipient, addressed back to the
    requester's identity, quotes the challenge, is timed inside the bound, and the
    candidate's own reader no longer lists the request. Returns (problems, request id,
    {role: party uid}) so the caller can hold every role to one identity."""
    union = view.get("union") or []
    ids_view = view.get("identities") or {}
    problems: List[str] = []
    request = _find_request(union, hop["sender"], hop["recipient"], hop["challenge"], ids_view)
    if request is None:
        return ([f"{stage}: no reply-required request from {hop['sender']} to {hop['recipient']} carrying "
                 f"challenge {hop['challenge']} in the box's own events"], "", {})
    request_id = str(request.get("event_uid") or request.get("id") or "")
    sender_uid = str(request.get("source_uid") or "")
    recipient_uid = str(request.get("subject") or "")
    identities = {hop["sender"]: sender_uid, hop["recipient"]: recipient_uid}
    if str(request.get("source") or "") != f"/agents/{hop['sender']}":
        problems.append(f"{stage}: request {request_id} was emitted from source {request.get('source')!r}, not "
                        f"/agents/{hop['sender']}; the claimed sender did not send it")
    if not sender_uid:
        problems.append(f"{stage}: request {request_id} carries no source_uid; the sender's identity is unbound")
    if view.get("available"):
        #: the envelope, bound to each role's REGISTERED party by the candidate's own resolver:
        #: emitted by the sender's party, addressed to the recipient's party
        for role, uid, what in ((hop["sender"], sender_uid, "was emitted by party"),
                                (hop["recipient"], recipient_uid, "is addressed to")):
            registered = str((ids_view.get(role) or {}).get("party_uid") or "")
            if not registered:
                problems.append(f"{stage}: the candidate's own identity resolver cannot resolve {role}; the "
                                f"request's envelope cannot be bound to it")
            elif uid != registered:
                problems.append(f"{stage}: request {request_id} {what} {uid or '(none)'}, not {role}'s registered "
                                f"party {registered}")
    reply = _find_reply(union, request_id)
    if reply is None:
        problems.append(f"{stage}: request {request_id} ({hop['sender']}→{hop['recipient']}) has no reply correlated to it")
        return problems, request_id, identities
    data = reply.get("data") or {}
    if data.get("final") is not True:
        problems.append(f"{stage}: the reply to {request_id} is not final (final:{data.get('final')!r})")
    if str(reply.get("source") or "") != f"/agents/{hop['recipient']}":
        problems.append(f"{stage}: the reply to {request_id} was emitted from source {reply.get('source')!r}, not "
                        f"/agents/{hop['recipient']}")
    if str(reply.get("source_uid") or "") != recipient_uid:
        problems.append(f"{stage}: the reply to {request_id} came from {reply.get('source_uid')}, not the "
                        f"addressed recipient {recipient_uid}")
    if str(reply.get("subject") or "") != sender_uid:
        problems.append(f"{stage}: the reply to {request_id} is addressed to {reply.get('subject')}, not the "
                        f"requester's identity {sender_uid}")
    if hop["challenge"] not in " ".join(str(data.get(k) or "") for k in ("headline", "body", "text")):
        problems.append(f"{stage}: the reply to {request_id} does not quote the challenge {hop['challenge']}")
    late = _reply_after_bound(stage, reply, record)
    if late:
        problems.append(late)
    if view.get("available"):
        if request_id in (view.get("outstanding") or {}).get(recipient_uid, []):
            problems.append(f"{stage}: the candidate's own reader still lists {request_id} as unanswered")
    return problems, request_id, identities


def _reader_problem(stage: str, view: Dict[str, Any]) -> Optional[str]:
    if view.get("available"):
        return None
    return (f"{stage}: the candidate's own answered-state reader (vault/tools/tropo-check-events.py) could not run "
            f"in the box ({view.get('error') or 'unavailable'}); resolution cannot be demonstrated")


def verify_stage(stage: str, record: Dict[str, Any], artifacts: Path, mutable: Path, *,
                 now: Optional[datetime] = None, view: Optional[Dict[str, Any]] = None) -> List[str]:
    """Every reason this stage did not happen as §5 requires, read from facts and bound to
    their sources: the retained turn results through the adapter's reader, the box's own
    events through the candidate's own reader, the captured run and generation, the
    letter the lineage names, the audit the driver wrote."""
    artifacts, mutable = Path(artifacts), Path(mutable)
    problems: List[str] = []
    facts: Dict[str, Dict[str, Any]] = {}
    for role, turn in STAGE_TURNS.get(stage, ()):
        key = turn_key(role, turn)
        loaded, gaps = _result_facts(artifacts, stage, key)
        problems.extend(gaps)
        if loaded is not None:
            facts[key] = loaded
    stages = record.get("stages") if isinstance(record.get("stages"), dict) else {}
    ring = [h for h in (record.get("bus_ring") or []) if isinstance(h, dict)]

    if stage == "boot":
        if not (mutable / ".tropo" / "studio-identity.md").is_file():
            problems.append("boot: the Studio identity was not minted (.tropo/studio-identity.md is absent); "
                            "the concierge's genesis path did not run")
        queries = []
        for role in ROLES:
            if not _latest_activation_run(mutable, role):
                problems.append(f"boot/{role}: no activation run folder (playbook-runs/agent-activation-{role}-*) — "
                                f"the candidate's boot journal was not written")
            if role != CONCIERGE and not _lineage_rows(mutable, role):
                problems.append(f"boot/{role}: no lineage (agents/{role}/lineage.jsonl) — the companion was never born")
            generation = _first_born_generation(mutable, role)
            if not generation:
                problems.append(f"boot/{role}: no born generation in agents/{role}/lineage.jsonl to bind the boot to")
            queries.append({"agent": role, "generation": generation, "run": None})
            #: A startup signal is judged present, never by its wording (talos-t78, 2026-09-13: the
            #: counted Day 1 failed on Darin's complete signal lacking the words "startup" and
            #: "report"). Whether the agent booted is the activation primitive's fact, below.
            if not _final_output(artifacts, stage, role).strip():
                problems.append(f"boot/{role}: the final output is empty; no startup signal was delivered")
        #: the candidate's own activation-completion primitive decides "booted" for each role's
        #: first generation: one run_created for that agent and generation, its entry opened, the
        #: Active milestone and run_status complete (164: a JSON object is not a completed boot)
        for query, fact in zip(queries, candidate_activation_facts(mutable, queries)):
            if query["generation"] and not fact.get("ok"):
                problems.append(f"boot/{query['agent']}: the candidate's activation reader finds no completed boot for "
                                f"{query['agent']} {query['generation']}: {fact.get('error')}")

    elif stage == "bus":
        view = view if view is not None else candidate_bus_view(mutable)
        reader_problem = _reader_problem("bus", view)
        if reader_problem:
            problems.append(reader_problem)
        identities: Dict[str, set] = {}
        for hop in ring:
            hop_problems, _rid, ids = _hop_problems("bus", hop, view, record)
            problems.extend(hop_problems)
            for role, uid in ids.items():
                if uid:
                    identities.setdefault(role, set()).add(uid)
        for role, uids in sorted(identities.items()):
            if len(uids) > 1:
                problems.append(f"bus: {role} speaks with more than one identity ({', '.join(sorted(uids))}); "
                                f"one role, one party")
        #: the closing drain (725): the first sender, after the final recipient has run
        #: Decided by the candidate's own answered-state scan for the first sender's party, never
        #: by the agent's wording (talos-t78, 2026-09-13; Argus A180 hold 794: a heading substring
        #: in prose is still prose). The first real Day 1 failed here on Po writing "Unanswered
        #: reply-required requests: none listed." over a log whose three requests all had final
        #: replies. An unavailable view already raises its own reader problem above.
        first_sender_uids = identities.get(RING[0][0]) or set()
        outstanding = (view.get("outstanding") or {}) if view.get("available") else {}
        if not _final_output(artifacts, stage, turn_key(RING[0][0], "drain-final")).strip():
            problems.append("bus: the first sender's closing drain turn produced no output")
        if any(outstanding.get(uid) for uid in first_sender_uids):
            problems.append("bus: the first sender's closing drain still reports an unanswered request")

    elif stage == "late-reply":
        view = view if view is not None else candidate_bus_view(mutable)
        reader_problem = _reader_problem("late-reply", view)
        if reader_problem:
            problems.append(reader_problem)
        hop = (stages.get("late-reply") or {}).get("late_hop") or {}
        if not hop:
            problems.append("late-reply: the record names no late hop (sender, recipient, challenge)")
        else:
            hop_problems, request_id, ids = _hop_problems("late-reply", hop, view, record)
            problems.extend(hop_problems)
            sender = str(hop.get("sender") or LATE_HOP[0])
            held_turn = _final_output(artifacts, stage, turn_key(sender, "drain-held"))
            released_turn = _final_output(artifacts, stage, turn_key(sender, "drain-released"))
            #: the orchestrator's snapshots of the candidate's own SENDER view (check-events --sent
            #: --json), judged by the ids in its JSON rows: outstanding during the hold, resolved after
            during = artifacts / DRAINS_DIR / f"during-hold-{sender}.json"
            after = artifacts / DRAINS_DIR / f"after-release-{sender}.json"
            if not during.is_file() or not after.is_file():
                problems.append("late-reply: the sender's drain snapshots during the hold and after the release "
                                "were not retained")
            elif request_id:
                held, why = _sent_snapshot_ids(during, ids.get(sender, ""))
                if held is None:
                    problems.append(f"late-reply: the during-hold snapshot {why}; outstanding during the hold cannot "
                                    f"be shown")
                elif request_id not in held:
                    problems.append(f"late-reply: the drain during the hold does not show {request_id} outstanding")
                released, why = _sent_snapshot_ids(after, ids.get(sender, ""))
                if released is None:
                    problems.append(f"late-reply: the after-release snapshot {why}; resolution after the release "
                                    f"cannot be shown")
                elif request_id in released:
                    problems.append(f"late-reply: the drain after the release still lists {request_id} as "
                                    f"outstanding; the withheld recipient did not resolve it")
            #: Outstanding-during-the-hold is the retained sender-view snapshot's fact. The held turn
            #: shows the sender SAW its outstanding request (A180): the prompt runs the sender view
            #: (check-events --as <sender> --sent), whose rendered row prints the request's headline with
            #: the planted late challenge, and the prompt never carries it. The only test on the agent's
            #: words is that planted token as a plain substring; the released turn is judged present.
            planted_late = str(hop.get("challenge") or "")
            if not held_turn.strip():
                problems.append("late-reply: the sender's own drain turn during the hold produced no output")
            elif planted_late and planted_late not in held_turn:
                problems.append(f"late-reply: the sender's own drain turn during the hold never quotes the planted "
                                f"late challenge {planted_late} its sender view prints; it did not show the sender "
                                f"saw its outstanding request")
            if not released_turn.strip():
                problems.append("late-reply: the sender's own drain turn after the release produced no output")
        if (record.get("bounds") or {}).get("late_replies"):
            problems.append("late-reply: a reply arrived after the bound; late evidence requires an explicit rerun")

    elif stage == "fresh-context-return":
        sessions = _all_sessions(artifacts)
        for role in ROLES:
            loaded = facts.get(role)
            if loaded is None:
                continue
            problems.extend(_fresh_request_problems(artifacts, stage, role))
            prior = {sid for st, key, sid in sessions
                     if st in ("boot", "bus", "late-reply") and _key_role(key) == role and sid}
            sid = str(loaded.get("session_id") or "")
            if sid and sid in prior:
                problems.append(f"fresh-context-return/{role}: the session id {sid} was already used in an earlier "
                                f"stage; not a fresh context")
            out = _final_output(artifacts, stage, role)
            if not out.strip():
                problems.append(f"fresh-context-return/{role}: the returned session's final output is empty")
            late = (stages.get("late-reply") or {}).get("late_hop") or {}
            hops = ring + ([late] if isinstance(late, dict) and late else [])
            sent = [str(h.get("challenge")) for h in hops if h.get("sender") == role and h.get("challenge")]
            answered = [str(h.get("challenge")) for h in hops if h.get("recipient") == role and h.get("challenge")]
            #: any planted challenge this identity sent / answered counts: the prompt asks for 'which', and
            #: cal sent two (ring + late) and darin answered two; recall of either is recovery from disk
            if sent and not any(c in out for c in sent):
                problems.append(f"fresh-context-return/{role}: the recovered state quotes none of the challenges this "
                                f"identity sent ({', '.join(sent)}); recovery from the persisted Studio is not shown")
            if answered and not any(c in out for c in answered):
                problems.append(f"fresh-context-return/{role}: the recovered state quotes none of the challenges this "
                                f"identity answered ({', '.join(answered)}); recovery from the persisted Studio is "
                                f"not shown")

    elif stage == "retirement":
        captured = (stages.get("retirement") or {}).get("captured") or {}
        generation = str(captured.get("generation") or "")
        run_name = str(captured.get("activation_run") or "")
        if not generation:
            problems.append("retirement: no predecessor generation was captured before the action (725: the "
                            "audit targets the captured generation, never the current card)")
        before = captured.get("captains_log_before")
        after = captured.get("captains_log_after")
        if not isinstance(before, dict) or not isinstance(after, dict):
            problems.append(f"retirement: no Captain's Log fact was captured around the retiring turn "
                            f"({CAPTAINS_LOG_REL}); the append cannot be shown")
        elif before.get("bytes") is None and after.get("bytes") is None:
            #: Not applicable, never a pass or a miss: this Studio keeps no Captain's Log before or after
            #: the turn. The candidate's own retire driver reads that as N/A (Mike-ruled v1.96 first-minute
            #: item 5, b2337011c), and a fresh box ships no log. The real 5098dc36 run failed here with a
            #: retirement the product called complete. Creating the log still passes; an existing log
            #: must still grow with its history as the prefix.
            pass
        elif not after.get("bytes") or int(after["bytes"]) <= int(before.get("bytes") or 0) \
                or (before.get("bytes") and after.get("prefix_sha256") != before.get("sha256")):
            problems.append(f"retirement: the retiring turn did not append to or create {CAPTAINS_LOG_REL} "
                            f"(agent retirement playbook step 4); its wording is never judged, the append is "
                            f"({before.get('bytes')} -> {after.get('bytes')} bytes)")
        entry_before = captured.get("entry_before")
        entry_after = captured.get("entry_after")
        if not isinstance(entry_before, dict) or not isinstance(entry_after, dict) or not entry_before.get("path"):
            problems.append(f"retirement: no unified-entry fact was captured around the retiring turn for "
                            f"{RETIRING_ROLE}; the crew-surface practice cannot be shown")
        elif entry_after.get("path") != entry_before.get("path") or not entry_after.get("body_bytes"):
            #: A180 e33 review: a deleted or emptied entry has a null/empty after-image, which differs
            #: from the old digest but is no update. A usable after snapshot of the SAME entry comes first.
            problems.append(f"retirement: the unified entry {entry_before['path']} is missing or empty after the "
                            f"retiring turn; deletion is not the close update step 6 asks for")
        elif generation and entry_before.get("generation") == generation:
            if entry_after.get("body_sha256") == entry_before.get("body_sha256"):
                problems.append(f"retirement: the unified entry {entry_before['path']} still represented {generation} "
                                f"and its body was not updated by the retiring turn (agent retirement playbook step 6: "
                                f"close and successor priorities); only its body change is judged, never its wording")
        elif entry_after.get("body_sha256") != entry_before.get("body_sha256"):
            problems.append(f"retirement: a successor already owned the unified entry {entry_before['path']}, and the "
                            f"retiring turn changed its body; step 6 requires it left byte-for-byte unchanged")
        if not run_name:
            problems.append("retirement: no predecessor activation run was captured before the action")
        elif not run_name.startswith(f"agent-activation-{RETIRING_ROLE}-"):
            problems.append(f"retirement: the captured activation run {run_name} is not {RETIRING_ROLE}'s")
        elif generation:
            #: the captured run must be THE completed boot of the captured generation, by the
            #: candidate's own primitive (run-bound: the folder the record names, no other)
            fact = candidate_activation_facts(
                mutable, [{"agent": RETIRING_ROLE, "generation": generation, "run": f"playbook-runs/{run_name}"}])[0]
            if not fact.get("ok"):
                problems.append(f"retirement: the captured activation run {run_name} is not {RETIRING_ROLE} "
                                f"{generation}'s completed boot: {fact.get('error')}")
        rows = _lineage_rows(mutable, RETIRING_ROLE)
        retired = [r for r in rows if (r.get("t") == "retired" or r.get("letter")) and
                   (not generation or str(r.get("gen") or "") == generation)]
        if not retired:
            problems.append(f"retirement: agents/{RETIRING_ROLE}/lineage.jsonl records no retirement of "
                            f"generation {generation or '(uncaptured)'}")
        elif len(retired) != 1:
            problems.append(f"retirement: {len(retired)} retirement lines for {generation}; the procedure is once-only")
        else:
            letter = str(retired[0].get("letter") or "")
            if not letter or not (mutable / letter).is_file():
                problems.append(f"retirement: the lineage names no handoff letter on disk ({letter or 'none'})")
            elif not (mutable / letter).read_text(encoding="utf-8", errors="replace").strip():
                problems.append("retirement: the handoff letter is empty")

    elif stage == "successor":
        captured = (stages.get("retirement") or {}).get("captured") or {}
        generation = str(captured.get("generation") or "")
        run_name = str(captured.get("activation_run") or "")
        rows = _lineage_rows(mutable, RETIRING_ROLE)
        retired_at = next((i for i, r in enumerate(rows) if (r.get("t") == "retired" or r.get("letter"))
                           and (not generation or str(r.get("gen") or "") == generation)), None)
        births_after = [r for i, r in enumerate(rows) if r.get("t") == "born" and retired_at is not None and i > retired_at]
        if retired_at is None or not births_after:
            problems.append(f"successor: agents/{RETIRING_ROLE}/lineage.jsonl records no birth after the retirement "
                            f"of {generation or '(uncaptured)'}")
        elif generation and str(births_after[-1].get("gen") or "") == generation:
            problems.append(f"successor: the birth after the retirement carries the predecessor's own generation "
                            f"{generation}; no generation progressed")
        problems.extend(_fresh_request_problems(artifacts, stage, RETIRING_ROLE))
        loaded = facts.get(RETIRING_ROLE)
        if loaded is not None:
            sid = str(loaded.get("session_id") or "")
            prior = {s for st, key, s in _all_sessions(artifacts)
                     if st != "successor" and _key_role(key) == RETIRING_ROLE and s}
            if sid and sid in prior:
                problems.append(f"successor: the session id {sid} was already used by {RETIRING_ROLE} in an earlier "
                                f"stage; the successor is not a fresh process")
        #: the successor's OWN completed boot: the candidate's primitive for the generation born
        #: after the retirement, and it must be a run other than the captured one
        successor_generation = str(births_after[-1].get("gen") or "") if births_after else ""
        if successor_generation and successor_generation != generation:
            fact = candidate_activation_facts(
                mutable, [{"agent": RETIRING_ROLE, "generation": successor_generation, "run": None}])[0]
            if not fact.get("ok"):
                problems.append(f"successor: the candidate's activation reader finds no completed boot for "
                                f"{RETIRING_ROLE} {successor_generation}: {fact.get('error')}")
            elif run_name and str(fact.get("path") or "") == f"playbook-runs/{run_name}":
                problems.append(f"successor: {RETIRING_ROLE} {successor_generation}'s boot is the captured run "
                                f"{run_name}; the successor did not boot through its own activation")
        #: the letter is the one the captured generation's OWN lineage line names — never
        #: another file in the folder (164: an unrelated letter's challenge must not count)
        letter_rel = str(rows[retired_at].get("letter") or "") if retired_at is not None else ""
        letter_path = (mutable / letter_rel) if letter_rel else None
        #: the PLANTED challenge (recorded at the capture), matched as a plain substring of the letter
        #: and of the successor's output: never a token cut out of agent-formatted prose
        planted = str(captured.get("letter_challenge") or "")
        if letter_path is None or not letter_path.is_file():
            problems.append("successor: the captured generation's lineage line names no handoff letter on disk; "
                            "there is nothing for the successor to recover from")
        elif not planted.startswith("ch-letter-"):
            problems.append("successor: the record carries no planted letter challenge "
                            "(stages.retirement.captured.letter_challenge); recovery cannot be judged")
        elif planted not in letter_path.read_text(encoding="utf-8", errors="replace"):
            problems.append(f"successor: the predecessor's letter {letter_rel} does not carry the planted challenge "
                            f"{planted}")
        elif planted not in _final_output(artifacts, stage, RETIRING_ROLE):
            problems.append(f"successor: the successor did not recover the challenge {planted} from the "
                            f"predecessor's letter {letter_rel}")
        audit_rel = str((stages.get("successor") or {}).get("audit") or "")
        audit = artifacts / audit_rel if audit_rel else None
        if audit is None or not audit.is_file():
            problems.append("successor: no retained retirement audit (the candidate's own retirement driver, "
                            "read-only, for the captured generation) — unavailable, not verified")
        else:
            try:
                report = json.loads(audit.read_text(encoding="utf-8"))
            except ValueError:
                report = {}
            if not isinstance(report, dict):
                report = {}
            if str(report.get("generation") or "") != generation or str(report.get("agent") or "") != RETIRING_ROLE:
                problems.append(f"successor: the retained audit targets {report.get('agent')} {report.get('generation')}, "
                                f"not the captured {RETIRING_ROLE} {generation}")
            #: the audit is bound to the retiring agent's REGISTERED party: without the uids the
            #: driver's drain and crew-surface observers see nothing
            invoked = report.get("invoked_with") if isinstance(report.get("invoked_with"), dict) else {}
            if not invoked.get("party_uid") or not invoked.get("unified_entry_uid"):
                problems.append(f"successor: the retirement audit for {generation} was run without {RETIRING_ROLE}'s "
                                f"party uid and unified entry uid; its drain and crew-surface steps observed nothing")
            else:
                view = view if view is not None else candidate_bus_view(mutable)
                registered = str(((view.get("identities") or {}).get(RETIRING_ROLE) or {}).get("party_uid") or "")
                if registered and str(invoked.get("party_uid")) != registered:
                    problems.append(f"successor: the retirement audit scanned party {invoked.get('party_uid')}, not "
                                    f"{RETIRING_ROLE}'s registered party {registered}")
            #: every step binds except the prose-shaped observers (REPORT_ONLY_AUDIT_STEPS): an open
            #: Captain's Log or Reflection is reported, and the driver's own overall/exit code must still
            #: agree with what it lists (A180: no verdict on agent wording)
            overall = str(report.get("overall") or "")
            open_steps = [str(s) for s in (report.get("open_steps") or [])]
            binding_open = [s for s in open_steps if s not in REPORT_ONLY_AUDIT_STEPS]
            if overall != "complete" and (binding_open or not open_steps):
                problems.append(f"successor: the retirement audit for {generation} reports {overall or 'nothing'}, "
                                f"not complete")
            if overall == "complete" and open_steps:
                problems.append(f"successor: the retirement audit for {generation} reports complete while listing "
                                f"open steps {open_steps}")
            try:
                exit_code = int(report.get("exit_code", 0) or 0)
            except (TypeError, ValueError):
                exit_code = -1
            if exit_code != (0 if overall == "complete" else 1):
                problems.append(f"successor: the retirement audit for {generation} exited {exit_code}; the driver "
                                f"exits 0 only when every required practice is complete")
            if binding_open:
                problems.append(f"successor: the retirement audit lists open steps {binding_open}")
            steps = report.get("steps")
            if not isinstance(steps, dict) or not steps:
                problems.append("successor: the retirement audit carries no per-step verdicts")
            else:
                for label, step in steps.items():
                    status = step.get("status") if isinstance(step, dict) else step
                    if label == "Close debt (row vs driver)":
                        #: The driver's row comparison reports evidence, not a required-practice
                        #: verdict. Dispatch first: even generic passing statuses are invalid here.
                        if str(status) not in ("no-debt-recorded", "agree", "DISAGREE"):
                            problems.append(f"successor: the retirement audit diagnostic {label!r} reads "
                                            f"unrecognized status {status!r}")
                        continue
                    if str(status) in ("complete", "not applicable") or \
                            (label in REPORT_ONLY_AUDIT_STEPS and str(status) == "open"):
                        continue
                    problems.append(f"successor: the retirement audit step {label!r} reads {status!r}, not complete")
    return problems


def verify_stages(record: Dict[str, Any], evidence_dir: Path, *, now: Optional[datetime] = None) -> List[str]:
    """Every stage's problems over the retained artifacts and the mutable box the record
    names, plus the run-wide facts: every turn a fresh process, and the recorded executor
    the runner rather than one of the scenario's own identities."""
    workspace = record.get("workspace") if isinstance(record.get("workspace"), dict) else {}
    mutable = Path(str(workspace.get("mutable") or ""))
    if not str(workspace.get("mutable") or "") or not mutable.is_dir():
        return [f"the mutable box {workspace.get('mutable') or '(unset)'} is not retained on this machine: the "
                f"stage facts are unavailable, not verified"]
    evidence_dir = Path(evidence_dir)
    view = candidate_bus_view(mutable)
    problems: List[str] = []
    for stage in STAGES:
        entry = (record.get("stages") or {}).get(stage) or {}
        if entry.get("verdict") != "pass":
            problems.append(f"{stage}: recorded verdict {entry.get('verdict')!r}")
        problems.extend(verify_stage(stage, record, evidence_dir, mutable, now=now, view=view))
    seen: Dict[str, List[str]] = {}
    for stage, key, sid in _all_sessions(evidence_dir):
        if sid:
            seen.setdefault(sid, []).append(f"{stage}/{key}")
    for sid, where in sorted(seen.items()):
        if len(where) > 1:
            problems.append(f"session {sid} appears in {len(where)} turns ({', '.join(where)}); every turn is a "
                            f"fresh process")
    execution = record.get("execution") if isinstance(record.get("execution"), dict) else {}
    executor_uid = str(execution.get("executor_principal_uid") or "")
    if not executor_uid or not str(execution.get("executor") or "").strip():
        problems.append("execution: the record carries no executor_principal_uid/executor; the original executor "
                        "is unbound and the run does not qualify")
    else:
        personas = set()
        for hop in (record.get("bus_ring") or []):
            if not isinstance(hop, dict):
                continue
            request = _find_request(view.get("union") or [], str(hop.get("sender") or ""),
                                    str(hop.get("recipient") or ""), str(hop.get("challenge") or ""),
                                    view.get("identities") or {})
            if request is not None:
                personas.update({str(request.get("source_uid") or ""), str(request.get("subject") or "")})
        personas.discard("")
        if executor_uid in personas:
            problems.append(f"execution: the recorded executor {executor_uid} is one of the scenario's own identities; "
                            f"the executor is the runner, never a persona")
    return problems


# ---------------------------------------------------------------------------
# The evidence fingerprint — the shared seam adoption revalidates against (Argus, 727/728)
# ---------------------------------------------------------------------------

#: The candidate tools whose behaviour the verifier consumes (the reader and its dependency
#: graph under vault/tools/lib are consumed proof: a changed reader is changed evidence).
CONSUMED_TOOL_FILES = ("vault/tools/tropo-check-events.py", "vault/tools/tropo-emit-event.py",
                       "vault/tools/tropo-retire-driver.py")
FINGERPRINT_SCHEMA_VERSION = 1


def evidence_fingerprint(record: Dict[str, Any], evidence_dir: Path) -> Dict[str, Any]:
    """A stable inventory of every fact the verifier consumes, for adoption to compare before
    and after verification, before append, and on later harness reads.

    {"schema_version": 1, "files": [{"path", "sha256", ...}, ...]} sorted by path, no invocation
    times: `artifacts/<rel>` for every file under the evidence directory except the record
    itself (each retained final output also carries `bytes` and `modified_at` — the same
    normalized values the adapter's own corroboration compares, retained-file evidence, not
    a clock); `mutable/<rel>` for the consumed world proof (the Studio identity, each role's
    lineage and letters, every activation journal, the event streams AND every companion body
    file a terminal reply resolves to by the candidate reader's own rule, the consumed tools
    and the whole `vault/tools/lib`); one row `pristine` whose hash is the tree fold.

    REQUIRED consumed proof is enumerated from the record's own identities and the box, and a
    missing or unreadable item REFUSES (`fingerprint-incomplete`) — never a shorter list: every
    artifact the record lists with its retained stream, final output and request file; the
    Studio identity; lineage for the retiring role and every companion; the letter the
    captured generation's lineage line names; a journal in every activation run folder of the
    three roles and the captured run's own; at least one event stream; every companion a
    terminal reply references; the candidate's reader and its two primitives
    (event_identity, lifecycle_target); the pristine tree.
    """
    if not isinstance(record, dict):
        raise ScenarioRefusal("fingerprint-incomplete", "the scenario record is not a mapping")
    workspace = record.get("workspace") if isinstance(record.get("workspace"), dict) else {}
    artifacts = Path(evidence_dir).resolve()
    mutable = Path(str(workspace.get("mutable") or "")).resolve() if str(workspace.get("mutable") or "") else None
    pristine = Path(str(workspace.get("pristine") or "")).resolve() if str(workspace.get("pristine") or "") else None
    for label, root in (("artifacts", artifacts), ("mutable", mutable), ("pristine", pristine)):
        if root is None or not root.is_dir():
            raise ScenarioRefusal("fingerprint-incomplete",
                                  f"the {label} directory {root or '(unset)'} is not retained; the consumed proof "
                                  f"cannot be inventoried")

    def refuse(what: str) -> None:
        raise ScenarioRefusal("fingerprint-incomplete", f"{what}; the consumed proof is incomplete")

    def require(path: Path, what: str) -> None:
        if not path.is_file():
            refuse(f"{what} ({path}) is missing")

    rows: List[Dict[str, Any]] = []

    def add(prefix: str, root: Path, path: Path, **meta: Any) -> None:
        try:
            digest = _sha256_file(path)
        except OSError as exc:
            raise ScenarioRefusal("fingerprint-incomplete", f"{path} is unreadable: {exc}") from exc
        row: Dict[str, Any] = {"path": f"{prefix}/{path.relative_to(root).as_posix()}", "sha256": digest}
        row.update(meta)
        rows.append(row)

    # -- artifacts: everything retained, and everything the record lists must be there ------
    for row in record.get("artifacts") or []:
        if not isinstance(row, dict):
            continue
        rel = str(row.get("path") or "")
        if not rel:
            continue
        listed = artifacts / rel
        require(listed, f"the listed artifact {rel}")
        if str(row.get("kind") or "") == "agent-result":
            for sibling in (ada.JSONL_NAME, ada.FINAL_OUTPUT_NAME, ada.REQUEST_FILE_NAME):
                require(listed.parent / sibling, f"the retained {sibling} beside {rel}")
    for path in sorted(artifacts.rglob("*")):
        if not path.is_file() or path.name == SCENARIO_RECORD_NAME:
            continue
        if path.name == ada.FINAL_OUTPUT_NAME:
            stat = path.stat()
            #: the adapter's own corroboration facts for this file (size and normalized mtime):
            #: retained-file evidence the reader compares, so a touched file is a changed fact
            add("artifacts", artifacts, path, bytes=stat.st_size, modified_at=ada._iso(stat.st_mtime))
        else:
            add("artifacts", artifacts, path)

    # -- the mutable world: required proof named from the record and the box -----------------
    consumed: List[Path] = []
    identity = mutable / ".tropo" / "studio-identity.md"
    require(identity, "the Studio identity")
    consumed.append(identity)
    stages = record.get("stages") if isinstance(record.get("stages"), dict) else {}
    captured = (stages.get("retirement") or {}).get("captured") if isinstance(stages.get("retirement"), dict) else {}
    captured = captured if isinstance(captured, dict) else {}
    captured_generation = str(captured.get("generation") or "")
    captured_run = str(captured.get("activation_run") or "")
    runs_root = mutable / "playbook-runs"
    for role in ROLES:
        lineage = mutable / "agents" / role / "lineage.jsonl"
        if role != CONCIERGE or lineage.is_file():
            require(lineage, f"{role}'s lineage")
            consumed.append(lineage)
        transfers = mutable / "agents" / role / "transfers"
        if transfers.is_dir():
            consumed.extend(sorted(p for p in transfers.glob("*.md") if p.is_file()))
        folders = sorted(p for p in runs_root.glob(f"agent-activation-{role}-*") if p.is_dir()) if runs_root.is_dir() else []
        if not folders:
            refuse(f"no activation run folder for {role} under playbook-runs")
        for folder in folders:
            journal = folder / "run.jsonl"
            require(journal, f"the boot journal of {folder.name}")
            consumed.append(journal)
    if captured_run:
        require(runs_root / captured_run / "run.jsonl", f"the captured activation run {captured_run}'s journal")
    if captured_generation:
        letter_rel = ""
        for row in _lineage_rows(mutable, RETIRING_ROLE):
            if (row.get("t") == "retired" or row.get("letter")) and str(row.get("gen") or "") == captured_generation:
                letter_rel = str(row.get("letter") or "")
        if letter_rel:
            require(mutable / letter_rel, f"the handoff letter {letter_rel} the captured generation's lineage names")
    events_root = mutable / "vault" / "events"
    streams = sorted(p for p in events_root.rglob("*") if p.is_file()) if events_root.is_dir() else []
    if not [p for p in streams if p.suffix == ".jsonl"]:
        refuse("no event stream under vault/events")
    consumed.extend(streams)
    #: the companion body files terminal replies resolve to, by the candidate reader's OWN rule,
    #: read in the candidate's process; a referenced companion that does not resolve is missing
    #: consumed proof (the reader would read that reply as non-terminal)
    view = candidate_bus_view(mutable)
    if not view.get("available"):
        refuse(f"the candidate's own reader could not run in the box ({view.get('error') or 'unavailable'}), so the "
               f"companion files its terminal replies consume cannot be resolved")
    if view.get("companions_missing"):
        refuse(f"terminal replies reference companion files that do not resolve under vault/events/files: "
               f"{', '.join(sorted(view['companions_missing']))}")
    for rel in sorted(set(view.get("companions") or [])):
        path = mutable / rel
        require(path, f"the companion file {rel}")
        if path not in consumed:
            consumed.append(path)
    #: the unified agent entries the candidate's identity resolver reads to bind each hop's
    #: envelope to a registered party
    agents_root = mutable / "vault" / "agents"
    if agents_root.is_dir():
        consumed.extend(sorted(p for p in agents_root.glob("*.md") if p.is_file()))
    #: the retiring agent's activation pointer: the uids the retirement audit was invoked with
    pointer = mutable / "agents" / RETIRING_ROLE / f"{RETIRING_ROLE}-activation.md"
    if pointer.is_file():
        consumed.append(pointer)
    tools_root = mutable / "vault" / "tools"
    for rel in ("tropo-check-events.py", "lib/event_identity.py", "lib/lifecycle_target.py"):
        require(tools_root / rel, f"the candidate's {rel}")
    for rel in CONSUMED_TOOL_FILES:
        path = mutable / rel
        if path.is_file():
            consumed.append(path)
    lib_root = tools_root / "lib"
    if not lib_root.is_dir():
        refuse("the candidate's vault/tools/lib is missing")
    consumed.extend(sorted(p for p in lib_root.rglob("*.py") if p.is_file() and "__pycache__" not in p.parts))
    seen: set = set()
    for path in consumed:
        if path in seen:
            continue
        seen.add(path)
        if path.is_file():
            add("mutable", mutable, path)
    rows.append({"path": "pristine", "sha256": sha256_of_tree(pristine)})
    rows.sort(key=lambda row: row["path"])
    return {"schema_version": FINGERPRINT_SCHEMA_VERSION, "files": rows}


def fingerprint_digest(fingerprint: Dict[str, Any]) -> str:
    """sha256 of the fingerprint's canonical JSON — what a wrapper or receipt may retain."""
    return hashlib.sha256(json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
