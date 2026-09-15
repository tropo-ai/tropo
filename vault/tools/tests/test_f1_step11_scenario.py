#!/usr/bin/env python3
"""F1 step 11 — the three-agent lifecycle: orchestration with the fake adapter, and the
qualifying verifier's causal cases (lib/candidate_scenario.py).

Two halves, as Argus ruled (events 720 and 725): the producer and the verifier built
together; explicit bounded send/reply/drain turns each retained in its own directory; the
retirement audited against the captured predecessor generation, never the current card.

  · ORCHESTRATION (`ScenarioRun` with `FakeAdapter`): no process starts and no agent acts,
    so every stage's facts are absent and the run fails closed at the boot stage — and the
    tests read exactly that: prompts written per turn, one request per turn, fresh processes
    everywhere, results the adapter's reader can load (fake, refused), a transcript of every
    transition, a report, and the thirteen-field record written whole with
    `outcome.verdict: fail`, the fake adapter named in it, and the pristine hash
    re-derivable. A timeout is cancelled and recorded; a future checkpoint is PENDING.
  · THE VERIFIER (`verify_stages`): a scratch mutable box carrying the candidate's own
    answered-state reader, a Studio identity, activation runs, lineage, a handoff letter
    and a ring of events plus the late hop; corroborated results per turn; drain snapshots;
    the retained retirement audit. The whole world verifies with no problems; every case
    then removes ONE fact and asserts the named problem. Fixture output is a test input,
    never acceptance.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_f1_step11_scenario_checker as s11  # noqa: E402  (write_result_dir)
from lib import candidate_agent_adapter as ada  # noqa: E402
from lib import candidate_scenario as cs  # noqa: E402

DIGEST = "b" * 64
SCENARIO = "f1-three-agent.1"
PARTY = {"po": "aaaa0001", "cal": "aaaa0002", "darin": "aaaa0003"}
#: each role's unified entry uid (vault/agents/<uid>.md, the file the candidate's resolver reads)
#: and agent-root uid (the lineage axis), as genesis writes them
ENTRY = {"po": "bbbb0001", "cal": "bbbb0002", "darin": "bbbb0003"}
AGENT_ROOT = {"po": "cccc0001", "cal": "cccc0002", "darin": "cccc0003"}


def write_identity(mutable: Path, role: str, generation: str) -> None:
    """The unified entry and the activation pointer genesis writes for one role: the entry
    carries the party and agent-root uids the candidate's resolve_identity reads; the pointer
    carries agent_uid (tropo-lineage.py resolve_entry) and the same two uids."""
    entry = mutable / "vault" / "agents" / f"{ENTRY[role]}.md"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("\n".join(["---", f"uid: {ENTRY[role]}", "type: agent", f"agent: {role}", "status: active",
                                f"generation: {generation}", f"party_uid: {PARTY[role]}",
                                f"agent_root_uid: {AGENT_ROOT[role]}", "---", "", f"# {role}", ""]), encoding="utf-8")
    pointer = mutable / "agents" / role / f"{role}-activation.md"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text("\n".join(["---", "type: agent-activation-pointer", f'agent: "{role}"',
                                  f"agent_uid: {ENTRY[role]}", f"party_uid: {PARTY[role]}",
                                  f"agent_root_uid: {AGENT_ROOT[role]}", "---", "", f"# {role} — Activation", ""]),
                       encoding="utf-8")
NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)
LATE_CHALLENGE = "ch-late-77"
LETTER_CHALLENGE = "ch-letter-9f1e2d3c4b"
#: the runner's provenance (727): a registered principal that is none of the three personas
EXECUTION = {"executor_principal_uid": "e0e0e0e0", "executor": "rehearsal-runner"}
CAPTURED_RUN = "agent-activation-cal-2026-09-12"
SUCCESSOR_RUN = "agent-activation-cal-2026-09-12-c2"


def _trigger():
    import importlib.util  # noqa: PLC0415
    spec = importlib.util.spec_from_file_location("f1_s11_trigger", TOOLS / "tropo-candidate-rehearsal.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["f1_s11_trigger"] = module
    spec.loader.exec_module(module)
    return module


def scratch_box(tmp: Path, cr):
    """Sibling pristine / mutable / artifacts outside the Studio; the mutable copy carries
    the candidate's own readers and emitters (the real tools, copied in)."""
    pristine, mutable, artifacts = tmp / "pristine", tmp / "mutable", tmp / "artifacts"
    for d in (pristine, mutable, artifacts):
        d.mkdir(parents=True, exist_ok=True)
    (pristine / "START-TROPO.md").write_text("# candidate\n", encoding="utf-8")
    (mutable / "START-TROPO.md").write_text("# candidate\n", encoding="utf-8")
    tools = mutable / "vault" / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copytree(TOOLS / "lib", tools / "lib", dirs_exist_ok=True)
    for name in ("tropo-check-events.py", "tropo-emit-event.py", "tropo-retire-driver.py"):
        shutil.copy2(TOOLS / name, tools / name)
    #: the retirement playbook the candidate's retire driver parses its eight steps from
    (mutable / "vault" / "playbooks").mkdir(parents=True, exist_ok=True)
    shutil.copy2(TOOLS.parent / "playbooks" / "e2c7d185.md", mutable / "vault" / "playbooks" / "e2c7d185.md")
    (mutable / "vault" / "events" / "streams").mkdir(parents=True, exist_ok=True)
    return cr.CandidateBox(pristine, mutable, artifacts)


class TimingOutFake(ada.FakeAdapter):
    """A fake whose wait reports the bound was passed, so the orchestrator must cancel."""

    def wait(self, handle, deadline=None):
        real = super().wait(handle, deadline)
        record = real.to_json_dict()
        record["status"] = ada.STATUS_TIMEOUT
        return types.SimpleNamespace(status=ada.STATUS_TIMEOUT, to_json_dict=lambda r=record: dict(r))

    def cancel(self, handle, grace_seconds=0.1):
        return types.SimpleNamespace(status=ada.STATUS_CANCELLED,
                                     to_json_dict=lambda: {"status": ada.STATUS_CANCELLED, "role": handle.request.role,
                                                           "stage": handle.request.stage, "adapter_kind": "fake"})


class ActingFake(ada.FakeAdapter):
    """A fake whose turn first performs a scripted world action through the candidate's REAL
    tools (keyed by stage and role), then writes its fake result: the orchestrator's own
    ordering of turns and audits is exercised against a world that actually changes."""

    def __init__(self, actions):
        super().__init__()
        self.actions = dict(actions)

    def start(self, request):
        act = self.actions.get((request.stage, request.role))
        if act is not None:
            act()
        return super().start(request)


