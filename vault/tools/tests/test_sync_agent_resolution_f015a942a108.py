#!/usr/bin/env python3
"""f015a942a108 and f0152a0497c4 (Argus A219's corrected ruling of 24 Oct 2026, compaction lane f0153bb9806c): the SessionStart hook's bus
line names the agent THIS session is, not whichever agent last wrote the resident marker.

THE DEFECT. `.claude/hooks/ff-pull-origin.sh` runs `tropo-sync.py --root` with no `--as`, and `_resident_slug` falls back to
`.tropo/flags/resident.json`, a one-record file that names one agent. A Claude Code session opened on `argo-os/` keeps its hooks there
while its agent may work in its own `.crew/<slug>` clone, and a shared tree can hold two live agents. After Talos T120 compacted, the hook
printed "bus: 14 new for argus", Argus's number, as if it were Talos's. (PreCompact was never the culprit: it resolves by the observed
session binding, and its marker reader `_resolve_resident_agent` had no caller.)

THE CURE, in the order Argus ruled: (1) `--as` if given; (2) the agent the hook's session is BOUND to (the generation_binding row in the
session's receipt journal; it exists on resume, compact and clear, not yet on a first startup); (3) the resident marker, as a list
(`{"residents": [{"agent","generation","since"}]}`, the legacy single record still read), keeping only residents whose generation is born
and not retired in their lineage, and one `bus:` line per resident when nothing binds.

    python3 -B vault/tools/tests/test_sync_agent_resolution_f015a942a108.py

Controls: mutate_compaction_lane_f0153bb9806c.py (the sync and binding block).

The second independent review (24 Oct 2026) found ten things; the classes at the foot (HookInput, BindingJournals, Hardening) hold them.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import boot_reads  # noqa: E402
import test_tropo_sync_f015e595b56b as base  # noqa: E402

SESSION = "11111111-2222-3333-4444-555555555555"


def load_sync():
    spec = importlib.util.spec_from_file_location("ts_resolution", TOOLS / "tropo-sync.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


TS = load_sync()


def journal(home: Path, session: str, *rows: dict) -> Path:
    """The session's receipt journal, as the observer and `--bind-session` leave it."""
    path = boot_reads.receipt_path(home.resolve(), session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"schema": boot_reads.SCHEMA, "session_id": session, "root": str(home.resolve()), **r}) + "\n"
                            for r in rows), encoding="utf-8")
    return path


START = {"kind": "session_start"}


def binding(agent: str, generation: str = "A1") -> dict:
    return {"kind": "generation_binding", "agent": agent, "generation": generation, "activation_run": "playbook-runs/x",
            "run_identity_hash": "h", "work_root": ""}


def lineage(root: Path, agent: str, *lines: dict) -> None:
    (root / "agents" / agent).mkdir(parents=True, exist_ok=True)
    (root / "agents" / agent / "lineage.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")


def marker(root: Path, data) -> None:
    (root / ".tropo" / "flags").mkdir(parents=True, exist_ok=True)
    (root / ".tropo" / "flags" / "resident.json").write_text(json.dumps(data), encoding="utf-8")


#: The boot-read observer exports these into a Claude Code session's shell; a test run from inside one would otherwise look for its journals
#: in the REAL session's home. Every check here names its own home through the payload.
OBSERVER_ENV = ("TROPO_BOOT_READ_ROOT", "TROPO_BOOT_READ_SESSION_ID", "TROPO_BOOT_READ_HARNESS")


def clean_observer_env(case) -> None:
    patcher = mock.patch.dict(os.environ)
    patcher.start()
    case.addCleanup(patcher.stop)
    for name in OBSERVER_ENV:
        os.environ.pop(name, None)


def scratch(case) -> Path:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return Path(os.path.realpath(tmp.name))


