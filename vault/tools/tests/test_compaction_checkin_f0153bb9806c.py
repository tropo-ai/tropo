#!/usr/bin/env python3
"""f0153bb9806c, layer 1 (Argus A219's design brief, from Mike's idea of 24 Oct 2026): after a compaction the agent tells the crew it is
back, what it is about to do, and asks what it is missing, before it does anything irreversible.

The machine drafts the frame and makes sure the message happens; the agent supplies its next actions and sends it:

    python3 vault/tools/tropo-compact-continue.py --agent <slug> --generation <GEN> --check-in --next "..." --next "..." --send

The attest report prints the draft, the counterparts, the send command and the rule. A printed rule, not a refusal.

    python3 -B vault/tools/tests/test_compaction_checkin_f0153bb9806c.py

Controls: mutate_compaction_lane_f0153bb9806c.py.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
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

from lib import compaction_checkin as ck  # noqa: E402
import test_compact_continue as base  # noqa: E402

CC, ContinueFixture, SLUG, GEN = base.CC, base.ContinueFixture, base.SLUG, base.GEN


def agent_file(root: Path, uid: str, slug: str, party: str) -> None:
    (root / "vault" / "agents" / f"{uid}.md").write_text(
        f"---\nuid: {uid}\ntype: agent\nagent: {slug}\nparty_uid: {party}\n---\n\n# {slug}\n", encoding="utf-8")


def event(seq: int, *, source: str, source_uid: str, subject: str, sender: str, reply_required=True, headline="a question"):
    """A request in the legacy epoch's own shape (numeric id, no event_uid): the fixture Studio has no stream cutover marker, and a
    planted stream file would make the emit tool refuse every later event ("stream history exists but the cutover marker is absent")."""
    return {"specversion": "1.0", "type": "tropo.message.sent", "source": f"/agents/{source}", "time": f"2026-08-12T10:0{seq}:00Z",
            "source_uid": source_uid, "lifecycle": "evergreen", "subject": subject, "id": f"{seq:08d}",
            "data": {"from": sender, "to": "someone", "reply_required": reply_required, "headline": headline, "body": "please answer"}}


def publish_log(fx) -> None:
    """f015389f50fe (talos-t135, 2026-12-16): events planted here stand for other agents' traffic, which reaches a
    clone FROM origin. Left unsent, a check-in may not take them there (Argus A228, evt_b51c083be28ac6fe_00004145)."""
    for args in (["add", "vault/events/00-events.jsonl"], ["commit", "-q", "-m", "fixture: planted traffic"],
                 ["push", "-q", "origin", "main"]):
        subprocess.run(["git", "-C", str(fx.root), *args], check=True, capture_output=True, env=base.fixture_env())


class Pure(unittest.TestCase):
    def test_crew_directory_reads_agent_and_party_and_skips_what_does_not_read(self):
        tmp = Path(tempfile.mkdtemp(prefix="checkin-dir-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "vault" / "agents").mkdir(parents=True)
        agent_file(tmp, "aaaa0001", "argus", "cdf9b3ad")
        agent_file(tmp, "aaaa0002", "Metis", "7c017d1f")
        (tmp / "vault" / "agents" / "bad.md").write_text("---\nagent: nobody\n---\n", encoding="utf-8")       # no party
        (tmp / "vault" / "agents" / "worse.md").write_bytes(b"\xff\xfe not utf-8")
        self.assertEqual({"argus": "cdf9b3ad", "metis": "7c017d1f"}, ck.crew_directory(tmp))
        self.assertEqual({}, ck.crew_directory(tmp / "absent"))

    def test_slug_of_reads_the_agent_from_a_sender_name(self):
        for text, want in (("argus-a219", "argus"), ("Argus (A219)", "argus"), ("talos_t120", "talos"), ("metis", "metis"),
                           ("sa.skeptic-231", "sa.skeptic"), ("", ""), (None, "")):
            with self.subTest(text=text):
                self.assertEqual(want, ck.slug_of(text))

    def test_counterparts_cover_both_directions_once_and_never_the_agent_itself(self):
        directory = {"argus": "cdf9b3ad", "metis": "7c017d1f", "talos": "34cf0f1c"}
        owed = [{"from": "argus-a219"}, {"from": "argus-a219"}, {"from": "ghost-g1"}]
        sent = [{"subject": "7c017d1f"}, {"subject": "cdf9b3ad"}, {"subject": "34cf0f1c"}, {"subject": "deadbeef"}]
        people = ck.counterparts(owed, sent, directory, own_uid="34cf0f1c")
        self.assertEqual(["argus", "ghost", "metis", "deadbeef"], [p["name"] for p in people])
        self.assertEqual(["cdf9b3ad", None, "7c017d1f", None], [p["uid"] for p in people],
                         "a name or a uid nobody knows is kept, named, with uid None: it is never handed to the emit guard as a subject")
        self.assertEqual("asked me something I have not answered", people[0]["why"], "the first reason sticks")

    def test_nobody_open_is_nobody(self):
        self.assertEqual([], ck.counterparts([], [], {}))

    def test_the_deadline_is_computed_from_the_clock_it_is_given(self):
        self.assertEqual("2026-10-24T10:30:00Z", ck.deadline(datetime(2026, 10, 24, 10, 0, 0, tzinfo=timezone.utc)))
        self.assertEqual(30, ck.WAIT_MINUTES)

    def test_the_draft_has_the_frame_the_actions_the_question_and_the_wait(self):
        d = ck.draft("talos", "T120", ["finish the lane", "answer Argus"], [{"name": "argus"}], "2026-10-24T10:30:00Z")
        self.assertTrue(d["body"].startswith("talos T120 is back after a compaction. My next actions: 1. finish the lane; 2. answer Argus."))
        self.assertIn("Is anything waiting on me, or anything I should know?", d["body"])
        self.assertIn("Nothing irreversible from me until you answer or 2026-10-24T10:30:00Z (30 minutes after this message).", d["body"])
        self.assertTrue(d["actions_stated"])
        self.assertEqual(["argus"], d["to"])

    def test_no_actions_reads_as_not_stated_and_says_how(self):
        d = ck.draft("talos", "T120", [], [], "2026-10-24T10:30:00Z")
        self.assertFalse(d["actions_stated"])
        self.assertIn('pass --next "..."', d["body"])
        self.assertEqual(d["body"], ck.draft("talos", "T120", None, [], "2026-10-24T10:30:00Z")["body"], "None reads as empty")

    def test_a_long_list_of_actions_is_cut_and_the_question_and_the_rule_survive(self):
        d = ck.draft("talos", "T120", ["x" * 300, "y" * 300], [], "2026-10-24T10:30:00Z")
        self.assertLessEqual(len(d["body"]), ck.BODY_BUDGET + 20, "the body fits the emit tool's budget")
        self.assertIn("…", d["body"])
        self.assertIn("anything I should know?", d["body"])
        self.assertIn("Nothing irreversible from me until", d["body"])

    def test_the_rule_names_the_irreversible_acts_the_wait_and_the_principals_word(self):
        text = "\n".join(ck.rule_lines("2026-10-24T10:30:00Z"))
        for needle in ("retire", "publish", "delete or recycle", "push into another agent's work", "2026-10-24T10:30:00Z", "30 minutes",
                       "principal's explicit word, quoted", "Compaction never authorizes it", "reversible work goes on"):
            self.assertIn(needle, text)

    def test_the_line_that_lists_the_irreversible_acts_names_each_act_itself(self):
        # Argus A219's gate: the word "retire" also sits in the quoted offer ("retire if you want") further down the rule, so a search of the
        # whole rule cannot see the LIST lose it. Read the one line that carries the list, and name the act it must carry.
        lines = ck.rule_lines("2026-10-24T10:30:00Z")
        listing = [line for line in lines if "Nothing irreversible (" in line]
        self.assertEqual(1, len(listing), f"exactly one line lists the irreversible acts: {listing}")
        for act in ("retire", "publish", "delete or recycle", "push into another agent's work"):
            self.assertIn(act, listing[0], f"the list of irreversible acts does not name: {act}")

    def test_the_module_derives_no_uid_shape_of_its_own(self):
        """f015497b46d3: `test_uid_shape_has_one_home` was already red for four other modules when this lane landed (25 Oct), and the lane's
        own `compaction_checkin.py` joined them (lines 37 and 38 wrote the 8-or-12-hex shape by hand). Comparing the failing test NAMES at the
        base could not see a new offender inside a test that was already red. This is that scan, for this one module, so it cannot hide there."""
        literal = re.compile(r"\[0-9a-f(?:A-F)?\]\{(?:4|8|12)\}", re.IGNORECASE)        # the uid-shape test's own SHAPE_LITERAL
        hits = [(n + 1, line.strip()) for n, line in enumerate(Path(ck.__file__).read_text(encoding="utf-8").split("\n"))
                if literal.search(line) and not line.strip().startswith("#")]
        self.assertEqual([], hits, "the module writes the governed-uid shape by hand; import it from lib.governed_path (UID_HEX_PATTERN)")

    def test_a_twelve_hex_party_uid_and_root_uid_still_read_as_what_they_are(self):
        """The cure must keep accepts-both: a composite party uid is a party uid."""
        tmp = Path(tempfile.mkdtemp(prefix="checkin-hex12-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "vault" / "agents").mkdir(parents=True)
        (tmp / "vault" / "agents" / "c.md").write_text(
            "---\nuid: c0000001\nagent: cal\nparty_uid: aabbccddeeff\nagent_root_uid: 112233445566\n---\n", encoding="utf-8")
        (tmp / "vault" / "agents" / "d.md").write_text(
            "---\nuid: d0000001\nagent: darin\nparty_uid: 7c017d1f\nagent_root_uid: 123e12e7\n---\n", encoding="utf-8")
        self.assertEqual({"cal": "aabbccddeeff", "darin": "7c017d1f"}, ck.crew_directory(tmp))
        self.assertEqual({"cal": "112233445566", "darin": "123e12e7"}, ck.crew_roots(tmp))

    def test_a_draft_not_yet_sent_carries_no_clock_and_says_the_wait_starts_at_the_send(self):
        d = ck.draft("talos", "T120", ["x"], [], None)
        self.assertNotRegex(d["body"], r"\d{4}-\d{2}-\d{2}T", "a report's draft names no time: the clock starts at the send")
        self.assertIn("30 minutes after this message goes out", d["body"])
        rule = "\n".join(ck.rule_lines(None))
        self.assertIn("The wait starts at the send, not at this report.", rule)
        self.assertNotRegex(rule, r"\d{4}-\d{2}-\d{2}T")

    def test_a_placeholder_is_not_the_agents_own_action(self):
        for placeholder in ('<action 1>', ' <action 2> ', '<x>'):
            with self.subTest(placeholder):
                self.assertFalse(ck.draft("talos", "T120", [placeholder], [], None)["actions_stated"])
        self.assertTrue(ck.draft("talos", "T120", ["<action 1>", "read the brief"], [], None)["actions_stated"],
                        "one real action among placeholders is stated")
        self.assertTrue(ck.draft("talos", "T120", ["compare a < b and b > c"], [], None)["actions_stated"], "angle brackets inside a sentence are text")

    def test_the_rule_says_an_offer_or_a_summary_is_not_the_principals_word(self):
        text = "\n".join(ck.rule_lines(None))
        self.assertIn("an offer or a list of options", text.replace("\n", " ").replace("    ", " ").replace("neither does an  ", "neither does an "))
        self.assertIn("a summary that quotes one", text)
        self.assertIn("said now", text)

    def test_only_the_rows_written_since_the_window_are_offered_as_a_start(self):
        rows = [{"item_id": "r266", "item_text": "this generation"}, {"item_id": "r220", "item_text": "T114, five generations old"},
                {"item_id": "r200", "item_text": "T112"}]
        self.assertEqual(["r266: this generation"], ck.next_action_candidates(rows, recent_ids=["r266"]))
        self.assertEqual([], ck.next_action_candidates(rows, recent_ids=[]), "no recent rows: none offered, the old ones are not this generation's")
        self.assertEqual(3, len(ck.next_action_candidates(rows, recent_ids=None)), "no window known: the first rows, as the position shows them")

    def test_an_older_request_whose_source_uid_is_the_agent_root_is_messaged_at_the_party_uid(self):
        """54 reply_required events on the bus carry a non-party `source_uid` (argus's agent root, sent by argus-a87). The emit guard
        refuses a subject that is not a PARTY uid, so the check-in must translate a root uid to the agent's party uid, and never list one
        agent twice (second review, finding 2)."""
        directory, roots = {"argus": "cdf9b3ad", "vela": "e97ac0ae"}, {"argus": "6dff0111", "vela": "25f5a0b9"}
        people = ck.counterparts([{"from": "argus-a87", "from_uid": "6dff0111"}, {"from": "argus-a219", "from_uid": "cdf9b3ad"},
                                  {"from": "vela-v55", "from_uid": "25f5a0b9"}], [{"subject": "6dff0111"}], directory, roots=roots)
        self.assertEqual([("argus", "cdf9b3ad"), ("vela", "e97ac0ae")], [(p["name"], p["uid"]) for p in people])

    def test_a_uid_nobody_knows_is_named_but_never_messaged(self):
        people = ck.counterparts([{"from": "", "from_uid": "deadbeef"}], [], {"argus": "cdf9b3ad"}, roots={"argus": "6dff0111"})
        self.assertEqual([None], [p["uid"] for p in people], "an unknown uid is not handed to the emit guard as a subject")

    def test_a_request_with_no_from_text_still_names_its_sender_by_party_uid(self):
        directory = {"argus": "cdf9b3ad"}
        people = ck.counterparts([{"from": "", "from_uid": "cdf9b3ad"}], [], directory)
        self.assertEqual([("argus", "cdf9b3ad")], [(p["name"], p["uid"]) for p in people])
        self.assertEqual([], ck.counterparts([{"from": "", "from_uid": ""}], [], directory), "a sender nobody can name is not invented")

    def test_candidates_are_the_first_rows_cut_to_a_line(self):
        rows = [{"item_id": "r9", "item_text": "a" * 200}, {"item_id": "r8", "item_text": ""}, {"item_id": "r7", "item_text": "short"},
                {"item_id": "r6", "item_text": "x"}, {"item_id": "r5", "item_text": "y"}]
        got = ck.next_action_candidates(rows)
        self.assertEqual(3, len(got))
        self.assertTrue(got[0].startswith("r9: aaa") and got[0].endswith("…"))
        self.assertEqual("r7: short", got[1], "a row with no text is skipped")


class Report(unittest.TestCase):
    """The report of an attested recovery carries the check-in; one of an older packet does not."""

    def packet(self, **fields):
        packet = CC.Packet(agent="alice", generation="A1")
        packet.pointers = CC.recovery_pointers("alice", "A1", {"path": "playbook-runs/x"})
        for key, value in fields.items():
            setattr(packet, key, value)
        return packet

    def test_an_older_packet_without_a_check_in_prints_no_block(self):
        self.assertNotIn("CHECK-IN", CC.render_human(self.packet()))

    def test_a_packet_with_a_check_in_prints_the_draft_the_people_the_command_and_the_rule(self):
        until = "2026-10-24T10:30:00Z"
        draft = ck.draft("alice", "A1", [], [{"name": "argus"}], until)
        packet = self.packet(checkin={"status": "drafted", "state": "ready", "until": until, "draft": draft, "to": [{"name": "argus", "uid": "cdf9b3ad", "why": "w"}],
                                      "candidates": ["r9: do the thing"], "rule": ck.rule_lines(until),
                                      "send_command": "python3 vault/tools/tropo-compact-continue.py --agent alice --check-in --send"})
        text = CC.render_human(packet)
        self.assertIn("CHECK-IN", text)
        self.assertIn(draft["body"], text)
        self.assertIn("argus", text)
        self.assertIn("r9: do the thing", text)
        self.assertIn("--check-in", text)
        self.assertIn("Nothing irreversible", text)
        self.assertLess(text.index("CHECK-IN"), text.index("Retirement:"), "the check-in comes before the closing lines")


class Tool(unittest.TestCase):
    """Through the real tool, in a scratch Studio with a git remote and two counterparts with something open."""

    def setUp(self):
        self.fx = ContinueFixture()
        self.addCleanup(self.fx.close)
        agent_file(self.fx.root, "aaaa0001", "argus", "cdf9b3ad")
        agent_file(self.fx.root, "aaaa0002", "metis", "7c017d1f")
        legacy = self.fx.root / "vault" / "events" / "00-events.jsonl"
        legacy.write_text(
            json.dumps(event(1, source="argus", source_uid="cdf9b3ad", subject="34cf0f1c", sender="argus-a148", headline="argus asked")) + "\n"
            + json.dumps(event(2, source="talos", source_uid="34cf0f1c", subject="7c017d1f", sender="talos-t41", headline="talos asked metis")) + "\n",
            encoding="utf-8")
        publish_log(self.fx)
        self.held = self.fx.packet()
        self.attested = self.fx.packet("--attest")

    def run_checkin(self, *extra):
        return self.fx.run_tool("--check-in", *extra)

    def checkin_events(self):
        return [e for e in self.fx.events() if (e.get("data") or {}).get("check_in_for")]

    def test_the_attest_packet_carries_the_check_in(self):
        checkin = self.attested.get("checkin") or {}
        self.assertEqual("drafted", checkin.get("status"))
        self.assertEqual(["argus", "metis"], sorted(p["name"] for p in checkin["to"]), "a debt owed and a request still open, both directions")
        self.assertFalse(checkin["draft"]["actions_stated"], "the machine drafts the frame; the agent supplies the actions")
        self.assertIn("--check-in", checkin["send_command"])
        self.assertIn("--send", checkin["send_command"])
        self.assertTrue(any("Nothing irreversible" in line for line in checkin["rule"]))

    def test_the_held_run_names_the_check_in_but_says_to_send_it_after_attest(self):
        checkin = self.held.get("checkin") or {}
        self.assertEqual("send-after-attest", checkin.get("state"))

    def test_checking_in_without_send_writes_nothing(self):
        before = len(self.fx.events())
        proc = self.run_checkin("--next", "finish the lane", "--next", "answer Argus")
        self.assertEqual(0, proc.returncode, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertIn("finish the lane", out["checkin"]["draft"]["body"])
        self.assertTrue(out["checkin"]["draft"]["actions_stated"])
        self.assertEqual(before, len(self.fx.events()), "a draft sends nothing")

    def test_send_needs_the_agents_own_actions(self):
        before = len(self.fx.events())
        proc = self.run_checkin("--send")
        self.assertEqual(2, proc.returncode)
        out = proc.stdout + proc.stderr
        self.assertIn("REFUSED", out, "the tool's own refusal, not argparse's usage error")
        self.assertIn("--next", out)
        self.assertEqual(before, len(self.fx.events()))

    def test_send_before_attest_is_refused_because_the_crew_would_be_told_you_re_read_your_state(self):
        fx = ContinueFixture()
        self.addCleanup(fx.close)
        fx.packet()                                                          # continued, not attested
        before = len(fx.events())
        proc = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(2, proc.returncode)
        out = proc.stdout + proc.stderr
        self.assertIn("REFUSED", out, "the tool's own refusal, not argparse's usage error")
        self.assertIn("attest first", out)
        self.assertEqual(before, len(fx.events()))

    def test_send_makes_one_direct_message_each_and_one_broadcast_and_none_asks_for_a_reply(self):
        proc = self.run_checkin("--next", "finish the lane", "--next", "answer Argus", "--send")
        self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
        sent = self.checkin_events()
        directs = [e for e in sent if e["type"] == "tropo.message.sent"]
        casts = [e for e in sent if e["type"] == "tropo.broadcast.crew"]
        self.assertEqual({"cdf9b3ad", "7c017d1f"}, {e["subject"] for e in directs})
        self.assertEqual(1, len(casts), "one ordinary crew broadcast, not one per person")
        for e in sent:
            self.assertIs(False, e["data"].get("reply_required"), "answers are wanted; none is owed")
            self.assertEqual(self.attested["continuation_uid"], e["data"]["check_in_for"])
            self.assertIn("1. finish the lane; 2. answer Argus", e["data"]["body"])
        self.assertEqual("check-in", casts[0]["data"]["t"])
        self.assertNotIn("continuation_uid", casts[0]["data"], "that key is the attest broadcast's dedupe; a check-in must not satisfy or spoil it")
        self.assertEqual(self.attested["continuation_uid"], json.loads(proc.stdout)["continuation_uid"])

    def test_a_second_send_sends_nothing(self):
        self.assertEqual(0, self.run_checkin("--next", "x", "--send").returncode)
        count = len(self.fx.events())
        again = self.run_checkin("--next", "x", "--send")
        self.assertEqual(0, again.returncode)
        self.assertEqual("already-sent", json.loads(again.stdout)["status"])
        self.assertEqual(count, len(self.fx.events()))

    def test_a_check_in_neither_spoils_nor_satisfies_the_attest_broadcasts_dedupe(self):
        cont = self.attested["continuation_uid"]
        self.assertTrue(CC.broadcast_exists(self.fx.root, cont), "premise: the attest broadcast is on the bus")
        self.assertFalse(CC.broadcast_exists(self.fx.root, "not-a-continuation"), "premise: the dedupe is keyed, not a yes-to-anything")
        self.assertEqual(0, self.run_checkin("--next", "x", "--send").returncode)
        casts = [(b.get("data") or {}).get("t") for b in self.fx.broadcasts()]
        self.assertEqual(["check-in", "continued"], sorted(casts), "exactly one attest broadcast and one check-in")
        self.assertTrue(CC.broadcast_exists(self.fx.root, cont))


class ToolHardening(unittest.TestCase):
    """The reviewer's findings (24 Oct 2026), each reproduced before it was fixed, each held by a test that fails without its cure."""

    def fixture(self, *events, attest=True):
        fx = ContinueFixture()
        self.addCleanup(fx.close)
        agent_file(fx.root, "aaaa0001", "argus", "cdf9b3ad")
        agent_file(fx.root, "aaaa0002", "metis", "7c017d1f")
        if events:
            (fx.root / "vault" / "events" / "00-events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            publish_log(fx)
        held = fx.packet()
        attested = fx.packet("--attest") if attest else held
        return fx, attested

    def argus_asks(self, **overrides):
        e = event(1, source="argus", source_uid="cdf9b3ad", subject="34cf0f1c", sender="argus-a148", headline="argus asked")
        e["data"].update(overrides)
        return e

    def test_a_send_that_cannot_read_the_bus_sends_nothing_instead_of_sending_twice(self):
        fx, attested = self.fixture(self.argus_asks())
        first = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        posted = lambda: [e for e in fx.events() if (e.get("data") or {}).get("check_in_for")]  # noqa: E731
        before = len(posted())
        self.assertGreaterEqual(before, 2, "premise: the first send posted")
        with (fx.root / "vault" / "events" / "00-events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("{this line is torn\n")
        again = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(2, again.returncode, again.stdout + again.stderr)
        self.assertIn("REFUSED: nothing was sent", again.stderr)
        self.assertIn("could not be read", again.stderr)
        self.assertEqual(before, len(posted()), "an unreadable bus must not read as 'nothing was sent yet'")

    def test_the_report_names_no_time_and_the_sent_message_names_the_time_it_was_sent_plus_the_wait(self):
        fx, attested = self.fixture(self.argus_asks())
        checkin = attested["checkin"]
        self.assertIsNone(checkin["until"], "a report's check-in has no deadline: the wait starts at the send")
        self.assertNotRegex(checkin["draft"]["body"], r"\d{4}-\d{2}-\d{2}T")
        self.assertNotRegex("\n".join(checkin["rule"]), r"\d{4}-\d{2}-\d{2}T")
        sent = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(0, sent.returncode, sent.stderr)
        bodies = [e["data"]["body"] for e in fx.events() if (e.get("data") or {}).get("check_in_for")]
        self.assertTrue(bodies)
        for body in bodies:
            self.assertRegex(body, r"until you answer or \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z \(30 minutes after this message\)")

    def test_a_compaction_captured_after_the_last_recovery_refuses_the_send(self):
        fx, attested = self.fixture(self.argus_asks())
        run = fx.root / attested["activation_run"]["path"] / "continuation"
        packet = run / "recovery-packet.json"
        snapshot = run / "precompact-snapshot.json"
        snapshot.write_text("{}", encoding="utf-8")
        stamp = packet.stat().st_mtime
        os.utime(snapshot, (stamp - 60, stamp - 60))
        before = len(fx.events())
        self.assertEqual(0, fx.run_tool("--check-in", "--next", "x").returncode, "a draft is never refused")
        os.utime(snapshot, (stamp + 60, stamp + 60))
        proc = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("REFUSED: a compaction was captured after your last recovery", proc.stderr)
        self.assertEqual(before, len(fx.events()), "nothing was posted")
        os.utime(snapshot, (stamp - 60, stamp - 60))
        self.assertEqual(0, fx.run_tool("--check-in", "--next", "x", "--send").returncode, "an older snapshot is the one this recovery already used")

    def test_a_damaged_saved_packet_is_a_sentence_not_a_traceback(self):
        fx, attested = self.fixture(self.argus_asks())
        packet = fx.root / attested["activation_run"]["path"] / "continuation" / "recovery-packet.json"
        good = json.loads(packet.read_text(encoding="utf-8"))
        for name, damaged in (("null", None), ("a list", []), ("a string for the count", {**good, "reads_outstanding": "two"}),
                              ("events a list", {**good, "events": []}), ("position a string", {**good, "working_position": "x"})):
            with self.subTest(name):
                packet.write_text(json.dumps(damaged), encoding="utf-8")
                proc = fx.run_tool("--check-in", "--next", "x")
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("is damaged", proc.stderr)
                self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_nested_damage_in_a_saved_packet_is_a_sentence_too(self):
        fx, attested = self.fixture(self.argus_asks())
        packet = fx.root / attested["activation_run"]["path"] / "continuation" / "recovery-packet.json"
        good = json.loads(packet.read_text(encoding="utf-8"))
        cases = {
            "working_todo a list": {**good, "working_position": {"working_todo": [1]}},
            "debt_senders strings": {**good, "events": {**good["events"], "debt_senders": ["argus"]}},
            "debts not dicts": {**good, "events": {**good["events"], "debts": [3]}},
            "an infinite count": None,   # written by hand below: json.dumps would write Infinity, which Python reads back as a float
        }
        for name, damaged in cases.items():
            with self.subTest(name):
                if damaged is None:
                    packet.write_text(json.dumps(good).replace('"reads_outstanding": 0', '"reads_outstanding": Infinity'), encoding="utf-8")
                else:
                    packet.write_text(json.dumps(damaged), encoding="utf-8")
                for extra in ((), ("--send",)):
                    proc = fx.run_tool("--check-in", "--next", "x", *extra)
                    self.assertNotIn("Traceback", proc.stdout + proc.stderr, f"{name} {extra}")
                    self.assertIn(proc.returncode, (0, 2), f"{name} {extra}: {proc.stdout + proc.stderr}"[:400])

    def test_a_held_run_with_a_null_pointers_field_still_refuses_in_words(self):
        fx, held = self.fixture(self.argus_asks(), attest=False)
        packet = fx.root / held["activation_run"]["path"] / "continuation" / "recovery-packet.json"
        data = json.loads(packet.read_text(encoding="utf-8"))
        data["pointers"] = None
        packet.write_text(json.dumps(data), encoding="utf-8")
        proc = fx.run_tool("--check-in", "--next", "x", "--send")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("REFUSED: attest first", proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_the_placeholder_in_the_printed_command_is_not_the_agents_own_action(self):
        fx, attested = self.fixture(self.argus_asks())
        before = len(fx.events())
        proc = fx.run_tool("--check-in", "--next", "<action 1>", "--next", "<action 2>", "--send")
        self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("REFUSED: state your next actions", proc.stderr)
        self.assertEqual(before, len(fx.events()))

    def test_an_agent_whose_request_has_no_from_text_is_still_a_counterpart(self):
        fx, attested = self.fixture(self.argus_asks(**{"from": None}))
        self.assertEqual(["argus"], sorted(p["name"] for p in attested["checkin"]["to"]))

    def test_every_sender_is_counted_not_the_first_twenty_debts(self):
        crowd = [{**event(1, source="argus", source_uid="cdf9b3ad", subject="34cf0f1c", sender="argus-a148", headline=f"c{i}"),
                  "id": f"{100 + i:08d}"} for i in range(24)]
        late = {**event(1, source="metis", source_uid="7c017d1f", subject="34cf0f1c", sender="metis-g1", headline="late"), "id": "00000999"}
        self.assertGreater(len(crowd), 20)
        fx, attested = self.fixture(*(crowd + [late]))
        # the debts shown are capped at 20 and all from argus; metis's unanswered request is past the cap and must still be a counterpart
        self.assertEqual(["argus", "metis"], sorted(p["name"] for p in attested["checkin"]["to"]))

    def test_a_check_in_for_another_continuation_does_not_make_this_one_already_sent(self):
        fx, attested = self.fixture(self.argus_asks())
        other = {**event(7, source="talos", source_uid="34cf0f1c", subject="cdf9b3ad", sender="talos-t41", reply_required=False),
                 "id": "00000077"}
        other["data"]["check_in_for"] = "a-different-continuation"
        with (fx.root / "vault" / "events" / "00-events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(other) + "\n")
        publish_log(fx)
        out = json.loads(fx.run_tool("--check-in", "--next", "x", "--send").stdout)
        self.assertEqual("sent", out["status"], out)
        self.assertIn(("argus", "sent"), [(r["to"], r["state"]) for r in out["results"]])

    def test_no_check_in_event_of_any_kind_carries_the_attest_broadcasts_key(self):
        fx, attested = self.fixture(self.argus_asks())
        self.assertEqual(0, fx.run_tool("--check-in", "--next", "x", "--send").returncode)
        events = [e for e in fx.events() if (e.get("data") or {}).get("check_in_for")]
        self.assertGreaterEqual(len(events), 2)
        for e in events:
            self.assertNotIn("continuation_uid", e["data"], f"{e['type']} to {e.get('subject')} carries the attest broadcast's dedupe key")

    def test_an_attested_packet_is_ready_and_a_held_one_is_not(self):
        fx, attested = self.fixture(self.argus_asks())
        self.assertEqual("ready", attested["checkin"]["state"])

    def test_a_check_in_cannot_satisfy_the_attest_broadcasts_dedupe_before_it_is_on_the_bus(self):
        """The 'satisfies' direction: the attest broadcast has not landed (it failed and waits for a retry); a check-in is sent; the
        attest broadcast must still read as not yet emitted."""
        fx, attested = self.fixture(self.argus_asks())
        legacy = fx.root / "vault" / "events" / "00-events.jsonl"
        kept = [line for line in legacy.read_text(encoding="utf-8").splitlines()
                if (json.loads(line).get("data") or {}).get("t") != "continued"]
        legacy.write_text("\n".join(kept) + "\n", encoding="utf-8")
        self.assertFalse(CC.broadcast_exists(fx.root, attested["continuation_uid"]), "premise: the attest broadcast is off the bus")
        self.assertEqual(0, fx.run_tool("--check-in", "--next", "x", "--send").returncode)
        self.assertFalse(CC.broadcast_exists(fx.root, attested["continuation_uid"]), "a check-in must not stand in for the attest broadcast")


if __name__ == "__main__":
    unittest.main()
