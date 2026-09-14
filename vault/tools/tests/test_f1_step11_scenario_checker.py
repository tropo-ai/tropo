#!/usr/bin/env python3
"""F1 step 11c — the scenario record, its STRUCTURAL checker, and the qualifying seam
(tropo-candidate-rehearsal.py).

§5's closing sentence names a versioned aggregate record with thirteen required fields
and says the receipt writer may summarize it as a release-harness PASS only "after the
checker validates every required stage". Two functions carry that here, on purpose
(Argus, step 13 review, event 720):

  · `check_scenario_record` — STRUCTURAL: is the record whole and consistent with what
    is retained on disk? Bytes, contract, real adapter, a sibling workspace RE-DERIVED
    from the retained directories and a re-hashed pristine extraction, real times, five
    passing stages, a ring of three DISTINCT identities, an adapter result behind every
    stage for every role read through the adapter's own `load_result` (re-derived and
    corroborated against its retained stream and final output), every artifact with its
    hash, something observed, no timeout, no late reply, and a calendar return bounded by
    the recorded execution and by now. Every rule is one sentence; every case here
    removes one thing from a record that passes and watches exactly the named problem.
  · `verify_scenario_evidence` — QUALIFICATION: the structural problems, or — while the
    actual stage verifier is not built — a named unavailability. An empty structural list
    authorizes nothing; adoption refuses on either answer.

The fixture writes what a real orchestrator run leaves behind: per role and stage a
result directory the adapter's reader corroborates (events.jsonl with the session id,
last-message.txt with the recorded size and mtime), sibling pristine/mutable/artifacts
directories, a hashed pristine extraction. Fixture output is a test input, never
acceptance.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import candidate_agent_adapter as adapter  # noqa: E402

TRIGGER = TOOLS / "tropo-candidate-rehearsal.py"
DIGEST = "b" * 64
NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)
ROLES = ("po", "cal", "darin")  # the scenario's identities: the concierge and the two shipped companions


def _load():
    spec = importlib.util.spec_from_file_location("f1_s11_rehearsal", TRIGGER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["f1_s11_rehearsal"] = module
    spec.loader.exec_module(module)
    return module


def write_result_dir(directory: Path, *, role: str, stage: str, events: int = 3,
                     adapter_kind: str = adapter.ADAPTER_KIND_REAL) -> dict:
    """A result directory the adapter's own reader corroborates: the stream carries the
    session id and exactly `events` events; the final output's size and mtime are the
    ones the record claims. Returns the record written."""
    directory.mkdir(parents=True, exist_ok=True)
    #: one session per TURN (the directory), never per role: every turn is a fresh process
    session = f"sess-{stage}-{directory.name}-7f3a9c1d2e"
    rows = [{"type": "session.created", "session_id": session}]
    rows += [{"type": "message", "n": i} for i in range(events - 1)]
    (directory / adapter.JSONL_NAME).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    final = directory / adapter.FINAL_OUTPUT_NAME
    final.write_text(f"{role} finished {stage}\n", encoding="utf-8")
    stat = final.stat()
    record = {
        "schema_version": adapter.RESULT_SCHEMA_VERSION,
        "adapter_kind": adapter_kind, "adapter_class": "CodexAgentAdapter", "adapter_module": "lib.candidate_agent_adapter",
        "role": role, "stage": stage, "status": adapter.STATUS_COMPLETED, "exit_code": 0,
        "model": "gpt-6-codex", "event_count": events, "session_id": session,
        "session_id_source": "session.created.session_id", "ephemeral": False, "resumable": True,
        "jsonl_path": str(directory / adapter.JSONL_NAME), "stderr_path": str(directory / adapter.STDERR_NAME),
        "final_output_path": str(final), "final_output_bytes": stat.st_size,
        "final_output_modified_at": adapter._iso(stat.st_mtime),
        "started_at": "2026-09-12T09:00:00.000Z", "ended_at": "2026-09-12T09:05:00.000Z",
        "child_still_running": False, "surviving_group_pids": [], "descendants_alive": [],
        "liveness_scope": adapter.LIVENESS_SCOPE_GROUP_AND_DESCENDANTS,
    }
    (directory / adapter.RESULT_FILE_NAME).write_text(json.dumps(record), encoding="utf-8")
    return record


class Evidence:
    """A passing evidence directory: sibling pristine/mutable/artifacts, four artifacts,
    one corroborated agent result per role per stage, and the record naming them all."""

    def __init__(self, cr, root: Path, *, coverage: str = "fresh-context-return", roles=ROLES):
        self.cr = cr
        self.root = Path(root)
        self.roles = tuple(roles)
        self.root.mkdir(parents=True, exist_ok=True)
        self.pristine = self.root.parent / "pristine"
        self.mutable = self.root.parent / "mutable"
        for d in (self.pristine, self.mutable):
            d.mkdir(parents=True, exist_ok=True)
        (self.pristine / "AGENT-ORIENTATION.md").write_text("# candidate\n", encoding="utf-8")
        (self.mutable / "note.txt").write_text("agents ran here\n", encoding="utf-8")
        self.files = {}
        for kind, name, body in (("transcript", "transcript.jsonl", b'{"event":"boot"}\n'),
                                 ("report", "report.md", b"# report\n"),
                                 ("lineage", "lineage.jsonl", b'{"born":"companion-a"}\n'),
                                 ("handoff", "handoff.md", b"# letter\n")):
            (self.root / name).write_bytes(body)
            self.files[name] = (kind, None, None, body)
        for stage in cr.SCENARIO_STAGES:
            for role in self.roles:
                rel = f"results/{stage}/{role}/{adapter.RESULT_FILE_NAME}"
                write_result_dir(self.root / "results" / stage / role, role=role, stage=stage)
                self.files[rel] = ("agent-result", stage, role, (self.root / rel).read_bytes())
        self.record = self.build(coverage)

    def artifact_rows(self) -> list:
        rows = []
        for name, (kind, stage, role, body) in self.files.items():
            row = {"kind": kind, "path": name, "sha256": hashlib.sha256(body).hexdigest()}
            if stage:
                row["stage"] = stage
            if role:
                row["role"] = role
            rows.append(row)
        return rows

    def build(self, coverage: str) -> dict:
        stages = {s: {"verdict": "pass"} for s in self.cr.SCENARIO_STAGES}
        stages["fresh-context-return"]["fresh_context"] = True
        calendar = coverage == "calendar-return"
        ring = []
        for i, sender in enumerate(self.roles):
            recipient = self.roles[(i + 1) % len(self.roles)]
            ring.append({"request_id": f"evt_{sender}_1", "reply_id": f"evt_{recipient}_2", "sender": sender,
                         "recipient": recipient, "challenge": f"q-{i + 1}", "reply_final": True})
        return {
            "schema_version": self.cr.SCENARIO_RECORD_SCHEMA_VERSION,
            "execution": {"executor_principal_uid": "e0e0e0e0", "executor": "rehearsal-runner"},
            "release_run_uid": None,
            "candidate_sha256": DIGEST,
            "scenario_version": self.cr.SCENARIO_VERSION,
            "adapter": {"kind": "real", "class": "CodexAgentAdapter", "model": "gpt-6-codex"},
            "workspace": {"pristine": str(self.pristine), "mutable": str(self.mutable),
                          "artifacts": str(self.root), "pristine_sha256": self.cr.sha256_of_tree(self.pristine),
                          "siblings": True, "real_studio_refused": True},
            # Yesterday, on purpose: the checker reads the REAL clock when no `now` is
            # passed (the engine passes none), and a record completed an hour from now is
            # refused as "in the future".
            "times": {"started_at": "2026-09-12T09:00:00Z", "completed_at": "2026-09-12T10:00:00Z",
                      "requested_return_date": "2026-09-12" if calendar else None,
                      "actual_return_at": "2026-09-12T09:50:00Z" if calendar else None},
            "stages": stages,
            "bus_ring": ring,
            "artifacts": self.artifact_rows(),
            "observation": {"observed": ["boot journal written"], "reported_only": ["observer status"]},
            "bounds": {"timeout_seconds": 1800, "timed_out": False, "late_replies": []},
            "outcome": {"verdict": "pass", "return_coverage": coverage},
        }

    def write(self, record: dict) -> None:
        (self.root / self.cr.SCENARIO_RECORD_NAME).write_text(json.dumps(record), encoding="utf-8")


class TheChecker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cr = _load()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s11c-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ev = Evidence(self.cr, self.tmp / "a1" / "artifacts")

    def check(self, record: dict, ev=None) -> list:
        ev = ev or self.ev
        return self.cr.check_scenario_record(record, ev.root, candidate_sha256=DIGEST,
                                             scenario_version=self.cr.SCENARIO_VERSION, now=NOW)

    def test_the_schema_is_the_thirteen_clauses_plus_execution_provenance_and_the_adapters_stages(self):
        """§5's thirteen clauses plus `execution` (Argus, 727): the runner's canonical principal
        uid and label, recorded at admission — fourteen required fields."""
        self.assertEqual(len(self.cr.SCENARIO_RECORD_FIELDS), 14)
        self.assertIn("execution", self.cr.SCENARIO_RECORD_FIELDS)
        self.assertEqual(self.cr.SCENARIO_STAGES,
                         ("boot", "bus", "late-reply", "fresh-context-return", "retirement", "successor"))
        self.assertEqual(self.cr.SCENARIO_STAGES, tuple(adapter.STAGES),
                         "one stage vocabulary: the record's stages are the adapter's request stages")
        self.assertEqual(self.cr.RETURN_COVERAGE_LABELS, ("fresh-context-return", "calendar-return"))

    def test_execution_provenance_is_required_and_canonical(self):
        """727: the original executor is a fact of the record, not of the discovery manifest.
        Missing, malformed, or unlabelled provenance is named; nothing rewrites it in."""
        record = json.loads(json.dumps(self.ev.record))
        del record["execution"]
        self.assertTrue(any("missing execution" in p for p in self.check(record)))
        record = json.loads(json.dumps(self.ev.record))
        record["execution"] = {"executor_principal_uid": "not-a-uid", "executor": "someone"}
        self.assertTrue(any("not a canonical principal uid" in p for p in self.check(record)))
        record = json.loads(json.dumps(self.ev.record))
        record["execution"] = {"executor_principal_uid": "e0e0e0e0", "executor": ""}
        self.assertTrue(any("execution.executor is empty" in p for p in self.check(record)))
        record = json.loads(json.dumps(self.ev.record))
        record["execution"] = "talos"
        self.assertTrue(any("execution is not a mapping" in p for p in self.check(record)))

    def test_a_complete_passing_record_has_no_structural_problems(self):
        self.assertEqual(self.check(self.ev.record), [])
        calendar = Evidence(self.cr, self.tmp / "cal" / "artifacts", coverage="calendar-return")
        self.assertEqual(self.check(calendar.record, calendar), [])

    def test_the_fixture_results_are_corroborated_by_the_adapters_own_reader(self):
        """The fixture is only as honest as the reader that judges it: load_result must
        re-derive a qualifying verdict from what is on disk, for every role and stage."""
        for stage in self.cr.SCENARIO_STAGES:
            for role in ROLES:
                loaded = adapter.load_result(str(self.ev.root / "results" / stage / role / adapter.RESULT_FILE_NAME))
                self.assertTrue(loaded["evidence_is_qualifying"], (stage, role, loaded["qualification_gaps"]))
                self.assertIn(adapter.CORROBORATION_EVENTS_SESSION_ID, loaded["corroborated"])
                self.assertIn(adapter.CORROBORATION_FINAL_OUTPUT_MTIME, loaded["corroborated"])

    def test_qualification_refuses_on_facts_before_anything_else(self):
        """Argus, 720: an empty structural list must never authorize adoption. The
        qualifying seam refuses a whole record whose stage FACTS are absent, in the
        stage verifier's words, and a broken one in the structural checker's."""
        self.assertTrue(self.cr.QUALIFYING_VERIFIER_AVAILABLE, "the stage verifier is built (step 11c)")
        #: a structurally whole record whose stage FACTS are absent (no Studio identity, no
        #: events, no lineage in the fixture's bare mutable box) is refused on those facts —
        #: never read as "merely unavailable" (Argus, 720).
        unqualified = self.cr.verify_scenario_evidence(self.ev.record, self.ev.root, candidate_sha256=DIGEST,
                                                       scenario_version=self.cr.SCENARIO_VERSION, now=NOW)
        self.assertTrue(unqualified)
        self.assertTrue(any("Studio identity was not minted" in p for p in unqualified), unqualified[:5])
        self.assertFalse(any("not available in this build" in p for p in unqualified),
                         "facts refuse first; the unavailability line is for a record whose facts all verify")
        broken = json.loads(json.dumps(self.ev.record))
        broken["stages"]["bus"]["verdict"] = "fail"
        problems = self.cr.verify_scenario_evidence(broken, self.ev.root, candidate_sha256=DIGEST,
                                                    scenario_version=self.cr.SCENARIO_VERSION, now=NOW)
        self.assertEqual(len(problems), 1)
        self.assertIn("stage 'bus' ended 'fail'", problems[0])

    def test_load_reads_the_record_the_orchestrator_left_and_refuses_its_absence(self):
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.cr.load_scenario_record(self.ev.root)
        self.assertEqual(ctx.exception.reason, "scenario-record-missing")
        self.ev.write(self.ev.record)
        self.assertEqual(self.cr.load_scenario_record(self.ev.root), self.ev.record)
        (self.ev.root / self.cr.SCENARIO_RECORD_NAME).write_text("{not json", encoding="utf-8")
        with self.assertRaises(self.cr.RehearsalRefusal) as ctx:
            self.cr.load_scenario_record(self.ev.root)
        self.assertEqual(ctx.exception.reason, "scenario-record-unreadable")

    def test_a_missing_field_is_a_shape_refusal_before_anything_else_is_read(self):
        for field in self.cr.SCENARIO_RECORD_FIELDS:
            with self.subTest(field=field):
                record = dict(self.ev.record)
                del record[field]
                problems = self.check(record)
                self.assertEqual(len(problems), 1)
                self.assertIn(f"missing {field}", problems[0])

    def test_each_rule_names_exactly_its_own_defect(self):
        def set_path(path, value):
            def m(r):
                target = r
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
            return m

        def same_pair_ring(r):
            for hop in r["bus_ring"]:
                hop["sender"], hop["recipient"] = "po", "cal"

        cases = [
            ("another schema", set_path(("schema_version",), 2), "schema_version 2 is not 1"),
            ("other bytes", set_path(("candidate_sha256",), "d" * 64), "no results transfer between different bytes"),
            ("another contract", set_path(("scenario_version",), "f1-three-agent.0"), "a different contract"),
            ("an invented run", set_path(("release_run_uid",), ""), "never invents one"),
            ("a fake adapter", set_path(("adapter", "kind"), "fake"), "can never emit qualifying agent-mode evidence"),
            ("no model", set_path(("adapter", "model"), ""), "adapter.model is empty"),
            ("a siblings flag the directories contradict", set_path(("workspace", "siblings"), False),
             "not recorded true although the directories are siblings"),
            ("a real-studio flag the directories contradict", set_path(("workspace", "real_studio_refused"), False),
             "real_studio_refused is not recorded true"),
            ("the real Studio as the mutable copy", set_path(("workspace", "mutable"), str(self.cr.STUDIO_ROOT)),
             "lies inside or around this Studio"),
            ("a nonexistent pristine (Argus #3)", set_path(("workspace", "pristine"), "/does-not-exist"),
             "not a retained directory on this machine: unavailable, not verified"),
            ("no pristine hash", set_path(("workspace", "pristine_sha256"), "short"), "pristine extraction was not hashed"),
            ("a pristine hash the retained tree contradicts (Argus #3)", set_path(("workspace", "pristine_sha256"), "a" * 64),
             "the retained pristine extraction at"),
            ("a future completion", set_path(("times", "completed_at"), "2027-01-01T00:00:00Z"), "in the future"),
            ("completed before started", set_path(("times", "completed_at"), "2026-09-12T08:00:00Z"), "precedes"),
            ("a fake clock", set_path(("times", "started_at"), "yesterday"), "not real UTC timestamps"),
            ("a failed stage", set_path(("stages", "retirement", "verdict"), "fail"), "stage 'retirement' ended 'fail'"),
            ("a stage with no verdict", set_path(("stages", "bus"), {}), "stage 'bus' records no verdict"),
            ("an unknown stage", set_path(("stages", "coffee"), {"verdict": "pass"}), "unknown stage(s) coffee"),
            ("a two-message ring", lambda r: r["bus_ring"].pop(), "exactly three requests"),
            ("the same pair three times (Argus #2)", same_pair_ring, "not a ring of three distinct identities"),
            ("a duplicate request id", set_path(("bus_ring", 1, "request_id"), "evt_po_1"),
             "request_id 'evt_po_1' is duplicated"),
            ("a non-final reply", set_path(("bus_ring", 2, "reply_final"), False), "final:false does not satisfy"),
            ("nothing observed or reported", set_path(("observation",), {"observed": [], "reported_only": []}),
             "distinguishes nothing"),
            ("no bound", set_path(("bounds", "timeout_seconds"), 0), "ran under no bound"),
            ("a timeout", set_path(("bounds", "timed_out"), True), "a timeout is never a pass"),
            ("a late reply", set_path(("bounds", "late_replies"), [{"request_id": "evt_c_1"}]),
             "late evidence requires an explicit rerun"),
            ("a failing verdict", set_path(("outcome", "verdict"), "fail"), "the final verdict is 'fail'"),
            ("a made-up coverage label", set_path(("outcome", "return_coverage"), "calendar-day-two"),
             "not one of fresh-context-return, calendar-return"),
            ("no fresh context behind the return", set_path(("stages", "fresh-context-return", "fresh_context"), False),
             "does not record fresh_context: true"),
            ("calendar with no checkpoint", set_path(("outcome", "return_coverage"), "calendar-return"),
             "no requested_return_date"),
        ]
        for label, mutate, expected in cases:
            with self.subTest(label=label):
                record = json.loads(json.dumps(self.ev.record))
                mutate(record)
                problems = self.check(record)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(expected, problems[0])

    def test_a_self_addressed_hop_is_named_and_breaks_the_ring(self):
        record = json.loads(json.dumps(self.ev.record))
        record["bus_ring"][0]["recipient"] = "po"
        problems = self.check(record)
        self.assertTrue(any("addressed to its own sender" in p for p in problems), problems)
        self.assertTrue(any("not a ring of three distinct identities" in p for p in problems), problems)

    def test_the_workspace_is_re_derived_from_the_directories_not_the_flags(self):
        """Argus #3: booleans are not evidence. Nest the mutable copy inside the pristine
        extraction and the recorded siblings:true is contradicted by the disk."""
        nested = self.ev.pristine / "mutable-inside"
        nested.mkdir()
        record = json.loads(json.dumps(self.ev.record))
        record["workspace"]["mutable"] = str(nested)
        problems = self.check(record)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("workspace directories overlap", problems[0])
        other = self.tmp / "elsewhere"
        other.mkdir()
        record = json.loads(json.dumps(self.ev.record))
        record["workspace"]["artifacts"] = str(other)
        problems = self.check(record)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("is not this evidence directory", problems[0])

    def test_calendar_return_is_real_and_inside_the_recorded_execution(self):
        """Argus #4: a 2099 checkpoint with a 2099 return was accepted. The real return
        must be at or after the requested date AND inside the recorded execution AND not
        after now; the requested checkpoint cannot be after the run's own completion."""
        calendar = Evidence(self.cr, self.tmp / "cal" / "artifacts", coverage="calendar-return")

        def spoiled(**times):
            record = json.loads(json.dumps(calendar.record))
            record["times"].update(times)
            return self.check(record, calendar)

        with self.subTest("Argus #4: a 2099 checkpoint and return"):
            problems = spoiled(requested_return_date="2099-01-01", actual_return_at="2099-01-02T00:00:00Z")
            self.assertTrue(any("actual_return_at is in the future" in p for p in problems), problems)
            self.assertTrue(any("after times.completed_at" in p for p in problems), problems)
            self.assertTrue(any("after the recorded completion" in p for p in problems), problems)
        with self.subTest("a return after the run completed"):
            problems = spoiled(actual_return_at="2026-09-12T11:00:00Z")
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("after times.completed_at", problems[0])
        with self.subTest("a return before the checkpoint"):
            problems = spoiled(requested_return_date="2026-09-14", actual_return_at="2026-09-12T09:50:00Z")
            self.assertEqual(sorted(problems), sorted([
                "the real return 2026-09-12 precedes the requested checkpoint 2026-09-14; an incomplete "
                "future-date checkpoint fulfils nothing (§5/§6)",
                "the requested checkpoint 2026-09-14 is after the recorded completion 2026-09-12; the run "
                "ended before its own checkpoint"]))
        with self.subTest("no real return time"):
            problems = spoiled(actual_return_at=None)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("no real times.actual_return_at", problems[0])

    def test_every_stage_needs_three_distinct_roles_behind_it(self):
        """Argus #1: five results for one role are not three agents. The artifacts must
        carry results for three distinct roles, and those roles must be the ring's."""
        one_role = Evidence(self.cr, self.tmp / "one" / "artifacts", roles=("po",))
        record = json.loads(json.dumps(one_role.record))
        # the ring still names three identities, as the fixture's one-role record would
        record["bus_ring"] = self.ev.record["bus_ring"]
        problems = self.check(record, one_role)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("agent results cover 1 distinct role(s) (po)", problems[0])
        record = json.loads(json.dumps(self.ev.record))
        for hop in record["bus_ring"]:
            hop["sender"] = {"po": "narrator", "cal": "cal", "darin": "darin"}[hop["sender"]]
            hop["recipient"] = {"po": "narrator", "cal": "cal", "darin": "darin"}[hop["recipient"]]
        problems = self.check(record)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("are not the roles that left agent results", problems[0])

    def test_artifacts_are_present_under_the_directory_with_their_hashes(self):
        """One fresh evidence directory per row: a subTest that fails skips its own
        restore (T75's lesson), so nothing here is restored — it is rebuilt."""

        def changed(ev, record):
            (ev.root / "report.md").write_bytes(b"# rewritten report\n")

        def moved(ev, record):
            (ev.root / "handoff.md").rename(ev.root / "handoff-moved.md")

        def outside(ev, record):
            (ev.root.parent / "outside.md").write_bytes(b"x")
            record["artifacts"].append({"kind": "report", "path": "../outside.md",
                                        "sha256": hashlib.sha256(b"x").hexdigest()})

        def unlisted_stage(ev, record):
            record["artifacts"] = [a for a in record["artifacts"] if a.get("stage") != "late-reply"]

        def stream_cut(ev, record):
            #: the adapter's reader, not a typed count: drop one event from the retained
            #: stream and the recorded event_count no longer corroborates.
            path = ev.root / "results" / "boot" / "po" / adapter.JSONL_NAME
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            path.write_text("".join(lines[:-1]), encoding="utf-8")

        def final_output_regrown(ev, record):
            (ev.root / "results" / "bus" / "cal" / adapter.FINAL_OUTPUT_NAME).write_text(
                "a longer final message than the one the run recorded\n", encoding="utf-8")

        def role_relabelled(ev, record):
            for row in record["artifacts"]:
                if row.get("stage") == "boot" and row.get("role") == "po":
                    row["role"] = "darin"

        rows = [
            ("a changed artifact", changed, ["artifact 'report.md' hashes to"]),
            ("a moved artifact", moved, ["artifact 'handoff.md' is missing from the evidence directory"]),
            ("an artifact outside the directory", outside, ["not a path under the evidence directory"]),
            ("a stage with no agent result recorded", unlisted_stage,
             ["stage 'late-reply' has no agent result recorded behind it"]),
            ("a retained stream the count does not corroborate", stream_cut,
             [adapter.QUALIFICATION_GAP_EVENTS_UNCORROBORATED]),
            ("a final output the record does not corroborate", final_output_regrown,
             [adapter.QUALIFICATION_GAP_FINAL_OUTPUT_UNCORROBORATED]),
            ("an artifact row relabelling the role", role_relabelled,
             ["is listed as role 'darin' but records 'po'"]),
        ]
        for index, (label, mutate, expected) in enumerate(rows):
            with self.subTest(label=label):
                ev = Evidence(self.cr, self.tmp / f"row{index}" / "artifacts")
                record = json.loads(json.dumps(ev.record))
                mutate(ev, record)
                problems = self.cr.check_scenario_record(record, ev.root, candidate_sha256=DIGEST,
                                                         scenario_version=self.cr.SCENARIO_VERSION, now=NOW)
                self.assertEqual(len(problems), len(expected), problems)
                for needle in expected:
                    self.assertTrue(any(needle in p for p in problems), (needle, problems))


if __name__ == "__main__":
    unittest.main(verbosity=2)