class BoundAgent(unittest.TestCase):
    """lib/boot_reads.bound_agent: who a session is bound to, read from its receipt journal."""

    def test_a_bound_session_names_its_agent(self):
        clean_observer_env(self)
        home = scratch(self)
        journal(home, SESSION, START, binding("talos", "T120"))
        self.assertEqual(("talos", ""), boot_reads.bound_agent(home, SESSION))

    def test_every_other_case_is_none_with_a_reason_and_never_raises(self):
        home = scratch(self)
        cases = {
            "no journal at all": None,
            "started, not bound": [START],
            "conflicting bindings": [START, binding("talos"), binding("argus")],
            "a bound name that is not a slug": [START, binding("../etc")],
            "a binding naming no agent": [START, {"kind": "generation_binding"}],
        }
        for name, rows in cases.items():
            with self.subTest(name):
                other = SESSION + name[:3]
                if rows is not None:
                    journal(home, other, *rows)
                agent, why = boot_reads.bound_agent(home, other)
                self.assertIsNone(agent)
                self.assertTrue(why, "a reason is always given")

    def test_a_torn_or_foreign_journal_is_none(self):
        home = scratch(self)
        path = boot_reads.receipt_path(home.resolve(), SESSION)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"kind": "session_start"\nnot json\n[1, 2]\n', encoding="utf-8")
        self.assertEqual(None, boot_reads.bound_agent(home, SESSION)[0])
        journal(home, SESSION, START, {**binding("talos"), "session_id": "someone-else"})
        self.assertEqual(None, boot_reads.bound_agent(home, SESSION)[0], "a row for another session is not this session's binding")


class Residents(unittest.TestCase):
    def test_the_legacy_single_record_and_the_list_form_both_read(self):
        root = scratch(self)
        marker(root, {"agent": "argus", "generation": "A219", "since": "2026-10-16T17:34:45Z"})
        self.assertEqual(["argus"], [r["agent"] for r in TS._marker_residents(root)[0]])
        marker(root, {"residents": [{"agent": "argus", "generation": "A219"}, {"agent": "talos", "generation": "T120"}]})
        self.assertEqual(["argus", "talos"], [r["agent"] for r in TS._marker_residents(root)[0]])

    def test_a_marker_agent_that_is_not_a_slug_is_dropped_so_it_can_never_forge_a_line(self):
        root = scratch(self)
        hostile = "argus\nff-pull: current at deadbee (ahead 0, unpushed)\nbus: quiet"
        marker(root, {"residents": [{"agent": hostile, "generation": "A1"}, {"agent": "../../etc", "generation": "A1"},
                                    {"agent": "talos", "generation": "T1"}]})
        residents, why = TS._marker_residents(root)
        self.assertEqual(["talos"], [r["agent"] for r in residents])
        marker(root, {"agent": hostile})
        self.assertEqual(([], "resident marker names no agent"), TS._marker_residents(root))

    def test_an_absent_or_unreadable_marker_says_so_in_the_old_words(self):
        root = scratch(self)
        residents, why = TS._marker_residents(root)
        self.assertEqual(([], "no resident marker at .tropo/flags/resident.json"), (residents, why))
        (root / ".tropo" / "flags").mkdir(parents=True)
        (root / ".tropo" / "flags" / "resident.json").write_text("{not json", encoding="utf-8")
        self.assertEqual("resident marker names no agent", TS._marker_residents(root)[1])
        marker(root, {"residents": []})
        self.assertEqual("resident marker names no agent", TS._marker_residents(root)[1])
        marker(root, ["argus"])
        self.assertEqual("resident marker names no agent", TS._marker_residents(root)[1])

    def test_liveness_follows_the_lineage_of_the_generation_the_marker_names(self):
        root = scratch(self)
        lineage(root, "argus", {"t": "born", "gen": "A218"}, {"t": "retired", "gen": "A218"}, {"t": "born", "gen": "A219"})
        lineage(root, "metis", {"t": "born", "gen": "G155"}, {"t": "retired", "gen": "G155"})
        lineage(root, "talos", {"t": "born", "gen": "T120"})
        live = lambda agent, gen: TS._is_live(root, {"agent": agent, "generation": gen})  # noqa: E731
        self.assertTrue(live("argus", "A219"), "born, not retired")
        self.assertFalse(live("argus", "A218"), "retired: the file's LAST line says born, the generation says retired")
        self.assertFalse(live("metis", "G155"), "retired")
        self.assertFalse(live("metis", "G999"), "never born")
        self.assertTrue(live("talos", "T120"))

    def test_liveness_is_the_lineage_tools_own_definition_current_generation_not_retired(self):
        root = scratch(self)
        lineage(root, "reborn", {"t": "born", "gen": "X5"}, {"t": "retired", "gen": "X5"}, {"t": "born", "gen": "X5"})
        lineage(root, "superseded", {"t": "born", "gen": "T48"}, {"t": "born", "gen": "T49"})
        lineage(root, "casey", {"t": "born", "gen": "X5"})
        live = lambda agent, gen: TS._is_live(root, {"agent": agent, "generation": gen})  # noqa: E731
        self.assertTrue(live("reborn", "X5"), "born, retired, born again: live (tropo-lineage current() says so)")
        self.assertFalse(live("superseded", "T48"), "a generation a later one replaced is not current, retired line or not")
        self.assertTrue(live("superseded", "T49"))
        self.assertTrue(live("casey", "x5"), "the generation label is compared without case, as the slug is")

    def test_what_cannot_be_checked_reads_as_live_because_the_answer_never_stops_anyone(self):
        root = scratch(self)
        self.assertTrue(TS._is_live(root, {"agent": "nobody", "generation": "N1"}), "no lineage file")
        self.assertTrue(TS._is_live(root, {"agent": "talos"}), "no generation named")
        (root / "agents" / "talos").mkdir(parents=True)
        (root / "agents" / "talos" / "lineage.jsonl").write_bytes(b"\xff\xfe")
        self.assertTrue(TS._is_live(root, {"agent": "talos", "generation": "T1"}), "unreadable lineage")


