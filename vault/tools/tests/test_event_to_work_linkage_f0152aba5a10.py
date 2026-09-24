#!/usr/bin/env python3
"""Event-to-work linkage — the acceptance suite dev-spec f0152aba5a10 names.

THIS MODULE DID NOT EXIST while AC2 was reported built (argus-a188's handoff).
Its locked command printed `Ran 1 test ... FAILED (errors=1)` — a loader error
wearing a failing test's face — and the behaviour it would have pinned was
wrong: `auto_emit` warned twice and WROTE an unregistered type. Found by
argus-a189 by running the emit on a scratch studio, not by reading the code.

EVERY FIXTURE HERE EXERCISES THE PRODUCTION PATH (the spec's third risk): the
scratch studio carries copies of the real tools, emits run as real
subprocesses, and what is asserted is what LANDED on the scratch bus. Nothing
in this file writes an event by hand.

The scratch studio builder is `test_customer_event_bus.make_studio`, reused
rather than re-written: a capability that exists is used.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
EMITTER_SRC = REPO / ".tropo" / "scripts" / "lib" / "event_emitter.py"
for _p in (str(TOOLS), str(TOOLS / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_customer_event_bus as bus_fixture  # noqa: E402

#: Definitely unregistered, and not in the `tropo.` namespace on purpose: the
#: types least likely to have passed a gate are the ones a `tropo.`-anchored
#: check is blind to (talos-t85's scope rule, recorded in the spec).
NEVER_REGISTERED = "zz.linkage.never_registered"
REGISTERED = "tropo.broadcast.crew"

_AUTO_EMIT = """
import sys
sys.path.insert(0, r"{root}/.tropo/scripts")
sys.path.insert(0, r"{root}/vault/tools")
from lib import event_emitter
event_emitter.auto_emit(sys.argv[1], "/agents/alice", "{party}",
                        lifecycle="ephemeral", data={{"work": "f015aaaaaaaa"}})
