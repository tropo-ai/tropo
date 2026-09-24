#!/usr/bin/env python3
"""Same-generation recovery (dev-spec f015cdfd8a8a) — AC1 to AC4.

WHAT THIS DEFENDS, in the spec's own words: *the agent that has lost its
context and does not know what it has lost*. A recovery that returns a
confident partial answer is worse than one that returns the same partial
answer and names the gap, because the first cannot be checked by the agent
reading it — it has no memory to check it against.

So every case here asserts on PARSED STRUCTURE, never on rendered prose, and
every named weld carries a control that changes the verdict when the
mechanism it names is removed. A green test over a blind mechanism is worse
than no test (crew pin f015a7546c60).

Fixtures reuse `ContinueFixture` from test_compact_continue.py — a scratch
Studio with the real tools, a live lineage and its own Git remote — rather
than a second constructor that could drift from the shape the production
functions actually resolve against. Two tools the shared fixture does not
carry are copied in per-case, because recovery delegates to both and a test
that silently exercised the degraded path would prove nothing: the pipeline
reader (tropo-precompact-snapshot.py) and the work-type set recovery reads
from the founder's own board (tropo-studio-status.py).

AC5 (a run on a harness with no PreCompact mechanism) and AC6 (a non-author
recovering a genuinely compacted session) are not here and cannot be: one is
a recorded manual run on another harness, the other is by definition not the
author's to perform.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CC = _load("compact_continue_under_recovery_test", TOOLS / "tropo-compact-continue.py")
PCS = _load("precompact_under_recovery_test", TOOLS / "tropo-precompact-snapshot.py")
CC_FIXTURES = _load("cc_fixture_for_recovery", TOOLS / "tests" / "test_compact_continue.py")

ContinueFixture = CC_FIXTURES.ContinueFixture
SLUG = CC_FIXTURES.SLUG
GEN = CC_FIXTURES.GEN

#: Tools recovery delegates to that the shared fixture does not carry.
DELEGATED_TOOLS = ("tropo-precompact-snapshot.py", "tropo-studio-status.py")


class RecoveryCase(unittest.TestCase):
    """A scratch Studio with governed records, ready to be recovered from."""

    def setUp(self) -> None:
        clean = patch.dict(os.environ, CC_FIXTURES.fixture_env(), clear=True)
        clean.start()
        self.addCleanup(clean.stop)
        self.fx = ContinueFixture()
        self.addCleanup(self.fx.close)
        for name in DELEGATED_TOOLS:
            shutil.copy2(TOOLS / name, self.fx.root / "vault" / "tools" / name)
        self.files = self.fx.root / "vault" / "files"
        self.files.mkdir(parents=True, exist_ok=True)

    # -- fixture parts ---------------------------------------------------- #
    def write_record(self, uid: str, *, kind: str = "task", status: str = "new",
                     owner: str = SLUG, title: str = "a record",
                     state: str = "active") -> Path:
        path = self.files / f"{uid}.md"
        path.write_text(
            "---\n"
            f"uid: '{uid}'\n"
            f"type: {kind}\n"
            f"status: {status}\n"
            f"state: {state}\n"
            f"owner: {owner}\n"
            f"title: \"{title}\"\n"
            "---\n\n"
            "body\n",
            encoding="utf-8",
        )
        return path

    def write_annotated_record(self, uid: str, *, owner_line: str,
                               status_line: str, kind: str = "task",
                               title: str = "an annotated record") -> Path:
        """A record whose frontmatter carries YAML inline comments.

        Written RAW, because the annotation is the subject. This Studio writes
        rulings into frontmatter as trailing comments and they are load-bearing
        prose, so a fixture with clean scalars cannot tell a reader that strips
        them from one that does not.
        """
        path = self.files / f"{uid}.md"
        path.write_text(
            "---\n"
            f"uid: '{uid}'\n"
            f"type: {kind}\n"
            f"{status_line}\n"
            "state: active\n"
            f"{owner_line}\n"
            f"title: \"{title}\"\n"
            "---\n\nbody\n",
            encoding="utf-8",
        )
        return path

    def continuation_dir(self) -> Path:
        return CC.journal_path(self.fx.root, SLUG, GEN).parent

    def snapshot_path(self) -> Path:
        return self.continuation_dir() / "precompact-snapshot.json"

    def attempt_path(self) -> Path:
        return self.continuation_dir() / "precompact-attempt.json"

    def recover(self) -> dict:
        """Run the production gesture and return its PARSED packet."""
        return CC.continue_session(self.fx.root, SLUG, GEN).to_dict()

    def lineage_bytes(self) -> bytes:
        return (self.fx.root / "agents" / SLUG / "lineage.jsonl").read_bytes()

    def remove_any_snapshot(self) -> None:
        for path in (self.snapshot_path(), self.attempt_path()):
            if path.exists():
                path.unlink()


# ------------------------------------------------------------------------- #
# AC1 — recovery with NO snapshot returns the facts a snapshot would carry,  #
#       or names each one it cannot.                                         #
# ------------------------------------------------------------------------- #

class AC1_NoSnapshotStillRecoversThePosition(RecoveryCase):

    def test_identity_and_generation_come_back_without_a_snapshot(self) -> None:
        self.remove_any_snapshot()
        packet = self.recover()
        self.assertFalse(packet["snapshot"].get("present"),
                         "this case is only meaningful with the snapshot ABSENT")
        self.assertEqual(packet["agent"], SLUG)
        self.assertEqual(packet["generation"], GEN)
        self.assertFalse(packet["lineage_written"])

    def test_open_work_is_read_from_the_records_themselves(self) -> None:
        self.remove_any_snapshot()
        self.write_record("aaaa1111", kind="task", status="new")
        self.write_record("aaaa2222", kind="dev-spec", status="draft")
        position = self.recover()["working_position"]
        work = position["open_work"]
        self.assertEqual(work["status"], "read", work.get("why"))
        uids = {item["uid"] for item in work["items"]}
        self.assertEqual({"aaaa1111", "aaaa2222"}, uids)

    def test_THE_CONTROL_a_changed_fact_changes_the_recovered_value(self) -> None:
        """The spec's own control for AC1.

        A recovery that returned plausible DEFAULTS rather than sourced facts
        would pass every assertion above. So: change one fact in the fixture
        Studio and require the recovered value to move with it. A value that
        does not move is not being read.
        """
        self.remove_any_snapshot()
        self.write_record("bbbb1111", kind="task", status="new")
        before = self.recover()["working_position"]["open_work"]
        self.assertEqual(before["total"], 1)

        # One fact changes: the record closes. Nothing else is touched.
        self.write_record("bbbb1111", kind="task", status="done")
        after = self.recover()["working_position"]["open_work"]
        self.assertEqual(
            after["total"], 0,
            "the recovered open-work total did not move when the record's own "
            "status did — this value is not being read from the source")

    def test_an_unavailable_source_is_NAMED_not_silently_empty(self) -> None:
        """Implementation Contract item 5, which is the whole discipline.

        The working to-do list is harness-private and has no Studio home yet
        (list capsule f015fd68af36, unbuilt). An empty list there would read
        as "you had nothing to do". It must read as "this could not be known".
        """
        self.remove_any_snapshot()
        position = self.recover()["working_position"]
        named = {gap["source"] for gap in position["unavailable"]}
        self.assertIn("working_todo", named)
        for gap in position["unavailable"]:
            self.assertTrue((gap.get("why") or "").strip(),
                            f"source {gap['source']} is named unavailable with no reason")


class AC1_AnnotatedFrontmatterIsReadCorrectly(RecoveryCase):
    """Found by metis-g141 as non-author, 2026-09-19, and she was right.

    The first cut of this suite had NO fixture carrying an inline comment. So
    the comment-stripping rule in `_scalar` was entirely unpinned: measured on
    her report, changing `find(" #")` to `find("  #")` left all 19 tests green,
    and DELETING the stripping outright also left all 19 green while the live
    open-work total moved 114 -> 119 — five finished records returning as live
    work with the suite reporting OK.

    That is the author's-control asymmetry exactly (`f0158f19fefe`): I wrote
    the mechanism, so I tested the outcome I had in mind on a corpus that
    happened to agree, and never wrote the input the mechanism exists for. The
    non-author wrote the mutation that mattered in one line.
    """

    def test_a_closed_status_with_a_trailing_note_is_CLOSED(self) -> None:
        self.remove_any_snapshot()
        self.write_annotated_record(
            "dddd1111",
            status_line="status: closed   # closed 2026-09-19 by metis-g140 (clean start)",
            owner_line=f"owner: {SLUG}")
        work = self.recover()["working_position"]["open_work"]
        self.assertEqual(
            work["total"], 0,
            "a record whose own status is `closed` came back as OPEN WORK "
            "because the trailing ruling was kept in the compared value")

    def test_the_SINGLE_SPACE_form_is_pinned_too(self) -> None:
        """The exact rule, not merely the shape of it.

        `find(" #")` and `find("  #")` behave identically on every record in
        this Studio today, because annotations here happen to be written with
        column padding. Corpus luck is not a contract, so the one-space form
        is written down as a fixture.
        """
        self.remove_any_snapshot()
        self.write_annotated_record(
            "dddd2222",
            status_line="status: closed # one space before the hash",
            owner_line=f"owner: {SLUG}")
        self.assertEqual(self.recover()["working_position"]["open_work"]["total"], 0)

    def test_an_annotated_owner_still_matches(self) -> None:
        self.remove_any_snapshot()
        self.write_annotated_record(
            "dddd3333",
            status_line="status: new",
            owner_line=f"owner: {SLUG}   # the graph contract's owner; this changes what AC12 proves")
        work = self.recover()["working_position"]["open_work"]
        self.assertEqual({item["uid"] for item in work["items"]}, {"dddd3333"},
                         "an annotated owner stopped matching this agent")

    def test_a_generation_stamped_owner_matches(self) -> None:
        self.remove_any_snapshot()
        self.write_annotated_record(
            "dddd4444", status_line="status: new", owner_line=f"owner: {SLUG}-{GEN.lower()}")
        self.assertEqual(self.recover()["working_position"]["open_work"]["total"], 1)

    def test_a_QUOTED_hash_is_not_treated_as_a_comment(self) -> None:
        """The inverse control, and the one that keeps the cure from becoming
        its own defect: a `#` inside a quoted scalar is data, not a comment.
        A normaliser that truncates it is worse than one that strips nothing,
        because it corrupts values that were never annotated."""
        self.remove_any_snapshot()
        self.assertEqual(CC._scalar('"release #7 candidate"'), "release #7 candidate")
        self.assertEqual(CC._scalar("'sprint #3'"), "sprint #3")

    def test_THE_CONTROL_deleting_the_stripping_turns_this_class_red(self) -> None:
        """What else prints this: a suite whose fixtures are all clean. The
        mechanism is exercised directly against a known-positive so that
        removing it cannot leave a green."""
        self.assertEqual(CC._scalar("closed   # closed by metis-g140"), "closed")
        self.assertEqual(CC._scalar("closed # one space"), "closed")
        self.assertEqual(CC._scalar("argus-a123  # a generation-stamped owner"), "argus-a123")


# ------------------------------------------------------------------------- #
# AC2 — the three named cases produce distinct, correct results.             #
# ------------------------------------------------------------------------- #

class AC2_TheThreeNamedCasesAreDistinguishable(RecoveryCase):
    """Asserted pairwise-unequal on PARSED STRUCTURE, never on rendered text.

    Three outputs that differ in prose and agree in every parsed field would
    satisfy a naive reading of this criterion and help nobody.
    """

    def signature(self, packet: dict) -> tuple:
        position = packet["working_position"]
        return (
            packet["snapshot_state"]["state"],
            position["recent_decisions"]["status"],
            bool(position["open_work"]["total"]),
        )

    def case_inbox_already_drained(self) -> dict:
        """History exists and has all been seen. The hardest case, because it
        returns cleanly and looks like an answer."""
        self.remove_any_snapshot()
        self.write_record("cccc1111", kind="task", status="active")
        return self.recover()

    def case_no_new_event_since_last_tick(self) -> dict:
        """Nothing has happened at all — and no record is open either."""
        self.remove_any_snapshot()
        for path in self.files.glob("*.md"):
            path.unlink()
        return self.recover()

    def case_precompact_hook_failed(self) -> dict:
        """The hook fired and the capture died."""
        self.remove_any_snapshot()
        self.write_record("cccc1111", kind="task", status="active")
        PCS.record_attempt(
            self.fx.root,
            {"activation_run": {"path": str(
                self.continuation_dir().parent.relative_to(self.fx.root))}},
            SLUG, "auto", "failed", reason="fixture: the capture died")
        return self.recover()

    def test_the_three_cases_are_pairwise_unequal_on_structure(self) -> None:
        drained = self.signature(self.case_inbox_already_drained())
        quiet = self.signature(self.case_no_new_event_since_last_tick())
        failed = self.signature(self.case_precompact_hook_failed())
        self.assertNotEqual(drained, quiet)
        self.assertNotEqual(drained, failed)
        self.assertNotEqual(quiet, failed)

    def test_a_drained_inbox_does_not_read_as_an_idle_agent(self) -> None:
        """Implementation Contract item 3, and the case most likely to be got
        wrong: the message cursor is not the boundary of what is worth
        recovering. An agent that drained everything before compacting has a
        cursor saying nothing and a history saying everything."""
        packet = self.case_inbox_already_drained()
        self.assertEqual(packet["events"].get("new_events", 0), 0,
                         "this case is only meaningful with the inbox drained")
        position = packet["working_position"]
        self.assertGreater(
            position["open_work"]["total"], 0,
            "a drained inbox produced an empty working position — recovery is "
            "reading the cursor, not the records")
        self.assertFalse(
            position["derived_from_inbox_cursor"],
            "working position must not be sourced from the inbox cursor at all")


# ------------------------------------------------------------------------- #
# AC3 — never-attempted vs attempted-and-failed vs succeeded(-and-empty).    #
# ------------------------------------------------------------------------- #

class AC3_TheThreeCaptureStatesAreDistinguishable(RecoveryCase):
    """Today all three were one silence, which is why the A179 case left no
    trace: a continuation ran six days after the hook went live, produced no
    snapshot, and nothing anywhere said why."""

    def state_for(self, packet: dict) -> str:
        return packet["snapshot_state"]["state"]

    def test_never_attempted(self) -> None:
        self.remove_any_snapshot()
        self.assertEqual(self.state_for(self.recover()), "never-attempted")

    def test_attempted_and_failed(self) -> None:
        self.remove_any_snapshot()
        PCS.record_attempt(
            self.fx.root,
            {"activation_run": {"path": str(
                self.continuation_dir().parent.relative_to(self.fx.root))}},
            SLUG, "auto", "failed", reason="fixture: the capture died")
        packet = self.recover()
        self.assertEqual(self.state_for(packet), "attempted-failed")
        self.assertIn("fixture: the capture died", packet["snapshot_state"]["why"])

    def test_succeeded(self) -> None:
        self.remove_any_snapshot()
        rc = PCS.main(["--agent", SLUG, "--generation", GEN,
                       "--studio", str(self.fx.root), "--trigger", "auto"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.state_for(self.recover()), "succeeded")

    def test_succeeded_but_empty_is_its_own_state(self) -> None:
        """A snapshot existing is not evidence it carries anything. Every
        section in the capture tool degrades to a recorded reason rather than
        raising, which is correct for a hook and means presence proves
        nothing."""
        self.remove_any_snapshot()
        PCS.main(["--agent", SLUG, "--generation", GEN,
                  "--studio", str(self.fx.root), "--trigger", "auto"])
        body = json.loads(self.snapshot_path().read_text(encoding="utf-8"))
        body["sections"] = {"resolved": {}, "count": 0, "of": 5}
        self.snapshot_path().write_text(json.dumps(body, indent=2), encoding="utf-8")
        self.assertEqual(self.state_for(self.recover()), "succeeded-empty")

    def test_the_four_states_are_all_distinct(self) -> None:
        self.assertEqual(len(set(CC.SNAPSHOT_STATES)), len(CC.SNAPSHOT_STATES))

    def test_THE_TOOL_ITSELF_records_an_attempt_when_its_capture_dies(self) -> None:
        """The WRITER, not the reader — and it was unpinned until a mutation said so.

        Every other case in this class plants the attempt record by calling
        `record_attempt` directly, which exercises `snapshot_state`'s reading of
        it and nothing else. Measured: deleting the `record_attempt` call from
        the snapshot tool's own failure handler left this whole suite GREEN.
        A criterion whose producer can be removed without a red is a declared
        primitive with no caller — inside the test written to catch that family.

        So this drives the real tool through a real failure: a resolvable
        target, then a capture that raises after the target is resolved, which
        is precisely the shape A179's silent continuation had.
        """
        self.remove_any_snapshot()

        def explode(*_a, **_k):
            raise RuntimeError("fixture: the capture died mid-flight")

        with patch.object(PCS, "build_snapshot", explode):
            rc = PCS.main(["--agent", SLUG, "--generation", GEN,
                           "--studio", str(self.fx.root), "--trigger", "auto"])
        self.assertEqual(rc, 0, "a failing capture must never block a compaction")
        self.assertFalse(self.snapshot_path().is_file(), "no snapshot should exist")
        self.assertTrue(self.attempt_path().is_file(),
                        "the tool did not record that it TRIED — the producer is unwired")
        record = json.loads(self.attempt_path().read_text(encoding="utf-8"))
        self.assertEqual(record["outcome"], "failed")
        self.assertIn("the capture died mid-flight", record["reason"])
        # And recovery must then read that state back as attempted-failed.
        self.assertEqual(self.state_for(self.recover()), "attempted-failed")

    def test_a_SUCCESSFUL_capture_leaves_no_attempt_record_behind(self) -> None:
        """The success path clears it: the snapshot is its own evidence, and a
        second file beside it says nothing the first does not — while adding a
        write to a hook's hot path and a file to a run directory another
        suite asserts the exact contents of."""
        self.remove_any_snapshot()
        PCS.main(["--agent", SLUG, "--generation", GEN,
                  "--studio", str(self.fx.root), "--trigger", "auto"])
        self.assertTrue(self.snapshot_path().is_file())
        self.assertFalse(self.attempt_path().is_file(),
                         "an in-progress record survived a successful capture")

    def test_THE_CONTROL_removing_the_attempt_record_changes_the_verdict(self) -> None:
        """The spec's own control for AC3.

        What ELSE prints this: a tool that printed "no snapshot" for all three
        states — which is precisely today's behaviour and would pass a naive
        assertion. So delete the attempt-recording mechanism and require the
        verdict to CHANGE. If `attempted-failed` survives a world with no
        attempt record, it was never being read from one.
        """
        self.remove_any_snapshot()
        run_path = str(self.continuation_dir().parent.relative_to(self.fx.root))
        identity = {"activation_run": {"path": run_path}}

        PCS.record_attempt(self.fx.root, identity, SLUG, "auto", "failed",
                           reason="fixture: the capture died")
        self.assertEqual(self.state_for(self.recover()), "attempted-failed")

        # The mechanism, removed: the capture tool records nothing.
        self.remove_any_snapshot()
        with patch.object(PCS, "record_attempt", lambda *a, **k: None):
            PCS.record_attempt(self.fx.root, identity, SLUG, "auto", "failed",
                               reason="fixture: the capture died")
            collapsed = self.state_for(self.recover())
        self.assertEqual(
            collapsed, "never-attempted",
            "with attempt-recording removed the verdict did not change — "
            "`attempted-failed` is not being derived from the attempt record")


# ------------------------------------------------------------------------- #
# AC4 — recovery NEVER writes lineage, under every failure path.             #
# ------------------------------------------------------------------------- #

class AC4_LineageIsNeverWritten(RecoveryCase):
    """The most expensive possible failure in this contract.

    A recovery that wrote a lineage row on some failure path turns a
    compaction into a phantom generation, and the lineage is append-only — it
    cannot be edited afterwards. So this asserts BYTE-IDENTITY rather than the
    absence of an error, and every case also asserts that its failure actually
    FIRED. A clean run proves nothing here: the green would only mean the
    failure path was never reached.
    """

    def assert_failure_fired_and_lineage_intact(self, before: bytes, fired: bool,
                                                what: str) -> None:
        self.assertTrue(fired, f"the {what} path did not fire — this case proves nothing")
        self.assertEqual(before, self.lineage_bytes(),
                         f"lineage changed on the {what} path")

    def test_corrupt_snapshot(self) -> None:
        self.remove_any_snapshot()
        self.snapshot_path().parent.mkdir(parents=True, exist_ok=True)
        self.snapshot_path().write_text("{not json at all", encoding="utf-8")
        before = self.lineage_bytes()
        packet = self.recover()
        self.assert_failure_fired_and_lineage_intact(
            before,
            packet["snapshot"].get("present") is False
            and "malformed" in str(packet["snapshot"].get("reason", "")),
            "corrupt snapshot")

    def test_unresolvable_generation(self) -> None:
        before = self.lineage_bytes()
        fired = False
        try:
            CC.continue_session(self.fx.root, SLUG, "T999")
        except Exception:  # noqa: BLE001 — any refusal is a fired failure path
            fired = True
        self.assert_failure_fired_and_lineage_intact(
            before, fired, "unresolvable generation")

    def test_missing_activation_run(self) -> None:
        for folder in (self.fx.root / "playbook-runs").iterdir():
            if folder.is_dir():
                shutil.rmtree(folder)
        before = self.lineage_bytes()
        fired = False
        try:
            CC.continue_session(self.fx.root, SLUG, GEN)
        except Exception:  # noqa: BLE001
            fired = True
        self.assert_failure_fired_and_lineage_intact(
            before, fired, "missing activation run")

    def test_unknown_agent(self) -> None:
        before = self.lineage_bytes()
        fired = False
        try:
            CC.continue_session(self.fx.root, "nobody-here", GEN)
        except Exception:  # noqa: BLE001
            fired = True
        self.assert_failure_fired_and_lineage_intact(before, fired, "unknown agent")

    def test_the_happy_path_also_leaves_lineage_alone(self) -> None:
        self.remove_any_snapshot()
        before = self.lineage_bytes()
        packet = self.recover()
        self.assertFalse(packet["lineage_written"])
        self.assertEqual(before, self.lineage_bytes())


# ------------------------------------------------------------------------- #
# The locker's addition, folded under AC3's family: a read-shaped command     #
# that writes a record must say so in its own output.                        #
# ------------------------------------------------------------------------- #

class AReadShapedRunDeclaresWhatItWrote(RecoveryCase):
    """argus-a185 ran this tool without `--attest` expecting a pure read,
    because `--help` says that without the flag the run never claims
    re-anchored. That is true as written. It is not "writes nothing", which is
    what a reader takes it to mean — and the run left a continuation directory
    in an append-only journal for a session that was never compacted."""

    def test_the_packet_declares_the_record_it_wrote(self) -> None:
        self.remove_any_snapshot()
        packet = self.recover()
        self.assertTrue(packet["wrote"], "a run that wrote a journal declared nothing")
        written = packet["wrote"][0]
        self.assertIn("continuation", written["path"])
        self.assertEqual(written["lineage"], "untouched")
        self.assertTrue((written.get("why") or "").strip())

    def test_the_declaration_names_a_path_that_actually_exists(self) -> None:
        """What else prints this: a hard-coded string that describes a write
        which did not happen. The declaration is checked against the disk."""
        self.remove_any_snapshot()
        packet = self.recover()
        for written in packet["wrote"]:
            self.assertTrue((self.fx.root / written["path"]).exists(),
                            f"declared a write at {written['path']} that is not there")


class AC6_ThePacketIsWrittenByAMechanismNotABriefing(RecoveryCase):
    """metis-g142's finding and her own stated control, 2026-09-20.

    Scoring AC6 on my real trigger:auto compaction she found: *"AC6 says the
    agent 'records the packet' and a non-author scores THAT PACKET. There is no
    packet... G141's letter briefed him to save it with --json... A BRIEFING IS
    NOT A MECHANISM: he was told in writing and the step still did not happen,
    because nothing in the continue path requires the packet.
    Declared-but-not-wired, inside the acceptance criterion of the member meant
    to cure it."* She was describing me, and she was right.

    Her recommendation named the control, verbatim: *"run a continue and require
    the packet to exist with nobody told to save it."* That is this class, and
    the "nobody told" part is why every test here goes through the **CLI** with
    no `--json` and no saving flag of any kind — the agent's real path. Calling
    `continue_session()` in-process would prove the library writes a file when
    asked, which is the briefing again with extra steps.
    """

    def run_cli(self, *extra: str):
        run = str(self.continuation_dir().parent.relative_to(self.fx.root))
        return subprocess.run(
            [sys.executable, "-B",
             str(self.fx.root / "vault" / "tools" / "tropo-compact-continue.py"),
             "--agent", SLUG, "--generation", GEN,
             "--activation-run", run, "--studio", str(self.fx.root), *extra],
            cwd=self.fx.root, capture_output=True, text=True)

    def packets(self):
        folder = self.continuation_dir()
        return folder / "recovery-packet.json", folder / "recovery-packet-first.json"

    def test_a_plain_continue_writes_the_packet_with_nobody_told_to(self) -> None:
        """The control as she wrote it. No --json, no flag, no instruction."""
        self.remove_any_snapshot()
        latest, first = self.packets()
        for path in (latest, first):
            if path.exists():
                path.unlink()

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(
            latest.exists(),
            "a plain continue wrote no recovery packet — AC6's artifact still "
            "depends on somebody remembering a flag, which is the finding")
        body = json.loads(latest.read_text(encoding="utf-8"))
        self.assertEqual(body.get("agent"), SLUG)
        self.assertEqual(body.get("generation"), GEN)

    def test_the_first_packet_is_never_overwritten_by_a_later_run(self) -> None:
        """The two files answer different questions and must not collapse.

        `recovery-packet.json` is the latest; `-first.json` is what the agent
        knew at its FIRST recovery, which is the only one AC6 is really asking
        about. A later run quietly improving it would let an agent's recovery be
        scored on knowledge it did not have at the time.
        """
        self.remove_any_snapshot()
        latest, first = self.packets()
        for path in (latest, first):
            if path.exists():
                path.unlink()

        self.assertEqual(self.run_cli().returncode, 0)
        sealed = first.read_text(encoding="utf-8")

        # A world that moved between the two runs, so the packets must differ.
        self.write_record("cafe0001", kind="task", status="new")
        self.assertEqual(self.run_cli().returncode, 0)

        self.assertEqual(first.read_text(encoding="utf-8"), sealed,
                         "the FIRST packet changed under a later run")
        self.assertNotEqual(
            latest.read_text(encoding="utf-8"), sealed,
            "the latest packet did not move when the world did — these two "
            "files are not being written from the live state")

    def test_the_run_declares_the_packet_it_wrote(self) -> None:
        """The tool's own honesty rule, applied to its newest write.

        THIS TEST EXISTS BECAUSE THE FIRST CUT FAILED IT. `packet.wrote =
        (packet.wrote or []) + save(...)` evaluates the LEFT operand first, so
        the stale one-row list was captured, the call appended two rows, and the
        assignment threw them away. The file on disk listed three artifacts
        while the agent's screen listed one — two readers of one fact with only
        one updated, in the tool whose whole job is telling an agent the truth
        about its own state. Nothing else in the suite would have caught it:
        both the file and the packet inside it were perfectly correct.
        """
        self.remove_any_snapshot()
        latest, first = self.packets()
        for path in (latest, first):
            if path.exists():
                path.unlink()

        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("recovery-packet.json", proc.stdout,
                      "the run wrote a packet and did not say so")

        declared = {w["path"] for w in json.loads(
            latest.read_text(encoding="utf-8")).get("wrote") or []}
        self.assertTrue(
            any(p.endswith("recovery-packet.json") for p in declared),
            "the packet on disk does not name ITSELF among the run's writes")
        for path in declared:
            self.assertTrue((self.fx.root / path).exists(),
                            f"declared a write at {path} that is not there")


if __name__ == "__main__":
    unittest.main()