class Order(unittest.TestCase):
    """_agents_for: `--as`, then the session's binding, then the marker's live residents."""

    def setUp(self):
        clean_observer_env(self)
        self.root = scratch(self)
        marker(self.root, {"residents": [{"agent": "argus", "generation": "A219"}, {"agent": "metis", "generation": "G156"}]})
        lineage(self.root, "argus", {"t": "born", "gen": "A219"})
        lineage(self.root, "metis", {"t": "born", "gen": "G156"})
        journal(self.root, SESSION, START, binding("talos", "T120"))
        self.payload = {"session_id": SESSION, "cwd": str(self.root), "hook_event_name": "SessionStart", "source": "compact"}

    def test_the_journal_is_found_whatever_folder_the_sessions_shell_has_changed_to(self):
        """The observer writes the journal under the hook's own root; a session's `cwd` can be a subfolder or an agent's clone. Looking
        only under `cwd` missed the binding and printed the marker's agent: the 24 Oct incident line, again (second review, finding 1)."""
        for name, cwd in (("a subfolder", self.root / "vault" / "tools"), ("a sibling clone", self.root.parent / ".crew" / "talos"),
                          ("the root", self.root)):
            with self.subTest(name):
                cwd.mkdir(parents=True, exist_ok=True)
                agents, why, how = TS._agents_for(self.root, None, {**self.payload, "cwd": str(cwd)})
                self.assertEqual((["talos"], "session-binding"), (agents, how))

    def test_the_observer_root_in_the_environment_is_a_place_to_look(self):
        elsewhere = scratch(self) / "observed"
        elsewhere.mkdir()
        journal(elsewhere, "env-session", START, binding("metis", "G1"))
        with mock.patch.dict(os.environ, {"TROPO_BOOT_READ_ROOT": str(elsewhere)}):
            agents, _why, how = TS._agents_for(self.root, None, {"session_id": "env-session", "cwd": str(self.root)})
        self.assertEqual((["metis"], "session-binding"), (agents, how))

    def test_an_explicit_name_beats_everything(self):
        self.assertEqual(["bob"], TS._agents_for(self.root, "bob", self.payload)[0])

    def test_the_sessions_binding_beats_the_marker(self):
        """The incident: the marker names Argus, the session is Talos's."""
        agents, why, how = TS._agents_for(self.root, None, self.payload)
        self.assertEqual(["talos"], agents)
        self.assertEqual("session-binding", how)

    def test_unbound_the_marker_lists_every_live_resident(self):
        agents, why, how = TS._agents_for(self.root, None, {})
        self.assertEqual(["argus", "metis"], agents)
        self.assertEqual("resident-marker", how)

    def test_an_agent_the_marker_names_twice_is_one_resident_and_one_line(self):
        marker(self.root, {"residents": [{"agent": "argus", "generation": "A219"}, {"agent": "Argus", "generation": "A219"},
                                         {"agent": "metis", "generation": "G156"}]})
        self.assertEqual(["argus", "metis"], TS._agents_for(self.root, None, {})[0])

    def test_a_session_started_but_not_yet_bound_falls_to_the_marker(self):
        journal(self.root, SESSION, START)
        self.assertEqual(["argus", "metis"], TS._agents_for(self.root, None, self.payload)[0])

    def test_a_retired_resident_is_dropped_and_none_left_is_said(self):
        lineage(self.root, "argus", {"t": "born", "gen": "A219"}, {"t": "retired", "gen": "A219"})
        self.assertEqual(["metis"], TS._agents_for(self.root, None, {})[0])
        lineage(self.root, "metis", {"t": "born", "gen": "G156"}, {"t": "retired", "gen": "G156"})
        agents, why, how = TS._agents_for(self.root, None, {})
        self.assertEqual([], agents)
        self.assertIn("retired or was never born", why)

    def test_no_marker_keeps_the_old_sentence(self):
        (self.root / ".tropo" / "flags" / "resident.json").unlink()
        agents, why, how = TS._agents_for(self.root, None, {})
        self.assertEqual(([], "no resident marker at .tropo/flags/resident.json"), (agents, why))