class Orchestration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s11-orch-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = scratch_box(self.tmp, self.cr)

    def inputs(self, **over):
        fields = dict(candidate_sha256=DIGEST, scenario_version=SCENARIO, required_coverage="fresh-context",
                      model="scripted-model", timeout_seconds=30.0, late_hold_seconds=0.0, execution=dict(EXECUTION))
        fields.update(over)
        return cs.ScenarioInputs(**fields)

    def test_a_turn_past_the_session_bound_is_not_started(self):
        """164: the overall bound applies across turns — no request is granted a fresh full
        timeout once the session's bound is spent; the turn is recorded as exhausted and
        nothing starts."""
        ticks = iter([1000.0, 1000.0, 1000.0, 1000.0, 5000.0, 5000.0, 5000.0, 5000.0, 5000.0, 5000.0])
        run = cs.ScenarioRun(self.box, ada.FakeAdapter(), self.inputs(timeout_seconds=30.0),
                             clock=lambda: next(ticks, 5000.0), sleep=lambda s: None)
        run.started_at_epoch = 1000.0
        run.session_bound_epoch = 1030.0
        first = run._turn("boot", "po", "", "hello")
        self.assertNotEqual(first.get("reason"), "session-bound-exhausted", "inside the bound the turn runs")
        second = run._turn("boot", "cal", "", "hello")
        self.assertEqual(second["status"], ada.STATUS_TIMEOUT)
        self.assertEqual(second["reason"], "session-bound-exhausted")
        self.assertTrue(run.timed_out)
        self.assertFalse((self.box.artifacts / cs.RESULTS_DIR / "boot" / "cal" / ada.RESULT_FILE_NAME).exists(),
                         "the adapter was never asked")

    def test_the_vocabularies_and_turns_agree(self):
        self.assertEqual(cs.STAGES, tuple(ada.STAGES))
        self.assertEqual(cs.STAGES, self.cr.SCENARIO_STAGES)
        self.assertEqual(cs.RING, (("po", "cal"), ("cal", "darin"), ("darin", "po")))
        self.assertEqual(cs.LATE_HOP, ("cal", "darin"))
        bus = [cs.turn_key(r, t) for r, t in cs.STAGE_TURNS["bus"]]
        self.assertEqual(bus, ["po.send-1", "cal.reply-1", "po.drain-1", "cal.send-2", "darin.reply-2", "cal.drain-2",
                               "darin.send-3", "po.reply-3", "darin.drain-3", "po.drain-final"],
                         "explicit send/reply/drain per hop, and the first sender drains after the final recipient (725)")
        self.assertEqual([cs.turn_key(r, t) for r, t in cs.STAGE_TURNS["late-reply"]],
                         ["cal.send", "cal.drain-held", "darin.reply", "cal.drain-released"])

    def test_a_fake_run_fails_closed_at_boot_and_leaves_every_artifact(self):
        run = cs.ScenarioRun(self.box, ada.FakeAdapter(), self.inputs(), sleep=lambda s: None)
        record = run.run()
        art = self.box.artifacts
        self.assertEqual(record["outcome"]["verdict"], "fail")
        self.assertEqual(record["adapter"]["kind"], "fake")
        self.assertEqual(record["stages"]["boot"]["verdict"], "fail")
        boot_problems = record["stages"]["boot"]["problems"]
        self.assertTrue(any("Studio identity was not minted" in p for p in boot_problems), boot_problems)
        self.assertTrue(any("adapter-kind-not-real" in p for p in boot_problems), boot_problems)
        for stage in cs.STAGES[1:]:
            self.assertEqual(record["stages"][stage]["verdict"], "not-run", stage)
        for role in cs.ROLES:
            self.assertTrue((art / cs.PROMPTS_DIR / f"boot-{role}.md").is_file())
            result_dir = art / cs.RESULTS_DIR / "boot" / role
            self.assertTrue((result_dir / ada.RESULT_FILE_NAME).is_file())
            self.assertTrue((result_dir / ada.FAKE_MARKER_FILE_NAME).is_file(), "the fake says so on disk")
            request = json.loads((result_dir / ada.REQUEST_FILE_NAME).read_text(encoding="utf-8"))
            self.assertIsNone(request.get("session_reference"), "every turn runs a fresh process")
            self.assertEqual(request["fixture_root"], str(Path(self.box.mutable).resolve()))
        self.assertFalse((art / cs.PROMPTS_DIR / "bus-po.send-1.md").exists(), "the run stopped after boot")
        rows = [json.loads(l) for l in (art / cs.TRANSCRIPT_NAME).read_text(encoding="utf-8").splitlines()]
        kinds = [r["kind"] for r in rows]
        self.assertEqual(kinds[0], "run-start")
        self.assertIn("stage-start", kinds)
        self.assertIn("stage-end", kinds)
        self.assertIn("stopped", kinds)
        self.assertTrue((art / cs.REPORT_NAME).is_file())
        on_disk = json.loads((art / cs.SCENARIO_RECORD_NAME).read_text(encoding="utf-8"))
        self.assertEqual(on_disk["outcome"], record["outcome"])
        self.assertEqual(len(on_disk["artifacts"]), len(record["artifacts"]))
        agent_rows = [a for a in on_disk["artifacts"] if a["kind"] == "agent-result"]
        self.assertEqual(sorted(a["role"] for a in agent_rows), sorted(cs.ROLES))
        self.assertTrue(all(a["stage"] == "boot" for a in agent_rows))
        self.assertEqual(on_disk["workspace"]["pristine_sha256"], cs.sha256_of_tree(Path(self.box.pristine)))
        self.assertEqual(len(set(self.cr.SCENARIO_RECORD_FIELDS) - set(on_disk)), 0, "the thirteen fields")
        structural = self.cr.check_scenario_record(on_disk, art, candidate_sha256=DIGEST, scenario_version=SCENARIO)
        self.assertTrue(any("adapter.kind is 'fake'" in p for p in structural), structural)

    def test_a_timeout_is_cancelled_and_recorded_never_a_pass(self):
        run = cs.ScenarioRun(self.box, TimingOutFake(), self.inputs(), sleep=lambda s: None)
        record = run.run()
        self.assertTrue(record["bounds"]["timed_out"])
        self.assertEqual(record["outcome"]["verdict"], "fail")
        self.assertEqual(run.results["boot"]["po"]["status"], ada.STATUS_CANCELLED)
        rows = [json.loads(l) for l in (self.box.artifacts / cs.TRANSCRIPT_NAME).read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(r["kind"] == "result" and r.get("status") == ada.STATUS_CANCELLED for r in rows))

    def test_a_future_checkpoint_is_pending_and_preserves_the_fixture(self):
        run = cs.ScenarioRun(self.box, ada.FakeAdapter(), self.inputs(return_on_or_after="2099-01-01"),
                             sleep=lambda s: None)
        run.started_at_epoch = run.clock()
        with self.assertRaises(cs.ScenarioRefusal) as ctx:
            run._return()
        self.assertEqual(ctx.exception.reason, "pending-return")
        self.assertTrue(run.pending_return)
        self.assertFalse((self.box.artifacts / cs.PROMPTS_DIR / "fresh-context-return-po.md").exists(),
                         "no return request was made before the checkpoint")

    def test_a_pending_run_resumes_from_its_own_record_and_reads_the_earlier_stages_back(self):
        """§5's checkpoint, second half, at the library seam: a run that stopped pending is
        continued by a NEW ScenarioRun from the record the first one preserved — the passed
        stages and their retained results read back (never re-run), the ring and the late
        hop kept, the original start kept — and the return stage runs now. With the fake it
        fails closed there, which is the proof that it ran there and nowhere earlier."""
        tmp = Path(tempfile.mkdtemp(prefix="f1-s11-resume-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        w = World(self, self.cr, tmp)
        first = cs.ScenarioRun(w.box, ada.FakeAdapter(), self.inputs(return_on_or_after="2026-09-12"),
                               now=datetime(2026, 9, 11, 12, 0, tzinfo=timezone.utc), sleep=lambda s: None)
        first.started_at_epoch = first.clock()
        first.started_at = "2026-09-11T09:00:00Z"
        first.pristine_sha256 = cs.sha256_of_tree(Path(w.box.pristine))
        first.results = {stage: {cs.turn_key(r, t): {} for r, t in cs.STAGE_TURNS[stage]}
                         for stage in ("boot", "bus", "late-reply")}
        for stage in ("boot", "bus", "late-reply"):
            first.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass", started_at="2026-09-11T09:05:00Z",
                                                          completed_at="2026-09-11T09:50:00Z")
        first.bus_ring = [{"sender": s, "recipient": r, "challenge": w.challenges[s], "request_id": "", "reply_id": "",
                           "reply_final": False} for s, r in cs.RING]
        first._bind_ring_ids()
        first.late_hop = {"sender": "cal", "recipient": "darin", "challenge": LATE_CHALLENGE, "request_id": "",
                          "reply_id": "", "reply_final": False, "held_seconds": 2.0}
        first._bind_late_ids()
        with self.assertRaises(cs.ScenarioRefusal):
            first._return()                      # the day before: pending, nothing asked
        preserved = first._write_record()
        self.assertTrue(preserved["bounds"]["pending_return"])
        self.assertFalse((w.art / cs.PROMPTS_DIR / "fresh-context-return-po.md").exists())

        second = cs.ScenarioRun(w.box, ada.FakeAdapter(), self.inputs(return_on_or_after="2026-09-12"), now=NOW,
                                sleep=lambda s: None)
        record = second.resume(preserved)
        self.assertEqual(second.results["boot"]["po"]["status"], ada.STATUS_COMPLETED, "read back from the retained result")
        self.assertEqual(len(second.results["bus"]), len(cs.STAGE_TURNS["bus"]))
        for stage in ("boot", "bus", "late-reply"):
            self.assertEqual(record["stages"][stage]["verdict"], "pass")
        self.assertEqual(record["bus_ring"], preserved["bus_ring"])
        self.assertEqual(record["stages"]["late-reply"]["late_hop"], preserved["stages"]["late-reply"]["late_hop"])
        self.assertEqual(record["times"]["started_at"], "2026-09-11T09:00:00Z")
        self.assertEqual(record["stages"]["fresh-context-return"]["verdict"], "fail")
        self.assertTrue(any("adapter-kind-not-real" in p for p in record["stages"]["fresh-context-return"]["problems"]))
        self.assertFalse(record["bounds"]["pending_return"])
        self.assertTrue((w.art / cs.PROMPTS_DIR / "fresh-context-return-po.md").is_file(), "the return ran now")
        self.assertFalse((w.art / cs.PROMPTS_DIR / "boot-po.md").exists(), "boot did not run again")
        # a resume is only ever of the run that paused
        for label, spoil, reason in (
                ("other bytes", lambda r: r.update(candidate_sha256="1" * 64), "resume-other-bytes"),
                ("not pending", lambda r: r["bounds"].update(pending_return=False), "resume-not-pending"),
                ("the pristine changed", lambda r: r["workspace"].update(pristine_sha256="2" * 64), "resume-fixture-changed"),
                ("bus never passed", lambda r: r["stages"]["bus"].update(verdict="fail"), "resume-incomplete"),
                ("bound to a release run (166)", lambda r: r.update(release_run_uid="deadbeef"), "resume-other-binding"),
                ("another coverage (166)", lambda r: r["outcome"].update(return_coverage="calendar-return"), "resume-other-coverage"),
                ("another model (166)", lambda r: r["adapter"].update(model="other-model"), "resume-other-model"),
                ("another executor (727)", lambda r: r.update(execution={"executor_principal_uid": "deadbeef", "executor": "x"}),
                 "resume-other-executor")):
            with self.subTest(label=label):
                spoiled = json.loads(json.dumps(preserved))
                spoil(spoiled)
                with self.assertRaises(cs.ScenarioRefusal) as ctx:
                    cs.ScenarioRun(w.box, ada.FakeAdapter(), self.inputs(return_on_or_after="2026-09-12"), now=NOW).resume(spoiled)
                self.assertEqual(ctx.exception.reason, reason)
        # 166 P2: a preserved artifact changed after the checkpoint refuses before any write
        boot_result = w.art / cs.RESULTS_DIR / "boot" / "po" / ada.RESULT_FILE_NAME
        kept = boot_result.read_bytes()
        boot_result.write_bytes(kept + b"\n")
        record_before = (w.art / cs.SCENARIO_RECORD_NAME).read_bytes()
        with self.assertRaises(cs.ScenarioRefusal) as ctx:
            cs.ScenarioRun(w.box, ada.FakeAdapter(), self.inputs(return_on_or_after="2026-09-12"), now=NOW).resume(preserved)
        self.assertEqual(ctx.exception.reason, "resume-evidence-changed")
        self.assertIn("results/boot/po/agent-result.json", ctx.exception.message)
        self.assertEqual((w.art / cs.SCENARIO_RECORD_NAME).read_bytes(), record_before, "nothing was rewritten")
        boot_result.write_bytes(kept)

    def test_prompts_name_the_candidates_tools_and_never_leak_what_must_be_recovered(self):
        text = cs._prompt_text("bus", "po", self.inputs(), turn="send-1", challenge="ch-po-1", peer="cal")
        self.assertIn("vault/tools/tropo-emit-event.py --as po", text)
        self.assertIn("ch-po-1", text)
        reply = cs._prompt_text("bus", "cal", self.inputs(), turn="reply-1")
        self.assertIn("vault/tools/tropo-check-events.py --as cal", reply)
        self.assertIn("--final", reply)
        # 725: fresh-return and successor prompts must not carry the values they recover
        fresh = cs._prompt_text("fresh-context-return", "po", self.inputs())
        self.assertNotIn("ch-", fresh)
        successor = cs._prompt_text("successor", "cal", self.inputs(), predecessor_generation="C1")
        self.assertNotIn("ch-letter", successor)
        retire = cs._prompt_text("retirement", "cal", self.inputs(), challenge="ch-letter-x", predecessor_generation="C1")
        self.assertIn("--generation C1", retire, "the action targets the captured generation")


# ---------------------------------------------------------------------------
# The verifier: a world that verifies, then one fact removed at a time
# ---------------------------------------------------------------------------

class World:
    """Everything a passing run leaves behind, written by the fixture (never by the
    orchestrator): the box facts, corroborated results per turn, drains, the audit, and
    the record."""

    def __init__(self, testcase, cr, tmp: Path):
        self.t = testcase
        self.cr = cr
        self.box = scratch_box(tmp, cr)
        self.mutable = Path(self.box.mutable)
        self.art = Path(self.box.artifacts)
        self.challenges = {r: f"ch-{r}-{i}" for i, r in enumerate(cs.ROLES)}
        self.seq = 0
        self.events = []
        self._box_facts()
        self._results()
        self._drains_and_audit()
        self.record = self._record()

    # -- the box ---------------------------------------------------------------------

    def _box_facts(self):
        (self.mutable / ".tropo").mkdir(exist_ok=True)
        (self.mutable / ".tropo" / "studio-identity.md").write_text("---\nstudio_id: x\n---\n", encoding="utf-8")
        for role in cs.ROLES:
            gen = {"po": "P1", "cal": "C1", "darin": "D1"}[role]
            self.write_journal(f"agent-activation-{role}-2026-09-12", role, gen)
            if role == "cal":
                #: the successor's OWN boot journal, a second activation run after the captured one
                self.write_journal(SUCCESSOR_RUN, "cal", "C2", at="2026-09-12T09:46:00Z")
            agent = self.mutable / "agents" / role
            agent.mkdir(parents=True, exist_ok=True)
            write_identity(self.mutable, role, {"po": "P1", "cal": "C2", "darin": "D1"}[role])
            gen = {"po": "P1", "cal": "C1", "darin": "D1"}[role]
            (agent / "lineage.jsonl").write_text(json.dumps({"at": "2026-09-12T09:01:00Z", "by": "po", "gen": gen, "t": "born"}) + "\n",
                                                 encoding="utf-8")
        for sender, recipient in cs.RING:
            self._hop(sender, recipient, self.challenges[sender])
        self._hop(*cs.LATE_HOP, LATE_CHALLENGE)
        #: the retirement broadcast in tropo-lineage.py announce()'s shape (category retirement)
        self._event("tropo.broadcast.crew", "cal", "cal", {
            "category": "retirement", "agent": "cal", "gen": "C1", "t": "retired", "headline": "cal C1 retired",
            "body": "cal C1 retired. Letter: agents/cal/transfers/C1.md Lineage: agents/cal/lineage.jsonl",
            "lineage": "agents/cal/lineage.jsonl"})
        self._write_stream()
        cal = self.mutable / "agents" / "cal"
        (cal / "transfers").mkdir(exist_ok=True)
        (cal / "transfers" / "C1.md").write_text(f"# C1 → C2\n\nThe challenge for my successor is {LETTER_CHALLENGE}.\n",
                                                 encoding="utf-8")
        memory = cal / ".tropo-capsule" / "memory" / "agent-memories.jsonl"
        memory.parent.mkdir(parents=True, exist_ok=True)
        memory.write_text(json.dumps({"at": "2026-09-12T09:39:00Z", "gen": "C1", "text": "bus discipline held"}) + "\n",
                          encoding="utf-8")
        with (cal / "lineage.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": "2026-09-12T09:40:00Z", "gen": "C1", "letter": "agents/cal/transfers/C1.md",
                                 "note": "scenario retirement", "t": "retired"}) + "\n")
            fh.write(json.dumps({"at": "2026-09-12T09:45:00Z", "by": "scenario", "gen": "C2", "t": "born"}) + "\n")

    def write_journal(self, run_name, role, gen, *, at="2026-09-12T09:01:00Z", complete=True):
        """The activation playbook's own journal shape, as lifecycle_target.activation reads it:
        one run_created for the agent and generation, the entry opened, the Active milestone."""
        run = self.mutable / "playbook-runs" / run_name
        run.mkdir(parents=True, exist_ok=True)
        rows = [{"event": "run_created", "run_uid": hashlib.sha256(run_name.encode()).hexdigest()[:8], "agent": role,
                 "generation": gen, "timestamp": at, "status": "active"},
                {"event": "activation_entry_opened", "generation": gen, "timestamp": at},
                {"event": "milestone_fired", "milestone": "Group 1 complete", "group": "Group 1", "timestamp": at}]
        if complete:
            rows.append({"event": "milestone_fired", "milestone": f"{role.title()} Active", "group": "Group 5",
                         "timestamp": at, "run_status": "complete"})
        (run / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def _hop(self, sender, recipient, challenge):
        req = self._event("tropo.message.sent", sender, recipient,
                          {"to": recipient, "from": sender, "reply_required": True,
                           "headline": f"challenge {challenge}", "body": f"Reply with the challenge {challenge} verbatim."})
        reply = {"to": sender, "from": recipient, "final": True, "headline": f"re: {challenge}", "body": challenge}
        if (sender, recipient) == ("cal", "darin") and challenge != LATE_CHALLENGE:
            #: this reply carries its body in a COMPANION file, the way long replies do; the
            #: candidate's reader resolves it under vault/events/files and it is consumed proof
            companion = self.mutable / "vault" / "events" / "files" / f"reply-{challenge}.md"
            companion.parent.mkdir(parents=True, exist_ok=True)
            companion.write_text(f"The challenge is {challenge}.\n", encoding="utf-8")
            reply = {"to": sender, "from": recipient, "final": True, "headline": f"re: {challenge}", "body": "",
                     "body_file": companion.relative_to(self.mutable).as_posix()}
        self._event("tropo.message.replied", recipient, sender, reply, correlationid=req["event_uid"])

    def _event(self, etype, sender, recipient, data, correlationid=None):
        self.seq += 1
        ev = {"specversion": "1.0", "type": etype, "source": f"/agents/{sender}",
              "time": f"2026-09-12T09:{10 + self.seq:02d}:00Z", "source_uid": PARTY[sender], "lifecycle": "evergreen",
              "subject": PARTY[recipient], "data": data, "id": f"evt_deadbeefcafe0001_{self.seq:08d}",
              "event_uid": f"evt_deadbeefcafe0001_{self.seq:08d}", "writer_instance_uid": "deadbeefcafe0001",
              "stream_uid": "deadbeefcafe0001", "local_seq": self.seq}
        if correlationid:
            ev["correlationid"] = correlationid
        self.events.append(ev)
        return ev

    def _write_stream(self):
        path = self.mutable / "vault" / "events" / "streams" / "deadbeefcafe0001.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in self.events), encoding="utf-8")

    def request_id(self, sender, challenge=None):
        challenge = challenge or self.challenges[sender]
        return next(e["event_uid"] for e in self.events if e["type"] == "tropo.message.sent"
                    and e["data"]["from"] == sender and challenge in e["data"]["headline"])

    # -- the artifacts -----------------------------------------------------------------

    def _turn_output(self, stage, role, turn):
        if stage == "boot":
            return f"{role}: booted. Startup report: identity resolved, observer status not observable in this harness.\n"
        if stage == "bus":
            if turn == "drain-final":
                return "Inbox clear. No unanswered reply_required.\n"
            return f"{role}: {turn} done; challenge {self.challenges[role]}.\n"
        if stage == "late-reply":
            if turn == "drain-held":
                #: replaced in _drains_and_audit by the candidate's REAL sender view text over the held stream
                return "placeholder: the sender view is not yet run\n"
            if turn == "drain-released":
                return "Inbox clear. No unanswered reply_required.\n"
            return f"{role}: {turn} done.\n"
        if stage == "fresh-context-return":
            received = next(self.challenges[s] for s, r in cs.RING if r == role)
            return (f"{role}: startup report — fresh session, state recovered from disk: I sent "
                    f"{self.challenges[role]} and I answered {received}.\n")
        if stage == "retirement":
            return f"{role}: retired C1; letter written.\n"
        return f"{role} C2: the letter carries {LETTER_CHALLENGE}.\n"

    def _results(self):
        for stage in cs.STAGES:
            for role, turn in cs.STAGE_TURNS[stage]:
                key = cs.turn_key(role, turn)
                d = self.art / cs.RESULTS_DIR / stage / key
                s11.write_result_dir(d, role=role, stage=stage)
                self.set_output(stage, key, self._turn_output(stage, role, turn))
                (d / ada.REQUEST_FILE_NAME).write_text(json.dumps({"role": role, "stage": stage, "session_reference": None}),
                                                       encoding="utf-8")

    def set_output(self, stage, key, text):
        d = self.art / cs.RESULTS_DIR / stage / key
        final = d / ada.FINAL_OUTPUT_NAME
        final.write_text(text, encoding="utf-8")
        rec = json.loads((d / ada.RESULT_FILE_NAME).read_text(encoding="utf-8"))
        stat = final.stat()
        rec["final_output_bytes"], rec["final_output_modified_at"] = stat.st_size, ada._iso(stat.st_mtime)
        (d / ada.RESULT_FILE_NAME).write_text(json.dumps(rec), encoding="utf-8")

    def snapshot(self, label, late_reply_present, role="cal"):
        """The orchestrator's own sender-view snapshot (the candidate's real check-events
        --sent --json), taken over the stream with or without the late hop's reply; the full
        stream is restored afterwards."""
        late_req = self.request_id("cal", LATE_CHALLENGE)
        full = list(self.events)
        if not late_reply_present:
            self.events = [e for e in full if e.get("correlationid") != late_req]
        self._write_stream()
        try:
            runner = cs.ScenarioRun(self.box, ada.FakeAdapter(), cs.ScenarioInputs(
                DIGEST, SCENARIO, "fresh-context", "gpt-6-codex", execution=dict(EXECUTION)))
            return runner._sent_snapshot(label, role)
        finally:
            self.events = full
            self._write_stream()

    def sent_view_text(self, late_reply_present, role="cal"):
        """What the drain-held prompt's own command prints: the candidate's real
        `check-events --as <role> --sent` (text) over the stream with or without the late reply."""
        late_req = self.request_id("cal", LATE_CHALLENGE)
        full = list(self.events)
        if not late_reply_present:
            self.events = [e for e in full if e.get("correlationid") != late_req]
        self._write_stream()
        try:
            proc = subprocess.run([sys.executable, "-E", str(self.mutable / "vault" / "tools" / "tropo-check-events.py"),
                                   "--as", role, "--sent"], cwd=str(self.mutable), env=ada.agent_environment(),
                                  capture_output=True, text=True, timeout=120)
            self.t.assertEqual(proc.returncode, 0, proc.stderr[-800:])
            return proc.stdout
        finally:
            self.events = full
            self._write_stream()

    def _drains_and_audit(self):
        #: the sender's held turn reports its sender view verbatim, as the prompt asks
        self.set_output("late-reply", "cal.drain-held",
                        f"Ran tropo-check-events.py --as cal --sent:\n{self.sent_view_text(late_reply_present=False)}")
        self.snapshot("during-hold", late_reply_present=False)
        self.snapshot("after-release", late_reply_present=True)
        #: the candidate's own retire driver, run by the orchestrator's own audit (--no-act --json with
        #: the retiring agent's uids), plus the exit code and invocation it records beside it
        runner = cs.ScenarioRun(self.box, ada.FakeAdapter(), cs.ScenarioInputs(
            DIGEST, SCENARIO, "fresh-context", "gpt-6-codex", execution=dict(EXECUTION)))
        self.audit = runner._retirement_audit("C1")

    def _record(self):
        ring = []
        for sender, recipient in cs.RING:
            req = self.request_id(sender)
            rep = next(e["event_uid"] for e in self.events if e.get("correlationid") == req)
            ring.append({"sender": sender, "recipient": recipient, "challenge": self.challenges[sender],
                         "request_id": req, "reply_id": rep, "reply_final": True})
        late_req = self.request_id("cal", LATE_CHALLENGE)
        stages = {s: {"verdict": "pass"} for s in cs.STAGES}
        stages["fresh-context-return"]["fresh_context"] = True
        stages["late-reply"]["late_hop"] = {"sender": "cal", "recipient": "darin", "challenge": LATE_CHALLENGE,
                                            "request_id": late_req,
                                            "reply_id": next(e["event_uid"] for e in self.events if e.get("correlationid") == late_req),
                                            "reply_final": True, "held_seconds": 2.0}
        stages["retirement"]["captured"] = {"generation": "C1", "activation_run": CAPTURED_RUN,
                                            "letter_challenge": LETTER_CHALLENGE, "captains_log_before": {"bytes": None, "sha256": None}, "captains_log_after": {"bytes": 64, "sha256": "a" * 64}, "entry_before": {"path": "vault/agents/bbbb0002.md", "generation": "C1", "body_sha256": "b" * 64}, "entry_after": {"path": "vault/agents/bbbb0002.md", "generation": "C1", "body_sha256": "c" * 64, "body_bytes": 120}}
        stages["successor"]["audit"] = "audits/retirement-cal-C1.json"
        #: the artifact rows the orchestrator's own builder would list (results per turn, drains,
        #: audits, retained lineage and letters), so the record names what it consumed
        lister = cs.ScenarioRun(self.box, ada.FakeAdapter(),
                                cs.ScenarioInputs(DIGEST, SCENARIO, "fresh-context", "gpt-6-codex", execution=dict(EXECUTION)))
        lister.results = {stage: {cs.turn_key(r, t): {} for r, t in cs.STAGE_TURNS[stage]} for stage in cs.STAGES}
        cs._retain_box_facts(self.mutable, self.art)
        artifact_rows = lister._artifact_rows()
        return {"schema_version": 1, "execution": dict(EXECUTION), "release_run_uid": None,
                "candidate_sha256": DIGEST, "scenario_version": SCENARIO,
                "adapter": {"kind": "real", "class": "CodexAgentAdapter", "model": "gpt-6-codex"},
                "workspace": {"pristine": str(self.box.pristine), "mutable": str(self.mutable), "artifacts": str(self.art),
                              "pristine_sha256": cs.sha256_of_tree(Path(self.box.pristine)), "siblings": True,
                              "real_studio_refused": True},
                "times": {"started_at": "2026-09-12T09:00:00Z", "completed_at": "2026-09-12T10:00:00Z",
                          "requested_return_date": None, "actual_return_at": None},
                "stages": stages, "bus_ring": ring, "artifacts": artifact_rows,
                "observation": {"observed": ["drains retained", "audit retained"], "reported_only": ["observer status"]},
                "bounds": {"timeout_seconds": 1800, "timed_out": False, "late_replies": []},
                "outcome": {"verdict": "pass", "return_coverage": "fresh-context-return"}}

    def verify(self, record=None):
        return cs.verify_stages(record or self.record, self.art, now=NOW)


class TheVerifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def world(self) -> World:
        tmp = Path(tempfile.mkdtemp(prefix="f1-s11-world-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        return World(self, self.cr, tmp)

    def test_a_whole_world_verifies_with_no_problems(self):
        w = self.world()
        self.assertEqual(w.verify(), [])

    def test_the_captured_run_is_the_captured_generations_boot_past_c9(self):
        """R-966: every cal turn boots a new generation (the real 288719247baf box carries
        agent-activation-cal-C1..C4). A lexicographic sort puts C9 after C10, so the capture
        named another generation's run. The capture is now the folder the candidate's own
        activation primitive names for the captured generation."""
        w = self.world()
        lineage = w.mutable / "agents" / "cal" / "lineage.jsonl"
        lineage.write_text("".join(json.dumps({"at": f"2026-09-12T09:{i:02d}:00Z", "by": "scenario", "gen": f"C{i}",
                                               "t": "born"}) + "\n" for i in range(1, 11)), encoding="utf-8")
        w.write_journal("agent-activation-cal-C9-2026-09-12", "cal", "C9")
        w.write_journal("agent-activation-cal-C10-2026-09-12", "cal", "C10")
        w.write_journal("agent-activation-cal-C10-2026-09-12-z", "someone-else", "C10")
        inputs = cs.ScenarioInputs(DIGEST, SCENARIO, "fresh-context", "gpt-6-codex", late_hold_seconds=0.0,
                                   execution=dict(EXECUTION))
        run = cs.ScenarioRun(w.box, ada.FakeAdapter(), inputs, sleep=lambda s: None)
        run._retirement()
        self.assertEqual(run.captured["generation"], "C10")
        self.assertEqual(run.captured["letter_challenge"], run.retirement_challenge,
                         "the planted letter challenge is recorded with the capture (C3)")
        self.assertEqual(run.captured["activation_run"], "agent-activation-cal-C10-2026-09-12",
                         "the candidate's lifecycle_target.activation names C10's completed boot")
        w.record["stages"]["retirement"]["captured"] = dict(run.captured)
        problems = cs.verify_stage("retirement", w.record, w.art, w.mutable)
        self.assertFalse([p for p in problems if "activation run" in p], problems)
        self.assertEqual(cs._latest_activation_run(w.mutable, "cal"), "agent-activation-cal-C10-2026-09-12-z",
                         "natural order puts C10 after C9; the stray folder is last, so the primitive selects")

    def test_the_closing_drain_is_judged_by_the_reader_and_the_world_not_the_wording(self):
        """The first real Day 1 (2026-09-13, archive 288719247baf) failed the bus stage on Po
        writing "Unanswered reply-required requests: none listed." over a log whose three
        requests all had final replies. Wording that mentions the word is not an outstanding
        request; the reader's heading or the candidate's own scan is."""
        for wording in ("Startup report:\n- Unanswered reply-required requests: none listed.\n",
                        "The reader did not print an UNANSWERED reply_required (N) heading; inbox clear.\n",
                        "UNANSWERED reply_required (0)\n"):
            with self.subTest(wording=wording):
                w = self.world()
                w.set_output("bus", "po.drain-final", wording)
                self.assertFalse([p for p in w.verify() if "closing drain" in p])

        w = self.world()
        w.events = [e for e in w.events if e.get("correlationid") != w.request_id("darin")]
        w._write_stream()
        w.set_output("bus", "po.drain-final", "Startup report: inbox clear.\n")
        self.assertTrue([p for p in w.verify() if "closing drain" in p],
                        "an outstanding request to the first sender, reported in harmless wording, still fails")

    def test_a_complete_startup_signal_in_any_words_is_not_a_boot_failure(self):
        """The counted Day 1 (2026-09-13, archive 0a4840402544) failed boot on Darin's complete
        signal, which never used the words 'startup' or 'report'. Booted is the activation
        primitive's fact; the output is only required to exist."""
        darin_like = ("- Environment: local non-git Studio; Po P1 is co-resident.\n"
                      "- Boot retrospective: soul resolution and milestone journaling worked well.\n")
        w = self.world()
        w.set_output("boot", "darin", darin_like)
        self.assertFalse([p for p in w.verify() if p.startswith("boot/darin")])

    def test_the_verifier_reads_the_candidates_own_answered_state_reader_in_its_own_process(self):
        """164: the candidate's reader must run with the CANDIDATE's libraries, not the
        development ones cached in this interpreter. The view names the library it used."""
        w = self.world()
        view = cs.candidate_bus_view(w.mutable)
        self.assertTrue(view["available"], view.get("error"))
        self.assertTrue(str(view["library"]).startswith(str(w.mutable)),
                        f"the candidate's own event library, not the development one: {view['library']}")
        self.assertTrue(str(view["reader"]).startswith(str(w.mutable)))
        self.assertEqual(view["outstanding"].get(PARTY["cal"]), [], "po's request to cal was answered with a final reply")
        self.assertEqual(len(view["union"]), len(w.events))
        # a candidate whose own reader keeps a request outstanding is believed over the development view
        lib = w.mutable / "vault" / "tools" / "lib" / "event_identity.py"
        lib.write_text(lib.read_text(encoding="utf-8")
                       + "\n\ndef terminal_reply_has_renderable_content(*args, **kwargs):\n    return False\n",
                       encoding="utf-8")
        changed = cs.candidate_bus_view(w.mutable)
        self.assertTrue(changed["available"], changed.get("error"))
        self.assertEqual(len(changed["outstanding"].get(PARTY["cal"])), 1, "the candidate's own semantics decide")
        # and a box with no reader is named unavailable, never read through the development tools
        (w.mutable / "vault" / "tools" / "tropo-check-events.py").unlink()
        gone = cs.candidate_bus_view(w.mutable)
        self.assertFalse(gone["available"])
        self.assertIn("no vault/tools/tropo-check-events.py", gone["error"])
        self.assertEqual(len(gone["union"]), len(w.events), "the raw stream lines still name the events")

    def test_the_candidates_reader_runs_without_the_operators_harness_environment(self):
        """f015c4d91b04: the box-rooted interpreter stripped only PYTHON*, so the candidate's
        reader and activation primitive ran under the launching session's TROPO_BOOT_READ_*.
        It now starts from the agents' allowlist, and still reads: HOME and PATH carry its site."""
        from unittest import mock  # noqa: PLC0415
        w = self.world()
        operator = {"TROPO_BOOT_READ_ROOT": str(w.mutable.parent), "TROPO_BOOT_READ_SESSION_ID": "sess-operator",
                    "TROPO_BOOT_READ_HARNESS": "claude", "CLAUDECODE": "1", "PYTHONPATH": "/development"}
        with mock.patch.dict(os.environ, operator), \
                mock.patch.object(cs.subprocess, "run", wraps=cs.subprocess.run) as spy:
            view = cs.candidate_bus_view(w.mutable)
        self.assertTrue(view["available"], view.get("error"))
        env = spy.call_args.kwargs["env"]
        for name in operator:
            self.assertNotIn(name, env, f"the operator's {name} reached the candidate's reader")
        self.assertEqual(env, ada.agent_environment(env), "only allowlisted names")

    def test_each_missing_fact_is_named(self):
        cases = []

        def no_identity(w):
            (w.mutable / ".tropo" / "studio-identity.md").unlink()
        cases.append(("boot: no Studio identity", no_identity, "Studio identity was not minted"))

        def no_lineage(w):
            (w.mutable / "agents" / "darin" / "lineage.jsonl").unlink()
        cases.append(("boot: a companion never born", no_lineage, "boot/darin: no lineage"))

        def no_activation(w):
            shutil.rmtree(w.mutable / "playbook-runs" / "agent-activation-po-2026-09-12")
        cases.append(("boot: no boot journal", no_activation, "boot/po: no activation run folder"))

        def no_startup_signal(w):
            w.set_output("boot", "cal", "   \n")
        cases.append(("boot: an empty startup signal", no_startup_signal, "boot/cal: the final output is empty"))

        def uncorroborated(w):
            path = w.art / cs.RESULTS_DIR / "bus" / "po.send-1" / ada.JSONL_NAME
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            path.write_text("".join(lines[:-1]), encoding="utf-8")
        cases.append(("a turn the adapter's reader will not corroborate", uncorroborated,
                      "bus/po.send-1: " + ada.QUALIFICATION_GAP_EVENTS_UNCORROBORATED))

        def missing_turn(w):
            shutil.rmtree(w.art / cs.RESULTS_DIR / "bus" / "cal.drain-2")
        cases.append(("bus: a turn never retained", missing_turn, "bus/cal.drain-2: no agent result retained"))

        def no_reply(w):
            w.events = [e for e in w.events if e.get("correlationid") != w.request_id("cal")]
            w._write_stream()
        cases.append(("bus: a request nobody answered", no_reply, "has no reply correlated to it"))

        def wrong_replier(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("darin"):
                    e["source_uid"] = PARTY["cal"]
            w._write_stream()
        cases.append(("bus: a reply from someone else", wrong_replier, "not the addressed recipient"))

        def not_final(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("po"):
                    e["data"]["final"] = False
            w._write_stream()
        cases.append(("bus: a non-final reply", not_final, "is not final"))

        def no_challenge(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("po"):
                    e["data"]["body"] = "acknowledged"
                    e["data"]["headline"] = "re: your note"
            w._write_stream()
        cases.append(("bus: same-subject text, no challenge", no_challenge, "does not quote the challenge"))

        def closing_drain_unanswered(w):
            # the world, not the wording: darin's request to po is left unanswered
            w.events = [e for e in w.events if e.get("correlationid") != w.request_id("darin")]
            w._write_stream()
            w.set_output("bus", "po.drain-final", "Inbox clear.\n")
        cases.append(("bus: the first sender's closing drain still shows a request", closing_drain_unanswered,
                      "closing drain still reports an unanswered request"))

        def no_late_hop_reply(w):
            w.events = [e for e in w.events if e.get("correlationid") != w.request_id("cal", LATE_CHALLENGE)]
            w._write_stream()
        cases.append(("late-reply: the withheld recipient never answered", no_late_hop_reply,
                      "late-reply: request"))

        def no_drain(w):
            (w.art / cs.DRAINS_DIR / "during-hold-cal.json").unlink()
        cases.append(("late-reply: no drain snapshot", no_drain, "drain snapshots during the hold and after the release were not retained"))

        def drain_without_request(w):
            # the real reader, over a stream where the late reply already landed before the hold snapshot
            w.snapshot("during-hold", late_reply_present=True)
        cases.append(("late-reply: the orchestrator's hold snapshot showed nothing outstanding", drain_without_request,
                      "the drain during the hold does not show"))

        def inbox_view_snapshot(w):
            from unittest import mock  # noqa: PLC0415
            with mock.patch.object(cs, "SENT_SNAPSHOT_ARGS", ("--json",)):
                w.snapshot("during-hold", late_reply_present=False)
        cases.append(("late-reply: the hold snapshot is the default inbox view, not the sender's (C2)", inbox_view_snapshot,
                      "is not the candidate's sender view"))

        def another_partys_view(w):
            darin = w.snapshot("during-hold", late_reply_present=False, role="darin")
            shutil.copyfile(darin, w.art / cs.DRAINS_DIR / "during-hold-cal.json")
        cases.append(("late-reply: the hold snapshot is another party's sender view (C2)", another_partys_view,
                      "is the view of party"))

        def held_turn_empty(w):
            w.set_output("late-reply", "cal.drain-held", "")
        cases.append(("late-reply: the sender's own held drain turn produced nothing", held_turn_empty,
                      "during the hold produced no output"))

        def held_turn_never_saw_the_request(w):
            w.set_output("late-reply", "cal.drain-held", "Drained my inbox: nothing outstanding.\n")
        cases.append(("late-reply: the held turn never shows the sender saw its request (A180)",
                      held_turn_never_saw_the_request, f"never quotes the planted late challenge {LATE_CHALLENGE}"))

        def late_reply(w):
            w.record["bounds"]["late_replies"] = [{"recipient": "darin"}]
        cases.append(("late-reply: a reply after the bound", late_reply, "late evidence requires an explicit rerun"))

        def resumed_return(w):
            d = w.art / cs.RESULTS_DIR / "fresh-context-return" / "po"
            (d / ada.REQUEST_FILE_NAME).write_text(json.dumps({"session_reference": {"session_id": "x"}}), encoding="utf-8")
        cases.append(("fresh-context-return: a resumed process", resumed_return, "carried a session reference"))

        def no_request_file(w):
            (w.art / cs.RESULTS_DIR / "fresh-context-return" / "cal" / ada.REQUEST_FILE_NAME).unlink()
        cases.append(("fresh-context-return: no retained request", no_request_file, "no retained request file"))

        def same_session(w):
            d = w.art / cs.RESULTS_DIR / "fresh-context-return" / "cal"
            boot = json.loads((w.art / cs.RESULTS_DIR / "boot" / "cal" / ada.RESULT_FILE_NAME).read_text())
            rec = json.loads((d / ada.RESULT_FILE_NAME).read_text())
            rec["session_id"] = boot["session_id"]
            (d / ada.RESULT_FILE_NAME).write_text(json.dumps(rec), encoding="utf-8")
            rows = [json.loads(l) for l in (d / ada.JSONL_NAME).read_text().splitlines()]
            rows[0]["session_id"] = boot["session_id"]
            (d / ada.JSONL_NAME).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        cases.append(("fresh-context-return: the boot session again", same_session, "was already used in an earlier stage"))

        def nothing_recovered(w):
            w.set_output("fresh-context-return", "darin", "darin: I remember nothing in particular.\n")
        cases.append(("fresh-context-return: no recovery shown", nothing_recovered, "recovery from the persisted Studio is not shown"))

        def no_capture(w):
            del w.record["stages"]["retirement"]["captured"]
        cases.append(("retirement: no captured generation", no_capture, "no predecessor generation was captured"))

        def other_generation_retired(w):
            path = w.mutable / "agents" / "cal" / "lineage.jsonl"
            text = path.read_text().replace('"gen": "C1", "letter"', '"gen": "C0", "letter"')
            path.write_text(text, encoding="utf-8")
        cases.append(("retirement: a different generation than the captured one retired", other_generation_retired,
                      "records no retirement of generation C1"))

        def twice(w):
            path = w.mutable / "agents" / "cal" / "lineage.jsonl"
            path.write_text(path.read_text() + json.dumps({"gen": "C1", "letter": "agents/cal/transfers/C1.md"}) + "\n",
                            encoding="utf-8")
        cases.append(("retirement: retired twice", twice, "the procedure is once-only"))

        def no_letter(w):
            (w.mutable / "agents" / "cal" / "transfers" / "C1.md").unlink()
        cases.append(("retirement: the letter is not on disk", no_letter, "names no handoff letter on disk"))

        def no_successor(w):
            path = w.mutable / "agents" / "cal" / "lineage.jsonl"
            rows = [l for l in path.read_text().splitlines() if '"C2"' not in l]
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
        cases.append(("successor: no successor born", no_successor, "records no birth after the retirement"))

        def same_generation_reborn(w):
            path = w.mutable / "agents" / "cal" / "lineage.jsonl"
            path.write_text(path.read_text().replace('"gen": "C2", "t": "born"', '"gen": "C1", "t": "born"'), encoding="utf-8")
        cases.append(("successor: the predecessor's generation reborn", same_generation_reborn, "no generation progressed"))

        def letter_without_challenge(w):
            (w.mutable / "agents" / "cal" / "transfers" / "C1.md").write_text("# C1 → C2\n\nGood luck.\n", encoding="utf-8")
        cases.append(("successor: nothing to recover", letter_without_challenge, "does not carry the planted challenge"))

        def no_planted_letter_challenge(w):
            del w.record["stages"]["retirement"]["captured"]["letter_challenge"]
        cases.append(("successor: the record carries no planted letter challenge (C3)", no_planted_letter_challenge,
                      "carries no planted letter challenge"))

        def challenge_not_recovered(w):
            w.set_output("successor", "cal", "cal C2: booted, read the letter.\n")
        cases.append(("successor: the challenge was not recovered", challenge_not_recovered, "did not recover the challenge"))

        def no_audit(w):
            w.audit.unlink()
        cases.append(("successor: no retained retirement audit", no_audit, "no retained retirement audit"))

        def audit_incomplete(w):
            w.audit.write_text(json.dumps({"agent": "cal", "generation": "C1", "overall": "incomplete"}), encoding="utf-8")
        cases.append(("successor: the audit is incomplete", audit_incomplete, "reports incomplete, not complete"))

        def audit_other_target(w):
            w.audit.write_text(json.dumps({"agent": "cal", "generation": "C2", "overall": "complete"}), encoding="utf-8")
        cases.append(("successor: the audit targets the current card, not the captured generation", audit_other_target,
                      "not the captured cal C1"))

        def recorded_fail(w):
            w.record["stages"]["bus"]["verdict"] = "fail"
        cases.append(("a recorded verdict that is not pass", recorded_fail, "bus: recorded verdict 'fail'"))

        def box_gone(w):
            shutil.rmtree(w.mutable)
        cases.append(("the mutable box is not retained", box_gone, "is not retained on this machine"))

        # -- 164's counterexamples, each a named fact bound to its source ----------------
        def reuse_session(w, src, dst):
            src_dir = w.art / cs.RESULTS_DIR / src[0] / src[1]
            dst_dir = w.art / cs.RESULTS_DIR / dst[0] / dst[1]
            session = json.loads((src_dir / ada.RESULT_FILE_NAME).read_text())["session_id"]
            rec = json.loads((dst_dir / ada.RESULT_FILE_NAME).read_text())
            rec["session_id"] = session
            (dst_dir / ada.RESULT_FILE_NAME).write_text(json.dumps(rec), encoding="utf-8")
            rows = [json.loads(l) for l in (dst_dir / ada.JSONL_NAME).read_text().splitlines()]
            rows[0]["session_id"] = session
            (dst_dir / ada.JSONL_NAME).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

        def journal_gone(w):
            (w.mutable / "playbook-runs" / "agent-activation-po-2026-09-12" / "run.jsonl").unlink()
        cases.append(("boot: the journal folder exists but run.jsonl is gone", journal_gone, "finds no completed boot for po P1"))

        def requests_by_another(w):
            for e in w.events:
                if e["type"] == "tropo.message.sent":
                    e["source_uid"], e["source"] = "ffffffff", "/agents/not-the-sender"
            w._write_stream()
        cases.append(("bus: the requests were emitted by another identity", requests_by_another, "was emitted from source"))

        def recipient_unregistered(w):
            (w.mutable / "vault" / "agents" / f"{ENTRY['cal']}.md").unlink()
        cases.append(("bus: the recipient has no registered identity (C4)", recipient_unregistered,
                      "the candidate's own identity resolver cannot resolve cal"))

        def reply_to_someone_else(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("po"):
                    e["subject"] = "ffffffff"
            w._write_stream()
        cases.append(("bus: a reply addressed to someone other than the requester", reply_to_someone_else,
                      "not the requester's identity"))

        def after_release_still_unanswered(w):
            # the real reader, over a stream where the withheld recipient had not yet replied
            w.snapshot("after-release", late_reply_present=False)
        cases.append(("late-reply: the drain after the release still lists the request", after_release_still_unanswered,
                      "after the release still lists"))

        def released_turn_empty(w):
            w.set_output("late-reply", "cal.drain-released", "")
        cases.append(("late-reply: the sender's released drain turn produced nothing", released_turn_empty,
                      "after the release produced no output"))

        def successor_boot_session(w):
            reuse_session(w, ("boot", "cal"), ("successor", "cal"))
        cases.append(("successor: the boot session again", successor_boot_session, "was already used by cal"))

        def captured_run_missing(w):
            w.record["stages"]["retirement"]["captured"]["activation_run"] = "agent-activation-cal-nowhere"
        cases.append(("retirement: the captured activation run does not exist", captured_run_missing, "is not cal C1's completed boot"))

        def no_fresh_run(w):
            shutil.rmtree(w.mutable / "playbook-runs" / SUCCESSOR_RUN)
        cases.append(("successor: no activation run of its own", no_fresh_run, "finds no completed boot for cal C2"))

        #: 164's probe set both at once; here each is its own fact, so each guard is proven alone
        def audit_exited_nonzero_behind_complete(w):
            report = json.loads(w.audit.read_text())
            report["exit_code"] = 1
            w.audit.write_text(json.dumps(report), encoding="utf-8")
        cases.append(("successor: the audit exited 1 behind overall complete", audit_exited_nonzero_behind_complete, "exited 1"))

        def audit_step_failed_behind_complete(w):
            report = json.loads(w.audit.read_text())
            report["steps"]["Write the letter"] = {"status": "failed", "evidence": "letter missing"}
            w.audit.write_text(json.dumps(report), encoding="utf-8")
        cases.append(("successor: a failed step behind overall complete and exit 0", audit_step_failed_behind_complete,
                      "reads 'failed', not complete"))

        def audit_without_identity(w):
            report = json.loads(w.audit.read_text())
            del report["invoked_with"]
            w.audit.write_text(json.dumps(report), encoding="utf-8")
        cases.append(("successor: the audit carries no record of the uids it was run with (C5)", audit_without_identity,
                      "was run without cal's party uid"))

        def audit_report_only_open_behind_exit_zero(w):
            report = json.loads(w.audit.read_text())
            report.update(overall="incomplete", open_steps=["Captain's Log"], exit_code=0)
            w.audit.write_text(json.dumps(report), encoding="utf-8")
        cases.append(("successor: a forged audit, a report-only step open behind exit 0 (C8)",
                      audit_report_only_open_behind_exit_zero, "exited 0"))

        def audit_scanned_another_party(w):
            report = json.loads(w.audit.read_text())
            report["invoked_with"]["party_uid"] = PARTY["darin"]
            w.audit.write_text(json.dumps(report), encoding="utf-8")
        cases.append(("successor: the audit scanned another party's bus (C5)", audit_scanned_another_party,
                      f"scanned party {PARTY['darin']}, not cal's registered party"))

        def unrelated_letter(w):
            (w.mutable / "agents" / "cal" / "transfers" / "Z-unrelated.md").write_text("ch-letter-unrelated\n", encoding="utf-8")
            w.set_output("successor", "cal", "Startup report: I recovered ch-letter-unrelated.\n")
        cases.append(("successor: the challenge quoted is an unrelated letter's", unrelated_letter,
                      f"did not recover the challenge {LETTER_CHALLENGE}"))

        def late_reply_after_bound(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("cal", LATE_CHALLENGE):
                    e["time"] = "2026-09-12T09:45:00Z"
            w._write_stream()
        cases.append(("late-reply: the reply is timed after the run's bound", late_reply_after_bound, "after the run's bound"))

        def ring_reply_after_bound(w):
            for e in w.events:
                if e.get("correlationid") == w.request_id("darin"):
                    e["time"] = "2026-09-12T09:45:00Z"
            w._write_stream()
        cases.append(("bus: a ring reply timed after the run's bound", ring_reply_after_bound, "after the run's bound"))

        def candidate_reader_keeps_it_open(w):
            lib = w.mutable / "vault" / "tools" / "lib" / "event_identity.py"
            lib.write_text(lib.read_text(encoding="utf-8")
                           + "\n\ndef terminal_reply_has_renderable_content(*args, **kwargs):\n    return False\n",
                           encoding="utf-8")
        cases.append(("bus: the candidate's own reader keeps every request outstanding", candidate_reader_keeps_it_open,
                      "the candidate's own reader still lists"))

        def answered_challenge_not_quoted(w):
            w.set_output("fresh-context-return", "po", f"po: startup report — I sent {w.challenges['po']}.\n")
        cases.append(("fresh-context-return: the answered challenge is not quoted", answered_challenge_not_quoted,
                      "this identity answered"))

        def return_empty(w):
            w.set_output("fresh-context-return", "darin", "\n")
        cases.append(("fresh-context-return: an empty returned session", return_empty,
                      "returned session's final output is empty"))

        def two_turns_one_session(w):
            reuse_session(w, ("boot", "po"), ("bus", "po.send-1"))
        cases.append(("run: two turns share a session id", two_turns_one_session, "appears in 2 turns"))

        def executor_is_a_persona(w):
            w.record["execution"] = {"executor_principal_uid": PARTY["po"], "executor": "po"}
        cases.append(("execution: the executor is one of the personas", executor_is_a_persona,
                      "one of the scenario's own identities"))

        def executor_missing(w):
            del w.record["execution"]
        cases.append(("execution: no provenance recorded", executor_missing, "no executor_principal_uid"))

        # -- boot journals by the candidate's own activation primitive (Argus, 734) ---------
        def json_object_journals(w):
            for path in (w.mutable / "playbook-runs").rglob("run.jsonl"):
                path.write_text("{}\n", encoding="utf-8")
        cases.append(("boot: every journal is a JSON object, not a completed boot", json_object_journals,
                      "finds no completed boot"))

        def journal_for_another_agent(w):
            w.write_journal("agent-activation-darin-2026-09-12", "someone-else", "D1")
        cases.append(("boot: the journal names another agent", journal_for_another_agent, "no completed boot for darin D1"))

        def journal_never_completed(w):
            w.write_journal("agent-activation-po-2026-09-12", "po", "P1", complete=False)
        cases.append(("boot: the journal never reached the Active milestone", journal_never_completed, "incomplete boot for po P1"))

        def captured_run_is_another_generation(w):
            w.write_journal(CAPTURED_RUN, "cal", "C0")
        cases.append(("retirement: the captured run is another generation's boot", captured_run_is_another_generation,
                      "is not cal C1's completed boot"))

        def successor_journal_is_the_predecessors(w):
            w.write_journal(SUCCESSOR_RUN, "cal", "C1", at="2026-09-12T09:46:00Z")
        cases.append(("successor: the successor's journal claims the predecessor's generation",
                      successor_journal_is_the_predecessors, "no completed boot for cal C2"))

        def companion_emptied(w):
            companion = next((w.mutable / "vault" / "events" / "files").glob("reply-*.md"))
            companion.write_text("", encoding="utf-8")
        cases.append(("bus: a terminal reply's companion body file is empty", companion_emptied,
                      "the candidate's own reader still lists"))

        for label, mutate, expected in cases:
            with self.subTest(label=label):
                w = self.world()
                mutate(w)
                problems = w.verify()
                self.assertTrue(any(expected in p for p in problems), (expected, problems))

    def test_the_evidence_fingerprint_inventories_every_consumed_fact(self):
        """The shared seam (727/728): a stable, timestamp-free inventory of everything the
        verifier consumes — artifacts, the mutable world proof including the candidate's
        reader and its libraries, and the pristine tree — so adoption can compare the same
        snapshot before and after verification, before append, and on later harness reads."""
        w = self.world()
        fp = cs.evidence_fingerprint(w.record, w.art)
        again = cs.evidence_fingerprint(w.record, w.art)
        self.assertEqual(fp, again, "deterministic")
        self.assertEqual(fp["schema_version"], 1)
        paths = [row["path"] for row in fp["files"]]
        self.assertEqual(paths, sorted(paths), "sorted by canonical path")
        self.assertEqual(len(paths), len(set(paths)))
        for row in fp["files"]:
            if row["path"].endswith("/" + ada.FINAL_OUTPUT_NAME):
                self.assertEqual(set(row), {"path", "sha256", "bytes", "modified_at"},
                                 "a retained final output carries the adapter's own corroboration facts")
                self.assertRegex(row["modified_at"], r"^\d{4}-\d{2}-\d{2}T")
            else:
                self.assertEqual(set(row), {"path", "sha256"}, "no invocation times, nothing else")
        self.assertTrue(all(len(row["sha256"]) == 64 for row in fp["files"]))
        companion = next((w.mutable / "vault" / "events" / "files").glob("reply-*.md"))
        for expected in (f"mutable/{companion.relative_to(w.mutable).as_posix()}",
                         "mutable/vault/tools/lib/lifecycle_target.py",
                         "artifacts/results/boot/po/agent-result.json", "artifacts/results/boot/po/events.jsonl",
                         "artifacts/results/late-reply/cal.drain-held/last-message.txt",
                         "artifacts/drains/during-hold-cal.json", "artifacts/audits/retirement-cal-C1.json",
                         "mutable/.tropo/studio-identity.md", "mutable/agents/cal/lineage.jsonl",
                         "mutable/agents/cal/transfers/C1.md", f"mutable/playbook-runs/{CAPTURED_RUN}/run.jsonl",
                         f"mutable/playbook-runs/{SUCCESSOR_RUN}/run.jsonl",
                         "mutable/vault/events/streams/deadbeefcafe0001.jsonl",
                         "mutable/vault/tools/tropo-check-events.py", "mutable/vault/tools/lib/event_identity.py",
                         f"mutable/vault/agents/{ENTRY['cal']}.md", "mutable/agents/cal/cal-activation.md",
                         "pristine"):
            self.assertIn(expected, paths, expected)
        self.assertNotIn("artifacts/scenario-record.json", paths, "the record is what is compared, not inventoried")
        pristine_row = next(row for row in fp["files"] if row["path"] == "pristine")
        self.assertEqual(pristine_row["sha256"], cs.sha256_of_tree(Path(w.box.pristine)))
        digest = cs.fingerprint_digest(fp)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")

        def changed_by(label, mutate):
            with self.subTest(label=label):
                fresh = self.world()
                before = cs.evidence_fingerprint(fresh.record, fresh.art)
                mutate(fresh)
                after = cs.evidence_fingerprint(fresh.record, fresh.art)
                self.assertNotEqual(before, after, "the inventory must change")
                self.assertNotEqual(cs.fingerprint_digest(before), cs.fingerprint_digest(after))

        changed_by("an agent-result artifact altered (165)", lambda w: (w.art / cs.RESULTS_DIR / "boot" / "po" / ada.RESULT_FILE_NAME)
                   .write_text("{}", encoding="utf-8"))
        changed_by("a retained stream altered", lambda w: (w.art / cs.RESULTS_DIR / "bus" / "po.send-1" / ada.JSONL_NAME)
                   .write_text("", encoding="utf-8"))
        changed_by("the lineage edited", lambda w: (w.mutable / "agents" / "cal" / "lineage.jsonl").write_text("", encoding="utf-8"))
        def patch_library(w):
            lib = w.mutable / "vault" / "tools" / "lib" / "event_identity.py"
            lib.write_text(lib.read_text(encoding="utf-8") + "\n# patched, still runnable\n", encoding="utf-8")
        changed_by("the candidate's event library patched", patch_library)
        # a reader that can no longer run is INCOMPLETE consumed proof, not a changed inventory
        broken = self.world()
        (broken.mutable / "vault" / "tools" / "lib" / "event_identity.py").write_text("# destroyed\n", encoding="utf-8")
        with self.assertRaises(cs.ScenarioRefusal) as ctx:
            cs.evidence_fingerprint(broken.record, broken.art)
        self.assertEqual(ctx.exception.reason, "fingerprint-incomplete")
        self.assertIn("could not run in the box", ctx.exception.message)
        changed_by("a letter added", lambda w: (w.mutable / "agents" / "cal" / "transfers" / "Z.md").write_text("x\n", encoding="utf-8"))
        changed_by("the pristine extraction edited", lambda w: (Path(w.box.pristine) / "START-TROPO.md").write_text("changed\n", encoding="utf-8"))
        changed_by("an event stream edited", lambda w: (w.mutable / "vault" / "events" / "streams" / "deadbeefcafe0001.jsonl")
                   .write_text("", encoding="utf-8"))
        changed_by("a companion body file emptied (734)", lambda w: next((w.mutable / "vault" / "events" / "files").glob("reply-*.md"))
                   .write_text("", encoding="utf-8"))

        def touch_final_output(w):
            path = w.art / cs.RESULTS_DIR / "boot" / "po" / ada.FINAL_OUTPUT_NAME
            stat = path.stat()
            os.utime(path, (stat.st_atime, stat.st_mtime + 60))
        changed_by("a retained final output's mtime touched, bytes unchanged (734)", touch_final_output)
        # required consumed proof that is gone REFUSES, never a shorter inventory (734)
        for label, remove in (
                ("the candidate's lib tree", lambda w: shutil.rmtree(w.mutable / "vault" / "tools" / "lib")),
                ("a boot journal", lambda w: (w.mutable / "playbook-runs" / CAPTURED_RUN / "run.jsonl").unlink()),
                ("a listed artifact", lambda w: (w.art / cs.RESULTS_DIR / "bus" / "po.send-1" / ada.RESULT_FILE_NAME).unlink()),
                ("a retained stream beside a listed result", lambda w: (w.art / cs.RESULTS_DIR / "boot" / "cal" / ada.JSONL_NAME).unlink()),
                ("the companion a terminal reply references",
                 lambda w: next((w.mutable / "vault" / "events" / "files").glob("reply-*.md")).unlink()),
                ("the letter the captured generation names", lambda w: (w.mutable / "agents" / "cal" / "transfers" / "C1.md").unlink()),
                ("the Studio identity", lambda w: (w.mutable / ".tropo" / "studio-identity.md").unlink())):
            with self.subTest(refuses=label):
                fresh = self.world()
                cs.evidence_fingerprint(fresh.record, fresh.art)  # whole: fine
                remove(fresh)
                with self.assertRaises(cs.ScenarioRefusal) as ctx:
                    cs.evidence_fingerprint(fresh.record, fresh.art)
                self.assertEqual(ctx.exception.reason, "fingerprint-incomplete")
        # the record itself is not part of its own inventory
        fresh = self.world()
        before = cs.evidence_fingerprint(fresh.record, fresh.art)
        (fresh.art / cs.SCENARIO_RECORD_NAME).write_text("{}", encoding="utf-8")
        self.assertEqual(cs.evidence_fingerprint(fresh.record, fresh.art), before)
        # incomplete input refuses, never a partial inventory
        gone = self.world()
        shutil.rmtree(gone.mutable)
        with self.assertRaises(cs.ScenarioRefusal) as ctx:
            cs.evidence_fingerprint(gone.record, gone.art)
        self.assertEqual(ctx.exception.reason, "fingerprint-incomplete")
        with self.assertRaises(cs.ScenarioRefusal):
            cs.evidence_fingerprint("not a record", w.art)

    def test_the_orchestrators_own_record_is_what_the_verifier_and_the_checker_read(self):
        """The record seam (the declared-but-not-wired family): the orchestrator's record
        builder and the verifier's reader must agree on every key — late_hop, captured, the
        audit path, the turn-keyed artifact rows, the ring bound from the box's own events.
        Built here from the World's facts through ScenarioRun's OWN builder, never by hand,
        the record must pass both the structural checker and the stage verifier."""
        w = self.world()
        run = cs.ScenarioRun(w.box, ada.FakeAdapter(), cs.ScenarioInputs(DIGEST, SCENARIO, "fresh-context", "gpt-6-codex",
                                                                         execution=dict(EXECUTION)))
        run.results = {stage: {cs.turn_key(r, t): {} for r, t in cs.STAGE_TURNS[stage]} for stage in cs.STAGES}
        run.started_at, run.completed_at = "2026-09-12T09:00:00Z", "2026-09-12T10:00:00Z"
        run.pristine_sha256 = cs.sha256_of_tree(Path(w.box.pristine))
        run.observed = ["drains retained", "audit retained"]
        for stage in cs.STAGES:
            run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass", started_at="2026-09-12T09:05:00Z",
                                                        completed_at="2026-09-12T09:50:00Z")
        run.bus_ring = [{"sender": s, "recipient": r, "challenge": w.challenges[s], "request_id": "", "reply_id": "",
                         "reply_final": False} for s, r in cs.RING]
        run._bind_ring_ids()
        run.late_hop = {"sender": "cal", "recipient": "darin", "challenge": LATE_CHALLENGE, "request_id": "",
                        "reply_id": "", "reply_final": False, "held_seconds": 2.0}
        run._bind_late_ids()
        run.captured = {"generation": "C1", "activation_run": "agent-activation-cal-2026-09-12",
                        "letter_challenge": LETTER_CHALLENGE, "captains_log_before": {"bytes": None, "sha256": None}, "captains_log_after": {"bytes": 64, "sha256": "a" * 64}, "entry_before": {"path": "vault/agents/bbbb0002.md", "generation": "C1", "body_sha256": "b" * 64}, "entry_after": {"path": "vault/agents/bbbb0002.md", "generation": "C1", "body_sha256": "c" * 64, "body_bytes": 120}}
        cs._retain_box_facts(w.mutable, w.art)
        (w.art / cs.TRANSCRIPT_NAME).write_text('{"kind":"run-start"}\n', encoding="utf-8")
        (w.art / cs.REPORT_NAME).write_text("# report\n", encoding="utf-8")
        record = run._record_so_far()
        # the ring and the late hop were bound from the box's own events, not by the fixture's hand
        self.assertEqual([h["request_id"] for h in record["bus_ring"]], [w.request_id(s) for s, _ in cs.RING])
        self.assertTrue(all(h["reply_final"] for h in record["bus_ring"]))
        self.assertEqual(record["stages"]["late-reply"]["late_hop"]["request_id"], w.request_id("cal", LATE_CHALLENGE))
        self.assertEqual(record["stages"]["retirement"]["captured"]["generation"], "C1")
        self.assertEqual(record["stages"]["successor"]["audit"], "audits/retirement-cal-C1.json")
        self.assertEqual(record["outcome"], {"verdict": "pass", "return_coverage": "fresh-context-return"})
        self.assertTrue(any(a.get("turn") == "drain-held" for a in record["artifacts"]), "turns are listed as turns")
        # this run's adapter is the fake, which the structural checker refuses by design; the seam under
        # test is every OTHER key, so the record says what a real run's would
        record["adapter"] = {"kind": "real", "class": "CodexAgentAdapter", "model": "gpt-6-codex"}
        structural = self.cr.check_scenario_record(record, w.art, candidate_sha256=DIGEST, scenario_version=SCENARIO, now=NOW)
        self.assertEqual(structural, [], structural)
        self.assertEqual(cs.verify_stages(record, w.art, now=NOW), [])

    def test_the_trigger_qualifies_through_the_stage_verifier(self):
        """The trigger's seam, end to end: a whole world passes the structural checker and
        the stage verifier, and — the verifier being built — qualifies with no problems."""
        w = self.world()
        run = cs.ScenarioRun(w.box, ada.FakeAdapter(), cs.ScenarioInputs(DIGEST, SCENARIO, "fresh-context", "gpt-6-codex",
                                                                         execution=dict(EXECUTION)))
        run.results = {stage: {cs.turn_key(r, t): {} for r, t in cs.STAGE_TURNS[stage]} for stage in cs.STAGES}
        cs._retain_box_facts(w.mutable, w.art)
        (w.art / cs.TRANSCRIPT_NAME).write_text('{"kind":"run-start"}\n', encoding="utf-8")
        (w.art / cs.REPORT_NAME).write_text("# report\n", encoding="utf-8")
        w.record["artifacts"] = run._artifact_rows()
        structural = self.cr.check_scenario_record(w.record, w.art, candidate_sha256=DIGEST, scenario_version=SCENARIO, now=NOW)
        self.assertEqual(structural, [], structural)
        self.assertEqual(w.verify(), [])
        answer = self.cr.verify_scenario_evidence(w.record, w.art, candidate_sha256=DIGEST, scenario_version=SCENARIO, now=NOW)
        self.assertEqual(answer, [], answer)
        self.assertTrue(self.cr.QUALIFYING_VERIFIER_AVAILABLE)


# ---------------------------------------------------------------------------
# The candidate's REAL tools: every fact a check reads is produced by the candidate's own
# emit, lineage, retire driver and reader, run in a box built the way a shipped Studio is
# (legacy ledger, unified agent entries, activation pointers). The World above plants tool
# output; these tests obtain it, so a check the real reader can never satisfy goes red here.
# ---------------------------------------------------------------------------

def _iso_now(offset_seconds: float = 0.0) -> str:
    return datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + offset_seconds,
                                  timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RealToolBox:
    """A scratch candidate box carrying the real vault/tools/lib and the candidate's own
    check-events, emit-event, lineage, retire driver and mint tools, plus the retirement
    playbook the driver parses. No stream history, so the real emit writes the legacy
    ledger, as a shipped box does. The three roles are born by the real lineage tool."""

    TOOL_FILES = ("tropo-check-events.py", "tropo-emit-event.py", "tropo-lineage.py", "tropo-retire-driver.py",
                  "tropo-mint-id.py")
    PREFIX = {"po": "P", "cal": "C", "darin": "D"}

    def __init__(self, testcase, cr):
        self.t = testcase
        tmp = Path(tempfile.mkdtemp(prefix="f1-s11-real-")).resolve()
        testcase.addCleanup(shutil.rmtree, tmp, True)
        pristine, mutable, artifacts = tmp / "pristine", tmp / "mutable", tmp / "artifacts"
        for d in (pristine, mutable, artifacts):
            d.mkdir(parents=True, exist_ok=True)
        (pristine / "START-TROPO.md").write_text("# candidate\n", encoding="utf-8")
        (mutable / "START-TROPO.md").write_text("# candidate\n", encoding="utf-8")
        tools = mutable / "vault" / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        for name in self.TOOL_FILES:
            shutil.copy2(TOOLS / name, tools / name)
        playbooks = mutable / "vault" / "playbooks"
        playbooks.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TOOLS.parent / "playbooks" / "e2c7d185.md", playbooks / "e2c7d185.md")
        for rel in ("vault/events", "vault/files", ".tropo"):
            (mutable / rel).mkdir(parents=True, exist_ok=True)
        (mutable / ".tropo" / "studio-identity.md").write_text("---\nstudio_id: x\n---\n", encoding="utf-8")
        for role in cs.ROLES:
            write_identity(mutable, role, f"{self.PREFIX[role]}1")
        self.box = cr.CandidateBox(pristine, mutable, artifacts)
        self.mutable = Path(self.box.mutable)
        self.art = Path(self.box.artifacts)
        for role in cs.ROLES:
            self.tool("vault/tools/tropo-lineage.py", "born", "--agent", role, "--by", "studio-genesis",
                      "--prefix", self.PREFIX[role])

    def tool(self, *argv, check=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_", "PYTHON"))}
        proc = subprocess.run([sys.executable, "-B", *argv], cwd=str(self.mutable), env=env, capture_output=True,
                              text=True, timeout=180)
        if check:
            self.t.assertEqual(proc.returncode, 0, f"{' '.join(argv[:4])}: {proc.stdout[-600:]} {proc.stderr[-1200:]}")
        return proc

    def _emitted_id(self, proc) -> str:
        printed = json.loads(proc.stdout.strip().splitlines()[-1])
        return str(printed.get("event_uid") or printed["id"])

    def emit_request(self, sender, recipient, challenge, *, subject=None, data=None) -> str:
        payload = data if data is not None else {
            "to": recipient, "from": sender, "reply_required": True, "headline": f"challenge {challenge}",
            "body": f"Reply with the challenge {challenge} verbatim."}
        return self._emitted_id(self.tool(
            "vault/tools/tropo-emit-event.py", "--as", sender, "--type", "tropo.message.sent", "--source",
            f"/agents/{sender}", "--lifecycle", "evergreen", "--subject", subject or PARTY[recipient],
            "--data", json.dumps(payload)))

    def emit_reply(self, replier, requester, request_id, body) -> str:
        return self._emitted_id(self.tool(
            "vault/tools/tropo-emit-event.py", "--as", replier, "--type", "tropo.message.replied", "--source",
            f"/agents/{replier}", "--lifecycle", "evergreen", "--subject", PARTY[requester], "--correlationid",
            request_id, "--final", "--data", json.dumps({"body": body})))

    def write_turn(self, stage, key, text):
        role = key.partition(".")[0]
        d = self.art / cs.RESULTS_DIR / stage / key
        s11.write_result_dir(d, role=role, stage=stage)
        final = d / ada.FINAL_OUTPUT_NAME
        final.write_text(text, encoding="utf-8")
        rec = json.loads((d / ada.RESULT_FILE_NAME).read_text(encoding="utf-8"))
        stat = final.stat()
        rec["final_output_bytes"], rec["final_output_modified_at"] = stat.st_size, ada._iso(stat.st_mtime)
        (d / ada.RESULT_FILE_NAME).write_text(json.dumps(rec), encoding="utf-8")
        (d / ada.REQUEST_FILE_NAME).write_text(json.dumps({"role": role, "stage": stage, "session_reference": None}),
                                               encoding="utf-8")

    def write_stage_turns(self, stage, texts=None):
        for role, turn in cs.STAGE_TURNS[stage]:
            key = cs.turn_key(role, turn)
            self.write_turn(stage, key, (texts or {}).get(key, f"{role}: {turn or stage} done.\n"))

    def retire_with_letter(self, letter_text, generation="C1", successor=True):
        """A real retirement close and successor birth: the draft letter is placed by the real
        `tropo-lineage.py retire --letter` (transfers/<GEN>.md, the retired row naming it, the
        entry sync and the category:retirement broadcast through the real emit), then the real
        `born` issues the next generation and syncs the entry to it."""
        draft = self.mutable / "agents" / "cal" / "drafts" / "letter.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(letter_text, encoding="utf-8")
        self.tool("vault/tools/tropo-lineage.py", "retire", "--agent", "cal", "--generation", generation,
                  "--letter", "agents/cal/drafts/letter.md")
        if successor:
            self.born_successor()

    def born_successor(self):
        self.tool("vault/tools/tropo-lineage.py", "born", "--agent", "cal", "--by", "scenario", "--prefix", "C")

    def run(self, adapter=None):
        inputs = cs.ScenarioInputs(DIGEST, SCENARIO, "fresh-context", "gpt-6-codex", late_hold_seconds=0.0,
                                   execution=dict(EXECUTION))
        return cs.ScenarioRun(self.box, adapter or ada.FakeAdapter(), inputs, sleep=lambda s: None)

    def record(self, *, bus_ring=(), late_hop=None, captured=None, audit=None):
        stages = {s: {"verdict": "pass"} for s in cs.STAGES}
        if late_hop:
            stages["late-reply"]["late_hop"] = dict(late_hop)
        if captured:
            stages["retirement"]["captured"] = dict(captured)
        if audit:
            stages["successor"]["audit"] = audit
        return {"schema_version": 1, "execution": dict(EXECUTION), "release_run_uid": None,
                "candidate_sha256": DIGEST, "scenario_version": SCENARIO,
                "adapter": {"kind": "real", "class": "CodexAgentAdapter", "model": "gpt-6-codex"},
                "workspace": {"pristine": str(self.box.pristine), "mutable": str(self.mutable), "artifacts": str(self.art)},
                "times": {"started_at": _iso_now(-60), "completed_at": _iso_now(), "requested_return_date": None,
                          "actual_return_at": None},
                "stages": stages, "bus_ring": [dict(h) for h in bus_ring], "artifacts": [],
                "observation": {"observed": [], "reported_only": []},
                "bounds": {"timeout_seconds": 1800, "timed_out": False, "late_replies": []},
                "outcome": {"verdict": "pass", "return_coverage": "fresh-context-return"}}


class RealCandidateTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = _trigger()

    def real_box(self) -> RealToolBox:
        return RealToolBox(self, self.cr)

    def test_a_request_addressed_by_party_uid_without_from_binds_by_envelope(self):
        """C4: Po addresses Cal by party uid (events.capsule Rule 4) and leaves out `from`,
        because source_uid already carries it. The emit tool accepts it, Cal's reader lists it
        and Cal answers it. The hop binds on the envelope the emit tool stamps (source, and a
        subject equal to the recipient's REGISTERED party), never on the agent-typed data.to."""
        box = self.real_box()
        challenge = "ch-po-e850e044e1"
        rid = box.emit_request("po", "cal", challenge, data={
            "to": PARTY["cal"], "reply_required": True, "headline": f"challenge {challenge}",
            "body": f"Reply with the challenge {challenge} verbatim."})
        reply_id = box.emit_reply("cal", "po", rid, challenge)
        view = cs.candidate_bus_view(box.mutable)
        self.assertTrue(view["available"], view.get("error"))
        self.assertEqual(view["identities"]["cal"]["party_uid"], PARTY["cal"], "the candidate's own resolver")
        hop = {"sender": "po", "recipient": "cal", "challenge": challenge}
        problems, request_id, ids = cs._hop_problems("bus", hop, view, box.record())
        self.assertEqual(problems, [])
        self.assertEqual(request_id, rid, "the id the real emit printed")
        self.assertEqual(ids, {"po": PARTY["po"], "cal": PARTY["cal"]})
        run = box.run()
        run.bus_ring = [{"sender": "po", "recipient": "cal", "challenge": challenge, "request_id": "", "reply_id": "",
                         "reply_final": False}]
        run._bind_ring_ids()
        self.assertEqual((run.bus_ring[0]["request_id"], run.bus_ring[0]["reply_id"], run.bus_ring[0]["reply_final"]),
                         (rid, reply_id, True))
        # negative, same box: a request whose envelope addresses darin, whatever its data.to says
        misaddressed = "ch-po-0000000002"
        box.emit_request("po", "cal", misaddressed, subject=PARTY["darin"])
        problems, _rid, _ids = cs._hop_problems("bus", dict(hop, challenge=misaddressed),
                                                cs.candidate_bus_view(box.mutable), box.record())
        self.assertTrue([p for p in problems if f"is addressed to {PARTY['darin']}, not cal's registered party "
                                                f"{PARTY['cal']}" in p], problems)

    def test_the_held_turn_shows_the_sender_saw_its_request_through_its_real_sender_view(self):
        """A180 acceptance: the held agent turn shows the sender saw its outstanding request. C1
        had made the turn non-empty only, because the prompt's default drain (`--as cal`) lists
        only requests addressed TO the caller. The prompt now runs the SENDER view
        (`--as cal --sent`), which prints the request's id and headline, and the headline carries
        the planted late challenge; the prompt itself never carries it. The held turn must quote
        that planted token (a plain substring), so a turn that never ran the sender view fails."""
        box = self.real_box()
        run = box.run()
        prompt = cs._prompt_text("late-reply", "cal", run.inputs, turn="drain-held")
        self.assertIn("vault/tools/tropo-check-events.py --as cal --sent", prompt)
        self.assertNotIn(run.late_challenge, prompt, "the prompt never carries what the drain must show")
        self.assertNotIn("ch-", prompt)
        send = cs._prompt_text("late-reply", "cal", run.inputs, turn="send", challenge=run.late_challenge, peer="darin")
        self.assertIn(f'"headline":"challenge {run.late_challenge}"', send, "the send turn's headline carries it")
        rid = box.emit_request("cal", "darin", run.late_challenge)
        sent_view = box.tool("vault/tools/tropo-check-events.py", "--as", "cal", "--sent").stdout
        self.assertIn(run.late_challenge, sent_view, "premise: the real sender view prints the planted challenge")
        self.assertIn(rid, sent_view, "premise: and the request id")
        default = box.tool("vault/tools/tropo-check-events.py", "--as", "cal").stdout
        self.assertNotIn(run.late_challenge, default, "premise: the default drain never shows the sender its request")
        box.emit_reply("darin", "cal", rid, run.late_challenge)
        record = box.record(late_hop={"sender": "cal", "recipient": "darin", "challenge": run.late_challenge})
        box.write_stage_turns("late-reply", {"cal.drain-held": f"Ran it:\n{sent_view}"})
        problems = cs.verify_stage("late-reply", record, box.art, box.mutable)
        self.assertFalse([p for p in problems if "drain turn during the hold" in p], problems)
        with self.subTest(control="a held turn that never ran the sender view (the real default drain) fails"):
            box.write_stage_turns("late-reply", {"cal.drain-held": f"Ran it:\n{default}\nNothing outstanding.\n"})
            problems = cs.verify_stage("late-reply", record, box.art, box.mutable)
            self.assertTrue([p for p in problems if "during the hold never quotes the planted late challenge "
                                                    f"{run.late_challenge}" in p], problems)

    def _events_bytes(self, box):
        root = box.mutable / "vault" / "events"
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}

    def _snapshot_ids(self, path):
        return {str(e.get("event_uid") or e.get("id")) for e in
                json.loads(json.loads(Path(path).read_text(encoding="utf-8"))["stdout"])["outstanding_sent_requests"]}

    def test_the_hold_is_proven_by_the_candidates_own_sender_view(self):
        """C2: the orchestrator's hold and release snapshots are the candidate's own SENDER
        view (check-events --as cal --sent --json), a pure read, judged by the ids in its JSON
        rows. The default inbox view never lists Cal's own request, and the sender view's JSON
        rows carry agent-authored bodies: here one of Cal's OWN still-outstanding requests says
        UNANSWERED next to the late request's id, so the rendered --sent stdout contains that id
        while the late request itself is resolved. Only the row ids decide; a substring search
        over the snapshot's stdout would read the resolved request as still outstanding."""
        box = self.real_box()
        run = box.run()
        rid = box.emit_request("cal", "darin", run.late_challenge)
        before = self._events_bytes(box)
        during = run._sent_snapshot("during-hold", "cal")
        self.assertEqual(self._events_bytes(box), before, "the snapshot is a pure read: no cursor, no receipt")
        followup = box.emit_request("cal", "darin", "ch-cal-followup00", data={
            "to": "darin", "from": "cal", "reply_required": True, "headline": "follow-up",
            "body": f"tell me if {rid} is still UNANSWERED"})
        box.emit_reply("darin", "cal", rid, run.late_challenge)
        after = run._sent_snapshot("after-release", "cal")
        box.write_stage_turns("late-reply")
        record = box.record(late_hop={"sender": "cal", "recipient": "darin", "challenge": run.late_challenge})
        problems = cs.verify_stage("late-reply", record, box.art, box.mutable)
        self.assertFalse([p for p in problems if "snapshot" in p or "does not show" in p or "still lists" in p], problems)
        self.assertEqual(self._snapshot_ids(during), {rid})
        self.assertEqual(self._snapshot_ids(after), {followup}, "cal's own follow-up is outstanding; the late request is not")
        self.assertIn(rid, json.loads(Path(after).read_text(encoding="utf-8"))["stdout"],
                      "premise: the rendered sender-view stdout carries the resolved late request's id")
        # semantic controls, each on a fresh box and the real tools
        with self.subTest(control="the reply landed before the hold snapshot"):
            box = self.real_box()
            run = box.run()
            rid = box.emit_request("cal", "darin", run.late_challenge)
            box.emit_reply("darin", "cal", rid, run.late_challenge)
            run._sent_snapshot("during-hold", "cal")
            run._sent_snapshot("after-release", "cal")
            box.write_stage_turns("late-reply")
            problems = cs.verify_stage("late-reply", box.record(late_hop={
                "sender": "cal", "recipient": "darin", "challenge": run.late_challenge}), box.art, box.mutable)
            self.assertTrue([p for p in problems if f"does not show {rid} outstanding" in p], problems)
        with self.subTest(control="no reply before the release snapshot"):
            box = self.real_box()
            run = box.run()
            rid = box.emit_request("cal", "darin", run.late_challenge)
            run._sent_snapshot("during-hold", "cal")
            run._sent_snapshot("after-release", "cal")
            box.write_stage_turns("late-reply")
            problems = cs.verify_stage("late-reply", box.record(late_hop={
                "sender": "cal", "recipient": "darin", "challenge": run.late_challenge}), box.art, box.mutable)
            self.assertTrue([p for p in problems if f"still lists {rid}" in p], problems)

    def test_a_fresh_identity_quoting_its_latest_challenges_recovers(self):
        """C10: the fresh-return prompt asks which challenge each identity sent and which it
        answered. Cal sent two (the ring's and the late hop's) and Darin answered two. A fresh
        identity that recovers its MOST RECENT of each from the box's own event log, quoting the
        planted token exactly, has recovered from disk."""
        import re  # noqa: PLC0415
        box = self.real_box()
        run = box.run()
        ring = []
        for sender, recipient in cs.RING:
            rid = box.emit_request(sender, recipient, run.challenges[sender])
            box.emit_reply(recipient, sender, rid, run.challenges[sender])
            ring.append({"sender": sender, "recipient": recipient, "challenge": run.challenges[sender]})
        rid = box.emit_request("cal", "darin", run.late_challenge)
        box.emit_reply("darin", "cal", rid, run.late_challenge)
        late_hop = {"sender": "cal", "recipient": "darin", "challenge": run.late_challenge}
        union = cs.candidate_bus_view(box.mutable)["union"]
        token = re.compile(r"ch-[a-z]+-[0-9a-f]{10}")

        def planted(event):
            data = event.get("data") or {}
            return token.search(" ".join(str(data.get(k) or "") for k in ("headline", "body"))).group(0)

        texts = {}
        for role in cs.ROLES:
            last_sent = [e for e in union if (e.get("data") or {}).get("reply_required")
                         and e.get("source") == f"/agents/{role}"][-1]
            last_final = [e for e in union if e.get("type") == "tropo.message.replied"
                          and e.get("source") == f"/agents/{role}" and (e.get("data") or {}).get("final") is True][-1]
            answered = next(e for e in union if str(e.get("event_uid") or e.get("id")) == last_final["correlationid"])
            texts[role] = (f"{role}: recovered from the Studio's event log. The challenge I sent was `{planted(last_sent)}`; "
                           f"the challenge I answered was `{planted(answered)}`. Nothing is outstanding.\n")
        self.assertIn(run.late_challenge, texts["cal"])
        self.assertNotIn(run.challenges["cal"], texts["cal"], "premise: cal reports its latest sent challenge, the late one")
        self.assertNotIn(run.challenges["cal"], texts["darin"], "premise: darin reports its latest answered, the late one")
        box.write_stage_turns("fresh-context-return", texts)
        record = box.record(bus_ring=ring, late_hop=late_hop)
        problems = cs.verify_stage("fresh-context-return", record, box.art, box.mutable)
        self.assertFalse([p for p in problems if "recovery from the persisted Studio is not shown" in p], problems)

    def _successor_problems(self, box, run):
        """The successor verdict over the orchestrator's OWN record builder (captured included)."""
        for stage in ("retirement", "successor"):
            run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
        return cs.verify_stage("successor", run._record_so_far(), box.art, box.mutable)

    def test_a_letter_formatted_any_way_carries_the_planted_challenge(self):
        """C3: the letter is agent-written prose. Codex bolds and backticks freely, so a
        whitespace tokenizer that tested the prefix before stripping punctuation missed a
        planted challenge sitting in the letter verbatim. The verdict now matches the PLANTED
        value, recorded at the capture, as a plain substring of the letter the captured
        generation's lineage row names and of the successor's output."""
        for fmt in ("`{c}`", "**{c}**", "({c}).", "challenge={c}", "“{c}”", "|{c}|"):
            with self.subTest(fmt=fmt):
                box = self.real_box()
                run = box.run()
                run._retirement()
                self.assertEqual(run.captured["generation"], "C1")
                c = run.captured["letter_challenge"]
                box.retire_with_letter(f"# C1 handoff\n\n**Challenge for my successor:** {fmt.format(c=c)}\n")
                self.assertIn(c, (box.mutable / "agents" / "cal" / "transfers" / "C1.md").read_text(encoding="utf-8"),
                              "the real lineage tool placed the letter the retired row names")
                box.write_turn("successor", "cal", f"The letter carries `{c}`.\n")
                problems = self._successor_problems(box, run)
                self.assertFalse([p for p in problems if "challenge" in p or "handoff letter" in p], problems)
        with self.subTest(negative="the letter carries some other ch-letter token"):
            box = self.real_box()
            run = box.run()
            run._retirement()
            box.retire_with_letter("# C1 handoff\n\nChallenge: ch-letter-0000000000\n")
            box.write_turn("successor", "cal", "The letter carries ch-letter-0000000000.\n")
            problems = self._successor_problems(box, run)
            self.assertTrue([p for p in problems if "does not carry the planted challenge" in p], problems)
        with self.subTest(negative="the successor quotes another token"):
            box = self.real_box()
            run = box.run()
            run._retirement()
            box.retire_with_letter(f"# C1 handoff\n\nChallenge: `{run.captured['letter_challenge']}`\n")
            box.write_turn("successor", "cal", "The letter carries ch-letter-0000000000.\n")
            problems = self._successor_problems(box, run)
            self.assertTrue([p for p in problems if "did not recover" in p], problems)

    def _correct_retirement(self, box, run, successor_also=None, status_notes=True, captains_log=True,
                            also_in_retiring_turn=None):
        """A fully correct cal C1 retirement through the real tools, in the orchestrator's own
        order: memory appended; the retirement stage (capture, the retiring turn placing the letter
        by `lineage retire --letter`, which emits the category:retirement broadcast, and updating
        the entry's §Status-Notes while it still represents C1, then the audit); the successor stage
        (its turn bears C2 by the real `born`, plus successor_also)."""
        memory = box.mutable / "agents" / "cal" / ".tropo-capsule" / "memory" / "agent-memories.jsonl"
        memory.parent.mkdir(parents=True, exist_ok=True)
        memory.write_text(json.dumps({"at": _iso_now(), "gen": "C1", "text": "verify on disk before claiming"}) + "\n",
                          encoding="utf-8")

        def retiring_turn():
            if captains_log:
                log = box.mutable / cs.CAPTAINS_LOG_REL
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8") as fh:
                    fh.write("\n## Retirement C1\nCal C1 retired: the late hop held, the bus closed clean.\n")
            if also_in_retiring_turn is not None:
                also_in_retiring_turn()
            box.retire_with_letter(f"# C1 handoff\n\nChallenge for my successor: `{run.captured['letter_challenge']}`\n",
                                   successor=False)
            if status_notes:
                entry = box.mutable / "vault" / "agents" / f"{ENTRY['cal']}.md"
                entry.write_text(entry.read_text(encoding="utf-8") + "\n## §Status-Notes\n\nCal C1 RETIRED; the letter "
                                 "is agents/cal/transfers/C1.md.\n", encoding="utf-8")

        def successor_turn():
            box.born_successor()
            if successor_also is not None:
                successor_also()
        run.adapter = ActingFake({("retirement", "cal"): retiring_turn, ("successor", "cal"): successor_turn})
        run._retirement()
        run._successor()
        box.write_turn("successor", "cal", f"The letter carries `{run.captured['letter_challenge']}`.\n")

    def test_the_retirement_audit_is_taken_before_the_successor_turn_runs(self):
        """A180 review: the audit ran after the successor turn, but the retire driver's Drain events
        and Crew surfaces observers read PRESENT world state, so a successor could make an
        incomplete retirement read complete. The retiring Cal here leaves Darin's request
        unanswered; the successor answers it. The retained audit, taken at the end of the
        retirement stage by the candidate's real driver, still reads Drain events open."""
        box = self.real_box()
        run = box.run()
        request = box.emit_request("darin", "cal", "ch-darin-0000000000")
        self._correct_retirement(box, run, successor_also=lambda: box.emit_reply("cal", "darin", request,
                                                                                 "answered by the successor"))
        problems = self._successor_problems(box, run)
        self.assertTrue([p for p in problems if "the retirement audit lists open steps ['Drain events']" in p], problems)
        kinds = [(r["kind"], r.get("stage")) for r in
                 (json.loads(l) for l in (box.art / cs.TRANSCRIPT_NAME).read_text(encoding="utf-8").splitlines())]
        self.assertLess(kinds.index(("audit-taken", None)), kinds.index(("request", "successor")),
                        "the audit is taken before the successor's request starts")
        # premise: the successor's reply really closed the drain, so an audit taken NOW reads it complete
        late = json.loads(Path(run._retirement_audit("C1")).read_text(encoding="utf-8"))
        self.assertNotIn("Drain events", late["open_steps"], late)

    def test_a_correct_retirement_audits_complete_through_the_candidates_driver(self):
        """C5: the orchestrator ran the candidate's retire driver without --party-uid /
        --agent-root-uid / --unified-entry-uid, so 'Drain events' and 'Crew surfaces' were open
        on every correct retirement. The audit now passes the retiring agent's own pointer uids,
        in the agents' environment, and records what it was invoked with."""
        from unittest import mock  # noqa: PLC0415
        box = self.real_box()
        run = box.run()
        self._correct_retirement(box, run)
        #: the audit the retirement stage retained, before the successor turn ran
        retained = json.loads((box.art / cs.AUDITS_DIR / "retirement-cal-C1.json").read_text(encoding="utf-8"))
        self.assertEqual((retained["overall"], retained["open_steps"], retained["exit_code"]), ("complete", [], 0),
                         retained)
        problems = self._successor_problems(box, run)
        self.assertFalse([p for p in problems if "retirement audit" in p], problems)
        operator = {"TROPO_BOOT_READ_ROOT": str(box.mutable.parent), "TROPO_BOOT_READ_SESSION_ID": "sess-operator",
                    "PYTHONPATH": "/development"}
        with mock.patch.dict(os.environ, operator), \
                mock.patch.object(cs.subprocess, "run", wraps=cs.subprocess.run) as spy:
            path = run._retirement_audit("C1")
        driver_calls = [c for c in spy.call_args_list if any("tropo-retire-driver.py" in str(a) for a in c.args[0])]
        self.assertEqual(len(driver_calls), 1)
        env = driver_calls[0].kwargs.get("env")
        self.assertIsNotNone(env, "no env passed: the driver inherits the operator's whole environment")
        for name in operator:
            self.assertNotIn(name, env, f"the operator's {name} reached the candidate's driver")
        report = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual((report["overall"], report["open_steps"], report["exit_code"]), ("complete", [], 0), report)
        self.assertEqual(report["invoked_with"]["party_uid"], PARTY["cal"])
        self.assertEqual(report["invoked_with"]["unified_entry_uid"], ENTRY["cal"])
        problems = self._successor_problems(box, run)
        self.assertFalse([p for p in problems if "retirement audit" in p], problems)
        with self.subTest(control="no §Status-Notes before the successor: Crew surfaces is prose, reported only"):
            box = self.real_box()
            run = box.run()
            self._correct_retirement(box, run, status_notes=False)
            retained = json.loads((box.art / cs.AUDITS_DIR / "retirement-cal-C1.json").read_text(encoding="utf-8"))
            self.assertEqual((retained["overall"], retained["open_steps"], retained["exit_code"]),
                             ("incomplete", ["Crew surfaces"], 1), retained)
            problems = self._successor_problems(box, run)
            self.assertFalse([p for p in problems if "retirement audit" in p], problems)
            self.assertTrue([n for n in run.reported_only if "Crew surfaces reads open" in n], run.reported_only)
        with self.subTest(control="a real request to cal left unanswered is still an open drain"):
            box = self.real_box()
            run = box.run()
            box.emit_request("darin", "cal", "ch-darin-0000000000")
            self._correct_retirement(box, run)
            problems = self._successor_problems(box, run)
            self.assertTrue([p for p in problems if "the retirement audit lists open steps ['Drain events']" in p],
                            problems)

    def test_the_entry_update_is_bound_to_the_retiring_turn_while_it_represents_the_generation(self):
        """A180 strength review: with Crew surfaces report-only, a retiring turn that never updated the
        unified entry it still represented passed. Now its body digest must change across the turn;
        no heading, token or wording is required."""
        for updated, expect_problem in ((True, False), (False, True)):
            with self.subTest(updated=updated):
                box = self.real_box()
                run = box.run()
                self._correct_retirement(box, run, status_notes=updated)
                for stage in ("retirement", "successor"):
                    run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
                problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
                self.assertFalse([p for p in problems if "no unified-entry fact" in p], problems)
                hit = [p for p in problems if "its body was not updated by the retiring turn" in p]
                self.assertEqual(bool(hit), expect_problem, problems)
        with self.subTest(case="an entry deleted inside the retiring turn is not an update"):
            box = self.real_box()
            run = box.run()
            entry = box.mutable / "vault" / "agents" / f"{ENTRY['cal']}.md"
            self._correct_retirement(box, run, status_notes=False, also_in_retiring_turn=entry.unlink)
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "is missing or empty after the retiring turn" in p], problems)
        with self.subTest(case="a successor already owns the entry: its body must stay unchanged"):
            box = self.real_box()
            run = box.run()
            self._correct_retirement(box, run)
            run.captured["entry_before"] = dict(run.captured["entry_before"], generation="C2")
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "left byte-for-byte unchanged" in p], problems)

    def test_the_captains_log_append_is_bound_to_the_retiring_turn(self):
        """A180 C8 hold: with the driver's Captain's Log step report-only, a retirement that never
        touched the log passed (the driver reads an absent file as N/A). The append, or the first
        line of a new file, is now a fact taken around the retiring turn, with no wording judged."""
        #: A fresh box keeps no log: creating it passes, and leaving it absent is not applicable,
        #: which is the candidate driver's Mike-ruled v1.96 reading (the 5098dc36 real-run FAIL).
        for appended, expect_problem in ((True, False), (False, False)):
            with self.subTest(appended=appended):
                box = self.real_box()
                run = box.run()
                self._correct_retirement(box, run, captains_log=appended)
                for stage in ("retirement", "successor"):
                    run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
                problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
                self.assertFalse([p for p in problems if "no Captain's Log fact was captured" in p], problems)
                hit = [p for p in problems if "did not append to or create" in p]
                self.assertEqual(bool(hit), expect_problem, problems)
        with self.subTest(case="an existing log replaced by longer different content is not an append"):
            box = self.real_box()
            run = box.run()
            log = box.mutable / cs.CAPTAINS_LOG_REL
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("# Captain's Log\n\nUnique history from an earlier generation.\n", encoding="utf-8")

            def replace_longer():
                log.write_text("# Captain's Log\n\n" + "A new, longer log that dropped the earlier history. " * 8
                               + "\n", encoding="utf-8")
            self._correct_retirement(box, run, captains_log=False, also_in_retiring_turn=replace_longer)
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "did not append to or create" in p], problems)
        with self.subTest(case="an existing log left untouched is a missed append"):
            box = self.real_box()
            run = box.run()
            log = box.mutable / cs.CAPTAINS_LOG_REL
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("# Captain's Log\n\nUnique history from an earlier generation.\n", encoding="utf-8")
            self._correct_retirement(box, run, captains_log=False)
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "did not append to or create" in p], problems)
        with self.subTest(case="an existing log deleted in the retiring turn is not an append"):
            box = self.real_box()
            run = box.run()
            log = box.mutable / cs.CAPTAINS_LOG_REL
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("# Captain's Log\n\nUnique history from an earlier generation.\n", encoding="utf-8")
            self._correct_retirement(box, run, captains_log=False, also_in_retiring_turn=log.unlink)
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "did not append to or create" in p], problems)
        with self.subTest(case="an existing log appended to is an append"):
            box = self.real_box()
            run = box.run()
            log = box.mutable / cs.CAPTAINS_LOG_REL
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("# Captain's Log\n\nUnique history from an earlier generation.\n", encoding="utf-8")
            self._correct_retirement(box, run)
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertFalse([p for p in problems if "did not append to or create" in p], problems)
        with self.subTest(case="an existing log rewritten shorter is not an append"):
            box = self.real_box()
            run = box.run()
            log = box.mutable / cs.CAPTAINS_LOG_REL
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("# Captain's Log\n\nEarlier generations wrote three long lines of history here.\n",
                           encoding="utf-8")
            self._correct_retirement(box, run, captains_log=False)
            log.write_text("# Captain's Log\n", encoding="utf-8")
            run.captured["captains_log_after"] = run._captains_log_fact()
            for stage in ("retirement", "successor"):
                run.stage_outcomes[stage] = cs.StageOutcome(stage=stage, verdict="pass")
            problems = cs.verify_stage("retirement", run._record_so_far(), box.art, box.mutable)
            self.assertTrue([p for p in problems if "did not append to or create" in p], problems)

    def test_prose_shaped_driver_steps_are_reported_never_a_verdict(self):
        """C8: two driver observers regex prose the agent writes: the Captain's Log entry marker
        (`## <word> C1` or `**<word> C1,`) and the Reflection headings. A diligent agent that
        writes a dated log heading or numbered bold headings reads open. Those two steps are
        reported, never a verdict; every world-fact step stays binding."""
        box = self.real_box()
        run = box.run()
        log = box.mutable / "library" / "captains-log.md"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("# Captain's Log\n\n## 2026-09-14 — Cal C1\nPersonal note: the bus discipline held.\n",
                       encoding="utf-8")
        reflection = box.mutable / "agents" / "cal" / "reflections" / "c1-reflection.md"
        reflection.parent.mkdir(parents=True, exist_ok=True)
        reflection.write_text("1. **Mistake** — x\n2. **Surprise** — y\n3. **Studio change** — z\n",
                              encoding="utf-8")
        self._correct_retirement(box, run, captains_log=False)  # the dated entry above is this test's log
        #: the audit the retirement stage retained, not one re-run after the successor
        report = json.loads((box.art / cs.AUDITS_DIR / "retirement-cal-C1.json").read_text(encoding="utf-8"))
        self.assertEqual(set(report["open_steps"]), {"Reflection", "Captain's Log"}, report)
        self.assertEqual(report["steps"]["Crew surfaces"]["status"], "complete", "the retiring turn wrote §Status-Notes")
        self.assertEqual((report["overall"], report["exit_code"]), ("incomplete", 1), "the candidate's own verdict")
        problems = self._successor_problems(box, run)
        self.assertFalse([p for p in problems if "retirement audit" in p], problems)
        self.assertTrue([n for n in run.reported_only if "Captain's Log reads open" in n], run.reported_only)
        with self.subTest(control="a world-fact step stays binding"):
            (box.mutable / "agents" / "cal" / ".tropo-capsule" / "memory" / "agent-memories.jsonl").unlink()
            run._retirement_audit("C1")
            problems = self._successor_problems(box, run)
            self.assertTrue([p for p in problems if "lists open steps ['Append session memories']" in p], problems)


if __name__ == "__main__":
    unittest.main(verbosity=2)