"""


class LinkageStudio(unittest.TestCase):
    """A scratch studio with BOTH emit paths and a studio-ops log to report into."""

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="linkage-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = bus_fixture.make_studio(self.base)
        self.emitter = self.root / ".tropo" / "scripts" / "lib" / "event_emitter.py"
        self.emitter.parent.mkdir(parents=True)
        shutil.copy2(EMITTER_SRC, self.emitter)
        self.ops_log = self.root / "vault" / "studio-ops" / "log.jsonl"
        self.ops_log.parent.mkdir(parents=True)
        self.ops_log.write_text("", encoding="utf-8")

    # -- helpers ---------------------------------------------------------- #
    def auto_emit(self, event_type: str) -> subprocess.CompletedProcess:
        code = _AUTO_EMIT.format(root=self.root, party=bus_fixture.AGENTS["alice"][1])
        return subprocess.run(
            [sys.executable, "-B", "-c", code, event_type], cwd=self.root,
            capture_output=True, text=True, env=bus_fixture._clean_env(), timeout=120)

    def landed(self) -> list:
        """Every event type on the scratch bus, read off the files."""
        types = []
        for path in sorted((self.root / "vault" / "events").rglob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    types.append(json.loads(line)["type"])
        return types

    def ops_rows(self) -> list:
        """Through the Studio's ONE ops-log reader (lib/ops_log, talos-t87,
        f015935d0982), which reads the legacy single file and every shard. This
        helper opened log.jsonl itself until the log was sharded underneath it
        mid-session — a fourth direct reader of one fact, in a test."""
        from lib import ops_log
        rows, bad = ops_log.read_rows(self.root)
        self.assertEqual(bad, 0, "the scratch ops log holds a line that does not parse")
        return rows


class AutoEmitRefusesAndReports(LinkageStudio):
    """AC2 — auto_emit refuses an unregistered type and never fails silently."""

    def test_an_unregistered_type_is_refused_and_the_refusal_is_visible(self) -> None:
        done = self.auto_emit(NEVER_REGISTERED)
        self.assertEqual(done.returncode, 0, "auto_emit must never fail its caller")
        # The refusal TEXT, not merely the absence of the event: absence is also
        # what a broken emitter produces (the spec's instrument rule for AC2).
        self.assertIn(f"auto_emit REFUSED unregistered event type {NEVER_REGISTERED!r}",
                      done.stderr)
        self.assertIn("NO EVENT WAS WRITTEN", done.stderr)
        self.assertEqual(self.landed(), [])

    def test_the_refusal_is_recorded_where_a_later_reader_will_pass(self) -> None:
        """stderr is discarded by real callers, so stderr alone is not a report."""
        self.auto_emit(NEVER_REGISTERED)
        rows = self.ops_rows()
        self.assertEqual([r["event"] for r in rows], ["auto_emit_refused"])
        self.assertEqual(rows[0]["runner"], "auto-emit")
        self.assertIn(NEVER_REGISTERED, rows[0]["result"])

    def test_a_registered_type_lands_and_reports_nothing(self) -> None:
        """The other side: a suite where nothing ever lands would pass the
        refusal test for the wrong reason."""
        done = self.auto_emit(REGISTERED)
        self.assertEqual(self.landed(), [REGISTERED], done.stderr)
        self.assertEqual(self.ops_rows(), [])
        self.assertNotIn("REFUSED", done.stderr)

    def test_an_unloadable_emitter_is_reported_not_swallowed(self) -> None:
        (self.root / "vault" / "tools" / "tropo-emit-event.py").unlink()
        done = self.auto_emit(REGISTERED)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.landed(), [])
        self.assertIn("wrote NOTHING", done.stderr)
        self.assertEqual([r["event"] for r in self.ops_rows()], ["auto_emit_unavailable"])

    def test_refused_and_unavailable_do_not_look_alike(self) -> None:
        """Both end with zero events. A reader must be able to tell which."""
        self.auto_emit(NEVER_REGISTERED)
        (self.root / "vault" / "tools" / "tropo-emit-event.py").unlink()
        self.auto_emit(REGISTERED)
        kinds = [r["event"] for r in self.ops_rows()]
        self.assertEqual(kinds, ["auto_emit_refused", "auto_emit_unavailable"])

    def test_with_no_ops_log_it_says_the_record_was_not_made(self) -> None:
        shutil.rmtree(self.ops_log.parent)
        done = self.auto_emit(NEVER_REGISTERED)
        self.assertIn("could NOT be recorded", done.stderr)
        self.assertEqual(self.landed(), [])

    def test_THE_CONTROL_without_the_refusal_this_fixture_writes_the_event(self) -> None:
        """The colliding state is 'nothing landed because nothing CAN land here'.

        Disable the refusal branch in the scratch copy and the very same call
        must put the unregistered type on the bus. If it does not, this fixture
        cannot express the failure and the refusal tests above prove nothing —
        which is exactly the state the handed-over build was in.
        """
        source = self.emitter.read_text(encoding="utf-8")
        needle = "    if registered is False:\n"
        self.assertEqual(source.count(needle), 1, "the refusal branch moved; re-aim this control")
        self.emitter.write_text(source.replace(needle, "    if False:\n"), encoding="utf-8")
        self.auto_emit(NEVER_REGISTERED)
        self.assertEqual(self.landed(), [NEVER_REGISTERED],
                         "control failed: with the refusal removed the event still did not "
                         "land, so the refusal is not what keeps it off the bus")


class TheRefusalReachesTheBootReport(LinkageStudio):
    """AC2's reader. A recorder nothing reads is a declared primitive with no caller."""

    @classmethod
    def setUpClass(cls) -> None:
        spec = importlib.util.spec_from_file_location(
            "linkage_status_subject", TOOLS / "tropo-studio-status.py")
        cls.status = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.status)

    def section(self) -> list:
        return self.status.section_auto_emit(root=str(self.root))[1]

    def test_none_some_and_unreadable_print_three_different_things(self) -> None:
        none = self.section()
        self.auto_emit(NEVER_REGISTERED)
        some = self.section()
        shutil.rmtree(self.ops_log.parent)
        unreadable = self.section()

        self.assertIn("[ok", none[0])
        self.assertIn("no refused or failed emits", none[0])
        self.assertIn("[WARN]", some[0])
        self.assertIn("refused 1", some[0])
        self.assertIn(NEVER_REGISTERED, some[1])
        self.assertIn("[WARN]", unreadable[0])
        self.assertIn("CANNOT be reported", unreadable[0])
        self.assertEqual(len({tuple(none), tuple(some), tuple(unreadable)}), 3)

    def test_an_old_refusal_ages_out_and_the_line_says_the_window(self) -> None:
        self.auto_emit(NEVER_REGISTERED)
        later = self.status.NOW + self.status.dt.timedelta(
            days=self.status.AUTO_EMIT_WINDOW_DAYS + 1)
        lines = self.status.section_auto_emit(root=str(self.root), now=later)[1]
        self.assertIn("[ok", lines[0])
        self.assertIn(f"last {self.status.AUTO_EMIT_WINDOW_DAYS} days", lines[0])