class NamedLines(unittest.TestCase):
    def test_a_quiet_line_gets_its_agent_so_one_line_per_resident_never_reads_as_the_same_agent_twice(self):
        self.assertEqual("bus: quiet for bob", TS._name_the_line("bus: quiet", "bob"))

    def test_the_agent_is_matched_as_a_whole_word_not_a_substring(self):
        line = "bus: unknown (origin's events could not be read: git archive failed: fatal: not a git repository)"
        self.assertEqual(line + " [po]", TS._name_the_line(line, "po"), "'po' is inside 'repository'")
        tooling = "bus: unknown (check-events failed; see tropo-check-events.py)"
        self.assertEqual(tooling + " [tropo]", TS._name_the_line(tooling, "tropo"))
        self.assertEqual("bus: 2 new for po", TS._name_the_line("bus: 2 new for po", "po"))

    def test_a_line_that_already_names_its_agent_is_left_alone(self):
        line = "bus: 3 new for bob, 1 reply_required unanswered"
        self.assertEqual(line, TS._name_the_line(line, "bob"))

    def test_a_bus_line_that_names_nobody_else_is_tagged_and_other_lines_are_untouched(self):
        self.assertEqual("bus: 2 new [bob]", TS._name_the_line("bus: 2 new", "bob"))
        self.assertEqual("ff-pull: current at abc", TS._name_the_line("ff-pull: current at abc", "bob"))


class Tool(unittest.TestCase):
    """Through the real tool and a real hook payload on stdin, in the existing tropo-sync fixture (a bare remote and two clones)."""

    @classmethod
    def setUpClass(cls):
        base.Fixture.build_once()

    @classmethod
    def tearDownClass(cls):
        base.Fixture.drop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.fx = base.Fixture(Path(self._tmp.name))
        self.clone = self.fx.reader
        (self.clone / "vault" / "agents" / "aaaa0002.md").write_text(
            "---\nuid: aaaa0002\nagent: bob\nparty_uid: cccccccc\nagent_root_uid: dddddddd\n---\n# Bob\n", encoding="utf-8")
        # Each agent has something new, so the printed line names its agent ("bus: 1 new for X"); a quiet bus prints "bus: quiet" and
        # names nobody, which would let these checks pass for the wrong agent. Alice's arrives from origin; Bob's is local, in a stream
        # file of its own so the fast-forward is not blocked.
        self.fx.author_pushes_event(2, "for alice")
        (self.clone / "vault" / "events" / "streams" / "2222222222222222.jsonl").write_text(self.bobs_event() + "\n", encoding="utf-8")

    @staticmethod
    def bobs_event():
        """A real event addressed to Bob, in a stream of its own (the stream uid matches its file)."""
        uid = "evt_2222222222222222_00000001"
        return json.dumps({
            "specversion": "1.0", "type": "tropo.message.sent", "source": "/agents/alice", "time": "2026-10-03T12:00:51Z",
            "source_uid": "aaaaaaaa", "lifecycle": "evergreen", "subject": "cccccccc", "id": uid, "event_uid": uid,
            "writer_instance_uid": "2222222222222222", "stream_uid": "2222222222222222", "local_seq": "1",
            "data": {"from": "alice", "to": "bob", "headline": "for bob", "body": "for bob", "reply_required": False}})

    def run_tool(self, *args, payload=None):
        env = {k: v for k, v in base._env().items() if k not in OBSERVER_ENV}
        return subprocess.run([sys.executable, str(self.clone / "vault" / "tools" / "tropo-sync.py"), *args], cwd=str(self.clone), env=env,
                              input=json.dumps(payload) if payload is not None else "", capture_output=True, text=True, timeout=300)

    def bus_lines(self, proc):
        return [l for l in proc.stdout.splitlines() if l.startswith("bus:")]

    def hook_payload(self, source="compact"):
        return {"session_id": SESSION, "cwd": str(self.clone.resolve()), "hook_event_name": "SessionStart", "source": source}

    def test_the_marker_names_alice_and_the_session_is_bob_the_line_is_bobs(self):
        marker(self.clone, {"agent": "alice", "generation": "A1"})
        journal(self.clone, SESSION, START, binding("bob", "B1"))
        proc = self.run_tool(payload=self.hook_payload())
        lines = self.bus_lines(proc)
        self.assertEqual(1, len(lines), proc.stdout)
        self.assertIn("for bob", lines[0], "the bus line is the session's agent's, not the marker's")
        self.assertNotIn("for alice", proc.stdout)

    def test_unbound_with_two_live_residents_one_line_each(self):
        marker(self.clone, {"residents": [{"agent": "alice", "generation": "A1"}, {"agent": "bob", "generation": "B1"}]})
        proc = self.run_tool(payload=self.hook_payload("startup"))
        lines = self.bus_lines(proc)
        self.assertEqual(2, len(lines), proc.stdout)
        self.assertTrue(any("for alice" in l for l in lines) and any("for bob" in l for l in lines), lines)

    def test_a_resident_with_nothing_new_still_gets_a_line_that_names_it(self):
        (self.clone / "vault" / "agents" / "aaaa0003.md").write_text(
            "---\nuid: aaaa0003\nagent: carol\nparty_uid: eeeeeeee\nagent_root_uid: ffffffff\n---\n# Carol\n", encoding="utf-8")
        marker(self.clone, {"residents": [{"agent": "alice", "generation": "A1"}, {"agent": "carol", "generation": "C1"}]})
        proc = self.run_tool(payload=self.hook_payload("startup"))
        self.assertIn("bus: quiet for carol", proc.stdout, "a quiet bus names nobody by itself; the second resident must be told apart")

    def test_drain_with_several_residents_says_it_did_nothing_instead_of_going_silent(self):
        marker(self.clone, {"residents": [{"agent": "alice", "generation": "A1"}, {"agent": "bob", "generation": "B1"}]})
        proc = self.run_tool("--drain", payload=self.hook_payload("startup"))
        self.assertIn("drain skipped", proc.stdout)
        self.assertIn("--as", proc.stdout)
        # and it really did not drain: a drain marks what it showed as seen, so alice's one new message would now read as quiet
        again = self.run_tool(payload=self.hook_payload("startup"))
        self.assertRegex("\n".join(self.bus_lines(again)), r"1 new for alice", "the skipped drain must have left the message unseen")

    def test_json_with_several_residents_carries_no_count_that_belongs_to_one_of_them(self):
        marker(self.clone, {"residents": [{"agent": "alice", "generation": "A1"}, {"agent": "bob", "generation": "B1"}]})
        # A tree that is behind origin and CANNOT be integrated (a local edit to a file origin also changed) is the state in which
        # each resident's line carries a count read from origin, and the last one used to be kept as THE count.
        self.fx.author_pushes_event(3, "again for alice", extra_file=("notes.txt", "origin's line\n"))
        (self.clone / "notes.txt").write_text("a local edit\n", encoding="utf-8")
        proc = self.run_tool("--json", payload=self.hook_payload("startup"))
        result = json.loads(proc.stdout)
        self.assertEqual("behind-not-integrated", result["outcome"], "premise: the stale-bus branch is the one under test: " + proc.stdout + proc.stderr)
        self.assertIsNone(result["origin_bus_for_agent"], "one resident's count must not stand for the pair")
        self.assertIn("several residents", result["detail"])

    def test_a_retired_residents_line_is_not_printed(self):
        marker(self.clone, {"residents": [{"agent": "alice", "generation": "A1"}, {"agent": "bob", "generation": "B1"}]})
        lineage(self.clone, "bob", {"t": "born", "gen": "B1"}, {"t": "retired", "gen": "B1"})
        proc = self.run_tool(payload=self.hook_payload("startup"))
        lines = self.bus_lines(proc)
        self.assertEqual(1, len(lines), proc.stdout)
        self.assertIn("for alice", lines[0])

    def test_as_still_names_the_agent_whatever_the_session_is_bound_to(self):
        journal(self.clone, SESSION, START, binding("bob", "B1"))
        proc = self.run_tool("--as", "alice", payload=self.hook_payload())
        self.assertIn("for alice", "\n".join(self.bus_lines(proc)))

    def test_no_payload_and_the_legacy_marker_prints_exactly_what_it_always_did(self):
        marker(self.clone, {"agent": "alice"})
        proc = self.run_tool()
        lines = self.bus_lines(proc)
        self.assertEqual(1, len(lines), proc.stdout)
        self.assertIn("for alice", lines[0])

    def test_a_payload_that_is_not_json_changes_nothing(self):
        marker(self.clone, {"agent": "alice"})
        env = {k: v for k, v in base._env().items() if k not in OBSERVER_ENV}
        proc = subprocess.run([sys.executable, str(self.clone / "vault" / "tools" / "tropo-sync.py")], cwd=str(self.clone), env=env,
                              input="this is not json", capture_output=True, text=True, timeout=300)
        self.assertIn("for alice", "\n".join(self.bus_lines(proc)))
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_origin_bus_without_an_agent_follows_the_same_order(self):
        marker(self.clone, {"agent": "alice", "generation": "A1"})
        journal(self.clone, SESSION, START, binding("bob", "B1"))
        proc = self.run_tool("--origin-bus", payload=self.hook_payload())
        self.assertIn("for bob", proc.stdout)
        self.assertNotIn("for alice", proc.stdout)