# --------------------------------------------------------------------------- #
# AC3 — events name the work they are about, and orient joins through it
# --------------------------------------------------------------------------- #
from unittest import mock  # noqa: E402

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from vault.tools.tests import test_orient_completion as recall  # noqa: E402

#: A uid that is in nobody's neighbourhood, for the event that must NOT join.
SOMETHING_ELSE = "f015dddddddd"


class OrientStudio(recall.RecallFixture):
    """The recall fixture's indexed studio, with the REAL emit tools copied in.

    The recall suite writes its events by hand, which is right for what it
    tests and wrong here: this contract's third risk is a green test over a bus
    that shares no code with the real one. So every event below is written by
    `tropo-emit-event.py` as a subprocess, and read back by orient's own CLI.
    """

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp(prefix="linkage-orient-")).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = bus_fixture.make_studio(self.base)
        self.roots = recall.legacy._RootFactory()
        self.addCleanup(self.roots.cleanup)
        self.records = recall.copy.deepcopy(recall.MANIFEST["records"])
        self.build()
        # Production-shaped bus: writer streams and event_uid, not the legacy log.
        bus_fixture.plant_v2_marker(self.root)
        self.planted = self.bus_count()  # the marker's one legacy row
        self.bob = bus_fixture.AGENTS["bob"][1]

    def say(self, body: str, *, work: str | None, subject: str | None = None,
            event_type: str = "tropo.message.sent") -> str:
        """alice tells bob something, optionally ABOUT a piece of work. Returns the event id."""
        args = ["--type", event_type, "--source", "/agents/alice", "--as", "alice",
                "--lifecycle", "evergreen", "--subject", subject or self.bob,
                "--data", json.dumps({"body": body})]
        if work:
            args += ["--work", work]
        return json.loads(bus_fixture.run_tool(self.root, "tropo-emit-event.py", *args).stdout)["event_uid"]

    def activity(self) -> dict:
        return self.cli("--task", recall.TASK, "--packet")["evidence"]["activity"]

    def bus_count(self) -> int:
        return sum(1 for path in (self.root / "vault" / "events").rglob("*.jsonl")
                   for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


class EventsNameTheirWork(OrientStudio):
    """AC3 — a task, an action on it and its outcome come back through orient
    by work uid, citing the exact events."""

    def test_action_and_outcome_come_back_by_work_uid_citing_the_exact_events(self) -> None:
        action = self.say("started the retune", work=recall.TASK)
        outcome = self.say("retune done, within tolerance", work=recall.TASK)
        self.say("unrelated chatter", work=SOMETHING_ELSE)
        # Non-zero BEFORE the join is asserted: an empty result because nothing
        # was ever written looks exactly like a join that found nothing.
        self.assertEqual(self.bus_count(), self.planted + 3)

        activity = self.activity()
        self.assertEqual(activity["status"], "complete")
        self.assertEqual([row["event_id"] for row in activity["events"]], [action, outcome])
        self.assertEqual([row["content"]["body"] for row in activity["events"]],
                         ["started the retune", "retune done, within tolerance"])

    def test_aboutness_is_not_addressing(self) -> None:
        """Addressed to bob, ABOUT the task — and the row says which is which."""
        self.say("started the retune", work=recall.TASK)
        row = self.activity()["events"][0]
        self.assertEqual(row["subject"], self.bob)
        self.assertNotEqual(row["subject"], recall.TASK)
        self.assertEqual(row["joined_by"], {recall.TASK: "work-reference"})

    def test_a_message_merely_addressed_to_the_uid_is_labelled_as_addressing(self) -> None:
        """History joined on subject, so that join stays — labelled, never
        passed off as aboutness."""
        # A directed message cannot do this any more — the door refuses a
        # non-party subject — but a broadcast still can, and history is full of it.
        self.say("sent AT the task uid, about nothing", work=None, subject=recall.TASK,
                 event_type="tropo.broadcast.crew")
        row = self.activity()["events"][0]
        self.assertEqual(row["joined_by"], {recall.TASK: "addressed-subject"})

    def test_THE_CONTROL_remove_the_reference_and_the_join_fails(self) -> None:
        """The spec's control for AC3. Same sender, same recipient, same words,
        no work reference: it must NOT come back."""
        self.say("started the retune", work=None)
        self.assertEqual(self.bus_count(), self.planted + 1,
                         "the event must exist for its absence to mean anything")
        activity = self.activity()
        self.assertEqual(activity["status"], "complete")
        self.assertEqual(activity["events"], [])

    def test_THE_CONTROL_a_reader_with_its_own_key_list_cannot_see_the_declared_key(self) -> None:
        """The defect this class was built against: orient's join kept a private
        list of reference keys that did not include the declared one. Point the
        declared key somewhere else and the join must go blind — proving the
        reader really consults the registry rather than a copy of it."""
        self.say("started the retune", work=recall.TASK)
        self.assertEqual(len(self.activity()["events"]), 1)
        from lib import event_types
        with mock.patch.object(event_types, "WORK_REFERENCE_KEY", "not_the_key"):
            self.assertEqual(self.activity()["events"], [])

    def test_work_flag_and_data_disagreeing_is_refused_at_the_door(self) -> None:
        done = bus_fixture.run_tool(
            self.root, "tropo-emit-event.py", "--type", "tropo.message.sent",
            "--source", "/agents/alice", "--as", "alice", "--lifecycle", "evergreen",
            "--subject", self.bob, "--work", recall.TASK,
            "--data", json.dumps({"body": "x", "work": SOMETHING_ELSE}), check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("disagrees", done.stderr)
        self.assertEqual(self.bus_count(), self.planted)


# --------------------------------------------------------------------------- #
# AC4 — the four no-data cases print four different things. THE CENTRAL CLAIM.
# --------------------------------------------------------------------------- #
class WhichKindOfNothing(OrientStudio):
    """Four facts that all used to print `[]`. Asked through orient's own CLI,
    over a bus written by the real emit tool."""

    def task_source(self, *, created: str, status: str) -> None:
        """The task's SOURCE FILE — what the classifier reads, never the index."""
        record = next(r for r in self.records if r["uid"] == recall.TASK)
        (self.root / record["path"]).write_text(
            f"---\nuid: {recall.TASK}\ntype: {record['type']}\nstatus: {status}  # a comment\n"
            f"state: active\ncreated: '{created}'\n---\n{record['body']}", encoding="utf-8")

    def about_work(self) -> dict:
        return self.activity()["about_work"]

    # -- the four cases, each built the way the world would build it -------- #
    def zero_activity(self) -> dict:
        self.task_source(created="2026-09-20", status="new")
        self.say("chatter about something else", work=SOMETHING_ELSE)
        return self.about_work()

    def recording_unavailable(self) -> dict:
        self.task_source(created="2026-09-20", status="new")
        shutil.rmtree(self.root / "vault" / "events")
        return self.about_work()

    def partial_coverage(self) -> dict:
        self.task_source(created="2026-04-01", status="new")
        return self.about_work()

    def disagreement(self) -> dict:
        self.task_source(created="2026-09-20", status="done")
        return self.about_work()

    CASES = ("zero_activity", "recording_unavailable", "partial_coverage", "disagreement")

    def four(self) -> dict:
        answers = {}
        for name in self.CASES:
            self.setUp()  # a fresh studio per case: the cases must not leak into each other
            answers[name] = getattr(self, name)()
        return answers

    @staticmethod
    def machine_part(answer: dict) -> str:
        """Everything a machine reads. `why` is prose and is deliberately excluded:
        two cases that differ only in their sentence are the failure, not the pass."""
        return json.dumps({k: v for k, v in answer.items() if k != "why"}, sort_keys=True)

    def test_each_case_names_its_own_state(self) -> None:
        answers = self.four()
        self.assertEqual({name: a["state"] for name, a in answers.items()}, {
            "zero_activity": "zero-activity",
            "recording_unavailable": "recording-unavailable",
            "partial_coverage": "partial-coverage",
            "disagreement": "disagreement"})
        for name, answer in answers.items():
            self.assertEqual(answer["events"], [], name)
            self.assertTrue(answer["why"], f"{name} must say why, not only what")

    def test_the_four_are_pairwise_unequal_on_what_a_machine_reads(self) -> None:
        answers = self.four()
        self.assertEqual(len({a["state"] for a in answers.values()}), 4)
        self.assertEqual(len({self.machine_part(a) for a in answers.values()}), 4)

    def test_none_of_them_is_the_bare_empty_list_it_used_to_be(self) -> None:
        """The old answer survives beside the new one, and must not be mistaken for it."""
        self.task_source(created="2026-09-20", status="new")
        activity = self.activity()
        self.assertEqual(activity["events"], [])
        self.assertEqual(activity["about_work"]["state"], "zero-activity")

    def test_THE_CONTROL_every_nothing_becomes_found_when_an_event_names_the_work(self) -> None:
        """Can this fixture express the opposite? A join that can never find
        anything would pass all four cases above for the wrong reason."""
        for name in ("zero_activity", "partial_coverage", "disagreement"):
            self.setUp()
            getattr(self, name)()
            cited = self.say("touched it", work=recall.TASK)
            answer = self.about_work()
            self.assertEqual((name, answer["state"], answer["events"]), (name, "found", [cited]))

    def test_THE_CONTROL_collapse_two_states_and_the_distinctness_check_notices(self) -> None:
        """metis-g141's control: make two of the four return the same thing and
        require the pairwise check to see three, not four."""
        from lib import work_activity
        with mock.patch.object(work_activity, "DISAGREEMENT", work_activity.ZERO_ACTIVITY):
            answers = self.four()
        self.assertEqual(len({a["state"] for a in answers.values()}), 3,
                         "control failed: two states were collapsed and the check still saw four")

    def test_an_inline_yaml_comment_does_not_hide_a_finished_status(self) -> None:
        """`status: done  # why` must read as done (the shared parser keeps the
        comment, f015bfb20062) — or every such record turns from a disagreement
        into a genuine-looking zero."""
        self.assertEqual(self.disagreement()["source"]["status"], "done")

    def test_a_corrupt_bus_is_unavailable_and_says_what_broke(self) -> None:
        """The OTHER way recording is unavailable: the store is there and cannot
        be read. Orient catches that error; before this it returned an empty
        activity block with no word about the work at all. (Added after mutation
        M16 survived: the missing-store case never reaches this branch.)"""
        self.task_source(created="2026-09-20", status="new")
        self.say("a real event first", work=SOMETHING_ELSE)
        stream = next((self.root / "vault" / "events" / "streams").glob("*.jsonl"))
        stream.write_text(stream.read_text(encoding="utf-8") + "{not json\n", encoding="utf-8")
        activity = self.activity()
        self.assertEqual(activity["status"], "unavailable")
        answer = activity["about_work"]
        self.assertEqual(answer["state"], "recording-unavailable")
        self.assertFalse(answer["bus"]["readable"])
        self.assertIn("could not be read", answer["why"])

    def test_an_addressed_message_is_not_activity_on_the_work(self) -> None:
        """6,551 of 7,133 rows on the real Studio were this. Not activity."""
        self.task_source(created="2026-09-20", status="new")
        self.say("sent AT the task uid", work=None, subject=recall.TASK,
                 event_type="tropo.broadcast.crew")
        answer = self.about_work()
        self.assertEqual((answer["state"], answer["events"]), ("zero-activity", []))


# --------------------------------------------------------------------------- #
# AC5 — a ruling and a decision, one gesture each, back attributed and verbatim
# --------------------------------------------------------------------------- #
#: Everything a normaliser would touch: leading and trailing spaces (LOAD-BEARING
#: — argus-a188's AC2 control was half inert without them), straight and curly
#: quotes, an apostrophe, an em dash, a newline, and a trailing newline.
MIKES_WORDS = '  "Lock it." It\u2019s Mike\'s call \u2014 not yours.\nSecond line.\n '


class RulingsAndDecisions(OrientStudio):
    """AC5 — written by ONE gesture at the moment it is made, read back through
    orient against the work it governs."""

    def setUp(self) -> None:
        super().setUp()
        self.tool = self.root / "vault" / "tools" / "tropo-judgement.py"
        shutil.copy2(TOOLS / "tropo-judgement.py", self.tool)

    def gesture(self, *args: str, check: bool = True):
        return bus_fixture.run_tool(self.root, "tropo-judgement.py", *args, check=check)

    def judgements(self) -> list:
        return self.activity()["about_work"]["judgements"]

    def test_a_ruling_comes_back_verbatim_attributed_and_citing_its_event(self) -> None:
        out = json.loads(self.gesture("ruling", "--as", "alice", "--work", recall.TASK,
                                      "--by", "mike", "--words", MIKES_WORDS).stdout)
        (row,) = self.judgements()
        self.assertEqual(row["words"], MIKES_WORDS)          # byte equality, not similarity
        self.assertEqual(row["words"].encode("utf-8"), MIKES_WORDS.encode("utf-8"))
        self.assertEqual((row["said_by"], row["recorded_by"]), ("mike", "alice"))
        self.assertEqual(row["event"], out["event_uid"])
        self.assertEqual(row["type"], "tropo.ruling.recorded")

    def test_words_from_a_file_are_the_files_bytes(self) -> None:
        path = self.base / "exact-words.txt"
        path.write_bytes(MIKES_WORDS.encode("utf-8"))
        self.gesture("ruling", "--as", "alice", "--work", recall.TASK, "--by", "mike",
                     "--words-file", str(path))
        self.assertEqual(self.judgements()[0]["words"].encode("utf-8"), path.read_bytes())

    def test_a_decision_comes_back_with_its_call_its_reason_and_its_maker(self) -> None:
        out = json.loads(self.gesture("decision", "--as", "alice", "--work", recall.TASK,
                                      "--call", "Refuse, never raise",
                                      "--reason", "the bus is append-only").stdout)
        (row,) = self.judgements()
        self.assertEqual((row["call"], row["reason"], row["made_by"], row["event"]),
                         ("Refuse, never raise", "the bus is append-only", "alice",
                          out["event_uid"]))

    def test_judgements_about_other_work_do_not_come_back(self) -> None:
        self.gesture("ruling", "--as", "alice", "--work", SOMETHING_ELSE, "--by", "mike",
                     "--words", "not about this task")
        self.assertEqual(self.judgements(), [])

    def test_a_gesture_that_did_not_land_does_not_say_it_did(self) -> None:
        """The door refuses a sender it cannot resolve; the gesture must exit
        nonzero with no `recorded` line. (Provoked through the SENDER, not the
        registry, on purpose: an earlier cut unregistered the type, which made
        this AC5 test a second detector of AC8's seam and blurred the spec's
        separation control — found by running linkage-mutations-ac8.py.)"""
        before = self.bus_count()
        done = self.gesture("ruling", "--as", "nobody-by-this-name", "--work", recall.TASK,
                            "--by", "mike", "--words", "x", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn('"recorded"', done.stdout)
        self.assertIn("NOT recorded", done.stderr)
        self.assertEqual(self.bus_count(), before)

    def test_a_multi_line_reason_is_refused(self) -> None:
        done = self.gesture("decision", "--as", "alice", "--work", recall.TASK,
                            "--call", "x", "--reason", "one\ntwo", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.judgements(), [])

    def test_THE_CONTROL_a_normaliser_in_the_gesture_changes_what_comes_back(self) -> None:
        """The colliding state is 'verbatim because the words had nothing to
        normalise'. Put a tidy-up in the scratch copy of the gesture: if the
        words still come back equal, MIKES_WORDS cannot express the failure."""
        source = self.tool.read_text(encoding="utf-8")
        needle = "    return args.words\n"
        self.assertEqual(source.count(needle), 1, "the verbatim return moved; re-aim this control")
        self.tool.write_text(source.replace(needle, "    return args.words.strip()\n"),
                             encoding="utf-8")
        self.gesture("ruling", "--as", "alice", "--work", recall.TASK, "--by", "mike",
                     "--words", MIKES_WORDS)
        self.assertNotEqual(self.judgements()[0]["words"], MIKES_WORDS)


# --------------------------------------------------------------------------- #
# AC6 + AC8 — writers proven by landing; the whole chain in ONE run
# --------------------------------------------------------------------------- #
class ComposedStudio(OrientStudio):
    """One scratch studio carrying BOTH emit paths, the judgement gesture and an
    ops log: everything the contract touches, together."""

    def setUp(self) -> None:
        super().setUp()
        shutil.copy2(TOOLS / "tropo-judgement.py", self.root / "vault" / "tools" / "tropo-judgement.py")
        self.emitter = self.root / ".tropo" / "scripts" / "lib" / "event_emitter.py"
        self.emitter.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(EMITTER_SRC, self.emitter)
        (self.root / "vault" / "studio-ops").mkdir(parents=True, exist_ok=True)

    def auto_emit(self, event_type: str, work: str) -> subprocess.CompletedProcess:
        code = _AUTO_EMIT.format(root=self.root, party=bus_fixture.AGENTS["alice"][1]).replace(
            '"f015aaaaaaaa"', json.dumps(work))
        return subprocess.run([sys.executable, "-B", "-c", code, event_type], cwd=self.root,
                              capture_output=True, text=True, env=bus_fixture._clean_env(),
                              timeout=120)

    def landed_types(self) -> list:
        types = []
        for path in sorted((self.root / "vault" / "events" / "streams").glob("*.jsonl")):
            types += [json.loads(line)["type"] for line in
                      path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return types

    def exercise(self, event_type: str) -> None:
        """Run the ONE writer lib/event_types.CONTRACT_WRITERS names for this type."""
        if event_type == "tropo.message.sent":
            self.say("via the emit tool", work=recall.TASK)
        elif event_type == "tropo.broadcast.crew":
            self.auto_emit(event_type, recall.TASK)
        elif event_type == "tropo.ruling.recorded":
            bus_fixture.run_tool(self.root, "tropo-judgement.py", "ruling", "--as", "alice",
                                 "--work", recall.TASK, "--by", "mike", "--words", "Lock it.")
        elif event_type == "tropo.decision.made":
            bus_fixture.run_tool(self.root, "tropo-judgement.py", "decision", "--as", "alice",
                                 "--work", recall.TASK, "--call", "c", "--reason", "r")
        # A type with no branch here has no writer this suite can exercise, and
        # lands nothing — which is the failure AC6 exists to produce.


class EveryContractTypeHasAWriterThatLands(ComposedStudio):
    """AC6 — counted off the scratch bus AFTER exercising each writer. Source
    presence is not a writer."""

    def landed_after_exercising(self, types) -> dict:
        counts = {}
        for event_type in types:
            before = self.landed_types().count(event_type)
            self.exercise(event_type)
            counts[event_type] = self.landed_types().count(event_type) - before
        return counts

    def test_every_type_the_contract_relies_on_lands_when_its_writer_runs(self) -> None:
        from lib import event_types
        counts = self.landed_after_exercising(event_types.CONTRACT_WRITERS)
        self.assertEqual(len(counts), 4, "the contract's type list changed; visit this suite")
        self.assertEqual({t: n for t, n in counts.items() if n != 1}, {},
                         "each writer must land exactly one event of its type")

    def test_every_contract_type_is_registered(self) -> None:
        from lib import event_types
        self.assertEqual([t for t in event_types.CONTRACT_WRITERS
                          if not event_types.is_registered(t)], [])

    def test_THE_CONTROL_a_declared_type_with_no_writer_fails_the_count(self) -> None:
        """`tropo.substrate.inboxed` is registered, documented, and has NO writer
        anywhere (the spec's own adjudication). Declared is not wired: exercising
        it lands nothing, and the count says so."""
        counts = self.landed_after_exercising(["tropo.message.sent", "tropo.substrate.inboxed"])
        self.assertEqual(counts, {"tropo.message.sent": 1, "tropo.substrate.inboxed": 0})


class ComposedPath(ComposedStudio):
    """AC8 — both emit paths, the shared registry, the work reference and the
    read-back through orient, IN ONE RUN on one scratch studio. Every unit above
    can pass while the seam between them is never crossed; this crosses it."""

    def test_the_whole_chain_in_one_run(self) -> None:
        # 1. both paths write an event ABOUT the same work
        via_tool = self.say("from the emit tool", work=recall.TASK)
        done = self.auto_emit("tropo.broadcast.crew", recall.TASK)
        self.assertEqual(done.returncode, 0, done.stderr)
        # 2. both paths refuse the SAME unregistered type, from the same registry
        refused_tool = bus_fixture.run_tool(
            self.root, "tropo-emit-event.py", "--type", NEVER_REGISTERED, "--source",
            "/agents/alice", "--as", "alice", "--lifecycle", "ephemeral", "--subject", self.bob,
            "--work", recall.TASK, "--data", "{}", check=False)
        refused_auto = self.auto_emit(NEVER_REGISTERED, recall.TASK)
        self.assertNotEqual(refused_tool.returncode, 0)
        self.assertIn("unregistered event type", refused_tool.stderr)
        self.assertIn("REFUSED unregistered event type", refused_auto.stderr)
        self.assertNotIn(NEVER_REGISTERED, self.landed_types())
        # 3. orient joins BOTH landed events to the work, by work reference
        answer = self.activity()
        about = answer["about_work"]
        self.assertEqual(about["state"], "found")
        self.assertEqual(len(about["events"]), 2)
        self.assertIn(via_tool, about["events"])
        joined = {row["type"]: row["joined_by"] for row in answer["events"]
                  if row["event_id"] in about["events"]}
        self.assertEqual(joined, {"tropo.message.sent": {recall.TASK: "work-reference"},
                                  "tropo.broadcast.crew": {recall.TASK: "work-reference"}})

    def test_a_type_added_to_the_ONE_registry_is_accepted_by_both_paths(self) -> None:
        """THE SEAM. Two lists that agree today pass every unit test above; they
        are found out only when the registry CHANGES and one path does not hear
        about it. Register a new type in the scratch studio's one registry and
        both paths must land it, with no other edit anywhere.

        This is the test the spec's control is aimed at: give either path a
        private copy of the list (linkage-mutations-ac8.py) and this goes red
        while AC1 to AC6 stay green.
        """
        new_type = "zz.linkage.registered_in_one_place"
        registry = self.root / "vault" / "tools" / "lib" / "event_types.py"
        source = registry.read_text(encoding="utf-8")
        needle = '    "tropo.broadcast.crew": OPTIONAL,\n'
        self.assertEqual(source.count(needle), 1)
        registry.write_text(source.replace(needle, needle + f'    "{new_type}": OPTIONAL,\n'),
                            encoding="utf-8")
        via_tool = bus_fixture.run_tool(
            self.root, "tropo-emit-event.py", "--type", new_type, "--source", "/agents/alice",
            "--as", "alice", "--lifecycle", "ephemeral", "--subject", self.bob,
            "--work", recall.TASK, "--data", "{}", check=False)
        via_auto = self.auto_emit(new_type, recall.TASK)
        self.assertEqual(via_tool.returncode, 0, via_tool.stderr)
        self.assertNotIn("REFUSED", via_auto.stderr)
        self.assertEqual(self.landed_types().count(new_type), 2,
                         "one registry, two paths: both must accept what it newly declares")

    def test_THE_CONTROL_one_path_with_its_own_registry_and_the_chain_breaks(self) -> None:
        """The seam itself. Give auto_emit a PRIVATE registry that knows the
        unregistered type — a second list, the defect this contract removes —
        and the chain must break at step 2 while each path still 'works'."""
        source = self.emitter.read_text(encoding="utf-8")
        needle = "        registered = event_types.is_registered(event_type)\n"
        self.assertEqual(source.count(needle), 1, "auto_emit's registry read moved; re-aim")
        self.emitter.write_text(source.replace(
            needle, f"        registered = event_type in {{{NEVER_REGISTERED!r}, {REGISTERED!r}}}\n"),
            encoding="utf-8")
        refused_auto = self.auto_emit(NEVER_REGISTERED, recall.TASK)
        self.assertNotIn("REFUSED", refused_auto.stderr,
                         "control failed: a private registry still refused, so the shared "
                         "one is not what the composed test is crossing")


if __name__ == "__main__":
    unittest.main()