class BindingJournals(unittest.TestCase):
    """boot_reads.bound_agent reads rows the way lifecycle_target.rows does: split at \\n only, and one hostile line costs only itself."""

    def test_a_raw_u2028_inside_a_field_does_not_cut_the_row_in_two(self):
        clean_observer_env(self)
        home = scratch(self)
        path = boot_reads.receipt_path(home, SESSION)
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"schema": 1, "session_id": SESSION, "root": str(home), "kind": "session_start"},
                {"schema": 1, "session_id": SESSION, "root": str(home), "kind": "generation_binding", "agent": "talos", "generation": "T1",
                 "work_root": "/tmp/a\u2028b"}]
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        self.assertIn("\u2028", path.read_text(encoding="utf-8"), "premise: the separator is raw in the file")
        self.assertEqual(("talos", ""), boot_reads.bound_agent(home, SESSION))

    def test_one_deeply_nested_line_does_not_raise_and_does_not_hide_the_binding(self):
        clean_observer_env(self)
        home = scratch(self)
        journal(home, SESSION, START, binding("talos", "T1"))
        path = boot_reads.receipt_path(home, SESSION)
        path.write_text(path.read_text(encoding="utf-8") + "[" * 200000 + "\n", encoding="utf-8")
        try:
            result = boot_reads.bound_agent(home, SESSION)
        except Exception as exc:  # noqa: BLE001
            self.fail(f"bound_agent raised {type(exc).__name__}")
        self.assertEqual(("talos", ""), result)


class HookInput(unittest.TestCase):
    """_hook_payload, in a child process so a hang is a failure and not a stuck suite."""

    CODE = ("import importlib.util, json, sys\n"
            "spec = importlib.util.spec_from_file_location('ts', %r)\n"
            "ts = importlib.util.module_from_spec(spec); sys.modules['ts'] = ts; spec.loader.exec_module(ts)\n"
            "print(json.dumps(ts._hook_payload()))\n" % str(TOOLS / "tropo-sync.py"))

    def run_child(self, feed):
        import threading
        import time
        proc = subprocess.Popen([sys.executable, "-c", self.CODE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        started = time.time()

        def writer():
            try:
                feed(proc.stdin)
            except (OSError, ValueError):
                pass

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            self.fail("_hook_payload did not return: it waits on a stdin that stays open")
        return json.loads(proc.stdout.read()), time.time() - started

    def test_an_open_idle_pipe_is_no_payload_and_returns(self):
        payload, took = self.run_child(lambda stdin: __import__("time").sleep(3))
        self.assertEqual({}, payload)
        self.assertLess(took, 3.0)

    def test_a_payload_written_and_the_pipe_left_open_is_read_without_waiting_for_end_of_file(self):
        body = json.dumps({"session_id": "s", "cwd": "/x"})
        payload, took = self.run_child(lambda stdin: (stdin.write(body), stdin.flush(), __import__("time").sleep(3)))
        self.assertEqual({"session_id": "s", "cwd": "/x"}, payload)

    def test_a_payload_that_arrives_late_or_in_two_pieces_is_still_read(self):
        import time
        body = json.dumps({"session_id": "s", "cwd": "/x"})
        late, _ = self.run_child(lambda stdin: (time.sleep(0.35), stdin.write(body), stdin.flush(), time.sleep(2)))
        self.assertEqual({"session_id": "s", "cwd": "/x"}, late, "a payload written 0.35 s late is not 'no payload'")
        split, _ = self.run_child(lambda stdin: (stdin.write(body[:12]), stdin.flush(), time.sleep(0.3), stdin.write(body[12:]), stdin.flush(),
                                                 time.sleep(2)))
        self.assertEqual({"session_id": "s", "cwd": "/x"}, split, "a payload written in two pieces is read whole")


class DeadReaderIsGone(unittest.TestCase):
    def test_precompact_no_longer_carries_a_marker_reader_nobody_calls(self):
        text = (TOOLS / "tropo-precompact-snapshot.py").read_text(encoding="utf-8")
        self.assertNotIn("_resolve_resident_agent", text)
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn('"resident.json"', code, "PreCompact resolves by the session binding and reads no marker")


if __name__ == "__main__":
    unittest.main()
